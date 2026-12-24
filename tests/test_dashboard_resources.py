"""Regressions for bounded auxiliary work and safe source selection."""
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
import time
from fastapi.testclient import TestClient
from test_dashboard import streamcore

def login(client):
    return {"X-CSRF-Token":client.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}

def test_reject_image_as_file_source_without_stopping_or_mutating_channel():
    with TestClient(streamcore.app) as client:
        headers=login(client)
        name="resource-test-still.png"
        (streamcore.MEDIA/name).write_bytes(b"fixture")
        with streamcore.connect() as db:
            db.execute("INSERT INTO media(file,name,bytes,duration,created,kind) VALUES(?,?,?,?,?,?)",(name,name,7,0,1,"image"))
            before=dict(db.execute("SELECT * FROM channels WHERE id='main'").fetchone())
        try:
            with patch.object(streamcore.controller,"stop") as stop:
                r=client.post("/api/channels/main/configure",headers=headers,json={"mode":"file","file":name})
                assert r.status_code==422
                stop.assert_not_called()
            with streamcore.connect() as db:
                assert dict(db.execute("SELECT * FROM channels WHERE id='main'").fetchone())==before
        finally:
            with streamcore.connect() as db:
                db.execute("DELETE FROM media WHERE file=?",(name,))
                db.execute("UPDATE channels SET mode=?,file=?,desired=? WHERE id='main'",(before["mode"],before["file"],before["desired"]))
            (streamcore.MEDIA/name).unlink(missing_ok=True)

def test_video_poster_concurrent_requests_render_once_and_reuse_cache():
    with TestClient(streamcore.app) as client:
        login(client)
        name="resource-test-video.mp4"
        (streamcore.MEDIA/name).write_bytes(b"fixture")
        with streamcore.connect() as db:
            cursor=db.execute("INSERT INTO media(file,name,bytes,duration,created,kind) VALUES(?,?,?,?,?,?)",(name,name,7,1,1,"video"))
            media_id=cursor.lastrowid
        barrier=Barrier(3);count=[];guard=Lock()
        def render(cmd,**kwargs):
            with guard:count.append(cmd)
            time.sleep(.20)
            # Mimic a complete JPEG created by FFmpeg.
            Path(cmd[-1]).write_bytes(b"\xff\xd8fakejpeg\xff\xd9")
        def fetch():
            barrier.wait()
            return client.get(f"/api/media/poster/{media_id}")
        try:
            with patch.object(streamcore.subprocess,"run",side_effect=render):
                with ThreadPoolExecutor(max_workers=2) as ex:
                    a,b=ex.submit(fetch),ex.submit(fetch);barrier.wait()
                    assert a.result().status_code==200
                    assert b.result().status_code==200
                assert len(count)==1
                assert client.get(f"/api/media/poster/{media_id}").status_code==200
                assert len(count)==1
        finally:
            with streamcore.connect() as db: db.execute("DELETE FROM media WHERE file=?",(name,))
            (streamcore.MEDIA/name).unlink(missing_ok=True)
            (streamcore.DATA/"posters"/"resource-test-video.jpg").unlink(missing_ok=True)

def test_hls_muxing_is_on_demand_and_rtmp_publishing_stays_enabled():
    config=(Path(__file__).resolve().parents[1]/"mediamtx.yml").read_text()
    assert "hlsAlwaysRemux: false" in config
    assert "hlsVariant: fmp4" in config
    assert "rtmp: true" in config
