"""Named scene drafts stored independently from the live program."""
import json
import secrets
import sqlite3
import time
import unicodedata

from scene import validate_scene, validate_text_layers, _validate_stack_ids, validate_key_budget
from scene_geometry import canvas_size
from music import validate_music

MAX_SCENES = 32


class SceneConflict(ValueError):
    pass


def init_scene_library(connect):
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS scene_library (
            id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, name TEXT NOT NULL,
            name_key TEXT NOT NULL, payload TEXT NOT NULL, updated INTEGER NOT NULL,
            UNIQUE(channel_id,name_key)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS scene_library_media (
            scene_id TEXT NOT NULL, media_file TEXT NOT NULL,
            PRIMARY KEY(scene_id,media_file)
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS ix_library_media ON scene_library_media(media_file)")


def require_channel(db, channel):
    if not db.execute("SELECT id FROM channels WHERE id=?", (channel,)).fetchone():
        raise LookupError("کانال پیدا نشد.")


def scene_name(value):
    name = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(name) <= 64 or any(unicodedata.category(c) in {"Cc", "Cs"} for c in name):
        raise ValueError("نام صحنه باید ۱ تا ۶۴ کاراکتر باشد.")
    return name


def info(row, include_scene=False):
    item = {key:row[key] for key in ("id", "name", "updated")}
    if include_scene:
        item["scene"] = json.loads(row["payload"])
    return item


def list_scenes(connect, channel):
    with connect() as db:
        require_channel(db, channel)
        return [info(row) for row in db.execute(
            "SELECT id,name,updated FROM scene_library WHERE channel_id=? ORDER BY name_key,id", (channel,))]


def get_scene_draft(connect, channel, scene_id):
    with connect() as db:
        row = db.execute("SELECT * FROM scene_library WHERE channel_id=? AND id=?",
                         (channel,scene_id)).fetchone()
        if row is None:
            raise LookupError("صحنه پیدا نشد.")
        return info(row, True)


def store_scene(connect, channel, name, scene, scene_id=None):
    """Only store a validated snapshot; do not spawn FFmpeg or mutate the channel."""
    name = scene_name(name)
    canvas_size(scene.canvas_preset)
    validate_key_budget(scene.layers,scene.canvas_preset)
    _validate_stack_ids(scene.layers, scene.text_layers)
    validate_text_layers(scene.text_layers)
    with connect() as db:
        # Serialize writes against media deletion/channel removal.
        db.execute("BEGIN IMMEDIATE")
        require_channel(db, channel)
        media = validate_scene(connect, scene.base_file, scene.layers)
        music=validate_music(db,getattr(scene,"music",None) or {"file":None,"enabled":True,"gain_db":0})
        if music["file"]:media[music["file"]]="audio"
        if scene_id is None:
            count = db.execute("SELECT count(*) FROM scene_library WHERE channel_id=?", (channel,)).fetchone()[0]
            if count >= MAX_SCENES:
                raise SceneConflict("حداکثر ۳۲ صحنه برای هر کانال مجاز است.")
        elif db.execute("SELECT id FROM scene_library WHERE id=? AND channel_id=?",
                        (scene_id,channel)).fetchone() is None:
            raise LookupError("صحنه پیدا نشد.")
        payload = json.dumps(scene.model_dump(),ensure_ascii=False,separators=(",",":"),allow_nan=False)
        if len(payload.encode("utf-8")) > 64*1024:
            raise ValueError("حجم چیدمان صحنه بیش از حد مجاز است.")
        stamp = int(time.time())
        try:
            if scene_id is None:
                scene_id = secrets.token_hex(16)
                db.execute("INSERT INTO scene_library VALUES(?,?,?,?,?,?)",
                           (scene_id,channel,name,name.casefold(),payload,stamp))
            else:
                db.execute("UPDATE scene_library SET name=?,name_key=?,payload=?,updated=? WHERE id=? AND channel_id=?",
                           (name,name.casefold(),payload,stamp,scene_id,channel))
            db.execute("DELETE FROM scene_library_media WHERE scene_id=?", (scene_id,))
            db.executemany("INSERT INTO scene_library_media VALUES(?,?)",[(scene_id,file) for file in media])
        except sqlite3.IntegrityError as exc:
            raise SceneConflict("این نام قبلاً ذخیره شده است.") from exc
    return {"id":scene_id,"name":name,"updated":stamp}


def remove_draft(connect, channel, scene_id):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT id FROM scene_library WHERE id=? AND channel_id=?",
                          (scene_id,channel)).fetchone():
            raise LookupError("صحنه پیدا نشد.")
        db.execute("DELETE FROM scene_library_media WHERE scene_id=?", (scene_id,))
        db.execute("DELETE FROM scene_library WHERE id=? AND channel_id=?", (scene_id,channel))


def remove_channel_library(db, channel):
    db.execute("DELETE FROM scene_library_media WHERE scene_id IN (SELECT id FROM scene_library WHERE channel_id=?)", (channel,))
    db.execute("DELETE FROM scene_library WHERE channel_id=?", (channel,))


def references_media(db, filename):
    return db.execute("SELECT 1 FROM scene_library_media WHERE media_file=? LIMIT 1", (filename,)).fetchone() is not None
