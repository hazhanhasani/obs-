"""No-change scene save must not churn the program; live apply is transactional."""
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from test_dashboard import streamcore


def test_unchanged_scene_save_never_restarts():
    with TestClient(streamcore.app) as c:
        h={"X-CSRF-Token":c.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}
        c.post("/api/channels",headers=h,json={"id":"switchtest","name":"Switch test"})
        root="/api/channels/switchtest/scene"
        payload={"base_file":None,"canvas_preset":"landscape","output_profile":"economy","layers":[],"text_layers":[],"music":{"file":None,"enabled":True,"gain_db":0}}
        try:
            with patch.object(streamcore.controller,"stop"),patch.object(streamcore.controller,"reconcile"):
                assert c.put(root,headers=h,json=payload).status_code==200
            with patch.object(streamcore.controller,"stop") as stop,patch.object(streamcore.controller,"reconcile") as reconcile:
                r=c.put(root,headers=h,json=payload)
                assert r.status_code==200,r.text
                stop.assert_not_called()
                reconcile.assert_not_called()
                assert r.json()["program_update"]=="unchanged"
        finally:c.delete("/api/channels/switchtest",headers=h)


def test_live_switch_rejection_rolls_back_and_keeps_egress():
    # A fake bridge isolates API transaction behavior. The bridge itself is
    # additionally covered by real FFmpeg/MediaMTX tests.
    with TestClient(streamcore.app) as c:
        h={"X-CSRF-Token":c.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}
        c.post("/api/channels",headers=h,json={"id":"livefixture","name":"Live fixture"})
        root="/api/channels/livefixture/scene"
        payload={"base_file":None,"canvas_preset":"landscape","output_profile":"economy","layers":[],"text_layers":[],
                 "music":{"file":None,"enabled":True,"gain_db":0}}
        with patch.object(streamcore.controller,"reconcile"),patch.object(streamcore.controller,"stop") as stop:
            try:
                assert c.put(root,headers=h,json=payload).status_code==200
                stop.reset_mock()
                proc=SimpleNamespace(pid=999999,stdout=None,poll=lambda:None)
                program=Mock()
                program.closed=threading.Event()
                program.egress=proc
                program.resource_pids.return_value=(proc.pid,)
                program.prepare.return_value=object()
                streamcore.controller.processes["livefixture"]=proc
                streamcore.controller.programs["livefixture"]=program
                with streamcore.connect() as db:
                    db.execute("UPDATE channels SET desired=1 WHERE id='livefixture'")
                old=c.get(root).json()
                changed={**payload,"audio_base_gain_db":-8}
                from live_scene import ProgramError
                program.activate.side_effect=ProgramError("Rejected")
                r=c.put(root,headers=h,json=changed)
                assert r.status_code==409,r.text
                assert c.get(root).json()==old
                program.cancel.assert_called()
                stop.assert_not_called()
                assert streamcore.controller.processes["livefixture"] is proc
                program.activate.side_effect=None
                r=c.put(root,headers=h,json=changed)
                assert r.status_code==200,r.text
                assert r.json()["program_update"]=="switched"
                assert r.json()["scene"]["audio_base_gain_db"]==-8
                stop.assert_not_called()
                assert streamcore.controller.processes["livefixture"] is proc
                r=c.put(root,headers=h,json={**changed,"canvas_preset":"portrait"})
                assert r.status_code==409
                assert c.get(root).json()["canvas_preset"]=="landscape"
                stop.assert_not_called()
            finally:
                streamcore.controller.programs.pop("livefixture",None)
                streamcore.controller.processes.pop("livefixture",None)
                with streamcore.connect() as db:db.execute("UPDATE channels SET desired=0 WHERE id='livefixture'")
                c.delete("/api/channels/livefixture",headers=h)


def test_active_non_scene_cannot_be_replaced_by_silent_restart():
    with TestClient(streamcore.app) as c:
        h={"X-CSRF-Token":c.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}
        c.post("/api/channels",headers=h,json={"id":"activefixture","name":"Active fixture"})
        root="/api/channels/activefixture/scene"
        proc=SimpleNamespace(pid=999999,stdout=None,poll=lambda:None)
        with patch.object(streamcore.controller,"reconcile"),patch.object(streamcore.controller,"stop") as stop:
            try:
                streamcore.controller.processes["activefixture"]=proc
                with streamcore.connect() as db:db.execute("UPDATE channels SET desired=1 WHERE id='activefixture'")
                old=c.get(root).json()
                r=c.put(root,headers=h,json={"base_file":None,"layers":[],"text_layers":[]})
                assert r.status_code==409,r.text
                assert c.get(root).json()==old
                assert streamcore.controller.processes["activefixture"] is proc
                stop.assert_not_called()
            finally:
                streamcore.controller.processes.pop("activefixture",None)
                with streamcore.connect() as db:db.execute("UPDATE channels SET desired=0 WHERE id='activefixture'")
                c.delete("/api/channels/activefixture",headers=h)
