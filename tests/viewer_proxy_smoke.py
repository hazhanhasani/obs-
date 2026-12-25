"""Real local Caddy + MediaMTX + dashboard integration using verified binaries.
Production Compose DNS is separately exercised by hosted CI.
"""
import os
import ssl
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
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


def test_https_only_hsts(caddy_bin):
    """Use the real production Caddyfile with disposable loopback HTTP and TLS."""
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            def log_message(self,*args):pass
        backend=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        thread=threading.Thread(target=backend.serve_forever,daemon=True)
        thread.start();http,tls=ports(2)
        template=(ROOT/"Caddyfile").read_text().replace("dashboard:8000",f"127.0.0.1:{backend.server_port}").replace("mediamtx:8888",f"127.0.0.1:{backend.server_port}")
        def site(address,secure):
            block=template.replace("{$STREAM_DOMAIN}",address)
            if secure:block=block.replace(address+" {",address+" {\n  tls internal",1)
            return block
        config="{\n  admin off\n  skip_install_trust\n  auto_https disable_redirects\n}\n"+site(f"http://127.0.0.1:{http}",False)+"\n"+site(f"https://127.0.0.1:{tls}",True)
        (root/"Caddyfile").write_text(config)
        caddy=None
        # Trust only the synthetic local CA for the HTTPS test. No production
        # certificate checks are disabled or modified.
        try:
            with (root/"caddy.log").open("wb") as logs:
                caddy=subprocess.Popen([caddy_bin,"run","--config",str(root/"Caddyfile"),"--adapter","caddyfile"],cwd=root,stdout=logs,stderr=logs,env=os.environ|{"XDG_CONFIG_HOME":str(root),"XDG_DATA_HOME":str(root)})
                smoke.wait(lambda:urlopen(f"http://127.0.0.1:{http}/health",timeout=1).status==200)
                ca=root/"caddy"/"pki"/"authorities"/"local"/"root.crt"
                smoke.wait(ca.exists)
                context=ssl.create_default_context(cafile=str(ca))
                smoke.wait(lambda:urlopen(f"https://127.0.0.1:{tls}/health",context=context,timeout=1).status==200)
                with urlopen(f"http://127.0.0.1:{http}/health",timeout=2) as r:
                    assert r.headers.get("Strict-Transport-Security") is None
                for path in ("/health","/assets/styles.css"):
                    with urlopen(f"https://127.0.0.1:{tls}{path}",context=context,timeout=2) as r:
                        assert r.headers.get_all("Strict-Transport-Security")==["max-age=86400"]
        except Exception:
            print((root/"caddy.log").read_text()[-2500:]);raise
        finally:
            terminate(caddy);backend.shutdown();backend.server_close();thread.join(2)
        print("Real Caddy HSTS enabled on HTTPS only; local HTTP unchanged")


def main():
    caddy_bin,mtx_bin=sys.argv[1:3]
    test_https_only_hsts(caddy_bin)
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
