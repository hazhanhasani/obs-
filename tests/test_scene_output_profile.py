"""Output profiles operate on the full scene graph, not just output metadata."""
import json
import os
import sqlite3
import subprocess
from unittest.mock import patch
import pytest
from PIL import Image
from types import SimpleNamespace
from scene import init_scene_db, save_scene, scene_for, scene_command, scene_snapshot_command
from output_profiles import resolve_output_profile

def test_output_bounds_and_legacy():
    assert resolve_output_profile("server",("superfast",2,2500))==("superfast",2,2500,25)
    assert resolve_output_profile("economy",("veryfast",4,6000))==("ultrafast",4,1200,15)
    assert resolve_output_profile("balanced",("superfast",1,800))==("superfast",1,800,20)
    with pytest.raises(ValueError): resolve_output_profile("arbitrary",("ultrafast",2,2500))

def test_real_output_profile(tmp_path):
    def connect():
        db=sqlite3.connect(tmp_path/"db.sqlite");db.row_factory=sqlite3.Row;return db
    with connect() as db:
        db.execute("CREATE TABLE channels (id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
        db.execute("CREATE TABLE media (file TEXT PRIMARY KEY,kind TEXT)")
        db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
        db.execute("INSERT INTO media VALUES('logo.png','image')")
        db.execute("CREATE TABLE scene_settings(channel_id TEXT PRIMARY KEY,canvas_preset TEXT NOT NULL DEFAULT 'landscape',audio_base_enabled INTEGER NOT NULL DEFAULT 1,audio_base_gain_db REAL NOT NULL DEFAULT 0)")
        db.execute("INSERT INTO scene_settings VALUES('main','landscape',1,-7)")
    Image.new("RGBA",(100,100),(200,20,40,128)).save(tmp_path/"logo.png")
    init_scene_db(connect)
    layer=SimpleNamespace(layer_id="layer_logo",media_file="logo.png",x=10,y=10,w=30,h=30,
        fit="contain",opacity=100)
    save_scene(connect,"main",None,[layer],[])
    assert scene_for(connect,"main")["output_profile"]=="server"
    assert scene_for(connect,"main")["audio_base_gain_db"]==-7
    with patch.dict(os.environ,{"SCENE_VIDEO_BITRATE_KBPS":"2500","SCENE_ENCODER_PRESET":"ultrafast","SCENE_ENCODER_THREADS":"2"}):
        for profile,fps,bitrate in [("server",25,"2500k"),("balanced",20,"2000k"),("economy",15,"1200k")]:
            save_scene(connect,"main",None,[layer],[],output_profile=profile)
            stored=scene_for(connect,"main")
            assert stored["output_profile"]==profile
            target=str(tmp_path/(profile+".flv"))
            cmd=scene_command(connect,"main",None,tmp_path,target)
            graph=cmd[cmd.index("-filter_complex")+1]
            assert graph.count("fps="+str(fps)+",")==2
            assert cmd[cmd.index("-r")+1]==str(fps)
            assert cmd[cmd.index("-g")+1]==str(fps*2)
            assert cmd[cmd.index("-b:v")+1]==bitrate
            assert cmd.count("libx264")==1
            # One second actual encoding, no network/production stream.
            cmd=[x for x in cmd if x!="-re"]
            cmd[-1:-1]=["-t","1"]
            p=subprocess.run(cmd,capture_output=True,timeout=30)
            assert p.returncode==0,p.stderr
            info=json.loads(subprocess.check_output(["ffprobe","-v","error","-select_streams","v:0","-count_frames","-show_entries","stream=r_frame_rate,nb_read_frames,width,height","-of","json",target]))
            stream=info["streams"][0]
            assert stream["r_frame_rate"]==f"{fps}/1"
            assert int(stream["nb_read_frames"])==fps
            assert (stream["width"],stream["height"])==(1280,720)
    draft=scene_command(connect,"main",None,tmp_path,"discard",scene_override={
        "media":[{**scene_for(connect,"main")["layers"][0],"kind":"image"}],
        "text_layers":[],"output_profile":"server"})
    assert "fps=25," in draft[draft.index("-filter_complex")+1]
    result=subprocess.run(scene_snapshot_command(draft),capture_output=True,timeout=30)
    assert result.returncode==0 and result.stdout.startswith(b"\xff\xd8")
    save_scene(connect,"main",None,[layer],[])
    assert scene_for(connect,"main")["output_profile"]=="economy"
    with pytest.raises(ValueError): save_scene(connect,"main",None,[layer],[],output_profile="invalid")
    assert scene_for(connect,"main")["output_profile"]=="economy"
