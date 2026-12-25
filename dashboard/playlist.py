"""Bounded local-file playback queues. A single FFmpeg process copies H.264."""
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

MAX_ITEMS = 32
SAFE_FILE = re.compile(r"[a-f0-9]{32}\.(mp4|mov|mkv)")
SAFE_CHANNEL = re.compile(r"[a-z][a-z0-9_-]{2,39}")
FORMAT = {".mp4":"mov",".mov":"mov",".mkv":"matroska"}


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS playlist_items (
        channel TEXT NOT NULL, position INTEGER NOT NULL, file TEXT NOT NULL,
        PRIMARY KEY(channel, position))""")


def files(db, channel):
    return [r[0] for r in db.execute(
        "SELECT file FROM playlist_items WHERE channel=? ORDER BY position", (channel,))]


def replace(db, channel, names):
    db.execute("DELETE FROM playlist_items WHERE channel=?", (channel,))
    db.executemany("INSERT INTO playlist_items(channel,position,file) VALUES(?,?,?)",
                   [(channel, i, name) for i, name in enumerate(names)])


def references(db, name):
    return bool(db.execute("SELECT 1 FROM playlist_items WHERE file=? LIMIT 1", (name,)).fetchone())


def safe_path(root, name):
    if not isinstance(name, str) or not SAFE_FILE.fullmatch(name):
        raise ValueError("نام فایل صف پخش معتبر نیست.")
    path = (root / name).resolve()
    if not path.is_relative_to(root) or path != root / name or not path.is_file():
        raise ValueError("فایل صف پخش روی سرور وجود ندارد.")
    return path


def signature(path, timeout=5):
    # Force the actual supported container and disallow remote protocols.
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
             "-f", FORMAT[path.suffix], "-show_streams", "-show_data_hash", "sha256",
             "-of", "json", str(path)], capture_output=True, timeout=timeout, check=True)
        streams = json.loads(proc.stdout)["streams"]
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError("اطلاعات فنی یکی از ویدئوهای صف قابل خواندن نیست.") from error
    kinds = [s.get("codec_type") for s in streams]
    if kinds.count("video") != 1 or kinds.count("audio") > 1 or len(kinds) != kinds.count("video")+kinds.count("audio"):
        raise ValueError("هر فایل باید یک مسیر ویدئو و حداکثر یک مسیر صدا داشته باشد.")
    result = []
    for s in streams:
        if s["codec_type"] == "video":
            if s.get("codec_name") != "h264" or not s.get("extradata_hash"):
                raise ValueError("ویدئوهای صف باید H.264 باشند.")
            keys = ("codec_type","codec_name","profile","width","height","pix_fmt",
                    "sample_aspect_ratio","field_order","r_frame_rate","time_base","extradata_hash")
        else:
            if s.get("codec_name") != "aac" or not s.get("extradata_hash"):
                raise ValueError("صدای صف باید AAC باشد یا فایل بدون صدا باشد.")
            keys = ("codec_type","codec_name","sample_rate","channels","channel_layout",
                    "time_base","extradata_hash")
        result.append(tuple(s.get(key) for key in keys))
    return FORMAT[path.suffix], tuple(result)


def validate(db, media, names):
    if not 1 <= len(names) <= MAX_ITEMS:
        raise ValueError("صف باید بین ۱ تا ۳۲ ویدئو داشته باشد.")
    expected = None
    stamps = {}
    deadline = time.monotonic() + 20
    for name in dict.fromkeys(names):
        path = safe_path(media, name)
        row = db.execute("SELECT kind FROM media WHERE file=?", (name,)).fetchone()
        if not row or row[0] != "video":
            raise ValueError("فقط ویدئوهای کتابخانه رسانه مجازند.")
        before = path.stat()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("بررسی صف پخش بیش از حد طول کشید؛ تعداد فایل‌ها را کاهش دهید.")
        current = signature(path, timeout=min(remaining, 5))
        after = path.stat()
        if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
            raise ValueError("فایل در حال تغییر است؛ دوباره تلاش کنید.")
        if expected is not None and current != expected:
            raise ValueError("ویدئوها از نظر فرمت، وضوح، نرخ فریم یا صدا سازگار نیستند؛ ابتدا یکسان‌سازی کنید.")
        expected = current
        stamps[name] = (after.st_size,after.st_mtime_ns)
    return stamps


def recheck(db, media, stamps):
    for name, stamp in stamps.items():
        path = safe_path(media, name)
        row = db.execute("SELECT kind FROM media WHERE file=?", (name,)).fetchone()
        stat = path.stat()
        if not row or row[0] != "video" or (stat.st_size, stat.st_mtime_ns) != stamp:
            raise ValueError("فایل صف تغییر کرده است؛ دوباره تلاش کنید.")


def manifest(media, data, channel, names):
    if not SAFE_CHANNEL.fullmatch(channel) or not 1 <= len(names) <= MAX_ITEMS:
        raise ValueError("صف پخش معتبر نیست.")
    paths = [safe_path(media, name) for name in names]
    # ffconcat single-quote syntax: close quote, escape apostrophe, reopen.
    # Reject newline/control characters in the configured media root.
    if any(ord(c)<32 for c in str(media)):
        raise ValueError("مسیر کتابخانه رسانه معتبر نیست.")
    body = "ffconcat version 1.0\n" + "".join(
        "file '" + str(path).replace("'", "'\\''") + "'\n" for path in paths)
    target = data / f"playlist-{channel}.ffconcat"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=data, delete=False) as temp:
        temp.write(body)
        name = temp.name
    try:
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return target
