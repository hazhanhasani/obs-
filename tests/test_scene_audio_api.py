from fastapi.testclient import TestClient
from unittest.mock import patch
from test_dashboard import streamcore

def test_audio_mixer_api_and_named_scene_roundtrip():
    with TestClient(streamcore.app) as c:
        h={"X-CSRF-Token":c.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}
        assert c.post("/api/channels",headers=h,json={"id":"audioscene","name":"Audio scene"}).status_code==200
        root="/api/channels/audioscene/scene"
        payload={"base_file":None,"canvas_preset":"landscape","layers":[],"text_layers":[],
                 "audio_base_enabled":False,"audio_base_gain_db":-12,"output_profile":"economy"}
        try:
            with patch.object(streamcore.controller,"stop"),patch.object(streamcore.controller,"reconcile"):
                r=c.put(root,headers=h,json=payload)
                assert r.status_code==200
                assert r.json()["scene"]["audio_base_enabled"] is False
                assert r.json()["scene"]["audio_base_gain_db"]==-12
                assert r.json()["scene"]["output_profile"]=="economy"
                assert c.put(root,headers=h,json={**payload,"output_profile":"unknown"}).status_code==422
                assert c.put(root,headers=h,json={**payload,"audio_base_gain_db":99}).status_code==422
                item=c.post(root+"/library",headers=h,json={"name":"Mute preset","scene":payload})
                assert item.status_code==201
                scene=c.get(root+"/library/"+item.json()["id"]).json()["scene"]
                assert scene["audio_base_enabled"] is False and scene["audio_base_gain_db"]==-12
                assert scene["output_profile"]=="economy"
        finally:
            c.delete("/api/channels/audioscene",headers=h)
