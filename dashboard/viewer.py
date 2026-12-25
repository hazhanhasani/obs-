"""Private HLS grants and bounded, non-identifying request metrics."""
import collections
import hashlib
import hmac
import re
import secrets
import socket
import threading
import time

CHANNEL=re.compile(r"[a-z][a-z0-9_-]{2,39}")
PATH=re.compile(r"/live/([a-z][a-z0-9_-]{2,39})(?:/([A-Za-z0-9_.-]*))?")
TOKEN=re.compile(r"[A-Za-z0-9_-]{43}")
IDENT=re.compile(r"[a-f0-9]{32}")
MAX_INVITES=16
MAX_DURATION=7*86400
MIN_DURATION=300


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS viewer_private(channel TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS viewer_invites (
        id TEXT PRIMARY KEY,channel TEXT NOT NULL,digest TEXT NOT NULL,expiry INTEGER NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS viewer_channel ON viewer_invites(channel)")


def remove(db,channel):
    db.execute("DELETE FROM viewer_private WHERE channel=?",(channel,))
    db.execute("DELETE FROM viewer_invites WHERE channel=?",(channel,))


def cookie_name(channel):
    return "sc_view_"+channel


def target(uri):
    if not isinstance(uri,str) or len(uri)>4096: return None
    path=uri.split("?",1)[0]
    m=PATH.fullmatch(path)
    if not m or m.group(2) in (".",".."): return None
    return m.group(1),m.group(2) or ""


class Viewer:
    def __init__(self,connect,secret,clock=time.time):
        self.connect=connect
        self.clock=clock
        self.key=hmac.digest(secret.encode(),"streamcore/viewer/v1".encode(),"sha256")
        self.lock=threading.RLock()
        self.snapshot={}
        self.count_lock=threading.Lock()
        self.counts={}

    def refresh(self):
        # A complete immutable-by-convention map is atomically swapped. No DB
        # operations or disk access in the Caddy authorization hot path.
        with self.lock:
            with self.connect() as db:
                channels={r[0]:{"private":False,"invites":{}} for r in db.execute("SELECT id FROM channels")}
                for r in db.execute("SELECT channel FROM viewer_private"):
                    if r[0] in channels: channels[r[0]]["private"]=True
                for r in db.execute("SELECT id,channel,digest,expiry FROM viewer_invites"):
                    if r["channel"] in channels:
                        channels[r["channel"]]["invites"][r["id"]]=(r["digest"],r["expiry"])
            self.snapshot=channels
            with self.count_lock:
                self.counts={k:v for k,v in self.counts.items() if k in channels}

    def info(self,channel):
        row=self.snapshot.get(channel)
        if row is None: return {"private":False,"invites":[]}
        return {"private":row["private"],"invites":[{"id":i,"expiry":e}
            for i,(_,e) in row["invites"].items() if e>self.clock()]}

    def set_private(self,channel,private):
        with self.lock:
            with self.connect() as db:
                if not db.execute("SELECT 1 FROM channels WHERE id=?",(channel,)).fetchone():
                    raise LookupError("کانال پیدا نشد.")
                current=bool(db.execute("SELECT 1 FROM viewer_private WHERE channel=?",(channel,)).fetchone())
                if current!=private:
                    remove(db,channel)
                    if private: db.execute("INSERT INTO viewer_private VALUES(?)",(channel,))
            self.refresh()

    def invite(self,channel,duration):
        if not MIN_DURATION<=duration<=MAX_DURATION:
            raise ValueError("اعتبار دعوت باید بین پنج دقیقه تا هفت روز باشد.")
        token=secrets.token_urlsafe(32)
        ident=secrets.token_hex(16)
        now=int(self.clock())
        expiry=now+duration
        with self.lock:
            with self.connect() as db:
                if not db.execute("SELECT 1 FROM viewer_private WHERE channel=?",(channel,)).fetchone():
                    raise ValueError("ابتدا پخش خصوصی را فعال کنید.")
                db.execute("DELETE FROM viewer_invites WHERE expiry<=?",(now,))
                if db.execute("SELECT count(*) FROM viewer_invites WHERE channel=?",(channel,)).fetchone()[0]>=MAX_INVITES:
                    raise ValueError("حداکثر ۱۶ دعوت فعال برای هر کانال.")
                db.execute("INSERT INTO viewer_invites VALUES(?,?,?,?)",(ident,channel,hashlib.sha256(token.encode()).hexdigest(),expiry))
            self.refresh()
        return {"id":ident,"token":token,"expiry":expiry}

    def revoke(self,channel,ident):
        if not IDENT.fullmatch(ident): raise LookupError("دعوت پیدا نشد.")
        with self.lock:
            with self.connect() as db:
                if not db.execute("DELETE FROM viewer_invites WHERE channel=? AND id=?",(channel,ident)).rowcount:
                    raise LookupError("دعوت پیدا نشد.")
            self.refresh()

    def sign(self,channel,ident,expiry):
        return hmac.digest(self.key,f"{channel}:{ident}:{expiry}".encode(),"sha256").hex()

    def admit(self,channel,token):
        row=self.snapshot.get(channel)
        if not row or not row["private"] or not isinstance(token,str) or not TOKEN.fullmatch(token):
            raise PermissionError("دعوت معتبر نیست یا منقضی شده است.")
        hashed=hashlib.sha256(token.encode()).hexdigest()
        for ident,(digest,expiry) in row["invites"].items():
            if expiry>self.clock() and hmac.compare_digest(digest,hashed):
                return f"{ident}.{expiry}.{self.sign(channel,ident,expiry)}"
        raise PermissionError("دعوت معتبر نیست یا منقضی شده است.")

    def valid(self,channel,row,cookie):
        if not isinstance(cookie,str) or len(cookie)>120: return False
        parts=cookie.split(".")
        if len(parts)!=3: return False
        ident,expiry,sig=parts
        if not re.fullmatch(r"[a-f0-9]{64}",sig): return False
        grant=row["invites"].get(ident)
        if not grant or str(grant[1])!=expiry or grant[1]<=self.clock(): return False
        return hmac.compare_digest(self.sign(channel,ident,grant[1]),sig)

    def allow(self,uri,method,admin,cookie):
        parsed=target(uri)
        if not parsed: return False
        channel,file=parsed
        row=self.snapshot.get(channel)
        if not row: return False
        permitted=method in ("GET","HEAD") and (not row["private"] or admin or self.valid(channel,row,cookie))
        self.count(channel,permitted,file.endswith((".mp4",".m4s",".ts")) and method=="GET")
        return permitted

    def count(self,channel,allowed,segment):
        now=int(self.clock())
        with self.count_lock:
            q=self.counts.setdefault(channel,collections.deque(maxlen=60))
            if not q or q[-1][0]!=now: q.append([now,0,0,0])
            q[-1][1 if allowed else 2]+=1
            if allowed and segment: q[-1][3]+=1

    def metrics(self,channel):
        now=int(self.clock())
        with self.count_lock:
            rows=[tuple(r) for r in self.counts.get(channel,()) if now-59<=r[0]<=now]
        return dict(allowed=sum(r[1] for r in rows),denied=sum(r[2] for r in rows),segments=sum(r[3] for r in rows))


class ProxyPeer:
    """Cache only the trusted Caddy service DNS addresses, never client IPs."""
    def __init__(self):
        self.expires=0
        self.peers=set()
        self.lock=threading.Lock()
    def cached(self,peer):
        if time.monotonic()<self.expires:
            return peer in self.peers
        return None
    def resolve(self,peer):
        with self.lock:
            cached=self.cached(peer)
            if cached is not None: return cached
            try:
                self.peers={r[4][0] for r in socket.getaddrinfo("caddy",None,type=socket.SOCK_STREAM)}
            except OSError:
                self.peers=set()
            self.expires=time.monotonic()+(30 if self.peers else 2)
            return peer in self.peers
