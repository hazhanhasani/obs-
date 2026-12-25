"""A named draft is durable SQLite data, not a second publisher."""
from unittest.mock import patch
from fastapi.testclient import TestClient
from test_dashboard import streamcore

def sign_in(client):
    return {"X-CSRF-Token":client.post("/api/login",json={"username":"testadmin","password":"test-password-12-chars-or-longer"}).json()["csrf"]}

def draft(name="شروع", file=None):
    return {"name":name,"scene":{"base_file":None,"canvas_preset":"portrait","layers":(
        [{"layer_id":"image1","media_file":file,"x":1,"y":2,"w":20,"h":10,"visible":False,"locked":True,"z_index":1}] if file else []),
        "text_layers":[{"layer_id":"title1","text":"سلام نورا","x":10,"y":20,"w":70,"h":10,"z_index":0}]}}

def test_scene_library_crud_does_not_apply_to_program():
    with TestClient(streamcore.app) as c:
        h=sign_in(c)
        assert c.post("/api/channels",headers=h,json={"id":"librarytest","name":"Library test"}).status_code==200
        root="/api/channels/librarytest/scene/library"
        try:
            before=c.get("/api/channels/librarytest/scene").json()
            with patch.object(streamcore.controller,"stop") as stop, patch.object(streamcore.controller,"reconcile") as reconcile:
                assert c.post(root,json=draft()).status_code==403
                created=c.post(root,headers=h,json=draft())
                assert created.status_code==201
                scene_id=created.json()["id"]
                assert c.get(root).json()["scenes"][0]["name"]=="شروع"
                item=c.get(root+"/"+scene_id).json()
                assert item["scene"]["canvas_preset"]=="portrait"
                assert item["scene"]["text_layers"][0]["text"]=="سلام نورا"
                assert c.post(root,headers=h,json=draft()).status_code==409
                assert c.get("/api/channels/main/scene/library/"+scene_id).status_code==404
                updated=c.put(root+"/"+scene_id,headers=h,json=draft("پایان"))
                assert updated.status_code==200
                assert c.get(root+"/"+scene_id).json()["name"]=="پایان"
                assert c.get("/api/channels/librarytest/scene").json()==before
                assert c.delete(root+"/"+scene_id,headers=h).status_code==200
                assert c.get(root).json()=={"scenes":[]}
                stop.assert_not_called();reconcile.assert_not_called()
        finally:
            c.delete("/api/channels/librarytest",headers=h)

def test_scene_library_validates_media_and_prevents_deleting_referenced_assets():
    with TestClient(streamcore.app) as c:
        h=sign_in(c)
        assert c.post("/api/channels",headers=h,json={"id":"librarymedia","name":"Library media"}).status_code==200
        root="/api/channels/librarymedia/scene/library"; file="library-test-image.png"
        (streamcore.MEDIA/file).write_bytes(b"fixture")
        with streamcore.connect() as db:
            media_id=db.execute("INSERT INTO media(file,name,bytes,duration,created,kind) VALUES(?,?,?,?,?,?)",(file,file,7,0,1,"image")).lastrowid
        try:
            assert c.post(root,headers=h,json=draft(file="missing.png")).status_code==422
            payload=draft(file=file)
            payload["scene"]["layers"][0].update(brightness=135,contrast=120,saturation=0,flip_h=True,flip_v=True,rotation=270,crop_left=15,crop_bottom=20)
            created=c.post(root,headers=h,json=payload)
            assert created.status_code==201
            scene_id=created.json()["id"]
            stored=c.get(root+"/"+scene_id).json()["scene"]["layers"][0]
            assert stored["locked"] is True and stored["visible"] is False
            assert stored["brightness"]==135 and stored["contrast"]==120 and stored["saturation"]==0
            assert stored["flip_h"] is True and stored["flip_v"] is True
            assert stored["rotation"]==270 and stored["crop_left"]==15 and stored["crop_bottom"]==20
            assert c.delete("/api/media/"+str(media_id),headers=h).status_code==409
            assert c.delete("/api/channels/librarymedia",headers=h).status_code==200
            assert c.delete("/api/media/"+str(media_id),headers=h).status_code==200
        finally:
            c.delete("/api/channels/librarymedia",headers=h)
            with streamcore.connect() as db: db.execute("DELETE FROM media WHERE file=?",(file,))
            (streamcore.MEDIA/file).unlink(missing_ok=True)

def test_scene_library_bounds_names_documents_and_list():
    with TestClient(streamcore.app) as c:
        h=sign_in(c)
        assert c.post("/api/channels",headers=h,json={"id":"librarycap","name":"Library capacity"}).status_code==200
        root="/api/channels/librarycap/scene/library"
        try:
            assert c.get(root).json()=={"scenes":[]}
            assert c.post(root,headers=h,json=draft("   ")).status_code==422
            assert c.post(root,headers=h,json=draft("bad\nname")).status_code==422
            assert c.post(root,headers=h,json=draft(" Intro ")).status_code==201
            assert c.post(root,headers=h,json=draft("intro")).status_code==409
            for n in range(31):
                assert c.post(root,headers=h,json=draft(f"Scene {n}")).status_code==201
            assert c.post(root,headers=h,json=draft("Overflow")).status_code==409
            items=c.get(root).json()["scenes"]
            assert len(items)==32 and all("scene" not in item for item in items)
        finally:
            c.delete("/api/channels/librarycap",headers=h)
