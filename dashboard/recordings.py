"""Private, explicitly requested stream-copy recordings with bounded storage."""
import json
import math
import tempfile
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
REPLAY_BYTES = 64*MIB
REPLAY_SEGMENTS = 6
REPLAY_SECONDS = 60
REPLAY_MAX_RUN = 3600
PART = re.compile(r'part-[0-9]{12}\.ts')
REPLAY_DIR = re.compile(r'replay-[a-f0-9]{32}')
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


def replay_command(channel, folder):
    if not CHANNEL.fullmatch(channel):
        raise ValueError("شناسه کانال معتبر نیست.")
    # HLS temporary files and a rolling playlist mark only completed segments.
    # The canonical program is already encoded; no new audio/video encoder.
    return ["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-n",
            "-rw_timeout","10000000","-i","rtmp://mediamtx:1935/"+channel,
            "-map","0:v:0","-map","0:a:0?","-c","copy","-t",str(REPLAY_MAX_RUN),
            "-f","hls","-hls_time","5","-hls_list_size",str(REPLAY_SEGMENTS),
            "-hls_delete_threshold","1","-hls_flags","delete_segments+temp_file+independent_segments",
            "-hls_segment_filename",str(folder/"part-%012d.ts"),str(folder/"index.m3u8")]


def replay_segments(folder):
    """Newest contiguous closed segments, up to 60s/64MiB, never a partial file."""
    try:
        playlist=folder/"index.m3u8"
        if playlist.is_symlink() or playlist.stat().st_size>8192:
            return []
        lines=playlist.read_text(encoding="utf-8").splitlines()
        if not lines or lines[0]!="#EXTM3U":
            return []
        pending=None
        parts=[]
        for line in lines[1:]:
            if line=="#EXT-X-DISCONTINUITY":
                parts=[];pending=None
            elif line.startswith("#EXTINF:"):
                pending=float(line[8:].split(",",1)[0])
                if not math.isfinite(pending) or pending<=0:
                    return []
            elif line and not line.startswith("#"):
                if pending is None or not PART.fullmatch(line) or any(entry[0]==line for entry in parts):
                    return []
                parts.append((line,pending))
                pending=None
        if pending is not None or len(parts)>REPLAY_SEGMENTS:
            return []
        result=[]
        duration=0
        total=0
        for name,seconds in reversed(parts):
            file=folder/name
            if file.is_symlink() or not file.is_file():
                break
            size=file.stat().st_size
            if not size or duration+seconds>REPLAY_SECONDS or total+size>REPLAY_BYTES:
                break
            result.append((name,seconds,size))
            duration+=seconds
            total+=size
        return list(reversed(result))
    except (OSError,ValueError,UnicodeError):
        return []


