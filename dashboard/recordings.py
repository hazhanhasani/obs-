"""Private, explicitly requested stream-copy recordings with bounded storage."""
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

MIB = 1024**2
MAX_FILE = 256*MIB
MAX_TOTAL = 2048*MIB
RESERVE = 512*MIB
MAX_SECONDS = 3600
MAX_FILES = 128
MAX_ACTIVE = 2
ID = re.compile(r"[a-f0-9]{32}")
CHANNEL = re.compile(r"[a-z][a-z0-9_-]{2,39}")


class CapacityError(Exception):
    pass


class ConflictError(Exception):
    pass


def command(channel, output):
    if not CHANNEL.fullmatch(channel):
        raise ValueError("شناسه کانال معتبر نیست.")
    # No extra encoder, no remote configurable address, no external process at idle.
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-rw_timeout", "10000000", "-i", "rtmp://mediamtx:1935/"+channel,
            "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
            "-t", str(MAX_SECONDS), "-fs", str(MAX_FILE), "-f", "matroska", str(output)]


def valid_recording(path):
    try:
        raw = subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file",
            "-f","matroska","-select_streams","v:0","-read_intervals","%+2",
            "-show_entries","stream=codec_type:packet=size","-of","json",str(path)],
            capture_output=True, check=True, timeout=4)
        result=json.loads(raw.stdout)
        return bool(result.get("packets")) and any(s.get("codec_type")=="video" for s in result.get("streams",[]))
    except (OSError,ValueError,subprocess.SubprocessError):
        return False


def terminate(proc):
    if proc.poll() is not None:
        return proc.returncode == 0
    try:
        os.killpg(proc.pid, signal.SIGINT)
        proc.wait(timeout=4)
        return True
    except (ProcessLookupError, subprocess.TimeoutExpired):
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=2)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
        return False


