"""Actual MediaMTX + dashboard + FFmpeg on loopback only; no live deployment.

The caller supplies the pinned official binary. Service DNS and RTMP addresses
are mapped onto loopback only in this test; the real auth route, database,
controller and relay command are exercised.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"dashboard"))


def wait(predicate, seconds=25):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if predicate(): return
        except (OSError,ValueError):
            pass
        time.sleep(.25)
    raise RuntimeError("Timed out waiting for isolated ingest condition")


def ports(count):
    sockets=[socket.socket() for _ in range(count)]
    try:
        for sock in sockets: sock.bind(("127.0.0.1",0))
        return [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets: sock.close()


def terminate(process):
    if process and process.poll() is None:
        process.terminate()
        try: process.wait(4)
        except subprocess.TimeoutExpired:
            process.kill();process.wait(4)


def main():
    binary=sys.argv[1]
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        os.environ.update(ADMIN_USERNAME="testadmin",ADMIN_PASSWORD="isolated-test-password-only",
            SESSION_SECRET="a"*64,COOKIE_SECURE="false",DATA_DIR=str(root/"data"),
            MEDIA_DIR=str(root/"media"),INGEST_ENABLED="true")
        import app
        import ingest
        import uvicorn
        api_port,rtmp_port,hls_port,http_port=ports(4)
        ingest.addresses=lambda name: {"127.0.0.1"} if name in {"dashboard","mediamtx","caddy"} else set()
        ingest.API=f"http://127.0.0.1:{api_port}"
        real_command=ingest.relay_command
        ingest.relay_command=lambda channel:[s.replace("mediamtx:1935",f"127.0.0.1:{rtmp_port}") for s in real_command(channel)]
        config=(ROOT/"mediamtx.ingest.yml").read_text().replace(
            "http://dashboard:8000",f"http://127.0.0.1:{http_port}").replace(
            "apiAddress: :9997",f"apiAddress: 127.0.0.1:{api_port}")
        config+=f"rtmpAddress: 127.0.0.1:{rtmp_port}\nhlsAddress: 127.0.0.1:{hls_port}\n"
        (root/"mediamtx.yml").write_text(config)
        server=uvicorn.Server(uvicorn.Config(app.app,host="127.0.0.1",port=http_port,log_level="error",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True)
        mtx=None;pub=None;mtx_log=(root/"server.log").open("wb")
        client=build_opener(HTTPCookieProcessor())
        csrf=""
        def call(path,method="GET",body=None):
            data=json.dumps(body).encode() if body is not None else None
            req=Request(f"http://127.0.0.1:{http_port}"+path,data=data,method=method,
                headers={"Content-Type":"application/json","X-CSRF-Token":csrf})
            with client.open(req,timeout=10) as r: return json.load(r)
        def publish(key,prefix="ingest/"):
            return subprocess.Popen(["ffmpeg","-nostdin","-hide_banner","-loglevel","error",
                "-re","-f","lavfi","-i","color=blue:s=160x90:r=25",
                "-f","lavfi","-i","anullsrc=r=48000:cl=stereo",
                "-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p","-g","25","-c:a","aac",
                "-f","flv",f"rtmp://127.0.0.1:{rtmp_port}/"+prefix+key],
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def paths():
            return {p["name"]:p for p in app.ingest_manager.paths()}
        try:
            thread.start()
            wait(lambda:call("/health").get("ok"))
            mtx=subprocess.Popen([binary,str(root/"mediamtx.yml")],cwd=root,
                stdout=mtx_log,stderr=mtx_log)
            wait(lambda:app.ingest_manager.paths()==[])
            csrf=call("/api/login","POST",{"username":"testadmin","password":"isolated-test-password-only"})["csrf"]
            call("/api/channels/main/configure","POST",{"mode":"ingest"})
            try:
                call("/api/channels/main/start","POST")
                raise AssertionError("Start without a key was accepted")
            except HTTPError as e: assert e.code==422
            key=call("/api/channels/main/ingest/key","POST")["stream_key"]
            assert key not in json.dumps(call("/api/overview"))
            call("/api/channels/main/start","POST")
            assert "main" not in app.controller.processes
            wrong=publish("main?token=invalid")
            try: wait(lambda:wrong.poll() is not None,10)
            finally: terminate(wrong)
            assert "ingest/main" not in paths()
            pub=publish(key)
            wait(lambda:paths().get("main",{}).get("ready") is True)
            assert paths()["ingest/main"]["ready"] is True
            assert "H264" in paths()["main"]["tracks"]
            print("Canonical tracks:",paths()["main"]["tracks"],flush=True)
            assert app.controller.state("main")["running"]
            # The contribution path is not a public HLS path. The canonical
            # program retains existing HLS behavior for viewers.
            try:
                client.open(f"http://127.0.0.1:{hls_port}/ingest/main/index.m3u8",timeout=10)
                raise AssertionError("Private ingest HLS was exposed")
            except HTTPError as e: assert e.code in (401,403,404)
            def has_playlist():
                with client.open(f"http://127.0.0.1:{hls_port}/main/index.m3u8",timeout=10) as r:
                    return b"#EXTM3U" in r.read(65536)
            wait(has_playlist)
            # Read real canonical output; the server does not decode or re-encode.
            result=subprocess.run(["ffprobe","-v","error","-rw_timeout","8000000",
                "-show_entries","stream=codec_name","-of","json",
                f"rtmp://127.0.0.1:{rtmp_port}/main"],capture_output=True,timeout=15,check=True)
            assert {s["codec_name"] for s in json.loads(result.stdout)["streams"]}=={"h264","aac"}
            new_key=call("/api/channels/main/ingest/key","POST")["stream_key"]
            assert key!=new_key
            wait(lambda:pub.poll() is not None)
            wait(lambda:"ingest/main" not in paths() and "main" not in paths())
            pub=publish(key)
            wait(lambda:pub.poll() is not None)
            pub=publish(new_key)
            wait(lambda:paths().get("main",{}).get("ready") is True)
            call("/api/channels/main/stop","POST")
            wait(lambda:pub.poll() is not None)
            wait(lambda:"ingest/main" not in paths() and "main" not in paths())
            call("/api/channels/main/ingest/key","DELETE")
            assert not call("/api/overview")["channels"][0]["ingest_key"]
            # Legacy local publisher still works after contribution is disabled.
            call("/api/channels/main/configure","POST",{"mode":"test"})
            pub=publish("main",prefix="")
            wait(lambda:paths().get("main",{}).get("ready") is True)
            terminate(pub)
            mtx_log.flush()
            assert key.split("=",1)[1] not in (root/"server.log").read_text()
            assert new_key.split("=",1)[1] not in (root/"server.log").read_text()
            print("Actual authenticated RTMP contribution, HLS, copy relay, rotation, stop and local publisher passed.")
        finally:
            terminate(pub)
            server.should_exit=True
            thread.join(10)
            terminate(mtx)
            mtx_log.close()


if __name__=="__main__":
    main()
