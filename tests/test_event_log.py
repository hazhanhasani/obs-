"""Audit log stores fixed event codes, never request-derived secrets."""
import sqlite3
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
import event_log

class EventLogTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"events.db"
        with self.connect() as db:
            event_log.init(db)
    def connect(self):
        db=sqlite3.connect(self.path)
        db.row_factory=sqlite3.Row
        return db

    def test_fixed_codes_and_paging(self):
        log=event_log.EventLog(self.connect)
        self.assertTrue(log.record("channel.start"))
        self.assertTrue(log.record("viewer.invite.create"))
        self.assertFalse(log.record("https://private.example/token"))
        page=log.read(limit=1)
        self.assertEqual(page["events"][0]["code"],"viewer.invite.create")
        self.assertEqual(set(page["events"][0]),{"id","timestamp","code"})
        older=log.read(before=page["next_before"])
        self.assertEqual([x["code"] for x in older["events"]],["channel.start"])
        self.assertIsNone(older["next_before"])

    def test_bounded_age_and_count(self):
        log=event_log.EventLog(self.connect)
        with self.connect() as db:
            db.execute("INSERT INTO event_log(timestamp,code) VALUES(?,?)",(int(time.time())-event_log.RETENTION_SECONDS-1,"channel.start"))
            db.executemany("INSERT INTO event_log(timestamp,code) VALUES(?,?)",[(int(time.time()),"channel.start")]*event_log.MAX_ROWS)
        self.assertTrue(log.record("channel.stop"))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM event_log").fetchone()[0],event_log.MAX_ROWS)
            self.assertTrue(all(row[0]>=time.time()-event_log.RETENTION_SECONDS-1 for row in db.execute("SELECT timestamp FROM event_log")))

    def test_login_failure_is_sampled_and_no_polling(self):
        log=event_log.EventLog(self.connect)
        self.assertTrue(log.record("auth.failure"))
        self.assertFalse(log.record("auth.failure"))
        self.assertTrue(log.record("auth.success"))
        self.assertEqual(event_log.classify("GET","/api/overview",200,{}),None)
        self.assertEqual(event_log.classify("POST","/api/login",401,{}),"auth.failure")
        self.assertEqual(event_log.classify("POST","/api/channels/{channel}/{operation}",200,{"operation":"start","channel":"secret"}),"channel.start")
        self.assertIsNone(event_log.classify("POST","/api/channels/{channel}/{operation}",403,{"operation":"start"}))
        self.assertIsNone(event_log.classify("POST","/api/channels/{channel}/{operation}",200,{"operation":"secret"}))

    def test_storage_failure_is_best_effort_and_unknown_rows_are_hidden(self):
        def unavailable():
            raise sqlite3.OperationalError("sensitive exception text")
        self.assertFalse(event_log.EventLog(unavailable).record("channel.start"))
        with self.connect() as db:
            db.execute("INSERT INTO event_log(timestamp,code) VALUES(?,?)",(int(time.time()),"raw-private-token"))
        log=event_log.EventLog(self.connect)
        self.assertEqual(log.read()["events"],[])
        with self.assertRaises(ValueError): log.read(limit=101)
        with self.assertRaises(ValueError): log.read(before=2**63)

    def test_api_logs_authenticated_actions_without_raw_details(self):
        from fastapi.testclient import TestClient
        from test_dashboard import streamcore
        with TestClient(streamcore.app) as client:
            self.assertEqual(client.get("/api/events").status_code,401)
            streamcore.audit_events.last_failure=float("-inf")
            failed=client.post("/api/login",json={"username":"raw-private-user","password":"raw-private-password"})
            self.assertEqual(failed.status_code,401)
            success=client.post("/api/login",json={"username":streamcore.USERNAME,"password":streamcore.PASSWORD})
            self.assertEqual(success.status_code,200)
            csrf=success.json()["csrf"]
            headers={"X-CSRF-Token":csrf}
            self.assertEqual(client.post("/api/channels",json={"id":"denied-private","name":"Denied secret"}).status_code,403)
            created=client.post("/api/channels",headers=headers,json={"id":"secret-audit-channel","name":"Raw private channel"})
            self.assertEqual(created.status_code,200)
            self.assertEqual(client.post("/api/channels/secret-audit-channel/configure",headers=headers,json={"mode":"test"}).status_code,200)
            self.assertEqual(client.delete("/api/channels/secret-audit-channel",headers=headers).status_code,200)
            first=client.get("/api/events?limit=5").json()
            codes=[r["code"] for r in first["events"]]
            self.assertEqual(codes,["channel.delete","channel.configure","channel.create","auth.success","auth.failure"])
            self.assertTrue(all(set(r)=={"id","timestamp","code"} for r in first["events"]))
            for secret in ("raw-private-user","raw-private-password","secret-audit-channel","Raw private channel","Denied secret",csrf):
                self.assertNotIn(secret,str(first))
            before=first["events"][0]["id"]
            self.assertEqual(client.get(f"/api/events?before={before}&limit=1").json()["events"][0]["code"],"channel.configure")
            for _ in range(3): client.get("/api/overview")
            self.assertEqual(client.get("/api/events?limit=1").json()["events"][0]["id"],before)
            self.assertEqual(client.get("/api/events?limit=101").status_code,422)
            self.assertEqual(client.post("/api/logout",headers=headers).status_code,200)
            self.assertEqual(client.get("/api/events").status_code,401)
