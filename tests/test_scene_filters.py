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
    assert old["key_enabled"] is False and old["key_color"]=="#00ff00"
    layer.brightness=145;layer.contrast=125;layer.saturation=0;layer.flip_h=True
    layer.key_enabled=True;layer.key_color="#C81428";layer.key_similarity=12;layer.key_blend=8
    save_scene(connect,"main",None,[layer],[])
    stored=scene_for(connect,"main")["layers"][0]
    assert stored["brightness"]==145 and stored["saturation"]==0 and stored["flip_h"] is True
    assert (stored["key_enabled"],stored["key_color"],stored["key_similarity"],stored["key_blend"])==(True,"#c81428",12,8)
    live=scene_command(connect,"main",None,tmp_path,"discard")
    preview=scene_command(connect,"main",None,tmp_path,"discard",
        scene_override={"media":[{**stored,"kind":"image"}],"text_layers":[]})
    graph=live[live.index("-filter_complex")+1]
    assert graph==preview[preview.index("-filter_complex")+1]
    assert "hflip" in graph and "lutrgb" in graph and "colorkey=color=0xc81428" in graph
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

def test_key_pixels_preserve_source_alpha_and_padding():
    from text_effects import effect_filters
    src=Image.new("RGBA",(4,2))
    src.putdata([(0,255,0,255),(255,0,0,127),(0,0,255,0),(0,200,0,127)]*2)
    raw=BytesIO();src.save(raw,format="PNG")
    layer=dict(x=0,y=0,w=100,h=100,fit="contain",opacity=100,
               key_enabled=True,key_color="#00ff00",key_similarity=10,key_blend=10)
    chains=effect_filters(layer,0,"base",1,4,4,25)
    assert any("colorkey=" in chain for chain in chains)
    # Isolate the final keyed overlay (pre-composite) to inspect exact RGBA.
    graph=";".join(chains[:-1])
    run=subprocess.run(["ffmpeg","-v","error","-filter_complex_threads","1","-i","pipe:0",
        "-filter_complex",graph,"-map","[ol1]","-frames:v","1","-c:v","png","-f","image2pipe","pipe:1"],
        input=raw.getvalue(),capture_output=True,timeout=10)
    assert run.returncode==0,run.stderr
    im=Image.open(BytesIO(run.stdout)).convert("RGBA")
    assert im.size==(4,4)
    assert im.getpixel((0,0))[3]==0 # transparent contain padding
    assert im.getpixel((0,1))[3]==0 # exact key
    assert im.getpixel((1,1))[3]==127 # original alpha, not opaque
    assert im.getpixel((2,1))[3]==0 # originally transparent
    assert 25<=im.getpixel((3,1))[3]<=33 # soft key times source alpha

def test_key_validation_and_pixel_budget():
    from media_filters import key_settings
    from text_effects import effect_filters
    from test_dashboard import streamcore
    from pydantic import ValidationError
    base=dict(layer_id="layer_logo",media_file="logo.png",x=0,y=0,w=10,h=10)
    assert key_settings({})==(False,"#00ff00",10,5)
    for k,bad in (("key_color","#abc"),("key_color","#00ff00;evil"),("key_similarity",0),
                  ("key_similarity",101),("key_blend",-1),("key_blend",101)):
        with pytest.raises(ValueError):key_settings({k:bad})
        with pytest.raises(ValidationError):streamcore.SceneLayerInput(**base,**{k:bad})
    with pytest.raises(ValueError):
        effect_filters(dict(x=0,y=0,w=200,h=200,key_enabled=True),0,"base",1,1920,1080)

def test_aggregate_key_budget():
    from scene import validate_key_budget
    layer=dict(x=0,y=0,w=100,h=100,key_enabled=True)
    validate_key_budget([layer,layer,dict(layer,visible=False)],"landscape_fullhd")
    with pytest.raises(ValueError):validate_key_budget([layer]*3,"landscape_fullhd")

def test_key_actually_filters_decoded_h264_video(tmp_path):
    from text_effects import effect_filters
    src=tmp_path/"greenscreen.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=0x00ff00:s=160x90:r=25",
        "-vf","drawbox=x=40:y=20:w=80:h=50:color=red:t=fill","-t","0.2",
        "-c:v","libx264","-pix_fmt","yuv420p","-threads","1",str(src)],check=True,timeout=10)
    layer=dict(x=0,y=0,w=100,h=100,key_enabled=True,key_color="#00ff00",key_similarity=10,key_blend=0)
    graph=";".join(effect_filters(layer,0,"unused",1,160,90,25)[:-1])
    run=subprocess.run(["ffmpeg","-v","error","-filter_complex_threads","1","-i",str(src),
        "-filter_complex",graph,"-map","[ol1]","-frames:v","1","-c:v","png","-f","image2pipe","pipe:1"],
        capture_output=True,timeout=10)
    assert run.returncode==0,run.stderr
    im=Image.open(BytesIO(run.stdout)).convert("RGBA")
    assert im.getpixel((10,10))[3]==0
    assert im.getpixel((80,45))[3]==255
    assert im.getpixel((80,45))[0]>220
