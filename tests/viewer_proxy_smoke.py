"""Real local Caddy + MediaMTX + dashboard integration using verified binaries.
Production Compose DNS is separately exercised by hosted CI.
"""
import os
from http.client import HTTPConnection
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen
import ingest_compose_smoke as smoke
from ingest_rtmp_smoke import ports,terminate

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"dashboard"))


def main():
    caddy_bin,mtx_bin=sys.argv[1:3]
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        os.environ.update(ADMIN_USERNAME="testadmin",ADMIN_PASSWORD="isolated-compose-password",
            SESSION_SECRET="a"*64,COOKIE_SECURE="false",DATA_DIR=str(root/"data"),
            MEDIA_DIR=str(root/"media"),INGEST_ENABLED="true")
        import app,ingest,uvicorn
        api,rtmp,hls,http,proxy=ports(5)
        ingest.addresses=lambda name: {"127.0.0.1"} if name in {"dashboard","mediamtx","caddy"} else set()
        app.viewer_peer.peers={"127.0.0.1"}
        app.viewer_peer.expires=time.monotonic()+3600
        ingest.API=f"http://127.0.0.1:{api}"
        actual=ingest.relay_command
        ingest.relay_command=lambda channel:[s.replace("mediamtx:1935",f"127.0.0.1:{rtmp}") for s in actual(channel)]
        config=(ROOT/"mediamtx.ingest.yml").read_text().replace("http://dashboard:8000",f"http://127.0.0.1:{http}").replace(
            "apiAddress: :9997",f"apiAddress: 127.0.0.1:{api}")+f"rtmpAddress: 127.0.0.1:{rtmp}\nhlsAddress: 127.0.0.1:{hls}\n"
        (root/"mediamtx.yml").write_text(config)
        caddyfile="{\n  admin off\n}\n"+(ROOT/"Caddyfile").read_text().replace(
            "{$STREAM_DOMAIN}",f"http://127.0.0.1:{proxy}").replace("dashboard:8000",f"127.0.0.1:{http}").replace("mediamtx:8888",f"127.0.0.1:{hls}")
        caddyfile=caddyfile.replace(f"http://127.0.0.1:{proxy} {{",f"http://127.0.0.1:{proxy} {{\n  bind 127.0.0.1",1)
        (root/"Caddyfile").write_text(caddyfile)
        server=uvicorn.Server(uvicorn.Config(app.app,host="127.0.0.1",port=http,log_level="error",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True)
        mtx=caddy=None
        with (root/"caddy.log").open("wb") as cl,(root/"mtx.log").open("wb") as ml:
            try:
                thread.start()
                smoke.wait(lambda:urlopen(f"http://127.0.0.1:{http}/health",timeout=1).status==200)
                mtx=subprocess.Popen([mtx_bin,str(root/"mediamtx.yml")],cwd=root,stdout=ml,stderr=ml)
                caddy=subprocess.Popen([caddy_bin,"run","--config",str(root/"Caddyfile"),"--adapter","caddyfile"],cwd=root,stdout=cl,stderr=cl,
                    env=os.environ|{"XDG_CONFIG_HOME":str(root),"XDG_DATA_HOME":str(root)})
                smoke.BASE=f"http://127.0.0.1:{proxy}"
                smoke.RTMP_PORT=rtmp
                smoke.main("Real loopback proxy (service DNS mapped only for test)")
                # Measure the full local HTTP auth route on persistent TCP,
                # not the media payload, WAN or production VPS.
                connection=HTTPConnection("127.0.0.1",http,timeout=5)
                samples=[]
                try:
                    for _ in range(500):
                        start=time.perf_counter()
                        connection.request("GET","/internal/viewer/auth",headers={
                            "X-Forwarded-Uri":"/live/main/segment.mp4","X-Forwarded-Method":"GET"})
                        response=connection.getresponse();response.read()
                        assert response.status==204
                        samples.append((time.perf_counter()-start)*1000)
                finally: connection.close()
                print(f"Local persistent HTTP auth only, n=500, median {statistics.median(samples):.3f} ms, p95 {sorted(samples)[474]:.3f} ms")
            except Exception:
                cl.flush();ml.flush()
                print((root/"caddy.log").read_text()[-4000:])
                print((root/"mtx.log").read_text()[-2000:])
                raise
            finally:
                terminate(caddy)
                server.should_exit=True
                thread.join(10)
                terminate(mtx)


if __name__=="__main__":main()
