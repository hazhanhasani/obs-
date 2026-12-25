"""Actual RGBA filter pixels, validation and legacy defaults."""
import subprocess
from PIL import Image
from io import BytesIO
import pytest
from media_filters import filters_for

def render(options):
    im=Image.new("RGBA",(4,2))
    im.putdata([(200,20,40,255),(100,30,20,127),(20,40,200,255),(0,0,0,0)]*2)
    src=BytesIO(); im.save(src,format="PNG")
    vf="format=rgba"+ "".join(","+x for x in filters_for(options))
    p=subprocess.run(["ffmpeg","-v","error","-filter_threads","1","-i","pipe:0","-vf",vf,
        "-frames:v","1","-c:v","png","-f","image2pipe","pipe:1"],input=src.getvalue(),capture_output=True,timeout=10)
    assert p.returncode==0,p.stderr
    return Image.open(BytesIO(p.stdout)).convert("RGBA")

def test_neutral_and_validation():
    assert filters_for({})==[]
    assert filters_for(dict(brightness=100,contrast=100,saturation=100,flip_h=False,flip_v=False))==[]
    for k in ("brightness","contrast","saturation"):
        for bad in (float("nan"),float("inf"),-1,201,"1;evil"):
            with pytest.raises(ValueError): filters_for({k:bad})

def test_filter_pixels_and_alpha():
    base=render({})
    flipped=render({"flip_h":True,"flip_v":True})
    assert flipped.getpixel((0,0))==base.getpixel((3,1))
    gray=render(dict(saturation=0,brightness=150,contrast=120))
    for x in range(4):
        r,g,b,a=gray.getpixel((x,0))
        assert max(r,g,b)-min(r,g,b)<=2
        assert a==base.getpixel((x,0))[3]
    assert render({"brightness":150}).getpixel((0,0))[0]>base.getpixel((0,0))[0]

def test_filter_persistence_and_live_preview_equivalence(tmp_path):
    import sqlite3
    from types import SimpleNamespace
    from scene import init_scene_db, save_scene, scene_for, scene_command, scene_snapshot_command
    def connect():
        db=sqlite3.connect(tmp_path/"db.sqlite")
        db.row_factory=sqlite3.Row
        return db
    with connect() as db:
        db.execute("CREATE TABLE channels (id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
        db.execute("CREATE TABLE media (file TEXT PRIMARY KEY,kind TEXT)")
        db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
        db.execute("INSERT INTO media VALUES('logo.png','image')")
    Image.new("RGBA",(120,40),(200,20,40,128)).save(tmp_path/"logo.png")
    init_scene_db(connect)
    layer=SimpleNamespace(layer_id="layer_logo",media_file="logo.png",x=10,y=10,w=30,h=30,
        fit="contain",opacity=100)
    save_scene(connect,"main",None,[layer],[])
    old=scene_for(connect,"main")["layers"][0]
    assert old["brightness"]==100 and old["flip_h"] is False
    layer.brightness=145;layer.contrast=125;layer.saturation=0;layer.flip_h=True
    save_scene(connect,"main",None,[layer],[])
    stored=scene_for(connect,"main")["layers"][0]
    assert stored["brightness"]==145 and stored["saturation"]==0 and stored["flip_h"] is True
    live=scene_command(connect,"main",None,tmp_path,"discard")
    preview=scene_command(connect,"main",None,tmp_path,"discard",
        scene_override={"media":[{**stored,"kind":"image"}],"text_layers":[]})
    graph=live[live.index("-filter_complex")+1]
    assert graph==preview[preview.index("-filter_complex")+1]
    assert "hflip" in graph and "lutrgb" in graph
    p=subprocess.run(scene_snapshot_command(preview),capture_output=True,timeout=30)
    assert p.returncode==0,p.stderr
    assert Image.open(BytesIO(p.stdout)).size==(1280,720)

def test_filter_input_validation():
    from test_dashboard import streamcore
    SceneLayerInput=streamcore.SceneLayerInput
    from pydantic import ValidationError
    base=dict(layer_id="layer_logo",media_file="logo.png",x=0,y=0,w=10,h=10)
    assert SceneLayerInput(**base).brightness==100
    for field in ("brightness","contrast","saturation"):
        for bad in (-1,201,float("nan"),"1;evil"):
            with pytest.raises(ValidationError):
                SceneLayerInput(**base,**{field:bad})
