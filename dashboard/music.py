"""Bounded audio-only imports for the independent scene music track."""
import json
import math
import subprocess
from pathlib import Path

AUDIO_FORMATS = {
    ".mp3": {"mp3"},
    ".wav": {"wav"},
    ".m4a": {"mov", "mp4", "m4a"},
    ".aac": {"aac"},
    ".ogg": {"ogg"},
    ".opus": {"ogg"},
    ".flac": {"flac"},
}
AUDIO_EXT = set(AUDIO_FORMATS)
AUDIO_DEMUXERS = "mp3,wav,mov,mp4,m4a,3gp,3g2,mj2,aac,ogg,flac"
MAX_AUDIO_BYTES = 128 * 1024 * 1024


def inspect_audio(path: Path):
    if path.stat().st_size > MAX_AUDIO_BYTES:
        raise ValueError("حداکثر حجم فایل صوتی ۱۲۸ مگابایت است.")
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
             "-format_whitelist", AUDIO_DEMUXERS, "-show_entries",
             "stream=codec_type,codec_name:stream_disposition=attached_pic:format=format_name,duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=20, check=True,
        )
        data = json.loads(result.stdout)
        fmt = data["format"]
        duration = float(fmt["duration"])
        streams = data["streams"]
        if not set(fmt["format_name"].split(",")).intersection(AUDIO_FORMATS[path.suffix.lower()]):
            raise ValueError()
        if not math.isfinite(duration) or not 0 < duration <= 86400:
            raise ValueError()
        if not any(x.get("codec_type") == "audio" and x.get("codec_name") not in (None, "unknown") for x in streams):
            raise ValueError()
        if any(x.get("codec_type") != "audio" and not (
            x.get("codec_type") == "video" and x.get("disposition", {}).get("attached_pic") == 1
        ) for x in streams):
            raise ValueError()
        return duration
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        raise ValueError("فایل صوتی معتبر نیست یا با پسوند آن مطابقت ندارد.") from error


def normalize_music(value):
    data = value.model_dump() if hasattr(value, "model_dump") else value
    if not isinstance(data, dict):
        raise ValueError("تنظیمات موسیقی نامعتبر است.")
    filename = data.get("file")
    if filename is not None and (not isinstance(filename, str) or not filename or
                                 Path(filename).name != filename or len(filename) > 255):
        raise ValueError("نام فایل موسیقی نامعتبر است.")
    enabled = data.get("enabled", True)
    gain = data.get("gain_db", 0)
    if not isinstance(enabled, bool) or isinstance(gain, bool) or not isinstance(gain, (int, float)):
        raise ValueError("تنظیمات موسیقی نامعتبر است.")
    if not math.isfinite(gain) or not -60 <= gain <= 12:
        raise ValueError("بهره صدا باید بین منفی ۶۰ و مثبت ۱۲ دسی‌بل باشد.")
    return {"file": filename, "enabled": enabled, "gain_db": gain}


def validate_music(db, value):
    music = normalize_music(value)
    if music["file"]:
        row = db.execute("SELECT kind FROM media WHERE file=?", (music["file"],)).fetchone()
        if not row or row["kind"] != "audio":
            raise ValueError("فایل موسیقی باید یک فایل صوتی موجود در کتابخانه باشد.")
    return music
