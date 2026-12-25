"""Real bounded replay, no external publisher, plus authentication checks."""
import subprocess
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_dashboard import streamcore
import recordings


def test_replay_manifest_only_completed_safe_segments():
    with tempfile.TemporaryDirectory() as root:
        path=Path(root)
        for i in range(3):
            (path/f"part-{i:012d}.ts").write_bytes(b"x"*10)
        (path/"part-000000000003.ts.tmp").write_bytes(b"partial")
        (path/"index.m3u8").write_text("#EXTM3U\n#EXTINF:5.0,\npart-000000000000.ts\n#EXTINF:5.0,\npart-000000000001.ts\n#EXTINF:5.0,\npart-000000000002.ts\n")
        assert recordings.replay_segments(path)==[(f"part-{i:012d}.ts",5.0,10) for i in range(3)]
        (path/"index.m3u8").write_text("#EXTM3U\n#EXTINF:5,\n../secret.ts\n")
        assert recordings.replay_segments(path)==[]
        (path/"index.m3u8").write_text("#EXTM3U\n#EXTINF:nan,\npart-000000000000.ts\n")
        assert recordings.replay_segments(path)==[]


def test_actual_replay_copy_and_private_library():
    with tempfile.TemporaryDirectory() as root:
        src=Path(root)/"clip.mp4"
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
                        "color=blue:s=160x90:r=25","-t","2","-c:v","libx264",
                        "-g","25","-pix_fmt","yuv420p",str(src)],check=True,timeout=10)
        original=recordings.replay_command
        def local_input(channel,path):
            args=original(channel,path)
            assert args[args.index("-c")+1]=="copy"
            i=args.index("-i")
            args[i+1]=str(src)
            args[i:i]=["-re","-stream_loop","-1"]
            args[args.index("-hls_time")+1]="1"
            return args
        with TestClient(streamcore.app) as client:
            start="/api/channels/main/replay/start";save="/api/channels/main/replay/save";stop="/api/channels/main/replay/stop"
            assert client.post(start).status_code==401
            login=client.post("/api/login",json={"username":streamcore.USERNAME,"password":streamcore.PASSWORD})
            headers={"X-CSRF-Token":login.json()["csrf"]}
            assert client.post(start,headers=headers).status_code==409
            assert client.post(start).status_code==403
            with patch.object(streamcore.recording_manager,"channel_state",return_value={"running":True}), patch.object(recordings,"replay_command",side_effect=local_input):
                try:
                    assert client.post(start,headers=headers).status_code==201
                    assert client.post(start,headers=headers).status_code==409
                    assert client.post(save).status_code==403
                    for _ in range(50):
                        status=client.get("/api/recordings").json()["replay"]["main"]
                        if status["seconds"]>=2:break
                        time.sleep(.2)
                    assert status["seconds"]>=2,status
                    original_rows=client.get("/api/recordings").json()["recordings"]
                    with patch.object(recordings,"replay_export",side_effect=recordings.ConflictError("rotating")):
                        assert client.post(save,headers=headers).status_code==409
                    assert client.get("/api/recordings").json()["recordings"]==original_rows
                    result=client.post(save,headers=headers)
                    assert result.status_code==201,result.text
                    ident=result.json()["recording"]["id"]
                    item=next(r for r in client.get("/api/recordings").json()["recordings"] if r["id"]==ident)
                    assert item["reason"]=="replay" and item["status"]=="finished"
                    assert client.get(f"/api/recordings/{ident}/download").content.startswith(bytes.fromhex("1a45dfa3"))
                    assert client.post(stop,headers=headers).status_code==200
                    assert "main" not in client.get("/api/recordings").json()["replay"]
                    assert client.get(f"/api/recordings/{ident}/download").status_code==200
                    # A second buffer ends automatically with its publisher, while the
                    # previous saved MKV remains available.
                    assert client.post(start,headers=headers).status_code==201
                    folder=streamcore.recording_manager.replays["main"][0]
                    with patch.object(streamcore.recording_manager,"channel_state",return_value={"running":False}):
                        streamcore.recording_manager.reconcile()
                    assert not folder.exists()
                    assert "main" not in streamcore.recording_manager.replays
                    assert client.get(f"/api/recordings/{ident}/download").status_code==200
                    assert client.delete(f"/api/recordings/{ident}",headers=headers).status_code==200
                finally:
                    if "main" in streamcore.recording_manager.replays:streamcore.recording_manager.stop_replay("main")


def test_replay_rolls_and_shares_recorder_capacity():
    import sqlite3
    with tempfile.TemporaryDirectory() as root:
        base=Path(root)
        src=base/"color.mp4"
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
            "color=red:s=160x90:r=25","-t","12","-c:v","libx264","-g","25",
            "-pix_fmt","yuv420p",str(src)],check=True,timeout=10)
        folder=base/"buffer";folder.mkdir()
        args=recordings.replay_command("main",folder)
        args[args.index("-i")+1]=str(src)
        args[args.index("-hls_time")+1]="1"
        subprocess.run(args,capture_output=True,check=True,timeout=10)
        parts=recordings.replay_segments(folder)
        assert len(parts)==6,parts
        assert int(parts[0][0][5:17])>=6
        assert len(list(folder.glob("*.ts")))<=8
        out=base/"clip.mkv"
        recordings.replay_export(folder,out,parts)
        assert recordings.valid_recording(out)
        seconds=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(out)]))
        assert 5.5<=seconds<=6.5,seconds
        def connect():
            db=sqlite3.connect(base/"db");db.row_factory=sqlite3.Row;return db
        manager=recordings.Recorder(connect,base/"library",lambda _:{"running":True})
        manager.init()
        with patch.object(recordings.shutil,"disk_usage",return_value=type("Disk",(),{"free":0})()):
            try:manager.start_replay("main")
            except recordings.CapacityError:pass
            else:raise AssertionError("Low disk allowed")
        manager.replays={"one":None,"two":None}
        for start in [manager.start_replay,manager.start]:
            try:start("main")
            except recordings.CapacityError:pass
            else:raise AssertionError("Combined capacity exceeded")
        manager.replays={}
        stale=manager.root/("replay-"+"a"*32);stale.mkdir();(stale/"partial.ts").write_bytes(b"partial")
        preserved=manager.root/("b"*32+".mkv");preserved.write_bytes(b"recording")
        manager.init()
        assert not stale.exists() and preserved.read_bytes()==b"recording"
