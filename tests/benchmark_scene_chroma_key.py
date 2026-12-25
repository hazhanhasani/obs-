"""Opt-in local CPU comparison of the alpha-preserving native key graph."""
import os
import resource
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
from scene import init_scene_db,save_scene,scene_command

def cpu():
    usage=resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime+usage.ru_stime

def main():
    os.environ.update(SCENE_VIDEO_BITRATE_KBPS="2500",SCENE_ENCODER_PRESET="ultrafast",SCENE_ENCODER_THREADS="2")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        def connect():
            db=sqlite3.connect(root/"db.sqlite");db.row_factory=sqlite3.Row;return db
        with connect() as db:
            db.execute("CREATE TABLE channels (id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
            db.execute("CREATE TABLE media (file TEXT PRIMARY KEY,kind TEXT)")
            db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
            db.execute("INSERT INTO media VALUES('logo.png','image')")
        im=Image.new("RGBA",(640,360),(0,255,0,255))
        ImageDraw.Draw(im).rectangle((170,80,480,280),fill=(160,20,50,128))
        im.save(root/"logo.png")
        init_scene_db(connect)
        layer=SimpleNamespace(layer_id="layer_logo",media_file="logo.png",x=10,y=10,w=50,h=50,fit="contain",opacity=100)
        measurements={False:[],True:[]}
        for order in [(False,True),(True,False),(False,True)]:
            for enabled in order:
                layer.key_enabled=enabled
                save_scene(connect,"main",None,[layer],[],output_profile="server")
                target=root/"output.flv"
                cmd=[x for x in scene_command(connect,"main",None,root,str(target)) if x!="-re"]
                cmd[-1:-1]=["-y","-t","3"]
                before=cpu();subprocess.run(cmd,check=True,capture_output=True,timeout=60)
                measurements[enabled].append(cpu()-before)
        for enabled,values in measurements.items():
            print(f"key={enabled}: median CPU {statistics.median(values):.3f}s ({len(values)} runs)")
if __name__=="__main__":main()
