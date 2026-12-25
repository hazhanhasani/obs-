"""Isolated tests: no Telegram token, network, or real user files."""
import io
import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from dashboard.telegram_ingest import (TelegramImporter, TelegramAPI, ImportRejected,
                                       Retryable, MAX_DOWNLOAD_BYTES)

TOKEN = "123456:" + "a" * 35
OWNER = 314159

def update(uid=1, owner=OWNER, chat="private", item=None):
    return {"update_id": uid, "message": {"from":{"id":owner,"is_bot":False},
            "chat":{"id":owner if chat=="private" else -99,"type":chat},
            **(item or {"audio":{"file_id":"abc","file_name":"test.mp3","file_size":4}})}}

class FakeAPI:
    def __init__(self, updates=None):
        self.updates = updates or []
        self.downloads = []
        self.replies = []
        self.calls = []
    def call(self, method, **kwargs):
        self.calls.append((method,kwargs))
        if method=="getUpdates": return self.updates
        if method=="getFile": return {"file_path":"music/song.mp3", "file_size":4}
        if method=="sendMessage": self.replies.append(kwargs); return {}
        raise AssertionError(method)
    def download(self, path, destination, expected_size=None):
        self.downloads.append(path)
        destination.write(b"test")
        return 4

class IngestionTests(unittest.TestCase):
    def setUp(self):
        self.t = TemporaryDirectory()
        self.root=Path(self.t.name)
        self.saved=[]
        self.api=FakeAPI()
    def tearDown(self): self.t.cleanup()
    def importer(self, callback=None):
        return TelegramImporter(TOKEN, OWNER, self.root/"staging", self.root/"state.json",
            callback or (lambda p,n,k,s: self.saved.append((p.read_bytes(),n,k,s))),
            api=self.api)
    def test_authorized_audio_persists_dedup_offset_and_cleans_temp(self):
        self.api.updates=[update(uid=2),update(uid=2),update(uid=3,owner=17)]
        self.assertEqual(self.importer().poll_once(), 2)
        self.assertEqual(self.saved,[(b"test","test.mp3","audio","telegram:123456:2")])
        self.assertEqual(len(self.api.replies),1)
        self.assertEqual(list((self.root/"staging").iterdir()),[])
        self.assertEqual(self.importer().poll_once(),0)
        self.assertEqual(self.api.calls[-1][1]["offset"],4)
    def test_private_owner_only(self):
        self.api.updates=[update(owner=17), update(uid=2,chat="group")]
        self.importer().poll_once()
        self.assertEqual(self.api.downloads,[])
        self.assertEqual(self.api.replies,[])
    def test_reject_large_dangerous_and_url_before_download(self):
        self.api.updates=[
            update(item={"document":{"file_id":"a","file_name":"danger.exe","file_size":4}}),
            update(uid=2,item={"audio":{"file_id":"b","file_name":"ok.mp3","file_size":MAX_DOWNLOAD_BYTES+1}}),
            update(uid=3,item={"text":"https://example.com/thing"})]
        self.importer().poll_once()
        self.assertEqual(self.saved,[])
        self.assertEqual(self.api.downloads,[])
    def test_photos_voice_video_documents_dispatch_inert_kinds(self):
        self.api.updates=[
           update(item={"photo":[{"file_id":"s","width":4,"height":4},{"file_id":"l","width":8,"height":8}]}),
           update(uid=2,item={"voice":{"file_id":"v","mime_type":"audio/ogg"}}),
           update(uid=3,item={"video":{"file_id":"v","file_name":"movie.mp4"}}),
           update(uid=4,item={"document":{"file_id":"d","file_name":"report.pdf"}})]
        self.importer().poll_once()
        self.assertEqual([x[2] for x in self.saved],["image","audio","video","document"])
        self.assertTrue(self.saved[0][1].endswith(".jpg"))
        self.assertTrue(self.saved[1][1].endswith(".ogg"))
        self.assertEqual([k["file_id"] for m,k in self.api.calls if m=="getFile"],["l","v","v","d"])
    def test_transient_error_retries_same_source_id_and_does_not_skip(self):
        self.api.updates=[update(uid=8),update(uid=9)]
        ids=[]
        def cb(p,n,k,s):
            ids.append(s)
            if len(ids)==1: raise Retryable("temporary")
        with self.assertRaises(Retryable): self.importer(cb).poll_once()
        self.assertEqual(list((self.root/"staging").iterdir()),[])
        self.importer(cb).poll_once()
        self.assertEqual(ids,["telegram:123456:8","telegram:123456:8","telegram:123456:9"])
    def test_content_rejection_advances_without_reuse(self):
        self.api.updates=[update()]
        def cb(*a): raise ImportRejected("invalid data")
        self.importer(cb).poll_once()
        self.assertEqual(self.importer().poll_once(),0)
        self.assertEqual(len(self.api.replies),1)
    def test_missing_filename_uses_known_mime_but_unknown_is_rejected(self):
        self.api.updates=[
            update(item={"audio":{"file_id":"x","mime_type":"audio/mp4"}}),
            update(uid=2,item={"audio":{"file_id":"x","mime_type":"application/octet-stream"}})]
        self.importer().poll_once()
        self.assertEqual(len(self.saved),1)
        self.assertTrue(self.saved[0][1].endswith(".m4a"))
    def test_invalid_unicode_filename_fails_closed(self):
        self.api.updates=[update(item={"document":{"file_id":"a","file_name":"evil\ud800.pdf"}})]
        self.importer().poll_once()
        self.assertEqual(self.api.downloads,[])
    def test_unsupported_evil_name(self):
        self.api.updates=[update(item={"document":{"file_id":"a","file_name":"../../bad.pdf"}})]
        self.importer().poll_once()
        self.assertEqual(self.api.downloads,[])

