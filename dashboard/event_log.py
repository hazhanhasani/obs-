"""Bounded best-effort local audit of accepted operator actions.

No request body, raw URLs, identifiers, network addresses, usernames, secrets,
or exception strings are persisted. Codes are a closed allowlist.
"""
from contextlib import closing
import sqlite3
import threading
import time

MAX_ROWS = 512
RETENTION_SECONDS = 14 * 86400
FAILED_LOGIN_SAMPLE_SECONDS = 60
MAX_PAGE = 100

ROUTES = {
    ("POST", "/api/logout"): "auth.logout",
    ("POST", "/api/channels"): "channel.create",
    ("DELETE", "/api/channels/{channel}"): "channel.delete",
    ("POST", "/api/channels/{channel}/configure"): "channel.configure",
    ("PUT", "/api/channels/{channel}/schedule"): "schedule.save",
    ("PUT", "/api/channels/{channel}/schedule/weekly"): "schedule.save",
    ("DELETE", "/api/channels/{channel}/schedule"): "schedule.cancel",
    ("PUT", "/api/channels/{channel}/scene"): "scene.apply",
    ("POST", "/api/channels/{channel}/scene/library"): "scene.library.save",
    ("PUT", "/api/channels/{channel}/scene/library/{scene_id}"): "scene.library.save",
    ("DELETE", "/api/channels/{channel}/scene/library/{scene_id}"): "scene.library.delete",
    ("PUT", "/api/channels/{channel}/viewer"): "viewer.configure",
    ("POST", "/api/channels/{channel}/viewer/invite"): "viewer.invite.create",
    ("DELETE", "/api/channels/{channel}/viewer/invite/{ident}"): "viewer.invite.revoke",
    ("POST", "/api/channels/{channel}/ingest/key"): "ingest.rotate",
    ("DELETE", "/api/channels/{channel}/ingest/key"): "ingest.revoke",
    ("POST", "/api/channels/{channel}/recording/start"): "recording.start",
    ("POST", "/api/channels/{channel}/recording/stop"): "recording.stop",
    ("DELETE", "/api/recordings/{ident}"): "recording.delete",
    ("POST", "/api/channels/{channel}/replay/start"): "replay.start",
    ("POST", "/api/channels/{channel}/replay/stop"): "replay.stop",
    ("POST", "/api/channels/{channel}/replay/save"): "replay.save",
    ("POST", "/api/media/raw"): "media.upload",
    ("POST", "/api/media"): "media.upload",
    ("DELETE", "/api/media/{media_id}"): "media.delete",
    ("POST", "/api/destinations"): "destination.create",
    ("PATCH", "/api/destinations/{destination_id}"): "destination.configure",
    ("DELETE", "/api/destinations/{destination_id}"): "destination.delete",
}
CODES = frozenset(ROUTES.values()) | {
    "auth.success","auth.failure","channel.start","channel.stop",
    "schedule.start","schedule.stop","schedule.missed","schedule.invalid"
}


def classify(method, route, status, params):
    """Classify a matched route template, never the literal request path."""
    if method=="POST" and route=="/api/login":
        if status==200: return "auth.success"
        if status in {401,429}: return "auth.failure"
        return None
    if not 200 <= status < 300:
        return None
    if (method,route)==("POST","/api/channels/{channel}/{operation}"):
        operation=params.get("operation")
        return {"start":"channel.start","stop":"channel.stop"}.get(operation)
    return ROUTES.get((method,route))


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS event_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp INTEGER NOT NULL,
        code TEXT NOT NULL CHECK(length(code)<=48))""")
    prune(db,int(time.time()))


def prune(db, now):
    db.execute("DELETE FROM event_log WHERE timestamp<?",(now-RETENTION_SECONDS,))
    db.execute("DELETE FROM event_log WHERE id < COALESCE((SELECT id FROM event_log ORDER BY id DESC LIMIT 1 OFFSET ?),0)",(MAX_ROWS-1,))


class EventLog:
    def __init__(self, connect):
        self.connect=connect
        self.lock=threading.Lock()
        self.last_failure=float("-inf")

    def record(self, code):
        if not isinstance(code,str) or code not in CODES:
            return False
        if code=="auth.failure":
            # A global sample, NOT an attempt counter: avoid unauthenticated
            # clients forcing unlimited DB writes or IP/user tracking.
            with self.lock:
                now=time.monotonic()
                if now-self.last_failure<FAILED_LOGIN_SAMPLE_SECONDS:
                    return False
                self.last_failure=now
        try:
            with closing(self.connect()) as db, db:
                db.execute("PRAGMA busy_timeout=250")
                now=int(time.time())
                db.execute("INSERT INTO event_log(timestamp,code) VALUES(?,?)",(now,code))
                prune(db,now)
            return True
        except (sqlite3.Error,OSError):
            # A diagnostic history must not interrupt broadcast control.
            return False

    def read(self, before=None, limit=MAX_PAGE):
        if type(limit) is not int or not 1<=limit<=MAX_PAGE:
            raise ValueError("Invalid page size")
        if before is not None and (type(before) is not int or not 1<=before<=2**63-1):
            raise ValueError("Invalid cursor")
        codes=tuple(sorted(CODES))
        args=[int(time.time())-RETENTION_SECONDS,*codes]
        query="SELECT id,timestamp,code FROM event_log WHERE timestamp>=? AND code IN ("+",".join("?" for _ in codes)+")"
        if before is not None:
            query+=" AND id<?"
            args.append(before)
        query+=" ORDER BY id DESC LIMIT ?"
        args.append(limit+1)
        with closing(self.connect()) as db:
            rows=[dict(row) for row in db.execute(query,args)]
        page=rows[:limit]
        return {"events":page,"next_before":page[-1]["id"] if len(rows)>limit else None,
                "retention_days":RETENTION_SECONDS//86400,"max_rows":MAX_ROWS}
