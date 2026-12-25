"""Opt-in RTMP contribution through an isolated local tunnel.

Only a scoped random key hash and the current MediaMTX connection ID are stored.
No arbitrary pull URLs, external calls, extra encoders or public listeners.
"""
import hashlib
import hmac
import json
import re
import secrets
import socket
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import URLError

CHANNEL = re.compile(r"[a-z][a-z0-9_-]{2,39}")
SESSION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
INPUT = "ingest/"
API = "http://mediamtx:9997"


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ingest_keys (
        channel TEXT PRIMARY KEY, digest TEXT NOT NULL, session TEXT)""")


def clear_session(db, channel):
    db.execute("UPDATE ingest_keys SET session=NULL WHERE channel=?", (channel,))


def addresses(name):
    try:
        return {r[4][0] for r in socket.getaddrinfo(name,None,type=socket.SOCK_STREAM)}
    except OSError:
        return set()


def trusted_callback(peer):
    return peer in addresses("mediamtx")


def digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


class Ingest:
    def __init__(self, connect, enabled):
        self.connect=connect
        self.enabled=enabled
        self.available=False
        self.unsupported=set()
        self.opener=build_opener(ProxyHandler({}),NoRedirect())

    def has_key(self, db, channel):
        return db.execute("SELECT 1 FROM ingest_keys WHERE channel=?",(channel,)).fetchone() is not None

    def rotate(self, channel):
        if not self.enabled or not CHANNEL.fullmatch(channel):
            raise ValueError("ورودی زنده فعال نیست.")
        token=secrets.token_urlsafe(32)
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM channels WHERE id=?",(channel,)).fetchone():
                raise LookupError("کانال پیدا نشد.")
            db.execute("""INSERT INTO ingest_keys(channel,digest,session) VALUES(?,?,NULL)
                ON CONFLICT(channel) DO UPDATE SET digest=excluded.digest,session=NULL""",
                (channel,digest(token)))
        return token

    def revoke(self, channel):
        with self.connect() as db:
            db.execute("DELETE FROM ingest_keys WHERE channel=?",(channel,))

    def authorize(self, data):
        if not self.enabled or not isinstance(data,dict):
            return False
        action,path,protocol,ip,ident,token=(data.get(k) for k in ("action","path","protocol","ip","id","token"))
        if not all(isinstance(v,str) for v in (action,path,protocol,ip)):
            return False
        dashboard=ip in addresses("dashboard")
        if action=="api":
            return dashboard
        private=path.startswith(INPUT)
        channel=path[len(INPUT):] if private else path
        if not CHANNEL.fullmatch(channel):
            return False
        with self.connect() as db:
            row=db.execute("SELECT mode,desired FROM channels WHERE id=?",(channel,)).fetchone()
            if row is None:
                return False
            if action=="read":
                # Never expose the contribution path to HLS or other clients.
                return (dashboard and protocol=="rtmp") or (not private and protocol=="hls" and ip in addresses("caddy"))
            if action!="publish" or protocol!="rtmp":
                return False
            if not private:
                return dashboard or (channel=="main" and row["mode"]!="ingest" and
                    (ip in addresses("demo-publisher") or ip in addresses("file-publisher")))
            if row["mode"]!="ingest" or not row["desired"]:
                return False
            if not isinstance(token,str) or not TOKEN.fullmatch(token) or not isinstance(ident,str) or not SESSION.fullmatch(ident):
                return False
            # Conditional write prevents a concurrent rotation, stop or mode change
            # from authorizing a stale credential. The raw token never enters SQLite.
            stored=db.execute("SELECT digest FROM ingest_keys WHERE channel=?",(channel,)).fetchone()
            hashed=digest(token)
            if stored is None or not hmac.compare_digest(stored["digest"],hashed):
                return False
            updated=db.execute("""UPDATE ingest_keys SET session=? WHERE channel=? AND digest=?
                AND EXISTS (SELECT 1 FROM channels WHERE id=? AND mode='ingest' AND desired=1)""",
                (ident,channel,hashed,channel))
            return updated.rowcount==1

    def paths(self):
        with self.opener.open(API+"/v3/paths/list?itemsPerPage=100",timeout=1.5) as response:
            data=json.loads(response.read(256*1024))
        return data["items"]

    def kick(self, ident):
        if not SESSION.fullmatch(ident):
            return
        try:
            with self.opener.open(Request(API+"/v3/rtmpconns/kick/"+ident,method="POST"),timeout=1.5):
                pass
        except (OSError,URLError):
            pass  # Existing supervisor retries the revocation on its next tick.

    def reconcile(self):
        if not self.enabled:
            return set()
        with self.connect() as db:
            db.execute("""UPDATE ingest_keys SET session=NULL WHERE session IS NOT NULL AND
                NOT EXISTS (SELECT 1 FROM channels WHERE id=ingest_keys.channel AND mode='ingest' AND desired=1)""")
        try:
            paths=self.paths()
            if not isinstance(paths,list):
                raise ValueError("Invalid media server response")
        except (ValueError,KeyError,OSError,URLError):
            self.available=False
            return set()
        self.available=True
        # Snapshot sessions AFTER reading paths: a real newly authorized
        # publisher cannot be mistaken for an unknown connection.
        with self.connect() as db:
            allowed={r["channel"]:r["session"] for r in db.execute(
                """SELECT k.channel,k.session FROM ingest_keys k JOIN channels c ON c.id=k.channel
                WHERE c.mode='ingest' AND c.desired=1 AND k.session IS NOT NULL""")}
        ready=set()
        self.unsupported.intersection_update(allowed)
        for row in paths:
            if not isinstance(row,dict):
                continue
            name=row.get("name","")
            if not isinstance(name,str) or not name.startswith(INPUT):
                continue
            channel=name[len(INPUT):]
            source=row.get("source") or {}
            if not isinstance(source,dict):
                continue
            ident=source.get("id","")
            if source.get("type")!="rtmpConn" or not isinstance(ident,str) or not SESSION.fullmatch(ident):
                continue
            if allowed.get(channel)!=ident:
                self.kick(ident)
            elif row.get("ready") is True:
                tracks=row.get("tracks") or []
                if isinstance(tracks,list) and tracks.count("H264")==1 and tracks.count("MPEG-4 Audio")<=1 and all(
                    track in ("H264","MPEG-4 Audio") for track in tracks
                ):
                    self.unsupported.discard(channel)
                    ready.add(channel)
                else:
                    self.unsupported.add(channel)
                    self.kick(ident)
        return ready


def relay_command(channel):
    if not CHANNEL.fullmatch(channel):
        raise ValueError("شناسه کانال معتبر نیست.")
    # No video/audio encoder: copy H.264 / optional AAC from the isolated input
    # to the same canonical output consumed by HLS, recording and destinations.
    return ["ffmpeg","-nostdin","-hide_banner","-loglevel","warning",
            "-rw_timeout","10000000","-i","rtmp://mediamtx:1935/"+INPUT+channel,
            "-map","0:v:0","-map","0:a:0?","-c","copy","-f","flv","rtmp://mediamtx:1935/"+channel]
