"""StreamCore: single-process control plane. Only media on the mounted VPS filesystem is accepted."""
import asyncio
import hmac
import json
import os
import re
import secrets
import signal
import sqlite3
import subprocess
import tempfile
import shutil
import math
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.request import urlopen

import psutil
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
from solid_sources import solid_source
from starlette.middleware.sessions import SessionMiddleware
from destinations import DestinationSupervisor, init_table
from telemetry import ProgressTracker
from live_scene import LiveSceneProgram, ProgramError, ProgramOutputError
from music import AUDIO_EXT, MAX_AUDIO_BYTES, inspect_audio, validate_music
from scene import init_scene_db, scene_for, save_scene, remove_scene, is_scene_media_used, scene_command, preflight_scene, validate_scene, validate_text_layers, scene_snapshot_command
from scene_geometry import canvas_size, CANVAS_PRESETS
import scene_library
import playlist
import scheduler
import recordings
import ingest
import viewer
import event_log
import telegram_library
from telegram_ingest import TelegramImporter, Retryable
from PIL import Image, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
MEDIA = Path(os.getenv("MEDIA_DIR", "/media")).resolve()
DATA = Path(os.getenv("DATA_DIR", "/data")).resolve()
USERNAME = os.getenv("ADMIN_USERNAME", "admin")
PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SECRET = os.getenv("SESSION_SECRET", "")
MAX_MB = max(1, int(os.getenv("MAX_UPLOAD_MB", "1024")))
INGEST_ENABLED = os.getenv('INGEST_ENABLED','false').lower() == 'true'
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").lower() == "true"
SLUG = re.compile(r"^[a-z][a-z0-9_-]{2,39}$")
VIDEO_EXT = {".mp4", ".mkv", ".mov"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
VALID_EXT = VIDEO_EXT | IMAGE_EXT | AUDIO_EXT
MAX_IMAGE_BYTES = 12 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 20_000_000

if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{2,31}", USERNAME):
    raise RuntimeError("ADMIN_USERNAME must be 3-32 ASCII letters, numbers, underscores or hyphens")
if len(PASSWORD) < 12 or PASSWORD in {"change-this-password", "replace-me", "CHANGE_ME"}:
    raise RuntimeError("Set a unique ADMIN_PASSWORD of at least 12 characters in .env")
if len(SECRET) < 32 or SECRET.startswith("replace") or SECRET.startswith("CHANGE"):
    raise RuntimeError("Set a random SESSION_SECRET (openssl rand -hex 32) in .env")

MEDIA.mkdir(parents=True, exist_ok=True)
DATA.mkdir(parents=True, exist_ok=True)
DB_FILE = DATA / "streamcore.sqlite3"

def connect():
    db = sqlite3.connect(DB_FILE, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=15000")
    return db

audit_events = event_log.EventLog(connect)

def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS channels (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'test',
            file TEXT, desired INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS media (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file TEXT UNIQUE NOT NULL, name TEXT NOT NULL, bytes INTEGER NOT NULL,
            duration REAL NOT NULL DEFAULT 0, created INTEGER NOT NULL
        )""")
        playlist.init(db)
        scheduler.init(db)
        ingest.init(db)
        viewer.init(db)
        event_log.init(db)
        telegram_library.init(db)
        db.execute("INSERT OR IGNORE INTO channels(id,name,created) VALUES('main','کانال اصلی',?)", (int(time.time()),))

class ChannelNew(BaseModel):
    id: str = Field(min_length=3, max_length=40)
    name: str = Field(min_length=2, max_length=60)

class ChannelConfig(BaseModel):
    mode: str
    file: str | None = None
    playlist: list[str] = Field(default_factory=list, max_length=playlist.MAX_ITEMS)
    clear_playlist: bool = False

class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str

def validate_media(path: Path):
    # Do not auto-probe a playlist or remote protocol masquerading as video.
    formats = {".mp4":"mov", ".mov":"mov", ".mkv":"matroska"}
    fmt = formats.get(path.suffix.lower())
    if fmt is None:
        raise ValueError("فرمت ویدئو معتبر نیست.")
    try:
        raw = subprocess.run(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-f", fmt, "-show_entries",
             "stream=codec_type,codec_name:format=duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30, check=True
        )
        parsed = json.loads(raw.stdout)
    except (subprocess.SubprocessError, ValueError) as error:
        raise ValueError("فایل ویدئویی معتبر نیست یا قابل خواندن نیست.") from error
    if not any(s.get("codec_type") == "video" and s.get("codec_name") == "h264"
               for s in parsed.get("streams", [])):
        raise ValueError("فرمت ویدئو باید H.264 باشد؛ ابتدا فایل را تبدیل کنید.")
    return float(parsed.get("format", {}).get("duration") or 0)

def inspect_media(path: Path):
    if path.suffix.lower() in IMAGE_EXT:
        if path.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError("حداکثر حجم تصویر ۱۲ مگابایت است.")
        formats = {".png": {"PNG"}, ".jpg": {"JPEG"}, ".jpeg": {"JPEG"}, ".webp": {"WEBP"}}
        try:
            with Image.open(path) as img:
                if img.format not in formats[path.suffix.lower()]:
                    raise ValueError("محتوای تصویر با پسوند فایل مطابقت ندارد.")
                if (img.width < 16 or img.height < 16 or img.width > 8192
                    or img.height > 8192 or img.width * img.height > 20_000_000):
                    raise ValueError("ابعاد تصویر باید حداقل ۱۶ پیکسل و حداکثر ۲۰ مگاپیکسل باشد.")
                if getattr(img, "n_frames", 1) != 1:
                    raise ValueError("تصاویر متحرک پشتیبانی نمی‌شوند.")
                img.verify()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise ValueError("فایل تصویر معتبر نیست.") from error
        return "image", 0.0
    if path.suffix.lower() in AUDIO_EXT:
        return "audio", inspect_audio(path)
    return "video", validate_media(path)


class Controller:
    def __init__(self):
        self.lock = threading.RLock()
        self.processes = {}
        self.programs = {}
        self.program_resources = {}
        self.switch_budget = threading.BoundedSemaphore(1)
        self.next_retry = {}
        self.errors = {}
        self.tracker = ProgressTracker()
        self.resource_processes = {}
        self.stop_event = threading.Event()
        self.thread = None

    def command(self, row):
        target = "rtmp://mediamtx:1935/" + row["id"]
        base = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning", "-y"]
        if row["mode"] == "ingest":
            with connect() as db:
                if not ingest_manager.enabled or not ingest_manager.has_key(db,row["id"]):
                    raise ValueError("ورودی زنده فعال نیست یا کلید ندارد.")
            return ingest.relay_command(row["id"])
        if row["mode"] == "playlist":
            with connect() as db:
                names = playlist.files(db, row["id"])
            source = playlist.manifest(MEDIA, DATA, row["id"], names)
            return base + ["-re", "-stream_loop", "-1", "-f", "concat",
                           "-safe", "0", "-protocol_whitelist", "file", "-i", str(source),
                           "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy",
                           "-c:a", "aac", "-b:a", "128k", "-f", "flv", target]
        if row["mode"] == "scene":
            return scene_command(connect, row["id"], row["file"], MEDIA, target, DATA / "scene_text")
        if row["mode"] == "test":
            return base + [
                "-re", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                "-pix_fmt", "yuv420p", "-g", "50", "-b:v", "1500k",
                "-maxrate", "1500k", "-bufsize", "3000k", "-c:a", "aac",
                "-b:a", "96k", "-f", "flv", target
            ]
        filename = row["file"]
        if not filename or Path(filename).name != filename:
            raise ValueError("فایل انتخاب‌شده معتبر نیست.")
        path = (MEDIA / filename).resolve()
        if not path.is_relative_to(MEDIA) or not path.is_file():
            raise ValueError("فایل انتخاب‌شده روی سرور وجود ندارد.")
        return base + [
            "-re", "-stream_loop", "-1", "-i", str(path),
            "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k", "-f", "flv", target
        ]

    def scene_renderer(self, channel, base_file, override=None):
        """Stage independent text cache and encode to a private FLV pipe."""
        directory=Path(tempfile.mkdtemp(prefix="scene-render-",dir=DATA))
        cleanup=lambda:shutil.rmtree(directory,ignore_errors=True)
        try:
            cmd=scene_command(connect,channel,base_file,MEDIA,"pipe:1",directory,scene_override=override)
            # Fixed stereo AAC and FLV headers for compatible live cutovers.
            cmd=cmd[:-3]+["-ac","2","-flvflags","no_duration_filesize","-flush_packets","1"]+cmd[-3:]
            fps=int(cmd[cmd.index("-r")+1])
            return cmd,cleanup,math.ceil(1000/fps)
        except BaseException:
            cleanup()
            raise

    def scene_egress(self,channel):
        return ["ffmpeg","-nostdin","-hide_banner","-loglevel","warning",
                "-nostats","-stats_period","5","-progress","pipe:1","-f","flv","-i","pipe:0",
                "-map","0:v:0","-map","0:a:0","-c","copy","-rw_timeout","15000000",
                "-f","flv","-flvflags","no_duration_filesize","rtmp://mediamtx:1935/"+channel]

    def stop(self, channel):
        with self.lock:
            process = self.processes.pop(channel, None)
            self.tracker.detach(channel, process.pid if process else None)
            self.resource_processes.pop(channel, None)
            self.program_resources.pop(channel,None)
            program=self.programs.pop(channel,None)
            if program is not None:
                program.close()
                return
            if process is not None and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=4)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=3)

    def reconcile(self):
        with self.lock:
            with connect() as db:
                schedule_events = scheduler.tick(db, int(time.time()))
                rows = [dict(x) for x in db.execute("SELECT * FROM channels")]
            for code in schedule_events:
                audit_events.record(code)
            ready_inputs = ingest_manager.reconcile()
            for row in rows:
                if row["mode"]=="ingest":
                    channel=row["id"]
                    if row["desired"] and not ingest_manager.available:
                        self.errors[channel]="ورودی زنده یا سرویس کنترل رسانه در دسترس نیست."
                    elif row["desired"] and channel in ingest_manager.unsupported:
                        self.errors[channel]="ورودی باید تصویر H.264 و حداکثر یک صدای AAC داشته باشد."
                    else:
                        self.errors.pop(channel,None)
            enabled = {row["id"]: row for row in rows if row["desired"]
                       and (row["mode"] != "ingest" or row["id"] in ready_inputs)}
            for channel in list(self.processes):
                if channel not in enabled:
                    self.stop(channel)
                elif channel in self.programs and (self.programs[channel].closed.is_set() or self.processes[channel].poll() is not None):
                    self.stop(channel)
                    self.errors[channel]="مسیر برنامه قطع شد؛ بازیابی خودکار فعال است."
                    self.next_retry[channel]=time.monotonic()+8
                elif self.processes[channel].poll() is not None:
                    finished = self.processes.pop(channel)
                    self.tracker.detach(channel, finished.pid)
                    self.resource_processes.pop(channel, None)
                elif self.tracker.snapshot(channel, self.processes[channel].pid, True)["state"] in {"stalled", "no-data"}:
                    # Recover a frozen publisher, never restart merely slow encoding.
                    self.stop(channel)
                    self.errors[channel] = "پیشرفت انکودر متوقف شد؛ بازیابی خودکار فعال است."
                    self.next_retry[channel] = time.monotonic() + 8
            for channel, row in enabled.items():
                if channel in self.processes or time.monotonic() < self.next_retry.get(channel, 0):
                    continue
                try:
                    log_path = DATA / ("ffmpeg-" + channel + ".log")
                    with log_path.open("ab") as log:
                        if row["mode"]=="scene":
                            cmd,cleanup,interval=self.scene_renderer(channel,row["file"])
                            try:
                                program=LiveSceneProgram(cmd,self.scene_egress(channel),
                                                         stderr=log,cleanup=cleanup,frame_interval_ms=interval)
                            except BaseException:
                                cleanup()
                                raise
                            self.programs[channel]=program
                            proc=program.egress
                        else:
                            cmd = self.command(row)
                            # Progress stdout is text except in scene renderer,
                            # where it belongs to the independent FLV egress.
                            cmd = [cmd[0], "-nostats", "-stats_period", "5",
                                   "-progress", "pipe:1", *cmd[1:]]
                            proc = subprocess.Popen(
                                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=log, start_new_session=True, close_fds=True
                            )
                    self.processes[channel] = proc
                    self.tracker.attach(channel, proc)
                    try:
                        resource = psutil.Process(proc.pid)
                        resource.cpu_percent(interval=None)  # Prime nonblocking CPU sampling.
                        self.resource_processes[channel] = resource
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        self.resource_processes.pop(channel, None)
                    self.errors.pop(channel, None)
                except ProgramError:
                    self.errors[channel]="آماده‌سازی مسیر پیوسته صحنه ناموفق بود."
                except (ValueError, OSError) as error:
                    self.errors[channel] = str(error)
                self.next_retry[channel] = time.monotonic() + 8

    def state(self, channel):
        with self.lock:
            process = self.processes.get(channel)
            program=self.programs.get(channel)
            running = process is not None and process.poll() is None and (program is None or not program.closed.is_set())
            encoder = self.tracker.snapshot(
                channel, process.pid if process else None, running
            )
            encoder["cpu_percent"] = None
            encoder["memory_mb"] = None
            if running and program is not None:
                resources=self.program_resources.setdefault(channel,{})
                pids=program.resource_pids()
                for pid in set(resources)-set(pids):resources.pop(pid,None)
                cpu=[]; memory=[]
                for pid in pids:
                    try:
                        if pid not in resources:
                            resource=psutil.Process(pid)
                            resource.cpu_percent(interval=None)
                            resources[pid]=resource
                        else:
                            resource=resources[pid]
                            cpu.append(resource.cpu_percent(interval=None))
                        memory.append(resource.memory_info().rss)
                    except (psutil.NoSuchProcess,psutil.AccessDenied,psutil.ZombieProcess):
                        resources.pop(pid,None)
                if cpu:encoder["cpu_percent"]=round(sum(cpu),1)
                if memory:encoder["memory_mb"]=round(sum(memory)/1048576,1)
            elif running:
                resource = self.resource_processes.get(channel)
                if resource is not None and resource.pid == process.pid:
                    try:
                        encoder["cpu_percent"] = round(resource.cpu_percent(interval=None), 1)
                        encoder["memory_mb"] = round(resource.memory_info().rss / (1024 * 1024), 1)
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                        self.resource_processes.pop(channel, None)
            return {
                "running": running,
                "error": self.errors.get(channel),
                "encoder": encoder,
            }

    def start(self):
        self.thread = threading.Thread(target=self.run, name="stream-supervisor", daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop_event.is_set():
            self.reconcile()
            try:
                recording_manager.reconcile()
            except (OSError,sqlite3.Error):
                # A recording-storage failure must not stop stream supervision.
                pass
            self.stop_event.wait(3)

    def shutdown(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        for channel in list(self.processes):
            self.stop(channel)

viewer_manager = viewer.Viewer(connect,SECRET)
viewer_peer = viewer.ProxyPeer()
ingest_manager = ingest.Ingest(connect,INGEST_ENABLED)
controller = Controller()
recording_manager = recordings.Recorder(connect, DATA / "recordings", controller.state)
destination_manager = DestinationSupervisor(connect, SECRET, controller.state, DATA)
failed_logins = {}
login_lock = threading.Lock()

def import_telegram_media(path, filename, kind, source_id):
    telegram_library.store(connect, MEDIA, inspect_media, media_upload_limit,
                           VALID_EXT, path, filename, kind, source_id)

def make_telegram_importer():
    if os.getenv("TELEGRAM_IMPORT_ENABLED", "false").lower() != "true":
        return None
    try:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        owner = os.getenv("TELEGRAM_OWNER_ID", "")
        if not re.fullmatch(r"[1-9][0-9]{0,15}", owner):
            return None
        return TelegramImporter(token, int(owner), DATA / "telegram-staging",
                                DATA / "telegram-offset.json", import_telegram_media)
    except (ValueError, OSError, Retryable):
        # Never expose or log bot token, path, or exception text.
        return None

@asynccontextmanager
async def lifespan(app):
    init_db()
    viewer_manager.refresh()
    init_scene_db(connect)
    scene_library.init_scene_library(connect)
    init_table(connect)
    recording_manager.init()
    controller.start()
    destination_manager.start()
    bot = make_telegram_importer()
    bot_stop = threading.Event()
    bot_thread = None
    app.state.telegram_import_enabled = bot is not None
    if bot is not None:
        bot_thread = threading.Thread(target=bot.run,args=(bot_stop,),name="telegram-import",daemon=True)
        bot_thread.start()
    try:
        yield
    finally:
        bot_stop.set()
        if bot_thread is not None:
            await asyncio.to_thread(bot_thread.join, 2)
        app.state.telegram_import_enabled = False
        destination_manager.shutdown()
        controller.shutdown()
        recording_manager.shutdown()

app = FastAPI(title="StreamCore", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(
    SessionMiddleware, secret_key=SECRET, session_cookie="streamcore_session",
    max_age=60*60*8, same_site="strict", https_only=COOKIE_SECURE
)
app.mount("/assets", StaticFiles(directory=ROOT / "static"), name="assets")

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    # Only matched templates + fixed outcome codes. No body, literal URL,
    # channel identifier or request headers are passed to the audit store.
    route=getattr(request.scope.get("route"),"path",None)
    code=event_log.classify(request.method,route,response.status_code,request.path_params)
    if code:
        await asyncio.to_thread(audit_events.record,code)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    # Only the unmodified, public vendor files can be cached. Never cache
    # HTML, API/session responses, thumbnails or authenticated media.
    public_vendor_assets = {
        "/assets/vendor/hls/hls.min.js",
        "/assets/vendor/bootstrap-icons/font/bootstrap-icons.min.css",
        "/assets/vendor/bootstrap-icons/font/fonts/bootstrap-icons.woff",
        "/assets/vendor/bootstrap-icons/font/fonts/bootstrap-icons.woff2",
    }
    response.headers["Cache-Control"] = (
        "public, max-age=86400" if request.method in {"GET", "HEAD"}
        and request.url.path in public_vendor_assets and response.status_code in {200, 304}
        else "no-store"
    )
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; worker-src 'self' blob:; "
        "style-src 'self'; style-src-attr 'unsafe-inline'; font-src 'self' data:; "
        "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    return response

def authorize(request: Request, unsafe=False):
    if request.session.get("authenticated") is not True:
        raise HTTPException(status_code=401, detail="ورود به پنل ضروری است.")
    if unsafe and not hmac.compare_digest(
        request.headers.get("x-csrf-token", ""), request.session.get("csrf", "_missing")
    ):
        raise HTTPException(status_code=403, detail="نشست نامعتبر است. صفحه را تازه‌سازی کنید.")

@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "static" / "index.html")

@app.get("/health")
def health():
    return {"ok": True}

@app.get("/api/events")
def list_events(request: Request, before: int | None = Query(default=None,ge=1,le=2**63-1),
                limit: int = Query(default=100,ge=1,le=100)):
    authorize(request)
    try:
        return audit_events.read(before,limit)
    except (sqlite3.Error,OSError):
        raise HTTPException(status_code=503,detail="گزارش رویدادها موقتاً در دسترس نیست.")

@app.get("/api/session")
def session(request: Request):
    return {
        "authenticated": request.session.get("authenticated") is True,
        "csrf": request.session.get("csrf") if request.session.get("authenticated") else None
    }

@app.post("/api/login")
def login(request: Request, credentials: Credentials):
    addr = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with login_lock:
        attempts = [t for t in failed_logins.get(addr, []) if now - t < 600]
        failed_logins[addr] = attempts
        if len(attempts) >= 8:
            raise HTTPException(status_code=429, detail="تلاش‌های زیاد؛ ۱۰ دقیقه بعد دوباره امتحان کنید.")
    if not (hmac.compare_digest(credentials.username, USERNAME) and hmac.compare_digest(credentials.password, PASSWORD)):
        with login_lock:
            failed_logins.setdefault(addr, []).append(now)
        raise HTTPException(status_code=401, detail="رمز عبور اشتباه است.")
    with login_lock:
        failed_logins.pop(addr, None)
    request.session.clear()
    request.session["authenticated"] = True
    request.session["csrf"] = secrets.token_urlsafe(32)
    return {"ok": True, "csrf": request.session["csrf"]}

@app.post("/api/logout")
def logout(request: Request):
    authorize(request, unsafe=True)
    request.session.clear()
    return {"ok": True}

def overview():
    with connect() as db:
        channels = [dict(row) for row in db.execute("SELECT * FROM channels ORDER BY created, id")]
        media = [dict(row) for row in db.execute("SELECT * FROM media ORDER BY created DESC, id DESC")]
        for channel in channels:
            channel["playlist"] = playlist.files(db, channel["id"])
            channel["schedule"] = scheduler.get(db, channel["id"])
            channel["ingest_key"] = ingest_manager.has_key(db,channel["id"])
            channel["viewer"] = viewer_manager.info(channel["id"])
            channel["viewer"]["requests_60s"] = viewer_manager.metrics(channel["id"])
    for channel in channels:
        channel.update(controller.state(channel["id"]))
    try:
        mem = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=None)
        ram = round(mem.percent, 1)
    except Exception:
        cpu = ram = 0
    return {
        "channels": channels, "media": media,
        "destinations": destination_manager.public_rows(),
        "recording": recording_manager.public(),
        "system": {"cpu": cpu, "ram": ram, "total_ram": round(psutil.virtual_memory().total / 1024**3, 1)},
        "limits": {"max_upload_mb": MAX_MB, "max_image_mb": 12, "max_audio_mb": min(MAX_MB,128), "ingest_enabled": ingest_manager.enabled,
                   "telegram_import_enabled": getattr(app.state,"telegram_import_enabled",False)},
        "time": int(time.time())
    }

@app.get("/internal/viewer/auth", include_in_schema=False)
async def viewer_auth(request: Request):
    peer=request.client.host if request.client else ""
    trusted=viewer_peer.cached(peer)
    if trusted is None:
        trusted=await asyncio.to_thread(viewer_peer.resolve,peer)
    if not trusted: return Response(status_code=403)
    uri=request.headers.get("x-forwarded-uri","")
    parsed=viewer.target(uri)
    if not parsed: return Response(status_code=403)
    allowed=viewer_manager.allow(uri,request.headers.get("x-forwarded-method",""),
        request.session.get("authenticated") is True,request.cookies.get(viewer.cookie_name(parsed[0])))
    return Response(status_code=204 if allowed else 403)


class ViewerPolicy(BaseModel):
    private: bool = Field(strict=True)


class ViewerInvite(BaseModel):
    duration: int = Field(strict=True,ge=viewer.MIN_DURATION,le=viewer.MAX_DURATION)


@app.put("/api/channels/{channel}/viewer")
def change_viewer_policy(request: Request,channel: str,body: ViewerPolicy):
    authorize(request,unsafe=True)
    try: viewer_manager.set_private(channel,body.private)
    except LookupError as error: raise HTTPException(404,str(error))
    return {"ok":True}


@app.post("/api/channels/{channel}/viewer/invite",status_code=201)
def create_viewer_invite(request: Request,channel: str,body: ViewerInvite):
    authorize(request,unsafe=True)
    try: return viewer_manager.invite(channel,body.duration)
    except ValueError as error: raise HTTPException(422,str(error))


@app.delete("/api/channels/{channel}/viewer/invite/{ident}")
def revoke_viewer_invite(request: Request,channel: str,ident: str):
    authorize(request,unsafe=True)
    try: viewer_manager.revoke(channel,ident)
    except LookupError as error: raise HTTPException(404,str(error))
    return {"ok":True}


@app.get("/watch/{channel}",include_in_schema=False)
def watch(channel: str):
    if not SLUG.fullmatch(channel) or channel not in viewer_manager.snapshot:
        raise HTTPException(404)
    return FileResponse(ROOT/"static"/"watch.html")


@app.post("/api/viewer/{channel}/admit")
async def viewer_admit(request: Request,channel: str):
    # Bearer invitation capability, not an administrative session. No CORS
    # or form POST; the browser sends JSON after removing the URL fragment.
    if not SLUG.fullmatch(channel) or request.headers.get("content-type","").split(";")[0]!="application/json":
        return Response(status_code=403)
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>2048: return Response(status_code=403)
        body.extend(chunk)
    try:
        data=json.loads(body)
        token=data.get("token") if isinstance(data,dict) else None
        cookie=viewer_manager.admit(channel,token)
    except (ValueError,TypeError,PermissionError):
        return JSONResponse({"detail":"دعوت معتبر نیست یا منقضی شده است."},status_code=403)
    response=JSONResponse({"ok":True})
    response.set_cookie(viewer.cookie_name(channel),cookie,
        max_age=max(0,int(cookie.split(".")[1])-int(time.time())),httponly=True,
        secure=COOKIE_SECURE,samesite="strict",path="/live/"+channel)
    return response


@app.post("/internal/mediamtx/auth", include_in_schema=False)
async def media_auth(request: Request):
    # This route is blocked at Caddy and only the MediaMTX container may call it.
    if not ingest_manager.enabled or not request.client or not await asyncio.to_thread(ingest.trusted_callback,request.client.host):
        return Response(status_code=403)
    body=bytearray()
    async for chunk in request.stream():
        if len(body)+len(chunk)>8192:
            return Response(status_code=403)
        body.extend(chunk)
    try:
        allowed=await asyncio.to_thread(ingest_manager.authorize,json.loads(body))
    except (ValueError,TypeError,sqlite3.Error):
        allowed=False
    return Response(status_code=200 if allowed else 403)


@app.post("/api/channels/{channel}/ingest/key")
def rotate_ingest_key(request: Request,channel: str):
    authorize(request,unsafe=True)
    with controller.lock:
        try:
            token=ingest_manager.rotate(channel)
        except LookupError as error:
            raise HTTPException(404,str(error))
        except ValueError as error:
            raise HTTPException(422,str(error))
        # Existing contribution is revoked; keep desired state for reconnection.
        with connect() as db:
            row=db.execute("SELECT mode FROM channels WHERE id=?",(channel,)).fetchone()
        if row and row["mode"]=="ingest":
            controller.stop(channel)
            controller.reconcile()
    return {"stream_key":channel+"?token="+token}


@app.delete("/api/channels/{channel}/ingest/key")
def revoke_ingest_key(request: Request,channel: str):
    authorize(request,unsafe=True)
    with controller.lock:
        with connect() as db:
            row=db.execute("SELECT mode FROM channels WHERE id=?",(channel,)).fetchone()
            if not row:
                raise HTTPException(404,"کانال پیدا نشد.")
            db.execute("DELETE FROM ingest_keys WHERE channel=?",(channel,))
            if row["mode"]=="ingest":
                scheduler.cancel(db,channel)
                db.execute("UPDATE channels SET desired=0 WHERE id=?",(channel,))
        if row["mode"]=="ingest":
            controller.stop(channel)
            controller.reconcile()
    return {"ok":True}


@app.get("/api/overview")
def get_overview(request: Request):
    authorize(request)
    return overview()

@app.post("/api/channels")
def create_channel(request: Request, body: ChannelNew):
    authorize(request, unsafe=True)
    if not SLUG.fullmatch(body.id):
        raise HTTPException(status_code=422, detail="شناسه کانال باید لاتین و بین ۳ تا ۴۰ کاراکتر باشد.")
    with connect() as db:
        if db.execute("SELECT count(*) FROM channels").fetchone()[0] >= 8:
            raise HTTPException(status_code=409, detail="نسخه اولیه حداکثر ۸ کانال را پشتیبانی می‌کند.")
        try:
            db.execute("INSERT INTO channels(id,name,created) VALUES(?,?,?)",
                       (body.id, body.name, int(time.time())))
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="شناسه کانال تکراری است.")
    viewer_manager.refresh()
    return {"ok": True}

playlist_validation = threading.BoundedSemaphore(1)

@app.post("/api/channels/{channel}/configure")
def configure(request: Request, channel: str, body: ChannelConfig):
    authorize(request, unsafe=True)
    if body.mode not in ("test", "file", "playlist", "ingest") or (body.mode=="ingest" and not ingest_manager.enabled):
        raise HTTPException(status_code=422, detail="نوع منبع معتبر نیست.")
    if body.mode == "playlist":
        if not playlist_validation.acquire(blocking=False):
            raise HTTPException(status_code=429, detail="بررسی صف دیگری در حال انجام است.")
        try:
            with connect() as db:
                if not db.execute("SELECT id FROM channels WHERE id=?", (channel,)).fetchone():
                    raise HTTPException(status_code=404, detail="کانال پیدا نشد.")
                stamps = playlist.validate(db, MEDIA, body.playlist)
            # Recheck catalog/file identities under the write lock; keep the old
            # publisher untouched until all validation and persistence succeed.
            with controller.lock:
                with connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if not db.execute("SELECT id FROM channels WHERE id=?", (channel,)).fetchone():
                        raise HTTPException(status_code=404, detail="کانال پیدا نشد.")
                    playlist.recheck(db, MEDIA, stamps)
                    playlist.replace(db, channel, body.playlist)
                    scheduler.cancel(db, channel)
                    ingest.clear_session(db,channel)
                    db.execute("UPDATE channels SET mode='playlist',file=NULL,desired=0 WHERE id=?", (channel,))
                controller.stop(channel)
            return {"ok": True}
        except (ValueError, OSError) as error:
            raise HTTPException(status_code=422, detail=str(error) if isinstance(error, ValueError) else "فایل صف پخش در دسترس نیست.")
        finally:
            playlist_validation.release()
    if body.mode == "file":
        with connect() as db:
            media = db.execute("SELECT file,kind FROM media WHERE file=?", (body.file,)).fetchone()
        if not media or media["kind"] != "video":
            raise HTTPException(status_code=422, detail="منبع پخش فایل باید یک ویدئوی H.264 معتبر باشد.")
        source = (MEDIA / media["file"]).resolve()
        if not source.is_relative_to(MEDIA) or not source.is_file():
            raise HTTPException(status_code=422, detail="فایل انتخاب‌شده وجود ندارد.")
    with controller.lock:
        with connect() as db:
            row = db.execute("SELECT desired FROM channels WHERE id=?", (channel,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="کانال پیدا نشد.")
            if body.clear_playlist:
                playlist.replace(db, channel, [])
            scheduler.cancel(db, channel)
            ingest.clear_session(db,channel)
            db.execute("UPDATE channels SET mode=?, file=?, desired=0 WHERE id=?",
                       (body.mode, body.file if body.mode == "file" else None, channel))
        controller.stop(channel)
    return {"ok": True}


class ScheduleInput(BaseModel):
    start_at: int = Field(strict=True, gt=0)
    end_at: int = Field(strict=True, gt=0)


class WeeklyScheduleInput(BaseModel):
    weekdays: list[int] = Field(min_length=1,max_length=7)
    local_time: str = Field(max_length=5)
    timezone: str = Field(max_length=100)
    duration_minutes: int = Field(strict=True,ge=1,le=scheduler.MAX_WEEKLY_MINUTES)

    @field_validator("weekdays",mode="before")
    @classmethod
    def validate_days(cls, value):
        if not isinstance(value,list) or any(type(day) is not int for day in value):
            raise ValueError("Weekdays must be integers")
        return value


@app.put("/api/channels/{channel}/schedule")
def set_schedule(request: Request, channel: str, body: ScheduleInput):
    return _set_schedule(request,channel,body)


@app.put("/api/channels/{channel}/schedule/weekly")
def set_weekly_schedule(request: Request, channel: str, body: WeeklyScheduleInput):
    return _set_schedule(request,channel,body)


def _set_schedule(request: Request, channel: str, body: ScheduleInput | WeeklyScheduleInput):
    authorize(request, unsafe=True)
    with controller.lock:
        with connect() as db:
            row = db.execute("SELECT * FROM channels WHERE id=?", (channel,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="کانال پیدا نشد.")
            if row["desired"]:
                raise HTTPException(status_code=409, detail="ابتدا پخش را متوقف کنید.")
            try:
                # Reject invalid/missing sources before accepting a schedule.
                controller.command(dict(row))
                now=int(time.time())
                if isinstance(body,WeeklyScheduleInput):
                    scheduler.save_weekly(db,channel,body.weekdays,body.local_time,body.timezone,body.duration_minutes,now)
                else:
                    scheduler.save(db,channel,body.start_at,body.end_at,now)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error))
            except OSError as error:
                raise HTTPException(status_code=422, detail="منبع پخش در دسترس نیست.")
            return {"ok": True, "schedule": scheduler.get(db,channel)}


@app.delete("/api/channels/{channel}/schedule")
def cancel_schedule(request: Request, channel: str):
    authorize(request, unsafe=True)
    with controller.lock:
        with connect() as db:
            if not db.execute("SELECT id FROM channels WHERE id=?", (channel,)).fetchone():
                raise HTTPException(status_code=404, detail="کانال پیدا نشد.")
            saved = scheduler.get(db,channel)
            scheduler.cancel(db,channel)
            active = saved and saved["status"] == "active"
            if active:
                ingest.clear_session(db,channel)
                db.execute("UPDATE channels SET desired=0 WHERE id=?", (channel,))
        if active:
            controller.stop(channel)
    return {"ok": True}

@app.post("/api/channels/{channel}/{operation}")
def control(request: Request, channel: str, operation: str):
    authorize(request, unsafe=True)
    if operation not in ("start", "stop"):
        raise HTTPException(status_code=404)
    with controller.lock:
        with connect() as db:
            row = db.execute("SELECT * FROM channels WHERE id=?", (channel,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="کانال پیدا نشد.")
            if operation == "start":
                try:
                    controller.command(dict(row))
                except ValueError as error:
                    raise HTTPException(status_code=422, detail=str(error))
            scheduler.cancel(db,channel)
            if operation=="stop": ingest.clear_session(db,channel)
            db.execute("UPDATE channels SET desired=? WHERE id=?",
                       (1 if operation == "start" else 0, channel))
        if operation == "stop":
            controller.stop(channel)
            if row["mode"]=="ingest": controller.reconcile()
        else:
            controller.next_retry.pop(channel, None)
            controller.reconcile()
    return {"ok": True}


def recording_result(work):
    try:
        return work()
    except recordings.ConflictError as error:
        raise HTTPException(status_code=409,detail=str(error))
    except recordings.CapacityError as error:
        raise HTTPException(status_code=507,detail=str(error))
    except LookupError as error:
        raise HTTPException(status_code=404,detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422,detail=str(error))
    except OSError:
        raise HTTPException(status_code=507,detail="ذخیره‌سازی ضبط در دسترس نیست.")


@app.get("/api/recordings")
def list_recordings(request: Request):
    authorize(request)
    return recording_manager.public()


@app.post("/api/channels/{channel}/recording/start",status_code=201)
def start_recording(request: Request,channel: str):
    authorize(request,unsafe=True)
    with connect() as db:
        if not db.execute("SELECT id FROM channels WHERE id=?",(channel,)).fetchone():
            raise HTTPException(status_code=404,detail="کانال پیدا نشد.")
    return {"recording":recording_result(lambda:recording_manager.start(channel))}


@app.post("/api/channels/{channel}/recording/stop")
def stop_recording(request: Request,channel: str):
    authorize(request,unsafe=True)
    recording_result(lambda:recording_manager.stop(channel))
    return {"ok":True}


@app.post("/api/channels/{channel}/replay/start",status_code=201)
def start_replay(request: Request,channel: str):
    authorize(request,unsafe=True)
    with connect() as db:
        if not db.execute("SELECT id FROM channels WHERE id=?",(channel,)).fetchone():
            raise HTTPException(status_code=404,detail="کانال پیدا نشد.")
    recording_result(lambda:recording_manager.start_replay(channel))
    return {"ok":True}


@app.post("/api/channels/{channel}/replay/stop")
def stop_replay(request: Request,channel: str):
    authorize(request,unsafe=True)
    recording_result(lambda:recording_manager.stop_replay(channel))
    return {"ok":True}


@app.post("/api/channels/{channel}/replay/save",status_code=201)
def save_replay(request: Request,channel: str):
    authorize(request,unsafe=True)
    return {"recording":recording_result(lambda:recording_manager.save_replay(channel))}


@app.get("/api/recordings/{ident}/download")
def download_recording(request: Request,ident: str):
    authorize(request)
    path,name=recording_result(lambda:recording_manager.downloadable(ident))
    return FileResponse(path,media_type="video/x-matroska",filename=name)


@app.delete("/api/recordings/{ident}")
def delete_recording(request: Request,ident: str):
    authorize(request,unsafe=True)
    recording_result(lambda:recording_manager.delete(ident))
    return {"ok":True}


@app.delete("/api/channels/{channel}")
def remove_channel(request: Request, channel: str):
    authorize(request, unsafe=True)
    if channel == "main":
        raise HTTPException(status_code=403, detail="کانال اصلی قابل حذف نیست.")
    with controller.lock:
        with connect() as db:
            row = db.execute("SELECT id FROM channels WHERE id=?", (channel,)).fetchone()
            if not row:
                raise HTTPException(status_code=404)
            scene_library.remove_channel_library(db, channel)
            playlist.replace(db, channel, [])
            scheduler.remove(db,channel)
            db.execute("DELETE FROM ingest_keys WHERE channel=?", (channel,))
            viewer.remove(db,channel)
            db.execute("DELETE FROM channels WHERE id=?", (channel,))
        controller.stop(channel)
        if playlist.SAFE_CHANNEL.fullmatch(channel):
            (DATA / f"playlist-{channel}.ffconcat").unlink(missing_ok=True)
    # Destination manager reads controller state under its own lock; do not
    # acquire its lock while holding the controller lock.
    viewer_manager.refresh()
    destination_manager.delete_channel(channel)
    remove_scene(connect, channel)
    return {"ok": True}

def media_upload_limit(suffix):
    if suffix in IMAGE_EXT:
        return MAX_IMAGE_BYTES
    return min(MAX_MB * 1024 * 1024, MAX_AUDIO_BYTES) if suffix in AUDIO_EXT else MAX_MB * 1024 * 1024

async def save_media_stream(original: str, chunks):
    """Write directly to persistent /media (without a second multipart temp copy)."""
    original = Path(original or "").name.strip()
    if not original or len(original.encode("utf-8")) > 255:
        raise HTTPException(status_code=422, detail="نام فایل معتبر نیست.")
    suffix = Path(original).suffix.lower()
    if suffix not in VALID_EXT:
        raise HTTPException(status_code=422, detail="فرمت‌های مجاز ویدئو، تصویر و MP3/WAV/M4A/AAC/OGG/OPUS/FLAC هستند.")

    stored_name = secrets.token_hex(16) + suffix
    destination = MEDIA / stored_name
    total = 0
    limit = media_upload_limit(suffix)
    try:
        with destination.open("xb") as out:
            async for chunk in chunks:
                if not chunk:
                    continue
                total += len(chunk)
                if total > limit:
                    raise HTTPException(
                        status_code=413,
                        detail="حجم فایل از محدودیت مجاز رسانه بیشتر است."
                    )
                await asyncio.to_thread(out.write, chunk)
        if not total:
            raise HTTPException(status_code=422, detail="فایل خالی است.")
        kind, duration = await asyncio.to_thread(inspect_media, destination)
        with connect() as db:
            db.execute(
                "INSERT INTO media(file,name,bytes,duration,created,kind) VALUES(?,?,?,?,?,?)",
                (stored_name, original[:180], total, duration, int(time.time()), kind)
            )
    except ValueError as error:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        destination.unlink(missing_ok=True)
        if error.errno == 28:
            raise HTTPException(status_code=507, detail="فضای ذخیره‌سازی سرور کافی نیست.") from error
        raise HTTPException(status_code=500, detail="خطا هنگام ذخیره فایل روی سرور.") from error
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return {"ok": True, "name": original, "bytes": total, "duration": duration, "kind": kind}


@app.post("/api/media/raw")
async def upload_raw(request: Request, filename: str):
    """Streaming binary endpoint for reliable mobile uploads with progress events."""
    authorize(request, unsafe=True)
    declared = request.headers.get("content-length")
    if declared:
        try:
            declared_size = int(declared)
        except ValueError as error:
            raise HTTPException(status_code=400, detail="اندازه درخواست معتبر نیست.") from error
        if declared_size > media_upload_limit(Path(filename).suffix.lower()):
            raise HTTPException(status_code=413, detail="حجم فایل بیشتر از حد مجاز است.")
    return await save_media_stream(filename, request.stream())


@app.post("/api/media")
async def upload(request: Request, file: UploadFile = File(...)):
    """Backward-compatible multipart endpoint for existing clients."""
    authorize(request, unsafe=True)

    async def chunks():
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            yield chunk

    try:
        return await save_media_stream(file.filename or "", chunks())
    finally:
        await file.close()


@app.get("/api/media/{media_id}/download")
def download_media(request: Request, media_id: int):
    authorize(request)
    with connect() as db:
        row = db.execute("SELECT file,name FROM media WHERE id=?",(media_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404,detail="فایل پیدا نشد.")
    path = (MEDIA / row["file"]).resolve()
    if not path.is_relative_to(MEDIA) or not path.is_file():
        raise HTTPException(status_code=404,detail="فایل وجود ندارد.")
    return FileResponse(path,media_type="application/octet-stream",filename=row["name"],
                        content_disposition_type="attachment",headers={"Cache-Control":"no-store"})

@app.delete("/api/media/{media_id}")
def delete_media(request: Request, media_id: int):
    authorize(request, unsafe=True)
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT file FROM media WHERE id=?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404)
        if db.execute("SELECT count(*) FROM channels WHERE file=?", (row["file"],)).fetchone()[0] or is_scene_media_used(connect, row["file"]):
            raise HTTPException(status_code=409, detail="این فایل به یک کانال متصل است.")
        if playlist.references(db, row["file"]):
            raise HTTPException(status_code=409, detail="این فایل در صف پخش استفاده شده است.")
        if scene_library.references_media(db, row["file"]):
            raise HTTPException(status_code=409, detail="این فایل در کتابخانه صحنه استفاده شده است.")
        db.execute("DELETE FROM media WHERE id=?", (media_id,))
    (MEDIA / row["file"]).unlink(missing_ok=True)
    return {"ok": True}


class SceneLayerInput(BaseModel):
    key_enabled: bool = False
    key_color: str = Field(default="#00ff00",pattern=r"^#[a-fA-F0-9]{6}$")
    key_similarity: int = Field(default=10,ge=1,le=100,strict=True)
    key_blend: int = Field(default=5,ge=0,le=100,strict=True)
    rotation: int = Field(default=0, ge=0, le=270, multiple_of=90)
    crop_left: int = Field(default=0, ge=0, le=45)
    crop_top: int = Field(default=0, ge=0, le=45)
    crop_right: int = Field(default=0, ge=0, le=45)
    crop_bottom: int = Field(default=0, ge=0, le=45)
    brightness: int = Field(default=100, ge=0, le=200)
    contrast: int = Field(default=100, ge=0, le=200)
    saturation: int = Field(default=100, ge=0, le=200)
    flip_h: bool = False
    flip_v: bool = False
    audio_enabled: bool = False
    audio_gain_db: float = Field(default=0, ge=-60, le=12, allow_inf_nan=False)
    locked: bool = False
    visible: bool = True
    z_index: int | None = Field(default=None, ge=0, le=1000)
    layer_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,35}$")
    media_file: str | None = Field(default=None,min_length=5,max_length=96)
    source_color: str | None = Field(default=None,pattern=r"^#[a-fA-F0-9]{6}$")

    x: float = Field(ge=-200, le=200, allow_inf_nan=False)
    y: float = Field(ge=-200, le=200, allow_inf_nan=False)
    w: float = Field(ge=0.1, le=200, allow_inf_nan=False)
    h: float = Field(ge=0.1, le=200, allow_inf_nan=False)
    fit: str = Field(default="contain", pattern=r"^(contain|cover|stretch)$")
    opacity: int = Field(default=100, ge=10, le=100)
    effect: str = Field(default="none", pattern=r"^(none|fade|slide-left|slide-right|blink)$")
    start_sec: float = Field(default=0, ge=0, le=3600)
    duration_sec: float = Field(default=0, ge=0, le=3600)
    repeat_sec: float = Field(default=0, ge=0, le=3600)

    @model_validator(mode="after")
    def source_kind(self):
        color=solid_source(self.model_dump())
        if color is None and not self.media_file:
            raise ValueError("فایل رسانه یا منبع رنگ الزامی است.")
        if color is not None:
            self.source_color=color
            self.fit="stretch"
        return self


class SceneTextInput(BaseModel):
    locked: bool = False
    visible: bool = True
    z_index: int | None = Field(default=None, ge=0, le=1000)
    layer_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,35}$")
    text: str = Field(min_length=1, max_length=240)
    x: float = Field(ge=-200, le=200, allow_inf_nan=False)
    y: float = Field(ge=-200, le=200, allow_inf_nan=False)
    w: float = Field(ge=0.1, le=200, allow_inf_nan=False)
    h: float = Field(ge=0.1, le=200, allow_inf_nan=False)
    font_size: int = Field(default=46, ge=12, le=110)
    color: str = Field(default="#ffffff", pattern=r"^#[0-9a-fA-F]{6}$")
    background: str = Field(default="transparent", pattern=r"^(transparent|#[0-9a-fA-F]{6})$")
    align: str = Field(default="right", pattern=r"^(left|center|right)$")
    outline: int = Field(default=2, ge=0, le=5)
    opacity: int = Field(default=100, ge=10, le=100)
    effect: str = Field(default="none", pattern=r"^(none|fade|slide-left|slide-right|blink)$")
    start_sec: float = Field(default=0, ge=0, le=3600)
    duration_sec: float = Field(default=0, ge=0, le=3600)
    repeat_sec: float = Field(default=0, ge=0, le=3600)


class MusicInput(BaseModel):
    file: str | None = Field(default=None,max_length=255)
    enabled: bool = True
    gain_db: float = Field(default=0,ge=-60,le=12,allow_inf_nan=False)

class SceneInput(BaseModel):
    music: MusicInput | None = None
    output_profile: str | None = Field(default=None, pattern=r"^(server|balanced|economy)$")
    audio_base_enabled: bool | None = None
    audio_base_gain_db: float | None = Field(default=None, ge=-60, le=12, allow_inf_nan=False)
    base_file: str | None = None
    canvas_preset: str | None = Field(
        default=None, pattern=r"^(landscape|landscape_fullhd|portrait|portrait_fullhd)$"
    )
    layers: list[SceneLayerInput] = Field(default_factory=list, max_length=8)
    text_layers: list[SceneTextInput] | None = Field(default=None, max_length=5)


class LibrarySceneInput(SceneInput):
    music: MusicInput = Field(default_factory=MusicInput)
    output_profile: str = Field(default="server", pattern=r"^(server|balanced|economy)$")
    audio_base_enabled: bool = True
    audio_base_gain_db: float = Field(default=0, ge=-60, le=12, allow_inf_nan=False)
    canvas_preset: str = Field(pattern=r"^(landscape|landscape_fullhd|portrait|portrait_fullhd)$")
    text_layers: list[SceneTextInput] = Field(max_length=5)


class LibrarySaveInput(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    scene: LibrarySceneInput


def library_result(work):
    try:
        return work()
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except scene_library.SceneConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/channels/{channel}/scene/library")
def list_scene_drafts(request: Request, channel: str):
    authorize(request)
    return {"scenes": library_result(lambda: scene_library.list_scenes(connect, channel))}


@app.post("/api/channels/{channel}/scene/library", status_code=201)
def create_scene_draft(request: Request, channel: str, body: LibrarySaveInput):
    authorize(request, unsafe=True)
    return library_result(lambda: scene_library.store_scene(connect, channel, body.name, body.scene))


@app.get("/api/channels/{channel}/scene/library/{scene_id}")
def get_scene_draft(request: Request, channel: str, scene_id: str):
    authorize(request)
    return library_result(lambda: scene_library.get_scene_draft(connect, channel, scene_id))


@app.put("/api/channels/{channel}/scene/library/{scene_id}")
def update_scene_draft(request: Request, channel: str, scene_id: str, body: LibrarySaveInput):
    authorize(request, unsafe=True)
    return library_result(lambda: scene_library.store_scene(connect, channel, body.name, body.scene, scene_id))


@app.delete("/api/channels/{channel}/scene/library/{scene_id}")
def delete_scene_draft(request: Request, channel: str, scene_id: str):
    authorize(request, unsafe=True)
    library_result(lambda: scene_library.remove_draft(connect, channel, scene_id))
    return {"ok": True}


@app.get("/api/channels/{channel}/scene")
def get_scene(request: Request, channel: str):
    authorize(request)
    try:
        return scene_for(connect, channel)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


def effective_scene(saved,body):
    """Canonical complete scene, keeping omitted legacy fields unchanged."""
    return LibrarySceneInput(
        base_file=body.base_file,
        canvas_preset=body.canvas_preset or saved["canvas_preset"],
        output_profile=body.output_profile or saved["output_profile"],
        audio_base_enabled=saved["audio_base_enabled"] if body.audio_base_enabled is None else body.audio_base_enabled,
        audio_base_gain_db=saved["audio_base_gain_db"] if body.audio_base_gain_db is None else body.audio_base_gain_db,
        music=saved["music"] if body.music is None else body.music,
        layers=body.layers,
        text_layers=saved["text_layers"] if body.text_layers is None else body.text_layers,
    )


def candidate_override(candidate,kinds):
    return {"media":[{**layer.model_dump(),"kind":"color" if layer.source_color is not None else kinds[layer.media_file]}
                     for layer in candidate.layers],
            "text_layers":[item.model_dump() for item in candidate.text_layers],
            "canvas_preset":candidate.canvas_preset,"output_profile":candidate.output_profile,
            "audio_base_enabled":candidate.audio_base_enabled,"audio_base_gain_db":candidate.audio_base_gain_db,
            "music":candidate.music.model_dump()}


def persist_complete_scene(channel,candidate,transaction=None):
    return save_scene(connect,channel,candidate.base_file,candidate.layers,candidate.text_layers,
                      candidate.canvas_preset,candidate.audio_base_enabled,candidate.audio_base_gain_db,
                      candidate.output_profile,candidate.music,transaction=transaction)


@app.put("/api/channels/{channel}/scene")
def update_scene(request: Request, channel: str, body: SceneInput):
    authorize(request, unsafe=True)
    stage=None;program=None;cleanup=None;budget=False;activated=False
    try:
        saved=scene_for(connect,channel)
        candidate=effective_scene(saved,body)
        old=LibrarySceneInput.model_validate(saved)
        if saved["mode"]=="scene" and candidate.model_dump()==old.model_dump():
            with controller.lock:
                if scene_for(connect,channel)!=saved:
                    raise HTTPException(409,"صحنه هم‌زمان تغییر کرده است؛ دوباره بررسی کنید.")
                return {"ok":True,"scene":saved,"program_update":"unchanged"}
        kinds=validate_scene(connect,candidate.base_file,candidate.layers)
        with connect() as db:
            music=validate_music(db,candidate.music)
        preflight_scene(MEDIA,candidate.base_file,candidate.layers,candidate.text_layers,
                        candidate.canvas_preset,candidate.output_profile,music)
        with controller.lock:
            if scene_for(connect,channel)!=saved:
                raise HTTPException(409,"صحنه هم‌زمان تغییر کرده است؛ دوباره بررسی کنید.")
            running=controller.state(channel)["running"]
            if not running:
                persist_complete_scene(channel,candidate)
                if saved["desired"]:
                    controller.next_retry.pop(channel,None)
                    controller.reconcile()
                return {"ok":True,"scene":scene_for(connect,channel),"program_update":"saved"}
            program=controller.programs.get(channel)
            if saved["mode"]!="scene" or program is None:
                raise HTTPException(409,"تغییر نوع منبع در پخش فعال مجاز نیست؛ پخش قبلی برقرار است. صحنه را به‌عنوان پیش‌نویس ذخیره کنید.")
            if candidate.canvas_preset!=saved["canvas_preset"] or candidate.output_profile!=saved["output_profile"]:
                raise HTTPException(409,"تغییر قالب یا پروفایل در پخش زنده مجاز نیست؛ صحنهٔ قبلی برقرار است.")
            if not controller.switch_budget.acquire(blocking=False):
                raise HTTPException(429,"تعویض صحنهٔ دیگری در حال آماده‌سازی است.")
            budget=True
        # Stage candidate outside controller lock, leaving current program and
        # all destination supervisors responsive while it prepares.
        cmd,cleanup,_=controller.scene_renderer(channel,candidate.base_file,candidate_override(candidate,kinds))
        with (DATA / ("ffmpeg-"+channel+".log")).open("ab") as log:
            stage=program.prepare(cmd,stderr=log,cleanup=cleanup)
        with controller.lock:
            if controller.programs.get(channel) is not program or scene_for(connect,channel)!=saved or not controller.state(channel)["running"]:
                raise HTTPException(409,"برنامه یا صحنه هنگام آماده‌سازی تغییر کرد؛ درخواست را دوباره اجرا کنید.")
            # Keep the old persisted scene until actual cutover succeeds. An
            # uncommitted SQLite transaction rolls back on rejection/crash.
            with connect() as db:
                db.execute("BEGIN IMMEDIATE")
                persist_complete_scene(channel,candidate,transaction=db)
                program.activate(stage)
                activated=True
            return {"ok":True,"scene":scene_for(connect,channel),"program_update":"switched"}
    except LookupError as error:
        raise HTTPException(404,str(error)) from error
    except ProgramOutputError as error:
        # The bridge may already have started writing the cut; do not describe
        # this as a successful rollback. Persisted transaction was rolled back,
        # recovery explicitly restarts the old program if output failed.
        with controller.lock:
            if program is not None and controller.programs.get(channel) is program:
                controller.stop(channel)
                controller.next_retry[channel]=time.monotonic()+3
        raise HTTPException(503,"مسیر خروجی هنگام تغییر صحنه دچار خطا شد؛ بازیابی برنامهٔ قبلی فعال است.") from error
    except ProgramError as error:
        raise HTTPException(409,"صحنه با پخش فعلی سازگار نیست یا آماده نشد؛ برنامهٔ قبلی برقرار است.") from error
    except sqlite3.Error as error:
        if activated:
            with controller.lock:
                if controller.programs.get(channel) is program:
                    controller.stop(channel)
                    controller.next_retry[channel]=time.monotonic()+3
        raise HTTPException(503,"ذخیرهٔ صحنه ناموفق بود؛ وضعیت برنامه را بررسی کنید.") from error
    except ValueError as error:
        raise HTTPException(422,str(error)) from error
    except OSError as error:
        raise HTTPException(422,"آماده‌سازی صحنه ناموفق بود؛ پخش قبلی حفظ شد.") from error
    finally:
        if program is not None and stage is not None and not activated:
            program.cancel(stage)
        elif stage is None and cleanup is not None:
            cleanup()
        if budget:controller.switch_budget.release()



# Restrict full-resolution snapshots to one FFmpeg process on a shared VPS.
scene_preview_limit = threading.BoundedSemaphore(1)


def render_scene_snapshot(channel: str, body: SceneInput):
    """Create a true FFmpeg preview without touching persistent channel state."""
    with tempfile.TemporaryDirectory(prefix="scene-preview-", dir=DATA) as temp:
        with connect() as db:
            kinds = {row["file"]: row["kind"] for row in db.execute(
                "SELECT file,kind FROM media"
            )}
        media_layers = [
            {**layer.model_dump(), "kind": "color" if layer.source_color is not None else kinds[layer.media_file], "audio_enabled": False}
            for layer in body.layers
        ]
        saved = scene_for(connect, channel)
        text_layers = (
            [dict(item) for item in saved["text_layers"]]
            if body.text_layers is None
            else [item.model_dump() for item in body.text_layers]
        )
        command = scene_command(
            connect, channel, body.base_file, MEDIA, "unused-preview-output",
            Path(temp) / "rendered_text",
            scene_override={"media": media_layers, "text_layers": text_layers,
                             "canvas_preset": body.canvas_preset or saved["canvas_preset"],
                             "output_profile": body.output_profile or saved["output_profile"],
                             "audio_base_enabled": False,"music":{"file":None,"enabled":False,"gain_db":0}}
        )
        snapshot = scene_snapshot_command(command)
        try:
            result = subprocess.run(
                snapshot, stdin=subprocess.DEVNULL, capture_output=True,
                check=False, timeout=25
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HTTPException(
                status_code=503,
                detail="پیش‌نمایش زمان زیادی گرفت؛ تعداد لایه‌ها را کاهش دهید."
            ) from error
        if result.returncode or result.stdout[:2] != bytes((255, 216)):
            raise HTTPException(
                status_code=422,
                detail="رندر FFmpeg ناموفق بود؛ فرمت یا افکت‌های صحنه را بررسی کنید."
            )
        return result.stdout


@app.post("/api/channels/{channel}/scene/preview")
async def preview_unpublished_scene(request: Request, channel: str, body: SceneInput):
    """Authenticate, preflight and render an unpublished frame; no live restart."""
    authorize(request, unsafe=True)
    try:
        saved = scene_for(connect, channel)
        validate_scene(connect, body.base_file, body.layers)
        texts = body.text_layers
        if texts is None:
            texts = [SceneTextInput(**item) for item in saved["text_layers"]]
        validate_text_layers(texts)
        with connect() as db:
            music=validate_music(db,body.music if body.music is not None else saved["music"])
        preflight_scene(MEDIA, body.base_file, body.layers, texts,
                        body.canvas_preset or saved["canvas_preset"],
                        body.output_profile or saved["output_profile"],music)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ValueError, OSError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if not scene_preview_limit.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="پیش‌نمایش دیگری در حال رندر است.")
    try:
        frame = await asyncio.to_thread(render_scene_snapshot, channel, body)
    finally:
        scene_preview_limit.release()
    return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# Avoid a CSS-only approximation of the FFmpeg testsrc2 background.
# Generate a single 720p frame with the same lavfi source as scene_command().
_test_pattern_guard = threading.Lock()

@app.get("/api/scene/test-pattern")
def scene_test_pattern(request: Request, preset: str = "landscape"):
    authorize(request)
    try:
        width, height = canvas_size(preset)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    poster = DATA / f"scene-test-pattern-{preset}.jpg"
    with _test_pattern_guard:
        if not poster.is_file() or poster.stat().st_size == 0:
            temporary = poster.with_suffix(".tmp.jpg")
            try:
                subprocess.run([
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=25",
                    "-frames:v", "1", "-q:v", "3", str(temporary)
                ], check=True, capture_output=True, timeout=15)
                if not temporary.is_file() or temporary.stat().st_size == 0:
                    raise ValueError("Blank test pattern")
                temporary.replace(poster)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                temporary.unlink(missing_ok=True)
                raise HTTPException(status_code=503, detail="ساخت تصویر پس‌زمینه آزمایشی ناموفق بود.") from error
    return FileResponse(poster, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600"})


# Only one auxiliary video decoder at a time; a shared VPS must prioritize live encoders.
_poster_guard = threading.Lock()

@app.get("/api/media/poster/{media_id}")
def media_poster(request: Request, media_id: int):
    authorize(request)
    with connect() as db:
        row = db.execute("SELECT file,kind FROM media WHERE id=?", (media_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="رسانه پیدا نشد.")
    path = (MEDIA / row["file"]).resolve()
    if not path.is_relative_to(MEDIA) or not path.is_file():
        raise HTTPException(status_code=404, detail="فایل وجود ندارد.")
    if row["kind"] == "image":
        return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})
    if row["kind"] != "video":
        raise HTTPException(status_code=422, detail="این نوع فایل تصویر بندانگشتی ندارد.")
    thumbnail_dir = DATA / "posters"
    thumbnail_dir.mkdir(parents=True, exist_ok=True)
    thumbnail = thumbnail_dir / (path.stem + ".jpg")
    if not thumbnail.is_file() or thumbnail.stat().st_size == 0:
        if not _poster_guard.acquire(timeout=16):
            raise HTTPException(status_code=503, detail="سرور در حال ساخت پیش‌نمایش است؛ کمی بعد دوباره امتحان کنید.")
        temporary = thumbnail.with_suffix(".tmp.jpg")
        try:
            # Recheck after acquiring the lock: concurrent requests for the same
            # immutable upload share the first completed image, not a second FFmpeg.
            if not thumbnail.is_file() or thumbnail.stat().st_size == 0:
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                     "-threads", "1", "-i", str(path), "-filter_threads", "1",
                     "-vf", "scale=480:-2", "-frames:v", "1", "-threads", "1",
                     str(temporary)], check=True, capture_output=True, timeout=15
                )
                if not temporary.is_file() or temporary.stat().st_size == 0:
                    raise ValueError("Blank thumbnail")
                temporary.replace(thumbnail)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            temporary.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail="امکان ساخت تصویر بندانگشتی نیست.") from error
        finally:
            _poster_guard.release()
    return FileResponse(thumbnail, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


class DestinationNew(BaseModel):
    channel_id: str = Field(min_length=3, max_length=40)
    platform: str
    label: str = Field(min_length=2, max_length=60)
    server_url: str = Field(min_length=9, max_length=700)
    stream_key: str = Field(min_length=1, max_length=512)
    enabled: bool = False


class DestinationUpdate(BaseModel):
    enabled: bool | None = None
    server_url: str | None = None
    stream_key: str | None = None
    label: str | None = Field(default=None, min_length=2, max_length=60)


@app.get("/api/destinations")
def list_destinations(request: Request):
    authorize(request)
    return {"destinations": destination_manager.public_rows()}


@app.post("/api/destinations", status_code=201)
def add_destination(request: Request, body: DestinationNew):
    authorize(request, unsafe=True)
    try:
        ident = destination_manager.create(
            body.channel_id, body.platform, body.label,
            body.server_url, body.stream_key, body.enabled
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"ok": True, "id": ident}


@app.patch("/api/destinations/{destination_id}")
def update_destination(request: Request, destination_id: str, body: DestinationUpdate):
    authorize(request, unsafe=True)
    try:
        destination_manager.update(
            destination_id, enabled=body.enabled, server_url=body.server_url,
            stream_key=body.stream_key, label=body.label
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"ok": True}


@app.delete("/api/destinations/{destination_id}")
def delete_destination(request: Request, destination_id: str):
    authorize(request, unsafe=True)
    try:
        destination_manager.delete(destination_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    return {"ok": True}
