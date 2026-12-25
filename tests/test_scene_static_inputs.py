"""One decode for static overlays; exact repeated frame and timing parity."""
import json
import sqlite3
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
from scene import init_scene_db, save_scene, scene_command, scene_snapshot_command


class StaticInputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with self.connect() as db:
            db.execute("CREATE TABLE channels (id TEXT PRIMARY KEY,mode TEXT,file TEXT,desired INTEGER)")
            db.execute("INSERT INTO channels VALUES('main','test',NULL,0)")
            db.execute("CREATE TABLE media (file TEXT PRIMARY KEY,kind TEXT)")
            for name in ("logo.png", "photo.jpg"):
                db.execute("INSERT INTO media VALUES(?,'image')", (name,))
        img = Image.new("RGBA", (160, 100), (20, 80, 160, 160))
        ImageDraw.Draw(img).rectangle((20, 20, 80, 80), fill=(0, 255, 0, 255))
        img.save(self.root / "logo.png")
        img.convert("RGB").save(self.root / "photo.jpg")
        init_scene_db(self.connect)

    def connect(self):
        db = sqlite3.connect(self.root / "db.sqlite")
        db.row_factory = sqlite3.Row
        return db

    def layers(self, effect="none"):
        return [
            SimpleNamespace(layer_id="layer_logo", media_file="logo.png", x=10,y=8,w=50,h=50,
                fit="contain",opacity=80,effect=effect,start_sec=.2,duration_sec=.8,repeat_sec=1,
                key_enabled=True,key_color="#00ff00",key_similarity=10,key_blend=5),
            SimpleNamespace(layer_id="layer_photo", media_file="photo.jpg", x=50,y=10,w=45,h=55,
                fit="cover",opacity=75,effect="slide-left",start_sec=.1,duration_sec=.8,repeat_sec=1),
        ]

    def texts(self, effect="blink"):
        return [SimpleNamespace(layer_id="text_caption", text="سلام StreamCore",
            x=10,y=60,w=80,h=35,font_size=17,color="#ffffff",background="transparent",
            align="center",outline=1,opacity=90,effect=effect,start_sec=.2,duration_sec=.8,repeat_sec=1)]

    def command(self, effect="none", text_effect="blink", profile="server"):
        save_scene(self.connect,"main",None,self.layers(effect),self.texts(text_effect),output_profile=profile)
        # Small actual frames for a broad, deterministic multi-frame regression.
        # Public resolution presets remain unchanged and are covered separately.
        with patch("scene.canvas_size",return_value=(320,180)):
            return scene_command(self.connect,"main",None,self.root,str(self.root/"result.flv"),
                                 self.root/"text-cache")

    def test_only_time_varying_alpha_keeps_loop(self):
        command = self.command()
        self.assertNotIn("-loop",command)
        command = self.command("fade","fade")
        self.assertEqual(command.count("-loop"),2)
        self.assertIn("fade=t=in",command[command.index("-filter_complex")+1])

    @staticmethod
    def hashes(command, frames):
        prefix=command[:command.index("-map")]
        prefix=[x for x in prefix if x!="-re"]
        p=subprocess.run(prefix+["-map","[vout]","-frames:v",str(frames),
                                 "-threads","2","-f","framemd5","-"],
                         capture_output=True,check=True,timeout=45)
        return [line for line in p.stdout.splitlines() if line and not line.startswith(b"#")]

    def test_actual_hashes_match_looped_reference_at_all_frame_rates(self):
        for profile, fps in [("server",25),("balanced",20),("economy",15)]:
            with self.subTest(profile=profile):
                command = self.command(profile=profile)
                reference = list(command)
                # Restore precisely the old looped image inputs; graph unchanged.
                for path in (str(self.root/"logo.png"), str(self.root/"photo.jpg"),
                             str(self.root/"text-cache"/"main_text_caption.png")):
                    idx=reference.index(path)
                    reference[idx-3:idx-3]=["-loop","1"]
                actual = self.hashes(command, 2*fps)
                expected = self.hashes(reference,2*fps)
                self.assertEqual(len(expected),2*fps)
                self.assertEqual(actual,expected)

    def test_actual_h264_aac_mixed_with_live_video_and_audio(self):
        with self.connect() as db:
            for filename in ("base.mp4","clip.mp4"):
                db.execute("INSERT INTO media VALUES(?,'video')", (filename,))
        for name, hz in (("base.mp4",440),("clip.mp4",660)):
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=160x90:r=25",
                            "-f","lavfi","-i",f"sine=frequency={hz}:sample_rate=48000",
                            "-t","1","-c:v","libx264","-threads","1","-c:a","aac",
                            str(self.root/name)],check=True,timeout=20)
        video=SimpleNamespace(layer_id="layer_video",media_file="clip.mp4",x=65,y=50,w=30,h=40,
            fit="contain",opacity=85,effect="none",audio_enabled=True,audio_gain_db=-5)
        # Image is ordered before the audio-enabled overlay; input indices
        # remain stable even after that image reaches EOF.
        save_scene(self.connect,"main","base.mp4",self.layers()+[video],self.texts(),audio_base_gain_db=-8)
        output=str(self.root/"mixed.flv")
        with patch("scene.canvas_size",return_value=(320,180)):
            command=scene_command(self.connect,"main","base.mp4",self.root,output,self.root/"text-cache")
        self.assertEqual(command.count("-stream_loop"),2)
        self.assertNotIn("-loop",command)
        self.assertIn("amix=inputs=2"," ".join(command))
        # Keep actual realtime pacing for the live input path.
        subprocess.run(command[:-1]+["-t","2",output],capture_output=True,check=True,timeout=40)
        info=json.loads(subprocess.check_output(["ffprobe","-v","error","-count_frames",
            "-show_entries","stream=codec_name,nb_read_frames,width,height","-of","json",output]))
        video_stream,audio=info["streams"]
        self.assertEqual((video_stream["codec_name"],video_stream["width"],video_stream["height"]),("h264",320,180))
        self.assertEqual(int(video_stream["nb_read_frames"]),50)
        self.assertEqual(audio["codec_name"],"aac")
        self.assertGreater(int(audio["nb_read_frames"]),70)

    def test_first_frame_and_mixed_fade_are_rendered(self):
        command=self.command("fade","blink")
        self.assertEqual(command.count("-loop"),1)
        result=subprocess.run(scene_snapshot_command(command),capture_output=True,check=True,timeout=30)
        self.assertTrue(result.stdout.startswith(b"\xff\xd8"))
        self.assertEqual(len(self.hashes(command,30)),30)


if __name__=="__main__":
    unittest.main()
