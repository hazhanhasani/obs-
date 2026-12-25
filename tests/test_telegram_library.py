"""Fake Telegram API -> real file validation/SQLite/library/API integration."""
import io
import hashlib
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from test_dashboard import streamcore
from telegram_ingest import TelegramImporter, ImportRejected

TOKEN="234567:"+"x"*35
OWNER=919191

class FakeAPI:
    def __init__(self, items):
        self.items=items
        self.replies=[]
    def call(self, method, **params):
        if method=="getUpdates":
            return [{"update_id":uid,"message":{"from":{"id":OWNER,"is_bot":False},
                       "chat":{"id":OWNER,"type":"private"},
                       field:{"file_id":str(uid),"file_name":name,"file_size":len(data)}}}
                   for uid,(field,name,data) in self.items.items()]
        if method=="getFile":
            data=self.items[int(params["file_id"])][2]
            return {"file_path":params["file_id"],"file_size":len(data)}
        if method=="sendMessage":
            self.replies.append(params["text"])
            return {}
        raise AssertionError(method)
    def download(self,path,destination,expected_size=None):
        data=self.items[int(path)][2]
        destination.write(data)
        return len(data)

def login(c):
    r=c.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"})
    assert r.status_code==200
    return {"X-CSRF-Token":r.json()["csrf"]}

def test_fake_bot_imports_real_media_and_opaque_document(tmp_path):
    from PIL import Image
    png=io.BytesIO(); Image.new("RGB",(32,32),"blue").save(png,format="PNG")
    tone=tmp_path/"tone.mp3"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440","-t","0.1","-c:a","libmp3lame",str(tone)],check=True,timeout=15)
    video=tmp_path/"small.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=black:s=32x32:r=2","-t","1","-c:v","libx264",str(video)],check=True,timeout=15)
    # Document bytes deliberately resemble active markup but remain opaque downloads.
    doc=b"<script>alert(1)</script>"
    fake=FakeAPI({1:("audio","tg-test-tone.mp3",tone.read_bytes()),
                  2:("document","tg-test-note.txt",doc),
                  3:("document","tg-test-photo.png",png.getvalue()),
                  4:("video","tg-test-video.mp4",video.read_bytes()),
                  5:("video","tg-test-unsupported.webm",b"bad"),
                  6:("audio","tg-test-invalid.mp3",b"not audio")})
    with TestClient(streamcore.app) as c:
        importer=TelegramImporter(TOKEN,OWNER,tmp_path/"staging",tmp_path/"offset.json",
                                  streamcore.import_telegram_media,api=fake)
        assert importer.poll_once()==6
        assert importer.poll_once()==0
        assert list((tmp_path/"staging").iterdir())==[]
        assert sum("ذخیره شد" in r for r in fake.replies)==4
        assert sum("پذیرفته نشد" in r for r in fake.replies)==2
        h=login(c)
        records={m["name"]:m for m in c.get("/api/overview").json()["media"] if m["name"].startswith("tg-test-")}
        assert {n:m["kind"] for n,m in records.items()}=={
            "tg-test-tone.mp3":"audio","tg-test-note.txt":"document","tg-test-photo.png":"image","tg-test-video.mp4":"video"}
        record=records["tg-test-note.txt"]; file=record["file"]; ident=record["id"]
        url=f"/api/media/{ident}/download"
        guest=TestClient(streamcore.app)
        assert guest.get(url).status_code==401
        guest.close()
        response=c.get(url)
        assert response.status_code==200
        assert response.content==doc
        assert response.headers["content-type"]=="application/octet-stream"
        assert response.headers["content-disposition"].startswith("attachment;")
        assert response.headers["x-content-type-options"]=="nosniff"
        assert c.get(f"/api/media/poster/{ident}").status_code==422
        assert c.post("/api/channels/main/configure",headers=h,json={"mode":"file","file":file}).status_code==422
        assert c.post("/api/channels/main/configure",headers=h,json={"mode":"playlist","playlist":[file]}).status_code==422
        assert c.put("/api/channels/main/scene",headers=h,json={"base_file":file,"layers":[],"music":{"file":None}}).status_code==422
        assert c.put("/api/channels/main/scene",headers=h,json={"base_file":None,"layers":[],"music":{"file":file}}).status_code==422
        assert c.delete(f"/api/media/{ident}").status_code==403
        assert c.delete(f"/api/media/{ident}",headers=h).status_code==200
        assert c.get(url).status_code==404
        # Lost checkpoint after deletion: durable receipt prevents resurrection.
        importer=TelegramImporter(TOKEN,OWNER,tmp_path/"staging",tmp_path/"lost-offset.json",
                                  streamcore.import_telegram_media,api=fake)
        importer.poll_once()
        got={m["name"] for m in c.get("/api/overview").json()["media"]}
        assert "tg-test-note.txt" not in got
        assert len([m for m in c.get("/api/overview").json()["media"] if m["name"]=="tg-test-tone.mp3"])==1
        for name,media in records.items():
            if name!="tg-test-note.txt":
                assert c.delete(f"/api/media/{media['id']}",headers=h).status_code==200

