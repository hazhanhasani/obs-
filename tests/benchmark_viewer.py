"""Reproducible CPU-only authorization hot-path microbenchmark (not VPS load)."""
import sqlite3,tempfile,time,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
import viewer
with tempfile.TemporaryDirectory() as root:
    def connect():
        db=sqlite3.connect(Path(root)/"bench.db")
        db.row_factory=sqlite3.Row
        return db
    with connect() as db:
        db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO channels VALUES(?)",[(f"ch{i}",) for i in range(8)])
        viewer.init(db)
    v=viewer.Viewer(connect,"fixture"*8);v.refresh();v.set_private("ch1",True)
    token=v.invite("ch1",3600)["token"];cookie=v.admit("ch1",token)
    def no_db(): raise RuntimeError("Hot-path database access")
    v.connect=no_db
    for name,channel,auth in [("public","ch0",None),("private","ch1",cookie)]:
        n=100000
        start=time.perf_counter()
        for i in range(n):
            assert v.allow("/live/"+channel+"/segment.mp4","GET",False,auth)
        print(f"{name}: {n} decisions, {(time.perf_counter()-start)*1e6/n:.2f} us/decision (Python only)")