class Response(io.BytesIO):
    def __init__(self,b,headers=None):
        super().__init__(b)
        self.headers=headers or {}
    def geturl(self): return self.url

class HTTPTests(unittest.TestCase):
    def test_fixed_host_path_and_no_redirect_handler(self):
        a=TelegramAPI(TOKEN)
        for invalid in ("../x","a/../x","//evil.org/x","https://evil.org/x","a/%2f","a/x?y=z","a\\x"):
            with self.subTest(path=invalid), self.assertRaises(ImportRejected):
                a.download(invalid,io.BytesIO())
        with self.assertRaises(ImportRejected): a.call("deleteWebhook")
    def test_bounded_download_stream_and_length(self):
        a=TelegramAPI(TOKEN, max_bytes=8)
        class Opener:
            def __init__(self,response): self.response=response
            def open(self,req,timeout):
                assert req.full_url.startswith("https://api.telegram.org/file/bot")
                self.response.url=req.full_url
                return self.response
        a._opener=Opener(Response(b"abcdefgh",{"Content-Length":"8"}))
        out=io.BytesIO()
        self.assertEqual(a.download("photos/a.jpg",out,8),8)
        self.assertEqual(out.getvalue(),b"abcdefgh")
        a._opener=Opener(Response(b"abcdefghi"))
        with self.assertRaises(ImportRejected): a.download("a",io.BytesIO())
        a._opener=Opener(Response(b"abc",{"Content-Length":"4"}))
        with self.assertRaises(Retryable): a.download("a",io.BytesIO())
    def test_incomplete_http_read_is_retryable(self):
        a=TelegramAPI(TOKEN)
        class IncompleteResponse(Response):
            def read(self,*args): raise http.client.IncompleteRead(b"partial")
            def read1(self,*args): return self.read(*args)
        class Opener:
            def open(self,req,timeout):
                response=IncompleteResponse(b"")
                response.url=req.full_url
                return response
        a._opener=Opener()
        with self.assertRaises(Retryable): a.download("a",io.BytesIO())
        with self.assertRaises(Retryable): a.call("getUpdates",timeout=1)
    def test_unexpected_redirect_response_is_rejected(self):
        a=TelegramAPI(TOKEN)
        class Opener:
            def open(self,req,timeout):
                r=Response(b"")
                r.url="https://example.org/private"
                return r
        a._opener=Opener()
        with self.assertRaises(ImportRejected): a.download("a",io.BytesIO())
    def test_errors_never_include_token(self):
        a=TelegramAPI(TOKEN)
        class Opener:
            def open(self,req,timeout): raise HTTPError(req.full_url,503,"bad "+TOKEN,{},None)
        a._opener=Opener()
        with self.assertRaises(Retryable) as ctx: a.call("getUpdates",timeout=1)
        self.assertNotIn(TOKEN,str(ctx.exception))

if __name__=="__main__": unittest.main()
