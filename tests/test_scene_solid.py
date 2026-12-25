"""A procedural solid-color source has no file or extra input/decoder."""
import sqlite3
import subprocess
from io import BytesIO
from pathlib import Path
from PIL import Image
import pytest
from test_dashboard import streamcore
from scene import init_scene_db,save_scene,scene_for,scene_command,scene_snapshot_command,validate_scene

def fixture(tmp_path):
    def connect():
        db=sqlite3.connect(tmp_path/"db.sqlite");db.row_factory=sqlite3.Row;return db
    with connect() as db:
        db.execute("CREATE TABLE channels (id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
        db.execute("CREATE TABLE media (file TEXT PRIMARY KEY,kind TEXT)")
        db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
        db.execute("INSERT INTO media VALUES('logo.png','image')")
    Image.new("RGBA",(30,30),(10,240,20,255)).save(tmp_path/"logo.png")
    init_scene_db(connect)
    return connect

def layer(**opts):
    return streamcore.SceneLayerInput(**{**dict(layer_id="layer_color",x=0,y=0,w=100,h=100,
                         source_color="#e02040"),**opts})

def test_procedural_color_persistence_render_and_budget(tmp_path):
    connect=fixture(tmp_path)
    solid=layer()
    image=streamcore.SceneLayerInput(layer_id="layer_logo",media_file="logo.png",x=25,y=25,w=20,h=20,fit="stretch")
    assert validate_scene(connect,None,[solid,image])=={"logo.png":"image"}
    save_scene(connect,"main",None,[solid,image],[])
    saved=scene_for(connect,"main")["layers"]
    assert saved[0]["source_color"]=="#e02040" and saved[0]["media_file"] is None
    assert saved[0]["fit"]=="stretch"
    assert saved[1]["source_color"] is None and saved[1]["media_file"]=="logo.png"
    cmd=scene_command(connect,"main",None,tmp_path,"unused")
    graph=cmd[cmd.index("-filter_complex")+1]
    assert "color=c=0xe02040" in graph
    assert "[1:v]" in graph and "[2:v]" not in graph
    assert cmd.count("-i")==3 # base + image + existing silent audio; solid is in-graph
    preview=scene_command(connect,"main",None,tmp_path,"unused",scene_override={"media":[{**saved[0],"kind":"color"},{**saved[1],"kind":"image"}],"text_layers":[]})
    assert preview[preview.index("-filter_complex")+1]==graph
    p=subprocess.run(scene_snapshot_command(cmd),capture_output=True,timeout=25)
    assert p.returncode==0,p.stderr
    im=Image.open(BytesIO(p.stdout)).convert("RGB")
    assert all(abs(a-b)<10 for a,b in zip(im.getpixel((90,90)),(224,32,64)))
    assert all(abs(a-b)<10 for a,b in zip(im.getpixel((400,240)),(10,240,20)))
    with pytest.raises(ValueError):validate_scene(connect,None,[layer(layer_id=f"layer_color_{i}") for i in range(6)])
    with pytest.raises(ValueError):validate_scene(connect,None,[image]+[layer(layer_id=f"layer_color_{i}") for i in range(5)])
    from scene_library import init_scene_library,store_scene,get_scene_draft
    init_scene_library(connect)
    scene=streamcore.LibrarySceneInput(canvas_preset="landscape",layers=[solid,image],text_layers=[])
    named=store_scene(connect,"main","Color",scene)
    draft=get_scene_draft(connect,"main",named["id"])["scene"]
    assert draft["layers"][0]["source_color"]=="#e02040"
    with connect() as db:
        refs=[r["media_file"] for r in db.execute("SELECT media_file FROM scene_library_media")]
    assert refs==["logo.png"]

def test_invalid_solid_sources_rejected():
    from pydantic import ValidationError
    for changes in ({"source_color":None},{"source_color":"red:evil"},{"media_file":"logo.png"},
                    {"audio_enabled":True},{"key_enabled":True},{"crop_left":1},{"brightness":101}):
        with pytest.raises(ValidationError):layer(**changes)

def test_color_alpha_and_hidden_source(tmp_path):
    connect=fixture(tmp_path)
    base=layer(source_color="#0000ff")
    overlay=layer(layer_id="layer_second",source_color="#ff0000",w=50,h=50,opacity=50)
    hidden=layer(layer_id="layer_hidden",source_color="#00ff00",visible=False)
    save_scene(connect,"main",None,[base,overlay,hidden],[])
    cmd=scene_command(connect,"main",None,tmp_path,"unused")
    graph=cmd[cmd.index("-filter_complex")+1]
    assert "color=c=0x00ff00" not in graph
    p=subprocess.run(scene_snapshot_command(cmd),capture_output=True,timeout=25)
    assert p.returncode==0,p.stderr
    im=Image.open(BytesIO(p.stdout)).convert("RGB")
    r,g,b=im.getpixel((80,80));assert 115<r<140 and g<10 and 115<b<140,(r,g,b)
    r,g,b=im.getpixel((1000,600));assert b>240 and r<10 and g<10

def test_solid_does_not_shift_video_audio_mapping(tmp_path):
    connect=fixture(tmp_path)
    src=tmp_path/"silent.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x90:r=25",
        "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","0.4","-c:v","libx264","-threads","1",
        "-c:a","aac","-pix_fmt","yuv420p",str(src)],check=True,timeout=10)
    with connect() as db:db.execute("INSERT INTO media VALUES('silent.mp4','video')")
    video=streamcore.SceneLayerInput(layer_id="layer_video",media_file="silent.mp4",x=0,y=0,w=50,h=50,audio_enabled=True)
    save_scene(connect,"main",None,[layer(),video],[])
    target=tmp_path/"real.flv"
    args=scene_command(connect,"main",None,tmp_path,str(target))
    assert "1:a:0" in args
    assert args.count("-i")==2 # base and video only
    assert "[1:v]" in args[args.index("-filter_complex")+1]
    command=[x for x in args if x!="-re"];command[-1:-1]=["-y","-t","0.4"]
    result=subprocess.run(command,capture_output=True,timeout=20)
    assert result.returncode==0,result.stderr
    codecs=subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=codec_name","-of","csv=p=0",str(target)],text=True)
    assert set(codecs.splitlines())=={"h264","aac"}
