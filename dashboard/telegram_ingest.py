"""Opt-in, owner-only Telegram media ingestion with no Telegram dependencies.

Only Telegram file IDs received by the configured private bot are downloaded.
No user-supplied URLs, execution, extraction, or raw API/error logging. The
library callback must perform the application's content validation and durable,
idempotent storage; see TelegramImporter for the exact contract.
"""
from __future__ import annotations

import fcntl
import http.client
import json
import os
import re
import ssl
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import BinaryIO, Callable
from urllib import error, request

MAX_DOWNLOAD_BYTES = 20_000_000  # conservative official hosted Bot API limit
MAX_JSON_BYTES = 1_048_576
CHUNK = 64 * 1024
IMAGE = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO = {".mp4", ".mov", ".mkv", ".webm"}
AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac"}
# Documents are opaque downloads, never a scene, preview, or extracted archive.
DOCUMENT = {".pdf", ".txt", ".csv", ".docx", ".xlsx", ".pptx", ".zip"}
KINDS = {ext: kind for kind, extensions in
         (("image", IMAGE), ("video", VIDEO), ("audio", AUDIO), ("document", DOCUMENT))
         for ext in extensions}
_TOKEN = re.compile(r"([1-9][0-9]{0,19}):[A-Za-z0-9_-]{20,128}")
_FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,512}")
_PATH_COMPONENT = re.compile(r"[A-Za-z0-9_.-]{1,200}")
_API_METHODS = {"getUpdates", "getFile", "sendMessage"}


class ImportRejected(Exception):
    """Permanent refusal: safe to acknowledge update without retrying."""


class Retryable(Exception):
    """Temporary failure: retain offset and retry with bounded backoff."""


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never send credentials or fetched data to a redirect target.
        return None


def _int(value, minimum=0, maximum=2**63 - 2):
    return type(value) is int and minimum <= value <= maximum


def _token_parts(token):
    match = _TOKEN.fullmatch(token) if isinstance(token, str) else None
    if not match:
        raise ValueError("Invalid Telegram bot credentials")
    return match.group(1)


def _safe_filename(name):
    if not isinstance(name, str):
        raise ImportRejected("Unsupported filename")
    name = unicodedata.normalize("NFC", name).strip()
    if (not name or name in {".", ".."} or "/" in name or "\\" in name or
            ":" in name or any(unicodedata.category(c).startswith("C") for c in name) or
            len(name.encode("utf-8")) > 180):
        raise ImportRejected("Unsupported filename")
    if Path(name).suffix.lower() not in KINDS:
        raise ImportRejected("Unsupported file format")
    return name


def _bounded_size(value, maximum):
    if value is None:
        return None
    if not _int(value, 1, maximum):
        raise ImportRejected("File exceeds supported size or is empty")
    return value