class Recorder:
    def __init__(self, connect, root, channel_state):
        self.connect = connect
        self.root = root.resolve()
        self.channel_state = channel_state
        self.lock = threading.RLock()
        self.active = {}

    def path(self, ident):
        if not ID.fullmatch(ident):
            raise LookupError("فایل ضبط پیدا نشد.")
        path = self.root/(ident+".mkv")
        if path.is_symlink() or path.resolve()!=path:
            raise LookupError("فایل ضبط پیدا نشد.")
        return path

    def bytes(self, ident):
        try:
            path=self.path(ident)
            return path.stat().st_size if path.is_file() else 0
        except (OSError,LookupError):
            return 0

    def init(self):
        self.root.mkdir(parents=True,exist_ok=True)
        with self.lock,self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS recordings (
                id TEXT PRIMARY KEY, channel TEXT NOT NULL, started INTEGER NOT NULL,
                ended INTEGER, status TEXT NOT NULL, bytes INTEGER NOT NULL DEFAULT 0,
                reason TEXT)""")
            # A recording never restarts implicitly after application/container restart.
            for row in db.execute("SELECT id FROM recordings WHERE status='recording'").fetchall():
                db.execute("UPDATE recordings SET status='interrupted',ended=?,bytes=?,reason='restart' WHERE id=?",
                           (int(time.time()),self.bytes(row[0]),row[0]))

    def public(self):
        with self.lock,self.connect() as db:
            rows=[dict(row) for row in db.execute("SELECT * FROM recordings ORDER BY started DESC,id DESC")]
            for row in rows:
                if row["status"]=="recording":
                    row["bytes"]=self.bytes(row["id"])
                row["downloadable"]=row["status"]!="recording" and row["bytes"]>0
            return {"recordings":rows,"limits":{"max_file_bytes":MAX_FILE,"max_total_bytes":MAX_TOTAL,
                    "max_seconds":MAX_SECONDS,"max_active":MAX_ACTIVE,"max_files":MAX_FILES},
                    "used_bytes":sum(row["bytes"] for row in rows)}

    def start(self, channel):
        if not CHANNEL.fullmatch(channel):
            raise ValueError("شناسه کانال معتبر نیست.")
        with self.lock:
            if channel in self.active:
                raise ConflictError("ضبط این کانال در حال اجراست.")
            if not self.channel_state(channel)["running"]:
                raise ConflictError("ابتدا پخش کانال را شروع کنید.")
            if len(self.active)>=MAX_ACTIVE:
                raise CapacityError("حداکثر دو ضبط هم‌زمان مجاز است.")
            ident=secrets.token_hex(16)
            path=self.path(ident)
            now=int(time.time())
            with self.connect() as db:
                count,used=db.execute("SELECT count(*),coalesce(sum(bytes),0) FROM recordings WHERE status!='recording'").fetchone()
                if count+len(self.active)>=MAX_FILES or used+(len(self.active)+1)*MAX_FILE>MAX_TOTAL:
                    raise CapacityError("سهمیه فایل‌های ضبط پر شده است؛ فایل‌های موردنیاز را دانلود و سپس حذف کنید.")
                # Reserve the maximum possible size of all active sessions plus
                # space for media uploads, metadata and container operation.
                if shutil.disk_usage(self.root).free < RESERVE+(len(self.active)+1)*MAX_FILE:
                    raise CapacityError("فضای آزاد برای ضبط کافی نیست.")
                db.execute("INSERT INTO recordings(id,channel,started,status,bytes) VALUES(?,?,?,'recording',0)",
                           (ident,channel,now))
            try:
                proc=subprocess.Popen(command(channel,path),stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,close_fds=True)
            except OSError:
                with self.connect() as db:
                    db.execute("DELETE FROM recordings WHERE id=?",(ident,))
                raise
            self.active[channel]=(ident,proc,time.monotonic())
            return {"id":ident,"channel":channel,"started":now,"status":"recording","bytes":0}

    def finalize(self, channel, reason, graceful=True):
        ident,proc,_=self.active[channel]
        if proc.poll() is None:
            clean=terminate(proc)
        else:
            clean=proc.returncode==0
        # A process that failed to exit is not safe to expose/delete.
        if proc.poll() is None:
            return False
        size=self.bytes(ident)
        good=bool(size and clean and graceful and valid_recording(self.path(ident)))
        with self.connect() as db:
            db.execute("UPDATE recordings SET ended=?,status=?,bytes=?,reason=? WHERE id=?",
                       (int(time.time()),"finished" if good else "interrupted",size,reason,ident))
        self.active.pop(channel,None)
        return True

    def stop(self, channel):
        with self.lock:
            if channel not in self.active:
                raise ConflictError("ضبط فعالی برای کانال وجود ندارد.")
            if not self.finalize(channel,"manual"):
                raise ConflictError("توقف ضبط هنوز کامل نشده است؛ دوباره تلاش کنید.")

    def reconcile(self):
        with self.lock:
            if not self.active:
                return
            try:
                disk_low=shutil.disk_usage(self.root).free<RESERVE
            except OSError:
                disk_low=True
            for channel,(ident,proc,start) in list(self.active.items()):
                if proc.poll() is not None:
                    self.finalize(channel,"ended")
                elif disk_low:
                    self.finalize(channel,"low_disk")
                elif time.monotonic()-start>=MAX_SECONDS or self.bytes(ident)>=MAX_FILE:
                    self.finalize(channel,"limit")
                elif not self.channel_state(channel)["running"]:
                    self.finalize(channel,"publisher_stopped")

    def shutdown(self):
        with self.lock:
            for channel in list(self.active):
                self.finalize(channel,"shutdown")

    def downloadable(self, ident):
        with self.lock,self.connect() as db:
            path=self.path(ident)
            row=db.execute("SELECT channel,started,status FROM recordings WHERE id=?",(ident,)).fetchone()
            if row is None:
                raise LookupError("فایل ضبط پیدا نشد.")
            if row["status"]=="recording":
                raise ConflictError("ابتدا ضبط را متوقف کنید.")
            if not path.is_file() or not path.stat().st_size:
                raise LookupError("فایل ضبط در دسترس نیست.")
            return path,f'{row["channel"]}-{row["started"]}.mkv'

    def delete(self, ident):
        with self.lock,self.connect() as db:
            path=self.path(ident)
            row=db.execute("SELECT status FROM recordings WHERE id=?",(ident,)).fetchone()
            if row is None:
                raise LookupError("فایل ضبط پیدا نشد.")
            if row["status"]=="recording":
                raise ConflictError("ابتدا ضبط را متوقف کنید.")
            path.unlink(missing_ok=True)
            db.execute("DELETE FROM recordings WHERE id=?",(ident,))
