import sqlite3
from pathlib import Path
from scene import init_scene_db,save_scene,scene_for,is_scene_media_used

def test_music_roundtrip_and_legacy_save(tmp_path):
    def connect():
        db=sqlite3.connect(tmp_path/"music.sqlite")
        db.row_factory=sqlite3.Row
        return db
    with connect() as db:
        db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
        db.execute("CREATE TABLE media(file TEXT PRIMARY KEY,kind TEXT)")
        db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
        db.execute("INSERT INTO media VALUES('tone.mp3','audio')")
    init_scene_db(connect)
    assert scene_for(connect,'main')["music"]=={"file":None,"enabled":True,"gain_db":0}
    music={"file":"tone.mp3","enabled":True,"gain_db":-9}
    save_scene(connect,'main',None,[],[],music=music)
    assert scene_for(connect,'main')["music"]==music
    save_scene(connect,'main',None,[],[])  # old callers do not clear audio selection
    assert scene_for(connect,'main')["music"]==music
    assert is_scene_media_used(connect,"tone.mp3")
