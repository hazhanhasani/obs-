"""Hosted CI smoke for the real optional Compose service network.

The workflow starts a disposable project with fixture credentials on loopback.
No production environment, service names or tokens are used here.
"""
import json
import subprocess
import time
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError

BASE="http://127.0.0.1:18080"
client=build_opener(HTTPCookieProcessor())
csrf=""


def call(path,method="GET",body=None):
    req=Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,
        method=method,headers={"Content-Type":"application/json","X-CSRF-Token":csrf})
    with client.open(req,timeout=10) as r:
        if path.startswith("/live/"): return r.read(65536)
        return json.load(r)


def wait(check,seconds=35):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if check(): return
        except (OSError,ValueError):
            pass
        time.sleep(.25)
    raise RuntimeError("Timed out waiting for isolated Compose contribution")


def must_deny(path,method="GET",body=None):
    try:
        call(path,method,body)
    except HTTPError as error:
        assert error.code in (401,403,404),error.code
        return
    raise AssertionError("Unexpected access to private endpoint")


def publish(key):
    return subprocess.Popen(["ffmpeg","-nostdin","-hide_banner","-loglevel","error",
        "-re","-f","lavfi","-i","color=blue:s=160x90:r=25",
        "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:a","aac",
        "-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p","-g","25",
        "-f","flv","rtmp://127.0.0.1:19350/ingest/"+key],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try: p.wait(4)
        except subprocess.TimeoutExpired: p.kill();p.wait(4)


def main():
    global csrf
    pub=None
    try:
        wait(lambda:call("/health").get("ok"))
        must_deny("/internal/mediamtx/auth","POST",{})
        must_deny("/api/overview")
        csrf=call("/api/login","POST",{"username":"testadmin","password":"isolated-compose-password"})["csrf"]
        call("/api/channels/main/configure","POST",{"mode":"ingest"})
        key=call("/api/channels/main/ingest/key","POST")["stream_key"]
        call("/api/channels/main/start","POST")
        pub=publish("main?token=invalid")
        wait(lambda:pub.poll() is not None,10)
        pub=publish(key)
        wait(lambda:call("/api/overview")["channels"][0]["running"])
        wait(lambda:b"#EXTM3U" in call("/live/main/index.m3u8"))
        must_deny("/live/ingest/main/index.m3u8")
        call("/api/channels/main/stop","POST")
        wait(lambda:pub.poll() is not None)
        assert not call("/api/overview")["channels"][0]["running"]
        call("/api/channels/main/ingest/key","DELETE")
        assert not call("/api/overview")["channels"][0]["ingest_key"]
        print("Real Compose DNS, Caddy protection, RTMP authorization, AAC/H.264 relay, HLS and stop passed.")
    finally:
        stop(pub)


if __name__=="__main__":
    main()
