"""Hosted CI smoke for the real optional Compose service network.

The workflow starts a disposable project with fixture credentials on loopback.
No production environment, service names or tokens are used here.
"""
import json
import sys
import subprocess
import time
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.parse import urljoin
from urllib.error import HTTPError

BASE="http://127.0.0.1:18080"
RTMP_PORT=19350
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
        "-f","flv",f"rtmp://127.0.0.1:{RTMP_PORT}/ingest/"+key],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try: p.wait(4)
        except subprocess.TimeoutExpired: p.kill();p.wait(4)


def private_viewer_smoke():
    guest=build_opener(HTTPCookieProcessor())
    def denied(path,headers=None):
        try:
            guest.open(Request(BASE+path,headers=headers or {}),timeout=10)
        except HTTPError as error:
            assert error.code in (403,404),error.code
            return
        raise AssertionError("Private media accessible without a valid grant")

    call("/api/channels","POST",{"id":"other","name":"Public test"})
    call("/api/channels/main/viewer","PUT",{"private":True})
    invitation=call("/api/channels/main/viewer/invite","POST",{"duration":3600})
    assert invitation["token"] not in json.dumps(call("/api/overview"))
    master="/live/main/index.m3u8"
    denied(master)
    denied(master,{"X-Forwarded-Uri":"/live/other/index.m3u8","X-Forwarded-Method":"GET"})
    for malformed in ("/live/other/../main/index.m3u8","/live/other/%2e%2e/main/index.m3u8",
                      "/live/main%2findex.m3u8","/live//main/index.m3u8"):
        denied(malformed)
    # Signed session is created using JSON, not in an address or log.
    req=Request(BASE+"/api/viewer/main/admit",
        data=json.dumps({"token":invitation["token"]}).encode(),method="POST",
        headers={"Content-Type":"application/json"})
    with guest.open(req,timeout=10) as r:
        cookie=r.headers["Set-Cookie"]
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/live/main" in cookie
    with guest.open(BASE+master,timeout=10) as response:
        playlist=response.read().decode()
    assert "#EXTM3U" in playlist
    variant=next(line for line in playlist.splitlines() if line and not line.startswith("#"))
    variant=urljoin(master,variant)
    with guest.open(BASE+variant,timeout=10) as response:
        media=response.read().decode()
    segment=next(line for line in media.splitlines() if line and not line.startswith("#"))
    segment=urljoin(variant,segment)
    with guest.open(BASE+segment,timeout=10) as response:
        assert len(response.read(1024))>0
        assert response.headers.get("Cache-Control")=="no-store"
    with guest.open(BASE+"/live/main/",timeout=10) as response:
        assert b"<video" in response.read(1024*1024).lower()
    call("/api/channels/main/viewer/invite/"+invitation["id"],"DELETE")
    denied(master);denied(segment)
    # The administrator retains authenticated preview access.
    assert b"#EXTM3U" in call(master)
    call("/api/channels/main/viewer","PUT",{"private":False})
    with guest.open(BASE+master,timeout=10) as response:
        assert b"#EXTM3U" in response.read()
    metrics=call("/api/overview")["channels"][0]["viewer"]["requests_60s"]
    assert metrics["allowed"]>0 and metrics["denied"]>0 and metrics["segments"]>0
    call("/api/channels/other","DELETE")
    print("Private HLS manifest, real segment, scoped cookies, path bypass denial, revocation and public restoration passed.")


def main(label="Real Compose DNS",persist_private=False):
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
        private_viewer_smoke()
        call("/api/channels/main/stop","POST")
        wait(lambda:pub.poll() is not None)
        assert not call("/api/overview")["channels"][0]["running"]
        call("/api/channels/main/ingest/key","DELETE")
        assert not call("/api/overview")["channels"][0]["ingest_key"]
        if persist_private:
            call("/api/channels/main/viewer","PUT",{"private":True})
        print(label+", Caddy protection, RTMP authorization, AAC/H.264 relay, HLS and stop passed.")
    finally:
        stop(pub)


def base_check():
    global csrf
    wait(lambda:call("/health").get("ok"))
    csrf=call("/api/login","POST",{"username":"testadmin","password":"isolated-compose-password"})["csrf"]
    overview=call("/api/overview")
    assert not overview["limits"]["ingest_enabled"]
    assert overview["channels"][0]["viewer"]["private"]
    guest=build_opener()
    try:
        # Even if the source is offline, authorization must occur first.
        guest.open(BASE+"/live/main/index.m3u8",timeout=10)
        raise AssertionError("Private policy bypassed without ingest overlay")
    except HTTPError as error:
        assert error.code==403,error.code
    call("/api/channels/main/viewer","PUT",{"private":False})
    print("Private policy persisted and remained enforced after removing ingest overlay.")


if __name__=="__main__":
    if "--base-check" in sys.argv: base_check()
    else: main(persist_private="--persist-private" in sys.argv)