def test_library_quota_and_name_validation(tmp_path):
    stage=tmp_path/"x.txt";stage.write_bytes(b"abc")
    with TestClient(streamcore.app) as c:
        h=login(c)
        with patch("telegram_library.MAX_RETAINED_BYTES",2):
            with pytest.raises(ImportRejected):
                streamcore.import_telegram_media(stage,"tg-quota.txt","document","telegram:555555:1")
        with patch("telegram_library.MAX_RETAINED_FILES",0):
            with pytest.raises(ImportRejected):
                streamcore.import_telegram_media(stage,"tg-quota.txt","document","telegram:555555:2")
        with pytest.raises(ImportRejected):
            streamcore.import_telegram_media(stage,"../x.txt","document","telegram:555555:3")
        with pytest.raises(ImportRejected):
            streamcore.import_telegram_media(stage,"x.exe","document","telegram:555555:4")
        assert not any(m["name"]=="tg-quota.txt" for m in c.get("/api/overview").json()["media"])

def test_recover_identical_orphan_but_never_overwrite_unrelated_bytes(tmp_path):
    source=tmp_path/"doc.txt"; source.write_bytes(b"safe")
    source_id="telegram:777777:1"
    expected=hashlib.sha256(("streamcore-telegram-v1:"+source_id).encode()).hexdigest()[:32]+".txt"
    orphan=streamcore.MEDIA/expected
    with TestClient(streamcore.app) as c:
        h=login(c)
        orphan.write_bytes(b"evil") # same-length mismatch
        from telegram_ingest import Retryable
        try:
            with pytest.raises(Retryable):
                streamcore.import_telegram_media(source,"tg-orphan.txt","document",source_id)
            assert orphan.read_bytes()==b"evil"
            assert not any(m["name"]=="tg-orphan.txt" for m in c.get("/api/overview").json()["media"])
            orphan.write_bytes(b"safe")
            streamcore.import_telegram_media(source,"tg-orphan.txt","document",source_id)
            row=next(m for m in c.get("/api/overview").json()["media"] if m["name"]=="tg-orphan.txt")
            assert row["file"]==expected
            assert c.delete(f"/api/media/{row['id']}",headers=h).status_code==200
        finally:
            orphan.unlink(missing_ok=True)

def test_bot_opt_in_and_invalid_config_does_not_start_worker(monkeypatch):
    monkeypatch.setenv("TELEGRAM_IMPORT_ENABLED","false")
    assert streamcore.make_telegram_importer() is None
    monkeypatch.setenv("TELEGRAM_IMPORT_ENABLED","true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN","bad-configuration")
    monkeypatch.setenv("TELEGRAM_OWNER_ID","42")
    assert streamcore.make_telegram_importer() is None
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN",TOKEN)
    monkeypatch.setenv("TELEGRAM_OWNER_ID",str(OWNER))
    assert streamcore.make_telegram_importer() is not None


def test_owner_id_discovery_only_private_human_ids():
    import importlib.util
    spec=importlib.util.spec_from_file_location("owner_id_script", Path(__file__).resolve().parents[1]/"scripts"/"telegram-owner-id.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def message(user,chat,is_bot=False):
        return {"message":{"from":{"id":user,"is_bot":is_bot},"chat":{"type":chat,"id":user}}}
    assert module.private_sender_ids([message(42,"private"),message(42,"private"),message(9,"group"),message(8,"private",True)])==[42]
