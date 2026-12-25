"""Durable, idempotent handoff from the private Telegram bot into StreamCore."""
import hashlib
import os
import re
import sqlite3
import tempfile
import time
from pathlib import Path

from telegram_ingest import (DOCUMENT, KINDS, MAX_DOWNLOAD_BYTES, ImportRejected,
                             Retryable, _safe_filename)

MAX_RETAINED_FILES = 200
MAX_RETAINED_BYTES = 512 * 1024 * 1024
_SOURCE_ID = re.compile(r"telegram:[1-9][0-9]{0,19}:[0-9]{1,19}")


def init(db):
    # A receipt survives media deletion: a retried Telegram update must not
    # resurrect an item deleted by the user. No secrets or Telegram file IDs.
    db.execute("""CREATE TABLE IF NOT EXISTS telegram_import_receipts (
        source_id TEXT PRIMARY KEY, file TEXT NOT NULL UNIQUE, created INTEGER NOT NULL
    )""")


def _quota(db, size):
    count, total = db.execute(
        """SELECT COUNT(*),COALESCE(SUM(m.bytes),0)
           FROM telegram_import_receipts r JOIN media m ON m.file=r.file"""
    ).fetchone()
    if count >= MAX_RETAINED_FILES or total+size > MAX_RETAINED_BYTES:
        raise ImportRejected("Telegram library quota")


def _digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").digest()


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def store(connect, media, inspect, upload_limit, valid_ext, path, filename, kind, source_id):
    """Staged file -> verified media + receipt committed together.

    The deterministic opaque filename allows a retry to recover an orphan from
    a crash between durable filesystem publication and the SQLite commit.
    Files are copied outside the SQLite write lock; no existing item is
    overwritten. Documents are saved as bytes only, not parsed/extracted.
    """
    if not isinstance(source_id,str) or not _SOURCE_ID.fullmatch(source_id):
        raise ImportRejected("Invalid source ID")
    filename = _safe_filename(filename)
    suffix = Path(filename).suffix.lower()
    if KINDS.get(suffix) != kind:
        raise ImportRejected("Unsupported Telegram file kind")
    if kind == "document":
        if suffix not in DOCUMENT:
            raise ImportRejected("Unsupported document")
        limit = MAX_DOWNLOAD_BYTES
    else:
        # E.g. WebM offered by Telegram is not a verified StreamCore H.264
        # source. Reject rather than mislabel it as playable video.
        if suffix not in valid_ext:
            raise ImportRejected("Unsupported playback format")
        limit = min(MAX_DOWNLOAD_BYTES, upload_limit(suffix))
    path = Path(path)
    media = Path(media)
    if path.is_symlink() or not path.is_file():
        raise ImportRejected("Invalid staged file")
    size = path.stat().st_size
    if not 0 < size <= limit:
        raise ImportRejected("Telegram file limit")
    name = hashlib.sha256(("streamcore-telegram-v1:"+source_id).encode()).hexdigest()[:32]+suffix
    destination = media / name
    with connect() as db:
        if db.execute("SELECT 1 FROM telegram_import_receipts WHERE source_id=?",(source_id,)).fetchone():
            return
        _quota(db,size)
    fd, staged = tempfile.mkstemp(prefix=".telegram-copy-", suffix=suffix, dir=media)
    staged = Path(staged)
    try:
        total = 0
        with os.fdopen(fd,"wb") as out, path.open("rb") as source:
            while chunk := source.read(65536):
                total += len(chunk)
                if total > limit:
                    raise ImportRejected("Telegram file limit")
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if total != size:
            raise Retryable("Staged file changed")
        if kind == "document":
            duration = 0.0
        else:
            try:
                actual_kind, duration = inspect(staged)
            except ValueError:
                raise ImportRejected("Unsupported media content") from None
            if actual_kind != kind:
                raise ImportRejected("Telegram media kind mismatch")
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM telegram_import_receipts WHERE source_id=?",(source_id,)).fetchone():
                return
            _quota(db,total)
            if db.execute("SELECT 1 FROM media WHERE file=?",(name,)).fetchone():
                raise Retryable("Library publication collision")
            if destination.exists() or destination.is_symlink():
                # Recover only an identical regular orphan; never overwrite
                # an unrelated file or follow a symlink.
                if (destination.is_symlink() or not destination.is_file() or
                    destination.stat().st_size != total or _digest(destination)!=_digest(staged)):
                    raise Retryable("Library publication collision")
            else:
                staged.replace(destination)
                _fsync_dir(media)
            now=int(time.time())
            db.execute("INSERT INTO media(file,name,bytes,duration,created,kind) VALUES(?,?,?,?,?,?)",
                       (name,filename,total,duration,now,kind))
            db.execute("INSERT INTO telegram_import_receipts(source_id,file,created) VALUES(?,?,?)",
                       (source_id,name,now))
    except (OSError,sqlite3.Error):
        # If filesystem publication succeeded but DB commit failed, keep only
        # the opaque orphan. The same source ID can safely recover it.
        raise Retryable("Telegram library temporarily unavailable") from None
    finally:
        staged.unlink(missing_ok=True)
