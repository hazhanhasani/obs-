"""Private stream-copy recording, with offline actual Matroska output tests."""
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_dashboard import streamcore
import recordings


def test_recording_copy_and_private_api():
    # Use synthetic silent color frames, never an external broadcast.
    with tempfile.TemporaryDirectory() as root:
        src=Path(root)/"clip.mp4"
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
                        "color=blue:s=160x90:r=25","-t","1","-c:v","libx264",
                        "-pix_fmt","yuv420p",str(src)],check=True,timeout=10)
        output=Path(root)/"copy.mkv"
        cmd=recordings.command("main", output)
        assert cmd[cmd.index("-c")+1]=="copy"
        assert cmd[cmd.index("-i")+1]=="rtmp://mediamtx:1935/main"
        cmd[cmd.index("-i")+1]=str(src)
        subprocess.run(cmd,check=True,timeout=10,capture_output=True)
        assert recordings.valid_recording(output)
        assert output.stat().st_size>0
        with TestClient(streamcore.app) as client:
            assert client.get("/api/recordings").status_code==401
            login=client.post("/api/login",json={"username":streamcore.USERNAME,"password":streamcore.PASSWORD})
            headers={"X-CSRF-Token":login.json()["csrf"]}
            assert client.post("/api/channels/main/recording/start",headers=headers).status_code==409
            assert client.post("/api/channels/main/recording/start").status_code==403
            original_command=recordings.command
            def local_input(channel,path):
                args=original_command(channel,path)
                args[args.index("-i")+1]=str(src)
                # Keep the actual FFmpeg remuxer alive until the stop endpoint runs.
                args[args.index("-i"):args.index("-i")]=["-re","-stream_loop","-1"]
                return args
            with patch.object(streamcore.recording_manager,"channel_state",return_value={"running":True}), patch.object(recordings,"command",side_effect=local_input):
                response=client.post("/api/channels/main/recording/start",headers=headers)
                assert response.status_code==201,response.text
                ident=response.json()["recording"]["id"]
                assert client.post("/api/channels/main/recording/start",headers=headers).status_code==409
                assert client.get(f"/api/recordings/{ident}/download").status_code==409
                assert client.delete(f"/api/recordings/{ident}",headers=headers).status_code==409
                # Allow the real remuxer to write media before graceful stop.
                time.sleep(1.5)
                assert client.post("/api/channels/main/recording/stop",headers=headers).status_code==200
                saved=client.get("/api/recordings").json()["recordings"]
                item=next(r for r in saved if r["id"]==ident)
                assert item["status"]=="finished"
                assert item["bytes"]>0
                response=client.get(f"/api/recordings/{ident}/download")
                assert response.status_code==200
                assert response.content.startswith(bytes.fromhex("1a45dfa3"))
                assert len(response.content)==item["bytes"]
                assert "attachment" in response.headers["content-disposition"]
                assert client.delete(f"/api/recordings/{ident}",headers=headers).status_code==200
                assert client.get(f"/api/recordings/{ident}/download").status_code==404


def test_recording_limits_and_recovery():
    with tempfile.TemporaryDirectory() as root:
        manager=recordings.Recorder(streamcore.connect,Path(root),lambda _:{"running":True})
        streamcore.init_db()
        manager.init()
        with patch.object(recordings.shutil,"disk_usage",return_value=SimpleNamespace(free=0)):
            try:manager.start("main")
            except recordings.CapacityError:pass
            else:raise AssertionError("Low disk accepted")
        with patch.object(recordings,"MAX_TOTAL",1):
            try:manager.start("main")
            except recordings.CapacityError:pass
            else:raise AssertionError("Quota exceeded")
        with streamcore.connect() as db:
            db.execute("INSERT INTO recordings(id,channel,started,status,bytes) VALUES(?,?,?,'recording',0)",
                       ("a"*32,"main",int(time.time())))
        p=Path(root)/("a"*32+".mkv");p.write_bytes(b"partial")
        manager.init()
        rows=manager.public()["recordings"]
        item=next(r for r in rows if r["id"]=="a"*32)
        assert item["status"]=="interrupted"
        assert item["bytes"]==7
        manager.delete("a"*32)
        assert not p.exists()