def replay_export(folder, destination, segments):
    """Hard-link immutable closed segments; brief local remux, never re-encode."""
    with tempfile.TemporaryDirectory(prefix="export-",dir=folder) as temp:
        scratch=Path(temp)
        for name,_,size in segments:
            try:
                os.link(folder/name,scratch/name,follow_symlinks=False)
                target=scratch/name
                if target.is_symlink() or not target.is_file() or target.stat().st_size!=size:
                    raise OSError("segment changed")
            except OSError as exc:
                raise ConflictError("بافر در حال چرخش است؛ دوباره ذخیره کنید.") from exc
        manifest=scratch/"clip.ffconcat"
        manifest.write_text("ffconcat version 1.0\n"+"".join("file "+name+"\n" for name,_,_ in segments),encoding="ascii")
        output=scratch/"clip.mkv"
        try:
            subprocess.run(["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-n",
                "-protocol_whitelist","file","-f","concat","-safe","1","-i",str(manifest),
                "-map","0:v:0","-map","0:a:0?","-c","copy","-f","matroska",str(output)],
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=12)
        except (OSError,subprocess.SubprocessError) as exc:
            raise ConflictError("ذخیرهٔ بازپخش ناموفق بود.") from exc
        size=output.stat().st_size
        if not size or size>REPLAY_BYTES or not valid_recording(output):
            raise ConflictError("خروجی بازپخش معتبر یا در محدوده مجاز نیست.")
        # No partial file ever becomes a library entry.
        if destination.exists():
            raise ConflictError("شناسهٔ ذخیره تکراری است.")
        os.replace(output,destination)
        return size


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
        self.replays = {}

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
            # Only disposable buffers owned by this feature; never recordings.
            for folder in self.root.iterdir():
                if REPLAY_DIR.fullmatch(folder.name) and not folder.is_symlink() and folder.is_dir():
                    shutil.rmtree(folder)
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
            status={}
            for channel,(folder,proc,started) in self.replays.items():
                parts=replay_segments(folder) if proc.poll() is None else []
                status[channel]={"seconds":round(sum(p[1] for p in parts),1),"bytes":sum(p[2] for p in parts),"running":proc.poll() is None}
            return {"recordings":rows,"replay":status,"limits":{"max_file_bytes":MAX_FILE,"max_total_bytes":MAX_TOTAL,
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
            if len(self.active)+len(self.replays)>=MAX_ACTIVE:
                raise CapacityError("حداکثر دو ضبط یا بافر هم‌زمان مجاز است.")
            ident=secrets.token_hex(16)
            path=self.path(ident)
            now=int(time.time())
            with self.connect() as db:
                count,used=db.execute("SELECT count(*),coalesce(sum(bytes),0) FROM recordings WHERE status!='recording'").fetchone()
                if count+len(self.active)>=MAX_FILES or used+(len(self.active)+1)*MAX_FILE>MAX_TOTAL:
                    raise CapacityError("سهمیه فایل‌های ضبط پر شده است؛ فایل‌های موردنیاز را دانلود و سپس حذف کنید.")
                # Reserve the maximum possible size of all active sessions plus
                # space for media uploads, metadata and container operation.
                if shutil.disk_usage(self.root).free < RESERVE+(len(self.active)+len(self.replays)+1)*MAX_FILE:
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

    def start_replay(self, channel):
        if not CHANNEL.fullmatch(channel):
            raise ValueError("شناسه کانال معتبر نیست.")
        with self.lock:
            if channel in self.replays:
                raise ConflictError("بافر بازپخش این کانال فعال است.")
            if not self.channel_state(channel)["running"]:
                raise ConflictError("ابتدا پخش کانال را شروع کنید.")
            if len(self.active)+len(self.replays)>=MAX_ACTIVE:
                raise CapacityError("حداکثر دو ضبط یا بافر هم‌زمان مجاز است.")
            if shutil.disk_usage(self.root).free < RESERVE+(len(self.active)+len(self.replays)+1)*MAX_FILE:
                raise CapacityError("فضای آزاد برای بافر کافی نیست.")
            folder=self.root/("replay-"+secrets.token_hex(16))
            folder.mkdir(mode=0o700)
            try:
                proc=subprocess.Popen(replay_command(channel,folder),stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,close_fds=True)
            except Exception:
                shutil.rmtree(folder)
                raise
            self.replays[channel]=(folder,proc,time.monotonic())

    def _finish_replay(self, channel):
        folder,proc,_=self.replays[channel]
        if proc.poll() is None:
            terminate(proc)
        if proc.poll() is None:
            return False
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        self.replays.pop(channel,None)
        return True

    def stop_replay(self, channel):
        with self.lock:
            if channel not in self.replays:
                raise ConflictError("بافر فعالی وجود ندارد.")
            if not self._finish_replay(channel):
                raise ConflictError("توقف بافر هنوز کامل نشده است.")

    def save_replay(self, channel):
        with self.lock:
            if channel not in self.replays:
                raise ConflictError("ابتدا بافر بازپخش را شروع کنید.")
            folder,proc,_=self.replays[channel]
            if proc.poll() is not None or not self.channel_state(channel)["running"]:
                raise ConflictError("پخش یا بافر فعال نیست.")
            parts=replay_segments(folder)
            if not parts:
                raise ConflictError("هنوز بخش کامل بازپخش آماده نشده است.")
            if shutil.disk_usage(self.root).free < RESERVE+(len(self.active)+len(self.replays))*MAX_FILE:
                raise CapacityError("فضای آزاد برای ذخیرهٔ بازپخش کافی نیست.")
            with self.connect() as db:
                count,used=db.execute("SELECT count(*),coalesce(sum(bytes),0) FROM recordings WHERE status!='recording'").fetchone()
                if count+len(self.active)>=MAX_FILES or used+len(self.active)*MAX_FILE+REPLAY_BYTES>MAX_TOTAL:
                    raise CapacityError("سهمیه فایل‌های ضبط پر شده است.")
                ident=secrets.token_hex(16)
                path=self.path(ident)
                now=int(time.time())
                started=now-math.ceil(sum(part[1] for part in parts))
                # Journal the export before creating its final file. A crash
                # between rename and commit is recovered by init() rather than
                # leaving an unaccounted file outside the recording quota.
                db.execute("INSERT INTO recordings(id,channel,started,status,bytes,reason) VALUES(?,?,?,'recording',0,'replay')",
                    (ident,channel,started))
                db.commit()
                try:
                    size=replay_export(folder,path,parts)
                    db.execute("UPDATE recordings SET ended=?,status='finished',bytes=? WHERE id=?",(now,size,ident))
                    db.commit()
                except Exception:
                    db.rollback()
                    path.unlink(missing_ok=True)
                    db.execute("DELETE FROM recordings WHERE id=?",(ident,))
                    db.commit()
                    raise
                return {"id":ident,"channel":channel,"started":started,"ended":now,"bytes":size,"status":"finished","reason":"replay"}

    def reconcile(self):
        with self.lock:
            if not self.active and not self.replays:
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

            for channel,(folder,proc,start) in list(self.replays.items()):
                try:
                    used=sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
                except OSError:
                    used=REPLAY_BYTES
                if proc.poll() is not None or disk_low or used>=REPLAY_BYTES or time.monotonic()-start>=REPLAY_MAX_RUN or not self.channel_state(channel)["running"]:
                    self._finish_replay(channel)

    def shutdown(self):
        with self.lock:
            for channel in list(self.active):
                self.finalize(channel,"shutdown")
            for channel in list(self.replays):
                self._finish_replay(channel)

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
