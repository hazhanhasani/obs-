"""Opt-in local CPU comparison (no network, no production processes)."""
import os
import resource
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
from scene import init_scene_db,save_scene,scene_command

def child_cpu():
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
        Image.new("RGBA",(320,180),(200,20,40,128)).save(root/"logo.png")
        init_scene_db(connect)
        layer=SimpleNamespace(layer_id="layer_logo",media_file="logo.png",x=10,y=10,w=30,h=30,
              fit="contain",opacity=100,saturation=80)
        measurements={k:[] for k in ("server","balanced","economy")}
        for profiles in (list(measurements),list(reversed(measurements)),list(measurements)):
            for profile in profiles:
                save_scene(connect,"main",None,[layer],[],output_profile=profile)
                target=root/"output.flv"
                cmd=scene_command(connect,"main",None,root,str(target))
                cmd=[x for x in cmd if x!="-re"]
                cmd[-1:-1]=["-y","-t","5"]
                before=child_cpu()
                subprocess.run(cmd,check=True,capture_output=True,timeout=60)
                measurements[profile].append((child_cpu()-before,target.stat().st_size))
        for profile,values in measurements.items():
            print(f"{profile}: CPU median {statistics.median(v[0] for v in values):.3f}s; FLV median {statistics.median(v[1] for v in values):.0f} bytes; runs {len(values)}")
if __name__=="__main__":main()