class TelegramAPI:
    """Small TLS-only client; caller never receives a secret-bearing exception."""
    def __init__(self, token: str, *, max_bytes: int = MAX_DOWNLOAD_BYTES):
        self.bot_id = _token_parts(token)
        if not _int(max_bytes, 1, MAX_DOWNLOAD_BYTES):
            raise ValueError("Invalid download limit")
        self._token = token
        self.max_bytes = max_bytes
        # Disable environment proxies and redirects. TLS chain/hostname verified
        # by the platform trust store; Telegram's API hostname is not configurable.
        self._opener = request.build_opener(request.ProxyHandler({}),
            request.HTTPSHandler(context=ssl.create_default_context()), _NoRedirect())

    def _open(self, req, timeout):
        try:
            res = self._opener.open(req, timeout=timeout)
            if res.geturl() != req.full_url:
                res.close()
                raise ImportRejected("Unexpected Telegram response location")
            return res
        except error.HTTPError as exc:
            code = exc.code
            exc.close()
            if 300 <= code < 400:
                raise ImportRejected("Telegram redirects are not accepted") from None
            if code == 400 and req.full_url.endswith("/getFile"):
                raise ImportRejected("File unavailable through Telegram Bot API") from None
            raise Retryable("Telegram request temporarily unavailable") from None
        except (OSError, error.URLError, http.client.HTTPException, ValueError):
            raise Retryable("Telegram request temporarily unavailable") from None

    def call(self, method, **params):
        if method not in _API_METHODS:
            raise ImportRejected("Unsupported Telegram method")
        url = f"https://api.telegram.org/bot{self._token}/{method}"
        req = request.Request(url, data=json.dumps(params).encode("utf-8"),
                              headers={"Content-Type":"application/json"}, method="POST")
        timeout = 30 if method == "getUpdates" else 12
        try:
            with self._open(req, timeout) as res:
                payload = res.read(MAX_JSON_BYTES + 1)
            if len(payload) > MAX_JSON_BYTES:
                raise Retryable("Telegram response too large")
            result = json.loads(payload)
        except (OSError, http.client.HTTPException, ValueError, UnicodeError):
            raise Retryable("Invalid Telegram response") from None
        if not isinstance(result, dict) or result.get("ok") is not True:
            if method == "getFile" and isinstance(result, dict) and result.get("error_code") == 400:
                raise ImportRejected("File unavailable through Telegram Bot API")
            raise Retryable("Telegram method temporarily unavailable")
        return result.get("result")

    def download(self, path: str, destination: BinaryIO, expected_size=None):
        if (not isinstance(path, str) or len(path)>512 or
                any(not _PATH_COMPONENT.fullmatch(p) or p in {".", ".."}
                    for p in path.split("/"))):
            raise ImportRejected("Unsupported Telegram file path")
        expected_size = _bounded_size(expected_size, self.max_bytes)
        url = f"https://api.telegram.org/file/bot{self._token}/{path}"
        req = request.Request(url, method="GET")
        start = time.monotonic()
        total = 0
        try:
            with self._open(req, 12) as res:
                header = res.headers.get("Content-Length")
                declared = None
                if header is not None:
                    if not re.fullmatch(r"[0-9]{1,16}", str(header)):
                        raise ImportRejected("Invalid file length")
                    declared = _bounded_size(int(header), self.max_bytes)
                    if expected_size is not None and declared != expected_size:
                        raise Retryable("Telegram file length changed")
                while True:
                    if time.monotonic() - start > 90:
                        raise Retryable("Telegram download timed out")
                    chunk = getattr(res,"read1",res.read)(min(CHUNK, self.max_bytes - total + 1))
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > self.max_bytes:
                        raise ImportRejected("File exceeds supported size")
                    destination.write(chunk)
        except (OSError, error.URLError, http.client.HTTPException, ValueError):
            raise Retryable("Telegram file download unsuccessful") from None
        if not total:
            raise ImportRejected("Empty Telegram file")
        if ((declared is not None and total != declared) or
                (expected_size is not None and total != expected_size)):
            raise Retryable("Telegram file incomplete")
        return total


