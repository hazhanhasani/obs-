"""Run with local exact MediaMTX binary: python tests/mediamtx_switch_smoke.py /path/to/mediamtx"""
import tempfile, pathlib, socket, subprocess, time, json, sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'dashboard'))
from live_scene import LiveSceneProgram, ProgramError

def port():
    s=socket.socket();s.bind(('127.0.0.1',0));v=s.getsockname()[1];s.close();return v
FF=["ffmpeg","-nostdin","-hide_banner","-loglevel","error"]
def renderer(color,size="160x90"):
    return FF+["-re","-f","lavfi","-i",f"color={color}:s={size}:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:v","libx264","-threads","1","-preset","ultrafast","-tune","zerolatency","-pix_fmt","yuv420p","-g","50","-c:a","aac","-ac","2","-ar","48000","-b:a","96k","-flush_packets","1","-f","flv","-flvflags","no_duration_filesize","pipe:1"]
def run(binary):
    procs=[];logs=[];program=None
    with tempfile.TemporaryDirectory(prefix="scene-switch-") as tmp:
        p=pathlib.Path(tmp);a,b=port(),port();main=f"rtmp://127.0.0.1:{a}/main";remote=f"rtmp://127.0.0.1:{b}/live/test"
        cfg=p/'mediamtx.yml';cfg.write_text(f"logLevel: info\nrtsp: false\nrtmp: true\nrtmpAddress: 127.0.0.1:{a}\nhls: false\nwebrtc: false\nsrt: false\nmoq: false\napi: false\nmetrics: false\npaths:\n  all_others:\n    source: publisher\n")
        def start(cmd,name):
            log=open(p/(name+".log"),"wb");logs.append(log)
            proc=subprocess.Popen(cmd,stderr=log,stdout=log);procs.append(proc);return proc
        try:
            mtx=start([binary,str(cfg)],"mtx");time.sleep(.4)
            dst=p/'capture.flv'
            sink=start(FF+["-y","-listen","1","-timeout","15","-i",remote,"-map","0:v:0","-map","0:a:0","-c","copy","-f","flv",str(dst)],"sink")
            time.sleep(.4)
            log=open(p/'program.log','wb');logs.append(log)
            program=LiveSceneProgram(renderer("red"),FF+["-f","flv","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c","copy","-f","flv","-flvflags","no_duration_filesize",main],stderr=log)
            time.sleep(3)
            relay=start(FF+["-rw_timeout","15000000","-i",main,"-map","0:v:0","-map","0:a?","-c:v","copy","-c:a","copy","-rw_timeout","15000000","-f","flv","-flvflags","no_duration_filesize",remote],"relay")
            time.sleep(6)
            pids=(program.egress.pid,relay.pid,sink.pid)
            assert not program.closed.is_set(),program.failure
            assert relay.poll() is None and sink.poll() is None
            stage=program.prepare(renderer("blue"),stderr=log);program.activate(stage)
            time.sleep(3)
            try:program.prepare(renderer("green","320x180"),stderr=log)
            except ProgramError:pass
            else:raise AssertionError("incompatible scene accepted")
            time.sleep(3)
            assert not program.closed.is_set(),program.failure
            assert (program.egress.pid,relay.pid,sink.pid)==pids
            assert relay.poll() is None and sink.poll() is None
            print("SAME PIDS (muxer, destination, sink):",pids,flush=True)
            program.close();program=None
            relay.wait(8);sink.wait(8)
            decoded=subprocess.run(FF+["-xerror","-i",str(dst),"-map","0:v:0","-f","null","-","-map","0:a:0","-f","null","-"],check=True,capture_output=True)
            assert not decoded.stderr,decoded.stderr.decode(errors="replace")
            packets=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_packets","-show_entries","packet=stream_index,dts_time","-of","json",str(dst)]))["packets"]
            intervals={}
            for idx in (0,1):
                pts=[float(x["dts_time"]) for x in packets if x["stream_index"]==idx]
                max_gap=max(b-a for a,b in zip(pts,pts[1:]))
                assert all(a<b for a,b in zip(pts,pts[1:]))
                assert max_gap<.15,max_gap
                intervals[idx]={"packets":len(pts),"max_gap":round(max_gap,3)}
            raw=subprocess.check_output(FF+["-i",str(dst),"-map","0:v:0","-vf","scale=1:1,format=rgb24","-fps_mode","passthrough","-f","rawvideo","pipe:1"])
            groups=[]
            for i in range(0,len(raw),3):
                pixel=raw[i:i+3];color=("red","green","blue")[max(range(3),key=lambda j:pixel[j])]
                if not groups or groups[-1][0]!=color:groups.append([color,1])
                else:groups[-1][1]+=1
            assert [k for k,_ in groups]==["red","blue"],groups
            print("decoded groups",groups,"DTS",intervals,flush=True)
        except BaseException:
            for f in logs:f.flush()
            for f in p.glob("*.log"): print(f.name, f.read_text(errors="replace")[-2500:],file=sys.stderr)
            raise
        finally:
            if program:program.close()
            for proc in reversed(procs):
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
            for f in logs:f.close()
if __name__=="__main__":run(sys.argv[1])
