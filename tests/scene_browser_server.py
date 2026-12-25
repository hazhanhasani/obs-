"""Isolated real API/SQLite/FFmpeg server; never connects to a live publisher."""
import os
from pathlib import Path
import sys
import tempfile
import subprocess
import shutil

root = tempfile.TemporaryDirectory(prefix="scene-browser-")
os.environ.update(DATA_DIR=root.name + "/data", MEDIA_DIR=root.name + "/media",
                  ADMIN_USERNAME="browseradmin", ADMIN_PASSWORD="browser-test-password",
                  SESSION_SECRET="browser-test-secret-" * 4, COOKIE_SECURE="false", INGEST_ENABLED="true")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import app
from PIL import Image
import uvicorn

# Only the external publishing supervisors are disabled. Routes, authentication,
# validation, SQLite and FFmpeg rendering run unmodified.
app.controller.start = lambda: None
app.controller.shutdown = lambda: None
app.controller.reconcile = lambda: None
app.destination_manager.start = lambda: None
app.destination_manager.shutdown = lambda: None
Image.new("RGB", (100, 100), (240, 20, 30)).save(app.MEDIA / "logo.png")
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:r=25", "-t", "0.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(app.MEDIA / "black.mp4")], check=True)
subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","0.2","-c:a","libmp3lame",str(app.MEDIA/"tone.mp3")],check=True)
app.init_db()
app.init_scene_db(app.connect)
# Same validated bot-library callback used by production, without a token.
document=Path(root.name)/"telegram-note.txt"
document.write_bytes(b"private inert document fixture")
app.import_telegram_media(document,"Telegram note.txt","document","telegram:111111:1")
with app.connect() as db:
    db.execute("INSERT INTO media(name,file,bytes,kind,created) VALUES('Logo','logo.png',100,'image',0)")
    db.execute("INSERT INTO media(name,file,bytes,kind,created) VALUES('Black','black.mp4',100,'video',0)")
    db.execute("INSERT INTO media(name,file,bytes,duration,kind,created) VALUES('Tone','tone.mp3',100,0.2,'audio',0)")
    for name in ("a"*32+".mp4", "b"*32+".mp4"):
        shutil.copyfile(app.MEDIA/"black.mp4", app.MEDIA/name)
        db.execute("INSERT INTO media(name,file,bytes,kind,created) VALUES(?,?,?,?,?)",
                   (name[0].upper(),name,100,"video",0))
# Only this isolated fixture channel uses a local looping file instead of RTMP.
# The recording API, FFmpeg remuxer, filesystem and authenticated download remain real.
with app.connect() as db:
    db.execute("INSERT INTO channels(id,name,created) VALUES('record-test','Recording fixture',1)")
original_state=app.controller.state
original_command=app.recordings.command
def fixture_state(channel):
    state=original_state(channel)
    if channel=="record-test":
        state["running"]=True
    return state
def fixture_record(channel,path):
    if channel!="record-test":
        raise ValueError("Recording fixture only")
    args=original_command(channel,path)
    i=args.index("-i")
    args[i+1]=str(app.MEDIA/"black.mp4")
    args[i:i]=["-re","-stream_loop","-1"]
    return args
app.controller.state=fixture_state
app.recording_manager.channel_state=fixture_state
app.recordings.command=fixture_record
original_replay=app.recordings.replay_command
def fixture_replay(channel,path):
    if channel!="record-test":
        raise ValueError("Replay fixture only")
    args=original_replay(channel,path)
    i=args.index("-i")
    args[i+1]=str(app.MEDIA/"black.mp4")
    args[i:i]=["-re","-stream_loop","-1"]
    args[args.index("-hls_time")+1]="1"
    return args
app.recordings.replay_command=fixture_replay
uvicorn.run(app.app, host="127.0.0.1", port=int(sys.argv[1]), log_level="error")