class TelegramImporter:
    """Persist one update at a time, only after durable application acceptance.

    ingest(path, filename, kind, source_id) is called with a private bounded
    staging file. It MUST perform content validation, library quotas, and
    atomically/idempotently persist by UNIQUE source_id, including retries
    after a crash between the library commit and this checkpoint. Do not
    reference the staging path after return: it is always removed. Raise
    ImportRejected (permanent invalid content) or Retryable (transient).
    Documents are opaque attachments, NEVER executed, previewed inline or
    unpacked. Media kinds still require actual validation by the library.
    The importer stores only numeric bot/owner/offset, never token or file ID.
    """
    def __init__(self, token: str, owner_id: int, staging_dir: Path, state_path: Path,
                 ingest: Callable, *, api=None):
        self.bot_id = _token_parts(token)
        if not _int(owner_id, 1, 2**52 - 1):
            raise ValueError("Telegram owner ID must be a positive numeric ID")
        self.owner_id = owner_id
        self.staging_dir = Path(staging_dir)
        self.state_path = Path(state_path)
        self.ingest = ingest
        self.api = api if api is not None else TelegramAPI(token)
        self.staging_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._offset = self._load_offset()
        self._stop_event = None

    def _load_offset(self):
        try:
            with self.state_path.open("rb") as state:
                raw = state.read(4097)
        except FileNotFoundError:
            return 0
        except OSError:
            raise Retryable("Cannot read Telegram checkpoint") from None
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or len(raw)>4096 or not _int(data.get("offset")):
                raise ValueError
        except (ValueError, UnicodeError):
            raise Retryable("Invalid Telegram checkpoint") from None
        # Changing bot or owner should not reuse a different bot's offset.
        if data.get("bot_id") != self.bot_id or data.get("owner_id") != self.owner_id:
            return 0
        return data["offset"]

    def _checkpoint(self, next_offset):
        fd, temporary = tempfile.mkstemp(prefix=".telegram-state-", dir=self.state_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump({"bot_id":self.bot_id,"owner_id":self.owner_id,"offset":next_offset},out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temporary, self.state_path)
            # Avoid a checkpoint disappearing across a power loss.
            dirfd = os.open(self.state_path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        except OSError:
            raise Retryable("Cannot save Telegram checkpoint") from None
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._offset = next_offset

    def _authorized_message(self, update):
        m = update.get("message")
        if not isinstance(m, dict):
            return None
        sender, chat = m.get("from"), m.get("chat")
        if not isinstance(sender, dict) or not isinstance(chat, dict):
            return None
        if (type(sender.get("id")) is not int or sender.get("id") != self.owner_id or
                sender.get("is_bot") is not False or chat.get("type") != "private" or
                type(chat.get("id")) is not int or chat.get("id") != self.owner_id):
            return None
        return m

    def _attachment(self, message, uid):
        # Telegram advertises ordered photo variants; choose largest available.
        if "photo" in message:
            photos = message["photo"]
            if not isinstance(photos, list) or not photos:
                raise ImportRejected("Unsupported photo")
            valid = [p for p in photos[:16] if isinstance(p, dict) and
                     _int(p.get("width"),1,100000) and _int(p.get("height"),1,100000)]
            if not valid:
                raise ImportRejected("Unsupported photo")
            obj = max(valid, key=lambda p:(p["width"]*p["height"],p.get("file_size") if _int(p.get("file_size")) else 0))
            expected, fallback = "image", f"telegram-{uid}.jpg"
        else:
            selected = next((k for k in ("audio","voice","video","animation","document")
                             if k in message),None)
            if selected is None:
                return None
            obj = message[selected]
            if not isinstance(obj, dict):
                raise ImportRejected("Unsupported attachment")
            expected = {"audio":"audio","voice":"audio","video":"video","animation":"video"}.get(selected)
            ext = {"audio":".mp3","voice":".ogg","video":".mp4","animation":".mp4"}.get(selected)
            mime = obj.get("mime_type")
            if not obj.get("file_name") and mime is not None:
                # Telegram may not preserve a name. Infer extension only from
                # known MIME hints; the library still probes actual content.
                ext = {
                    "audio/mpeg":".mp3", "audio/mp4":".m4a", "audio/x-m4a":".m4a",
                    "audio/aac":".aac", "audio/wav":".wav", "audio/x-wav":".wav",
                    "audio/ogg":".ogg", "audio/opus":".opus", "audio/flac":".flac",
                    "video/mp4":".mp4", "video/webm":".webm", "video/quicktime":".mov",
                    "video/x-matroska":".mkv", "application/pdf":".pdf",
                    "text/plain":".txt", "text/csv":".csv",
                }.get(mime.lower() if isinstance(mime,str) else "")
            fallback = f"telegram-{uid}{ext}" if ext else None
        name = _safe_filename(obj.get("file_name") or fallback)
        kind = KINDS[Path(name).suffix.lower()]
        if expected is not None and kind != expected:
            raise ImportRejected("Attachment type and extension do not match")
        fid = obj.get("file_id")
        if not isinstance(fid,str) or not _FILE_ID.fullmatch(fid):
            raise ImportRejected("Invalid Telegram file ID")
        size = _bounded_size(obj.get("file_size"), MAX_DOWNLOAD_BYTES)
        return fid,name,kind,size

    def _import(self, attachment, source_id):
        fid,name,kind,known_size = attachment
        info = self.api.call("getFile", file_id=fid)
        if not isinstance(info,dict):
            raise Retryable("Invalid Telegram file metadata")
        expected_size = _bounded_size(info.get("file_size"), MAX_DOWNLOAD_BYTES)
        if expected_size is None:
            expected_size = known_size
        fd, temp = tempfile.mkstemp(prefix="telegram-stage-", suffix=Path(name).suffix.lower(),dir=self.staging_dir)
        path = Path(temp)
        try:
            with os.fdopen(fd,"wb") as destination:
                self.api.download(info.get("file_path"), destination, expected_size)
            actual_size=path.stat().st_size
            _bounded_size(actual_size,MAX_DOWNLOAD_BYTES)
            if expected_size is not None and actual_size != expected_size:
                raise Retryable("Telegram file incomplete")
            if self._stop_event is not None and self._stop_event.is_set():
                raise Retryable("Telegram importer is stopping")
            self.ingest(path,name,kind,source_id)
        except (ImportRejected, Retryable):
            raise
        except Exception:
            # Callback may include paths or exception strings; do not leak them.
            raise Retryable("Telegram library ingestion temporarily failed") from None
        finally:
            path.unlink(missing_ok=True)

    def _reply(self, text):
        try:
            self.api.call("sendMessage",chat_id=self.owner_id,text=text)
        except (ImportRejected,Retryable):
            pass  # durable receipt already exists; never re-import to resend reply

    def poll_once(self):
        result = self.api.call("getUpdates",offset=self._offset,limit=10,timeout=20,
                               allowed_updates=["message"])
        if not isinstance(result,list) or len(result)>100:
            raise Retryable("Invalid Telegram update batch")
        valid = [u for u in result if isinstance(u,dict) and _int(u.get("update_id"))]
        count = 0
        for update in sorted(valid,key=lambda u:u["update_id"]):
            if self._stop_event is not None and self._stop_event.is_set():
                break
            uid=update["update_id"]
            if uid < self._offset:
                continue
            message=self._authorized_message(update)
            reply=None
            if message is not None:
                try:
                    attachment=self._attachment(message,uid)
                    if attachment:
                        self._import(attachment,f"telegram:{self.bot_id}:{uid}")
                        reply="✅ فایل در کتابخانه StreamCore ذخیره شد."
                    else:
                        reply="فایل مجاز صوتی، تصویری، ویدئویی یا سند را مستقیماً برای ربات بفرستید. سقف دریافت تلگرام ۲۰ مگابایت است."
                except ImportRejected:
                    reply="⚠️ فایل پذیرفته نشد؛ سقف دریافت ۲۰ مگابایت است. ویدئو باید MP4/MOV/MKV با کدک H.264 باشد؛ نوع، حجم و اعتبار محتوا را بررسی کنید."
            self._checkpoint(uid+1)
            if reply:
                self._reply(reply)
            count+=1
        return count

    def run(self, stop_event: threading.Event):
        """One optional polling worker, stop cooperatively (no external webhook)."""
        lock_path=self.state_path.with_suffix(self.state_path.suffix+".lock")
        with os.fdopen(os.open(lock_path,os.O_CREAT|os.O_RDWR,0o600),"rb") as lock:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                return
            self._stop_event = stop_event
            # Re-read after lock: an earlier worker may have advanced offset.
            # Leftover private staging files from an interrupted worker are
            # never used or published. Remove only our known staging names.
            for path in self.staging_dir.glob("telegram-stage-*"):
                try:
                    if not path.is_symlink() and path.is_file():
                        path.unlink()
                except OSError:
                    pass
            backoff=2
            while not stop_event.is_set():
                try:
                    self._offset=self._load_offset()
                    count=self.poll_once()
                    backoff=2
                    if not count:
                        stop_event.wait(1)
                except (Retryable,ImportRejected,OSError):
                    stop_event.wait(backoff)
                    backoff=min(backoff*2,60)
