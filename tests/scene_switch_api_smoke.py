"""Real API + controller + pinned MediaMTX + egress RTMP continuity smoke."""
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"dashboard"))

FF=["ffmpeg","-nostdin","-hide_banner","-loglevel","error"]
def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));return sock.getsockname()[1]
def wait_for(check,seconds=12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if check():return
        time.sleep(.2)
    raise AssertionError("Timed out waiting for active isolated program")

def run(binary):
    procs=[]; logs=[]
    with tempfile.TemporaryDirectory(prefix="scene-api-switch-") as tmp:
        root=pathlib.Path(tmp); a,b,api_port=port(),port(),port()
        path=f"rtmp://127.0.0.1:{a}/main"
        dst=f"rtmp://127.0.0.1:{b}/live/test"
        cfg=root/"mediamtx.yml";cfg.write_text(
            f"logLevel: info\nrtsp: false\nrtmp: true\nrtmpAddress: 127.0.0.1:{a}\nhls: false\nwebrtc: false\nsrt: false\nmoq: false\napi: true\napiAddress: 127.0.0.1:{api_port}\nmetrics: false\npaths:\n  all_others:\n    source: publisher\n")
        def start(cmd,name):
            log=(root/(name+".log")).open("wb"); logs.append(log)
            p=subprocess.Popen(cmd,stdout=log,stderr=log);procs.append(p);return p
        os.environ.update(DATA_DIR=str(root/"data"),MEDIA_DIR=str(root/"media"),
                          ADMIN_USERNAME="smokeadmin",ADMIN_PASSWORD="isolated-test-password",
                          SESSION_SECRET="isolated-switch-secret-"*3,COOKIE_SECURE="false",
                          SCENE_ENCODER_THREADS="2",SCENE_ENCODER_PRESET="ultrafast",SCENE_VIDEO_BITRATE_KBPS="1200")
        import app
        from fastapi.testclient import TestClient
        # Only change network routing to isolated loopback. Actual controller,
        # API, scene renderer, persistence, auth and publisher stay real.
        original_egress=app.controller.scene_egress
        def egress(channel):
            cmd=original_egress(channel)
            cmd[-1]=f"rtmp://127.0.0.1:{a}/"+channel
            return cmd
        app.controller.scene_egress=egress
        app.destination_manager.start=lambda: None
        app.destination_manager.shutdown=lambda: None
        music_file=None
        def scene(color):
            return {"base_file":None,"canvas_preset":"landscape","output_profile":"economy","layers":[
                {"layer_id":"background","source_color":color,"x":0,"y":0,"w":100,"h":100,
                 "fit":"stretch","opacity":100,"visible":True}],"text_layers":[],
                    "music":{"file":music_file,"enabled":True,"gain_db":-6}}
        try:
            mtx=start([binary,str(cfg)],"mtx");time.sleep(.5)
            output=root/"capture.flv"
            def media_ready():
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/v3/paths/get/main",timeout=1) as response:
                        return json.load(response).get("ready") is True
                except (OSError,ValueError):
                    return False
            with TestClient(app.app) as c:
                h={"X-CSRF-Token":c.post("/api/login",json={"username":"smokeadmin","password":"isolated-test-password"}).json()["csrf"]}
                endpoint="/api/channels/main/scene"
                tone=root/"tone.mp3"
                subprocess.run(FF+["-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","0.4","-c:a","libmp3lame",str(tone)],check=True,timeout=15)
                r=c.post("/api/media",headers=h,files={"file":("switch-tone.mp3",tone.read_bytes(),"audio/mpeg")});assert r.status_code==200,r.text
                music_file=next(x["file"] for x in c.get("/api/overview").json()["media"] if x["name"]=="switch-tone.mp3")
                r=c.put(endpoint,headers=h,json=scene("#ff0000"));assert r.status_code==200,r.text
                r=c.post("/api/channels/main/start",headers=h);assert r.status_code==200,r.text
                wait_for(lambda: app.controller.state("main")["running"])
                program=app.controller.programs["main"]
                wait_for(media_ready,25)
                sink=start(FF+["-y","-listen","1","-timeout","20","-i",dst,"-map","0:v:0","-map","0:a:0","-c","copy","-f","flv",str(output)],"sink")
                time.sleep(.5)
                relay=start(FF+["-rw_timeout","15000000","-i",path,"-map","0:v:0","-map","0:a?","-c","copy","-rw_timeout","15000000","-f","flv","-flvflags","no_duration_filesize",dst],"relay")
                time.sleep(5)
                pids=(program.egress.pid,relay.pid,sink.pid)
                assert relay.poll() is None and sink.poll() is None
                r=c.put(endpoint,headers=h,json=scene("#ff0000"));assert r.status_code==200,r.text
                assert r.json()["program_update"]=="unchanged"
                r=c.put(endpoint,headers=h,json=scene("#0000ff"));assert r.status_code==200,r.text
                assert r.json()["program_update"]=="switched"
                time.sleep(3)
                r=c.put(endpoint,headers=h,json={**scene("#00ff00"),"output_profile":"balanced"});assert r.status_code==409,r.text
                assert c.get(endpoint).json()["layers"][0]["source_color"]=="#0000ff"
                time.sleep(2)
                assert app.controller.programs["main"] is program and not program.closed.is_set(),program.failure
                assert (program.egress.pid,relay.pid,sink.pid)==pids
                assert relay.poll() is None and sink.poll() is None
                r=c.post("/api/channels/main/stop",headers=h);assert r.status_code==200,r.text
                assert "main" not in app.controller.programs
                print("Integrated API kept muxer, relay, sink PIDs:",pids,flush=True)
            relay.wait(timeout=10);sink.wait(timeout=10)
            decoded=subprocess.run(FF+["-xerror","-i",str(output),"-map","0:v:0","-f","null","-","-map","0:a:0","-f","null","-"],check=True,capture_output=True)
            assert not decoded.stderr,decoded.stderr.decode(errors="replace")
            packets=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_packets","-show_entries","packet=stream_index,dts_time","-of","json",str(output)]))["packets"]
            stats={}
            for idx in (0,1):
                dts=[float(x["dts_time"]) for x in packets if x["stream_index"]==idx]
                assert len(dts)>20
                assert all(a<b for a,b in zip(dts,dts[1:])),dts
                gap=max(b-a for a,b in zip(dts,dts[1:]));assert gap<.2,gap
                stats[idx]={"packets":len(dts),"max_gap":round(gap,3)}
            samples=subprocess.check_output(FF+["-i",str(output),"-vn","-f","s16le","-ac","1","pipe:1"])
            import array
            pcm=array.array("h",samples)
            assert pcm and max(abs(x) for x in pcm[len(pcm)//2:])>500
            raw=subprocess.check_output(FF+["-i",str(output),"-map","0:v:0","-vf","scale=1:1,format=rgb24","-fps_mode","passthrough","-f","rawvideo","pipe:1"])
            groups=[]
            for i in range(0,len(raw),3):
                color=("red","green","blue")[max(range(3),key=lambda n:raw[i+n])]
                if not groups or groups[-1][0]!=color:groups.append([color,1])
                else:groups[-1][1]+=1
            assert [x[0] for x in groups]==["red","blue"],groups
            print("Integrated decoded scenes",groups,"timestamps",stats,flush=True)
        except BaseException:
            for log in logs:log.flush()
            for file in list(root.glob("*.log"))+list((root/"data").glob("ffmpeg-*.log")):
                print(file.name,file.read_text(errors="replace")[-2500:],file=sys.stderr)
            raise
        finally:
            for p in reversed(procs):
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(timeout=3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
            for log in logs:log.close()

if __name__=="__main__":run(sys.argv[1])
