"""Audio routing remains opt-in and does not create another video encoder."""
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import pytest
from scene import init_scene_db,save_scene,scene_for,scene_command,scene_snapshot_command

@pytest.fixture
def studio():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        def connect():
            db=sqlite3.connect(root/"studio.db")
            db.row_factory=sqlite3.Row
            return db
        with connect() as db:
            db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
            db.execute("CREATE TABLE media(file TEXT PRIMARY KEY,kind TEXT)")
            db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
            db.executemany("INSERT INTO media VALUES(?,?)",[("base.mp4","video"),("clip.mp4","video"),("logo.png","image")])
        for name in ("base.mp4","clip.mp4","logo.png"):(root/name).write_bytes(b"fixture")
        init_scene_db(connect)
        yield connect,root

def layer(**args):
    return SimpleNamespace(**{"layer_id":"clip_audio","media_file":"clip.mp4","x":0,"y":0,"w":50,"h":50,
                              "fit":"contain","opacity":100,**args})

def test_default_audio_is_compatible_and_gain_mute_are_persisted(studio):
    connect,root=studio
    save_scene(connect,"main","base.mp4",[layer()],[])
    saved=scene_for(connect,"main")
    assert saved["audio_base_enabled"] is True
    assert saved["audio_base_gain_db"]==0
    with patch("scene._audio_present",return_value=True) as inspect:
        cmd=scene_command(connect,"main","base.mp4",root,"unused")
        assert "0:a:0" in cmd and "-af" not in cmd and cmd.count("-filter_complex")==1
        assert inspect.call_count==1
    save_scene(connect,"main","base.mp4",[layer()],[],audio_base_enabled=True,audio_base_gain_db=-8)
    with patch("scene._audio_present",return_value=True):
        cmd=scene_command(connect,"main","base.mp4",root,"unused")
        assert cmd[cmd.index("-af")+1]=="volume=-8dB"
        assert "-af" not in scene_snapshot_command(cmd)
    save_scene(connect,"main","base.mp4",[layer()],[],audio_base_enabled=False)
    assert scene_for(connect,"main")["audio_base_gain_db"]==-8
    with patch("scene._audio_present",return_value=True) as inspect:
        cmd=scene_command(connect,"main","base.mp4",root,"unused")
        assert "0:a:0" not in cmd
        inspect.assert_not_called()

def test_overlay_audio_mixes_only_enabled_video_and_snapshot_is_video_only(studio):
    connect,root=studio
    save_scene(connect,"main","base.mp4",[layer(audio_enabled=True,audio_gain_db=-5)],[])
    saved=scene_for(connect,"main")
    assert saved["layers"][0]["audio_enabled"] is True
    assert saved["layers"][0]["audio_gain_db"]==-5
    with patch("scene._audio_present",return_value=True):
        cmd=scene_command(connect,"main","base.mp4",root,"unused")
    assert cmd.count("-filter_complex")==2
    audio_graph=cmd[cmd.index("-filter_complex",cmd.index("-filter_complex")+1)+1]
    assert "[0:a:0]" in audio_graph and "[1:a:0]" in audio_graph
    assert "volume=-5dB" in audio_graph and "amix=inputs=2" in audio_graph
    assert "[aout]" in cmd and "amix=inputs=2" not in " ".join(scene_snapshot_command(cmd))

def test_audio_bounds_and_unsupported_sources_rejected(studio):
    connect,_=studio
    with pytest.raises(ValueError):save_scene(connect,"main","base.mp4",[],[],audio_base_gain_db=99)
    with pytest.raises(ValueError):save_scene(connect,"main","base.mp4",[layer(media_file="logo.png",audio_enabled=True)],[])
    with pytest.raises(ValueError):save_scene(connect,"main","base.mp4",[layer(audio_enabled=True,start_sec=3)],[])

def test_real_ffmpeg_audio_mix_and_video_snapshot(studio):
    import shutil
    import subprocess
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg unavailable")
    connect,root=studio
    # Short synthetic test signal, not user media or music; no remote connection.
    for file in ("base.mp4","clip.mp4"):
        subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=black:s=160x90:r=25",
                        "-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","0.3",
                        "-c:v","libx264","-threads","1","-c:a","aac",str(root/file)],check=True,timeout=20)
    save_scene(connect,"main","base.mp4",[layer(audio_enabled=True,audio_gain_db=-5)],[],audio_base_gain_db=-8)
    cmd=scene_command(connect,"main","base.mp4",root,"unused")
    result=subprocess.run(cmd[:-3]+["-t","0.2","-f","null","-"],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr.decode(errors="replace")[-2000:]
    frame=subprocess.run(scene_snapshot_command(cmd),capture_output=True,timeout=30)
    assert frame.returncode==0,frame.stderr.decode(errors="replace")[-2000:]
    assert frame.stdout.startswith(b"\xff\xd8")
    # Verify actual samples, not just command strings. Same source, same duration.
    import re
    def rendered_level(gain,enabled):
        save_scene(connect,"main","base.mp4",[],[],audio_base_enabled=enabled,audio_base_gain_db=gain)
        out=root/("audio-"+str(gain)+"-"+str(enabled)+".flv")
        command=scene_command(connect,"main","base.mp4",root,str(out))
        rendered=subprocess.run(command[:-3]+["-t","0.25","-f","flv",str(out)],capture_output=True,timeout=30)
        assert rendered.returncode==0,rendered.stderr.decode(errors="replace")[-2000:]
        measure=subprocess.run(["ffmpeg","-hide_banner","-i",str(out),"-vn","-af","volumedetect","-f","null","-"],
                               capture_output=True,text=True,timeout=15,check=True)
        return float(re.search(r"mean_volume: (-?[0-9.]+) dB",measure.stderr).group(1))
    neutral=rendered_level(0,True)
    attenuated=rendered_level(-10,True)
    muted=rendered_level(0,False)
    assert 8 <= neutral-attenuated <= 12
    assert muted < -70
