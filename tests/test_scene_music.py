"""Standalone uploaded audio is a bounded independent scene source."""
import subprocess
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_dashboard import streamcore


def test_audio_upload_music_source_and_reference_protection(tmp_path):
    # Diagnostic tone, not a song or remote asset.
    audio = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:sample_rate=48000",
                    "-t","0.25","-c:a","libmp3lame",str(audio)],check=True,timeout=15)
    with TestClient(streamcore.app) as c:
        h={"X-CSRF-Token":c.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}
        assert c.post("/api/channels",headers=h,json={"id":"musictest","name":"Music test"}).status_code==200
        root="/api/channels/musictest/scene"
        try:
            r=c.post("/api/media",headers=h,files={"file":("tone.mp3",audio.read_bytes(),"audio/mpeg")})
            assert r.status_code==200,r.text
            assert r.json()["kind"]=="audio"
            assert r.json()["duration"]>0
            media=next(m for m in c.get("/api/overview").json()["media"] if m["name"]=="tone.mp3")
            assert c.post("/api/media",headers=h,files={"file":("invalid.mp3",b"not audio","audio/mpeg")}).status_code==422
            payload={"base_file":None,"canvas_preset":"landscape","output_profile":"economy","layers":[],"text_layers":[],
                     "music":{"file":media["file"],"enabled":True,"gain_db":-3}}
            with patch.object(streamcore.controller,"stop"),patch.object(streamcore.controller,"reconcile"):
                resp=c.put(root,headers=h,json=payload)
                assert resp.status_code==200,resp.text
                assert resp.json()["scene"]["music"]==payload["music"]
                assert c.put(root,headers=h,json={**payload,"music":{"file":media["file"],"gain_db":70}}).status_code==422
                assert c.put(root,headers=h,json={**payload,"base_file":media["file"]}).status_code==422
                item=c.post(root+"/library",headers=h,json={"name":"Music preset","scene":payload})
                assert item.status_code==201,item.text
                scene=c.get(root+"/library/"+item.json()["id"]).json()["scene"]
                assert scene["music"]==payload["music"]
                assert c.delete("/api/media/"+str(media["id"]),headers=h).status_code==409
                command=streamcore.scene_command(streamcore.connect,"musictest",None,streamcore.MEDIA,"unused")
                assert command.count("libx264")==1
                assert "1:a:0" in command
                assert "-stream_loop" in command
                output=tmp_path/"program.flv"
                result=subprocess.run(command[:-3]+["-t","0.85","-f","flv",str(output)],capture_output=True,timeout=30)
                assert result.returncode==0,result.stderr.decode(errors="replace")[-1000:]
                # The tone remains audible after the original 0.25 s clip.
                samples=subprocess.check_output(["ffmpeg","-v","error","-ss","0.55","-i",str(output),
                                                "-t","0.2","-vn","-f","s16le","-ac","1","pipe:1"],timeout=10)
                import array
                pcm=array.array("h",samples)
                assert pcm and max(abs(x) for x in pcm)>500
                updated=c.put(root,headers=h,json={**payload,"music":{"file":None,"enabled":False,"gain_db":0}})
                assert updated.status_code==200,updated.text
                assert c.delete("/api/media/"+str(media["id"]),headers=h).status_code==409 # library still references
                assert c.delete(root+"/library/"+item.json()["id"],headers=h).status_code==200
                assert c.delete("/api/media/"+str(media["id"]),headers=h).status_code==200
        finally:
            c.delete("/api/channels/musictest",headers=h)
