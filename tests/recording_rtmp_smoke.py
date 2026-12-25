"""CI-only isolated loopback MediaMTX integration; never a production stream."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
import recordings

host="127.0.0.1"
port=int(os.environ.get("TEST_RTMP_PORT","19350"))
for attempt in range(50):
    try:
        with socket.create_connection((host,port),timeout=1):
            break
    except OSError:
        time.sleep(0.2)
else:
    raise RuntimeError("Local MediaMTX did not start")

url=f"rtmp://{host}:{port}/main"
publisher=subprocess.Popen(["ffmpeg","-nostdin","-hide_banner","-loglevel","error",
    "-re","-f","lavfi","-i","color=blue:s=160x90:r=25",
    "-c:v","libx264","-preset","ultrafast","-tune","zerolatency","-pix_fmt","yuv420p",
    "-g","25","-f","flv",url],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
try:
    time.sleep(2)
    if publisher.poll() is not None:
        raise RuntimeError(publisher.stderr.read().decode(errors="replace"))
    with tempfile.TemporaryDirectory() as root:
        path=Path(root)/"program.mkv"
        args=recordings.command("main",path)
        args[args.index("-i")+1]=url
        args[args.index("-t")+1]="2"
        result=subprocess.run(args,capture_output=True,timeout=20)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace"))
        if not recordings.valid_recording(path):
            raise RuntimeError("Matroska file does not contain a video packet")
        print(f"Actual MediaMTX RTMP stream-copy recording: {path.stat().st_size} bytes")
finally:
    if publisher.poll() is None:
        publisher.terminate()
        try:
            publisher.wait(timeout=4)
        except subprocess.TimeoutExpired:
            publisher.kill()
            publisher.wait(timeout=2)
    publisher.stderr.close()
