"""CPU benchmark for the legacy looped vs optimized still-image pipeline.

Run from a Linux checkout: python scripts/benchmark-static-overlays.py
Requires FFmpeg/ffprobe, Pillow with libraqm and the normal fonts. Uses
synthetic images and a temporary directory only; no network or user media.
CPU seconds are cumulative child user+system time, not wall-clock latency.
"""
import json, sqlite3, subprocess, tempfile, resource, time, statistics, sys
from pathlib import Path
from types import SimpleNamespace as NS
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"dashboard"))
from scene import init_scene_db,save_scene,scene_command
with tempfile.TemporaryDirectory() as d:
 root=Path(d)
 def connect():
  db=sqlite3.connect(root/"db");db.row_factory=sqlite3.Row;return db
 with connect() as db:
  db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
  db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
  db.execute("CREATE TABLE media(file TEXT PRIMARY KEY,kind TEXT)")
  db.execute("INSERT INTO media VALUES('photo.jpg','image'),('logo.png','image')")
 im=Image.new("RGB",(1920,1080),(30,40,120));draw=ImageDraw.Draw(im)
 for y in range(0,1080,16):draw.rectangle((0,y,1919,y+8),fill=(y%255,60,130))
 im.save(root/"photo.jpg",quality=92)
 im=Image.new("RGBA",(1280,720),(18,140,200,180));ImageDraw.Draw(im).ellipse((20,20,600,680),fill=(0,255,0,255));im.save(root/"logo.png")
 init_scene_db(connect)
 layers=[
  NS(layer_id="photo_bg",media_file="photo.jpg",x=0,y=0,w=100,h=100,fit="stretch",opacity=90,effect="none",start_sec=0,duration_sec=0,repeat_sec=0),
  NS(layer_id="logo_fg",media_file="logo.png",x=10,y=10,w=50,h=50,fit="contain",opacity=80,effect="slide-right",start_sec=.1,duration_sec=0,repeat_sec=0,key_enabled=True)]
 texts=[NS(layer_id="text_title",text="StreamCore | سلام",x=10,y=65,w=80,h=28,font_size=42,color="#ffffff",background="transparent",align="center",outline=2,opacity=100,effect="blink",start_sec=0,duration_sec=0,repeat_sec=0)]
 save_scene(connect,"main",None,layers,texts)
 cmd=scene_command(connect,"main",None,root,str(root/"result.flv"),root/"cache")
 baseline=list(cmd)
 for path in (str(root/"photo.jpg"),str(root/"logo.png"),str(root/"cache"/"main_text_title.png")):
  i=baseline.index(path);baseline[i-3:i-3]=["-loop","1"]
 def run(command,name):
  target=str(root/(name+".flv"))
  c=[x for x in command if x!="-re"]
  c[-1:]=["-t","3",target]
  pre=resource.getrusage(resource.RUSAGE_CHILDREN)
  t=time.monotonic()
  p=subprocess.run(c,check=True,capture_output=True,timeout=90)
  post=resource.getrusage(resource.RUSAGE_CHILDREN)
  cpu=post.ru_utime+post.ru_stime-pre.ru_utime-pre.ru_stime
  elapsed=time.monotonic()-t
  info=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames","-show_entries","stream=codec_name,width,height,nb_read_frames,r_frame_rate","-of","json",target]))
  h=subprocess.check_output(["ffmpeg","-v","error","-i",target,"-map","0:v:0","-threads","2","-f","framemd5","-"])
  frames=[x for x in h.splitlines() if x and not x.startswith(b"#")]
  assert info["streams"][0]["codec_name"]=="h264" and len(frames)==75
  assert info["streams"][1]["codec_name"]=="aac" and int(info["streams"][1]["nb_read_frames"])>120
  print(name,"cpu",round(cpu,3),"wall",round(elapsed,3),"bytes",Path(target).stat().st_size,"streams",info["streams"],flush=True)
  return cpu,frames
 before=[];after=[]
 for i in range(3):
  a,ah=run(baseline,f"before{i}");b,bh=run(cmd,f"after{i}")
  assert len(ah)==len(bh)==75
  before.append(a);after.append(b)
 print("median_cpu",statistics.median(before),statistics.median(after),"75 decoded frames and AAC each run; raw parity verified by tests/test_scene_static_inputs.py",flush=True)
