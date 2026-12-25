"""One-shot streaming windows: persistent state and deterministic clocks."""
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_dashboard import streamcore
import scheduler


class SchedulerTest(unittest.TestCase):
    def test_schedule_api_and_clock_transitions(self):
        with patch.object(streamcore.controller,"start"), patch.object(streamcore.controller,"reconcile"), TestClient(streamcore.app) as client:
            response=client.post("/api/login",json={"username":streamcore.USERNAME,"password":streamcore.PASSWORD})
            headers={"X-CSRF-Token":response.json()["csrf"]}
            self.assertEqual(client.post("/api/channels",headers=headers,json={"id":"scheduled","name":"Scheduled"}).status_code,200)
            url="/api/channels/scheduled/schedule"
            now=int(time.time())
            window={"start_at":now+120,"end_at":now+180}
            self.assertEqual(client.put(url,json=window).status_code,403)
            self.assertEqual(client.put(url,headers=headers,json={"start_at":now+180,"end_at":now+120}).status_code,422)
            self.assertEqual(client.put(url,headers=headers,json=window).status_code,200)
            def channel():
                return next(c for c in client.get("/api/overview").json()["channels"] if c["id"]=="scheduled")
            def tick(at):
                with streamcore.controller.lock,streamcore.connect() as db:
                    scheduler.tick(db,at)
            self.assertEqual(channel()["schedule"]["status"],"pending")
            tick(now+119);self.assertFalse(channel()["desired"])
            tick(now+120);self.assertTrue(channel()["desired"])
            self.assertEqual(channel()["schedule"]["status"],"active")
            tick(now+150);self.assertTrue(channel()["desired"])
            tick(now+180);self.assertFalse(channel()["desired"])
            self.assertEqual(channel()["schedule"]["status"],"completed")
            tick(now+120);self.assertFalse(channel()["desired"])
            self.assertEqual(client.put(url,headers=headers,json=window).status_code,200)
            tick(now+181);self.assertFalse(channel()["desired"])
            self.assertEqual(channel()["schedule"]["status"],"missed")
            self.assertEqual(client.put(url,headers=headers,json=window).status_code,200)
            self.assertEqual(client.post("/api/channels/scheduled/stop",headers=headers).status_code,200)
            tick(now+120);self.assertFalse(channel()["desired"])
            self.assertEqual(channel()["schedule"]["status"],"cancelled")
            self.assertEqual(client.put(url,headers=headers,json=window).status_code,200)
            tick(now+120)
            self.assertEqual(client.delete(url,headers=headers).status_code,200)
            self.assertFalse(channel()["desired"])
            self.assertEqual(channel()["schedule"]["status"],"cancelled")
            self.assertEqual(client.put(url,headers=headers,json=window).status_code,200)
            self.assertEqual(client.delete("/api/channels/scheduled",headers=headers).status_code,200)
            with streamcore.connect() as db:
                self.assertIsNone(scheduler.get(db,"scheduled"))

    def test_existing_supervisor_starts_once_and_stops_at_end(self):
        from types import SimpleNamespace
        streamcore.init_db()
        now=int(time.time())
        with streamcore.connect() as db:
            db.execute("INSERT INTO channels(id,name,created) VALUES('timer-test','Timer test',?)",(now,))
            scheduler.save(db,"timer-test",now+10,now+30,now)
        controller=streamcore.Controller()
        fake=SimpleNamespace(pid=999999,stdout=None,poll=lambda:None)
        try:
            with patch.object(streamcore.subprocess,"Popen",return_value=fake) as launch, patch.object(controller,"stop") as stop:
                with patch.object(streamcore.time,"time",return_value=now+9):
                    controller.reconcile()
                self.assertEqual(launch.call_count,0)
                with patch.object(streamcore.time,"time",return_value=now+10):
                    controller.reconcile()
                    controller.reconcile()
                self.assertEqual(launch.call_count,1)
                self.assertIn("timer-test",controller.processes)
                with patch.object(streamcore.time,"time",return_value=now+30):
                    controller.reconcile()
                stop.assert_called_once_with("timer-test")
                with streamcore.connect() as db:
                    self.assertEqual(scheduler.get(db,"timer-test")["status"],"completed")
                    self.assertEqual(db.execute("SELECT desired FROM channels WHERE id='timer-test'").fetchone()[0],0)
        finally:
            with streamcore.connect() as db:
                scheduler.remove(db,"timer-test")
                db.execute("DELETE FROM channels WHERE id='timer-test'")

    def test_weekly_api_validation_manual_stop_and_replacement(self):
        with patch.object(streamcore.controller,"start"), patch.object(streamcore.controller,"reconcile"), TestClient(streamcore.app) as client:
            response=client.post("/api/login",json={"username":streamcore.USERNAME,"password":streamcore.PASSWORD})
            headers={"X-CSRF-Token":response.json()["csrf"]}
            self.assertEqual(client.post("/api/channels",headers=headers,json={"id":"weekly-test","name":"Weekly test"}).status_code,200)
            url="/api/channels/weekly-test/schedule"
            week={"weekdays":[0,2],"local_time":"09:00","timezone":"Asia/Tehran","duration_minutes":45}
            try:
                self.assertEqual(client.put(url+"/weekly",json=week).status_code,403)
                for invalid in [{"weekdays":[True]},{"weekdays":[1,1]},{"timezone":"../UTC"},{"duration_minutes":721},{"local_time":"99:00"}]:
                    self.assertEqual(client.put(url+"/weekly",headers=headers,json={**week,**invalid}).status_code,422)
                result=client.put(url+"/weekly",headers=headers,json=week)
                self.assertEqual(result.status_code,200,result.text)
                schedule=result.json()["schedule"]
                self.assertEqual(schedule["weekly"],week)
                self.assertEqual(schedule["end_at"]-schedule["start_at"],2700)
                with streamcore.connect() as db:
                    scheduler.tick(db,schedule["start_at"])
                self.assertEqual(client.put(url+"/weekly",headers=headers,json=week).status_code,409)
                self.assertEqual(client.post("/api/channels/weekly-test/stop",headers=headers).status_code,200)
                with streamcore.connect() as db:
                    scheduler.tick(db,schedule["start_at"]+7*86400)
                    self.assertEqual(scheduler.get(db,"weekly-test")["status"],"cancelled")
                    self.assertEqual(db.execute("SELECT desired FROM channels WHERE id='weekly-test'").fetchone()[0],0)
                now=int(time.time())
                result=client.put(url,headers=headers,json={"start_at":now+120,"end_at":now+180})
                self.assertEqual(result.status_code,200)
                self.assertNotIn("weekly",result.json()["schedule"])
            finally:
                client.delete("/api/channels/weekly-test",headers=headers)
