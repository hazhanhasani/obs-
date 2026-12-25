import sqlite3,tempfile,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"dashboard"))
import viewer


class ViewerTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file=Path(self.temp.name)/"db"
        self.now=1000
        with self.connect() as db:
            db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO channels VALUES('main'),('other')")
            viewer.init(db)
        self.v=viewer.Viewer(self.connect,"test-secret"*6,clock=lambda:self.now)
        self.v.refresh()

    def connect(self):
        db=sqlite3.connect(self.file)
        db.row_factory=sqlite3.Row
        return db

    def test_public_and_path_validation(self):
        self.assertTrue(self.v.allow("/live/main/index.m3u8","GET",False,None))
        self.assertTrue(self.v.allow("/live/main/part1.mp4?_HLS_msn=3","GET",False,None))
        for uri in ("/live/main/../other/index.m3u8","/live/main/%2e%2e",
                    "/live/main%2fother/index.m3u8","/live/ingest/main/index.m3u8",
                    "/live/other\\main/index.m3u8","/live//main/index.m3u8",
                    "/live/nope/index.m3u8","/live/main/.","/live/main/.."):
            self.assertFalse(self.v.allow(uri,"GET",True,None),uri)
        self.assertFalse(self.v.allow("/live/main/index.m3u8","POST",True,None))
        self.assertEqual(self.v.metrics("main")["allowed"],2)
        self.assertEqual(self.v.metrics("main")["segments"],1)
        self.now+=61
        self.assertEqual(self.v.metrics("main")["allowed"],0)

    def test_private_expiry_revoke_and_scope(self):
        self.v.set_private("main",True)
        self.v.set_private("other",True)
        grant=self.v.invite("main",3600)
        token=grant["token"]
        self.assertNotIn(token,str(self.v.info("main")))
        with self.connect() as db:
            self.assertNotIn(token,str([tuple(r) for r in db.execute("SELECT * FROM viewer_invites")]))
        self.assertFalse(self.v.allow("/live/main/index.m3u8","GET",False,None))
        self.assertTrue(self.v.allow("/live/main/index.m3u8","GET",True,None))
        cookie=self.v.admit("main",token)
        self.assertTrue(self.v.allow("/live/main/segment1.mp4","GET",False,cookie))
        self.assertFalse(self.v.allow("/live/other/index.m3u8","GET",False,cookie))
        self.assertFalse(self.v.allow("/live/main/index.m3u8","GET",False,cookie+"x"))
        with self.assertRaises(PermissionError): self.v.admit("other",token)
        with self.assertRaises(PermissionError): self.v.admit("main","bad")
        self.v.revoke("main",grant["id"])
        self.assertFalse(self.v.allow("/live/main/index.m3u8","GET",False,cookie))
        fresh=self.v.invite("main",3600)
        cookie=self.v.admit("main",fresh["token"])
        self.now+=3601
        self.assertFalse(self.v.allow("/live/main/index.m3u8","GET",False,cookie))

    def test_persistence_and_policy_reset(self):
        self.v.set_private("main",True)
        invite=self.v.invite("main",3600)
        cookie=self.v.admit("main",invite["token"])
        new=viewer.Viewer(self.connect,"test-secret"*6,clock=lambda:self.now)
        new.refresh()
        self.assertTrue(new.allow("/live/main/index.m3u8","GET",False,cookie))
        new.set_private("main",False)
        new.set_private("main",True)
        self.assertFalse(new.allow("/live/main/index.m3u8","GET",False,cookie))
        self.assertEqual(new.info("main")["invites"],[])

    def test_maximum_and_no_db_on_playback(self):
        self.v.set_private("main",True)
        for _ in range(viewer.MAX_INVITES): self.v.invite("main",3600)
        with self.assertRaises(ValueError): self.v.invite("main",3600)
        self.v.connect=lambda: self.fail("per-segment database read")
        for _ in range(10): self.assertTrue(self.v.allow("/live/main/index.m3u8","GET",True,None))
