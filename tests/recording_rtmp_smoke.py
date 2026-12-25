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
    "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:a","aac","-b:a","96k",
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
        folder=Path(root)/"replay";folder.mkdir()
        args=recordings.replay_command("main",folder)
        args[args.index("-i")+1]=url
        replay=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,start_new_session=True)
        try:
            for _ in range(75):
                parts=recordings.replay_segments(folder)
                if parts:break
                if replay.poll() is not None:
                    raise RuntimeError(replay.stderr.read().decode(errors="replace"))
                time.sleep(.2)
            else:raise RuntimeError("No complete RTMP replay segment")
            clip=Path(root)/"clip.mkv"
            size=recordings.replay_export(folder,clip,parts)
            assert size>0 and recordings.valid_recording(clip)
            codecs=subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=codec_name","-of","csv=p=0",str(clip)],text=True).splitlines()
            assert codecs==["h264","aac"],codecs
            assert replay.poll() is None
            print(f"Actual MediaMTX RTMP replay: {size} bytes, {sum(p[1] for p in parts):.2f}s of closed segments")
        finally:
            recordings.terminate(replay)
            replay.stderr.close()

finally:
    if publisher.poll() is None:
        publisher.terminate()
        try:
            publisher.wait(timeout=4)
        except subprocess.TimeoutExpired:
            publisher.kill()
            publisher.wait(timeout=2)
    publisher.stderr.close()
