"""Validate crop/rotation on real asymmetric RGBA pixels before source sizing."""
from io import BytesIO
import subprocess
from PIL import Image
import pytest
from media_filters import source_transforms, filters_for

def render(options, size=None):
    im=Image.new("RGBA",(8,4))
    im.putdata([(x*25,y*50,20,255 if x%2==0 else 127) for y in range(4) for x in range(8)])
    src=BytesIO(); im.save(src,format="PNG")
    vf=["format=rgba",*source_transforms(options)]
    if size: vf.append(f"scale={size[0]}:{size[1]}:flags=neighbor")
    vf+=filters_for(options)
    p=subprocess.run(["ffmpeg","-v","error","-filter_threads","1","-i","pipe:0","-vf",",".join(vf),
                      "-frames:v","1","-c:v","png","-f","image2pipe","pipe:1"],
                      input=src.getvalue(),capture_output=True,timeout=10)
    assert p.returncode==0,p.stderr
    return Image.open(BytesIO(p.stdout)).convert("RGBA")

def test_rotation_crop_and_flip_pixels():
    base=render({})
    for degrees,op in [(90,Image.Transpose.ROTATE_270),(180,Image.Transpose.ROTATE_180),(270,Image.Transpose.ROTATE_90)]:
        actual=render({"rotation":degrees})
        expected=base.transpose(op)
        assert actual.size==expected.size and actual.tobytes()==expected.tobytes()
    actual=render({"crop_left":25,"crop_top":25,"rotation":90,"flip_h":True})
    expected=base.crop((2,1,8,4)).transpose(Image.Transpose.ROTATE_270).transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    assert actual.size==expected.size and actual.tobytes()==expected.tobytes()

def test_bounds():
    assert source_transforms({})==[]
    for bad in (-90,360,45,"90",float("nan")):
        with pytest.raises(ValueError):source_transforms({"rotation":bad})
    for key in ("crop_left","crop_top","crop_right","crop_bottom"):
        for bad in (-1,46,float("inf"),"1;evil"):
            with pytest.raises(ValueError):source_transforms({key:bad})

def test_transform_persistence_and_shared_scene_graph(tmp_path):
    import sqlite3
    from types import SimpleNamespace
    from scene import init_scene_db,save_scene,scene_for,scene_command,scene_snapshot_command
    def connect():
        db=sqlite3.connect(tmp_path/"db.sqlite");db.row_factory=sqlite3.Row;return db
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
    assert old["rotation"]==0 and old["crop_left"]==0
    layer.rotation=90;layer.crop_left=25;layer.crop_top=20;layer.flip_h=True
    for fit in ("contain","cover","stretch"):
        layer.fit=fit
        save_scene(connect,"main",None,[layer],[])
        stored=scene_for(connect,"main")["layers"][0]
        assert stored["rotation"]==90 and stored["crop_left"]==25 and stored["crop_top"]==20
        assert stored["w"]==30 and stored["h"]==30
        live=scene_command(connect,"main",None,tmp_path,"discard")
        preview=scene_command(connect,"main",None,tmp_path,"discard",scene_override={
            "media":[{**stored,"kind":"image"}],"text_layers":[]})
        graph=live[live.index("-filter_complex")+1]
        assert graph==preview[preview.index("-filter_complex")+1]
        overlay=graph.split(";")[1]
        assert overlay.index("crop=w=")<overlay.index("transpose=clock")<overlay.index("scale=")<overlay.index("hflip")
        p=subprocess.run(scene_snapshot_command(preview),capture_output=True,timeout=30)
        assert p.returncode==0,p.stderr
        assert Image.open(BytesIO(p.stdout)).size==(1280,720)

def test_transform_api_bounds():
    from test_dashboard import streamcore
    from pydantic import ValidationError
    base=dict(layer_id="layer_logo",media_file="logo.png",x=0,y=0,w=10,h=10)
    assert streamcore.SceneLayerInput(**base).rotation==0
    for kwargs in ({"rotation":45},{"rotation":360},{"crop_left":46},{"crop_top":-1},{"crop_right":float("nan")}):
        with pytest.raises(ValidationError):streamcore.SceneLayerInput(**base,**kwargs)

def test_subsampled_video_odd_crop_dimensions():
    from scene_geometry import LayerBounds, ffmpeg_sizing
    # Deliberately crops to odd dimensions on native yuv420p.
    graph=",".join([*source_transforms({"crop_left":13,"crop_top":13,"rotation":270}),
                    ffmpeg_sizing(LayerBounds(0,0,96,64),"contain")])
    p=subprocess.run(["ffmpeg","-v","error","-filter_threads","1","-f","lavfi","-i","testsrc2=s=70x42:r=25",
                      "-vf",graph,"-frames:v","1","-c:v","png","-f","image2pipe","pipe:1"],
                      capture_output=True,timeout=10)
    assert p.returncode==0,p.stderr
    assert Image.open(BytesIO(p.stdout)).size==(96,64)
