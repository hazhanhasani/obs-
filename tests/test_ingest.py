import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
import ingest


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file=Path(self.temp.name)/"db.sqlite"
        with self.connect() as db:
            db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY,mode TEXT,desired INTEGER)")
            db.execute("INSERT INTO channels VALUES('main','ingest',1),('other','file',1)")
            ingest.init(db)
        self.manager=ingest.Ingest(self.connect,True)
        self.token=self.manager.rotate("main")

    def connect(self):
        db=sqlite3.connect(self.file)
        db.row_factory=sqlite3.Row
        return db

    def request(self, **kw):
        return dict(action="publish",path="ingest/main",protocol="rtmp",
                    token=self.token,ip="192.0.2.4",id="a"*8+"-aaaa-aaaa-aaaa-"+"a"*12)|kw

    def test_scoped_hash_and_revoke(self):
        self.assertTrue(self.manager.authorize(self.request()))
        with self.connect() as db:
            row=db.execute("SELECT * FROM ingest_keys").fetchone()
            self.assertNotIn(self.token,str(tuple(row)))
        for data in (self.request(token="bad"),self.request(path="ingest/other"),
                     self.request(path="main"),self.request(protocol="hls"),
                     self.request(path="ingest/../main"),self.request(id="bad")):
            self.assertFalse(self.manager.authorize(data))
        new=self.manager.rotate("main")
        self.assertNotEqual(new,self.token)
        self.assertFalse(self.manager.authorize(self.request()))
        self.assertTrue(self.manager.authorize(self.request(token=new)))
        self.manager.revoke("main")
        self.assertFalse(self.manager.authorize(self.request(token=new)))

    def test_internal_permissions(self):
        peers={"dashboard":{"172.30.0.2"},"caddy":{"172.30.0.3"},"mediamtx":{"172.30.0.4"}}
        with patch.object(ingest,"addresses",side_effect=lambda name:peers.get(name,set())):
            self.assertTrue(self.manager.authorize(self.request(action="api",ip="172.30.0.2",path="")))
            self.assertFalse(self.manager.authorize(self.request(action="api",path="")))
            self.assertTrue(self.manager.authorize(self.request(action="read",ip="172.30.0.2")))
            self.assertFalse(self.manager.authorize(self.request(action="read",ip="172.30.0.3",protocol="hls")))
            self.assertTrue(self.manager.authorize(self.request(action="read",ip="172.30.0.3",protocol="hls",path="main")))
            self.assertTrue(self.manager.authorize(self.request(ip="172.30.0.2",path="main")))
            self.assertFalse(self.manager.authorize(self.request(ip="172.30.0.2",path="unknown")))
            self.assertFalse(self.manager.authorize(self.request(action="read",ip="172.30.0.3",path="main",protocol="rtmp")))
            self.assertTrue(ingest.trusted_callback("172.30.0.4"))
            self.assertFalse(ingest.trusted_callback("172.30.0.99"))

    def test_reconcile_kicks_only_ingest_and_requires_real_video(self):
        d=self.request()
        self.assertTrue(self.manager.authorize(d))
        source=lambda path,id: {"name":path,"ready":True,"source":{"type":"rtmpConn","id":id},"tracks":["H264"]}
        paths=[source("ingest/main",d["id"]),source("other",d["id"])]
        with patch.object(self.manager,"paths",return_value=paths),patch.object(self.manager,"kick") as kick:
            self.assertEqual(self.manager.reconcile(),{"main"})
            kick.assert_not_called()
            self.manager.rotate("main")
            self.assertEqual(self.manager.reconcile(),set())
            kick.assert_called_once_with(d["id"])
        with self.connect() as db:
            db.execute("UPDATE channels SET desired=0 WHERE id='main'")
        self.assertFalse(self.manager.authorize(d))

    def test_reject_unsupported_codec(self):
        d=self.request()
        self.assertTrue(self.manager.authorize(d))
        row={"name":"ingest/main","ready":True,"source":{"type":"rtmpConn","id":d["id"]},"tracks":["H265"]}
        with patch.object(self.manager,"paths",return_value=[row]),patch.object(self.manager,"kick") as kick:
            self.assertEqual(self.manager.reconcile(),set())
            self.assertEqual(self.manager.unsupported,{"main"})
            kick.assert_called_once_with(d["id"])

    def test_disabled_default(self):
        disabled=ingest.Ingest(self.connect,False)
        self.assertFalse(disabled.authorize(self.request()))
        self.assertEqual(disabled.reconcile(),set())
        with self.assertRaises(ValueError): disabled.rotate("main")
