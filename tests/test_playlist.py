"""Media queue acceptance and real FFmpeg verification (local files only)."""
import subprocess
import unittest
from unittest.mock import patch

from test_dashboard import streamcore
from fastapi.testclient import TestClient


class PlaylistTest(unittest.TestCase):
    def make_video(self, file, color="red", size="160x90"):
        path = streamcore.MEDIA / file
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color={color}:size={size}:rate=25", "-f", "lavfi", "-i",
                        "anullsrc=r=48000:cl=stereo", "-t", "0.8",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        str(path)], check=True, timeout=15)
        with streamcore.connect() as db:
            return db.execute("INSERT INTO media(file,name,bytes,duration,created,kind) VALUES(?,?,?,?,?,?)",
                              (file,file,path.stat().st_size,0.8,0,"video")).lastrowid

    def test_queue_api_and_repeatable_stream_copy(self):
        with TestClient(streamcore.app) as client:
            response = client.post("/api/login", json={"username":streamcore.USERNAME,"password":streamcore.PASSWORD})
            headers={"X-CSRF-Token":response.json()["csrf"]}
            self.assertEqual(client.post("/api/channels", headers=headers,json={"id":"queue", "name":"Queue"}).status_code,200)
            first="a"*32+".mp4"; second="b"*32+".mp4"; incompatible="c"*32+".mp4"
            media_id=self.make_video(first); self.make_video(second,"blue"); self.make_video(incompatible,size="320x180")
            url="/api/channels/queue/configure"
            body={"mode":"playlist","playlist":[first,second,first]}
            self.assertEqual(client.post(url,json=body).status_code,403)
            res=client.post(url,headers=headers,json=body)
            self.assertEqual(res.status_code,200,res.text)
            row=next(c for c in client.get("/api/overview").json()["channels"] if c["id"]=="queue")
            self.assertEqual(row["playlist"],[first,second,first])
            self.assertEqual(row["mode"],"playlist")
            self.assertFalse(row["desired"])
            self.assertEqual(client.delete(f"/api/media/{media_id}",headers=headers).status_code,409)
            for bad in [[],[first,incompatible],[first,"../evil.mp4"],[first]*33]:
                with patch.object(streamcore.controller,"stop") as stop:
                    self.assertEqual(client.post(url,headers=headers,json={"mode":"playlist","playlist":bad}).status_code,422)
                    stop.assert_not_called()
            self.assertEqual(next(c for c in client.get("/api/overview").json()["channels"] if c["id"]=="queue")["playlist"],body["playlist"])
            cmd=streamcore.controller.command(row)
            self.assertEqual(cmd[cmd.index("-c:v")+1],"copy")
            self.assertEqual(cmd[cmd.index("-stream_loop")+1],"-1")
            # Exercise an entire pass and loop boundary without external RTMP.
            cmd.remove("-re")
            out=streamcore.DATA/"playlist-test.flv"
            subprocess.run([*cmd[:-1],"-t","3.2",str(out)],check=True,timeout=20,capture_output=True)
            data=subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(out)],text=True)
            self.assertGreater(float(data),3)
            # Verify program order at the midpoint of each clip and the second loop.
            for timestamp, dominant in [("0.3",0),("1.2",2),("2.0",0),("2.8",0)]:
                pixel=subprocess.check_output(["ffmpeg","-v","error","-ss",timestamp,"-i",str(out),
                    "-frames:v","1","-vf","scale=1:1","-pix_fmt","rgb24","-f","rawvideo","-"],timeout=10)
                self.assertEqual(len(pixel),3)
                self.assertGreater(pixel[dominant],pixel[2-dominant]+80,(timestamp,pixel))
            self.assertEqual(client.delete("/api/channels/queue",headers=headers).status_code,200)
            self.assertEqual(client.delete(f"/api/media/{media_id}",headers=headers).status_code,200)
            for file in (second,incompatible):
                with streamcore.connect() as db:
                    db.execute("DELETE FROM media WHERE file=?",(file,))
                (streamcore.MEDIA/file).unlink()
