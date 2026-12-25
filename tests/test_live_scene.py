import io
import struct
import sys
import pathlib
import pytest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'dashboard'))
from live_scene import FLVTag, FLV_HEADER, read_tags, ProgramError, avc_config_length, aac_stereo_48k, is_idr

def video(pts=0, nal=b'\x65\x01', frame=0x17):
    return FLVTag(9,pts,bytes([frame,1,0,0,0])+len(nal).to_bytes(4,'big')+nal)
def test_flv_tag_roundtrip_and_timestamp_offset():
    t=video(0x12345678)
    data=FLV_HEADER+t.encode(99)
    result=list(read_tags(io.BytesIO(data)))
    assert len(result)==1
    assert result[0].kind==9 and result[0].timestamp==0x12345678+99 and result[0].body==t.body
def test_flv_malformed_and_bounds():
    data=FLV_HEADER+video().encode()
    with pytest.raises(ProgramError): list(read_tags(io.BytesIO(data[:-1])))
    with pytest.raises(ProgramError): list(read_tags(io.BytesIO(b'not an flv file')))
    with pytest.raises(ProgramError): FLVTag(9,0xFFFFFFFF,b'').encode(1)
def test_actual_idr_requires_valid_nal():
    assert is_idr(video(),4)
    assert not is_idr(video(nal=b'\x41\x01'),4)
    assert not is_idr(video(frame=0x27),4)
    bad=FLVTag(9,0,b'\x17\x01\x00\x00\x00\x00\x00\x00\x08\x65')
    assert not is_idr(bad,4)
def test_codec_configuration_validation():
    # AVCDecoderConfigurationRecord with one SPS and one PPS.
    config=FLVTag(9,0,bytes.fromhex('17000000000142001effe100046742001e0100026801'))
    assert avc_config_length(config)==4
    assert aac_stereo_48k(FLVTag(8,0,bytes.fromhex('af001190')))
    assert not aac_stereo_48k(FLVTag(8,0,bytes.fromhex('af001210'))) # 44.1kHz
    assert not aac_stereo_48k(FLVTag(8,0,bytes.fromhex('af001188'))) # mono

def test_buffer_bound_and_backpressure():
    from live_scene import TagBuffer,MAX_BUFFER,MAX_TAG
    import threading,time
    b=TagBuffer()
    tag=FLVTag(9,0,b'X'*(MAX_TAG-15))
    for _ in range(MAX_BUFFER//MAX_TAG):assert b.put(tag)
    assert b.bytes==MAX_BUFFER
    result=[]
    th=threading.Thread(target=lambda:result.append(b.put(tag)))
    th.start();time.sleep(.03)
    assert th.is_alive()
    b.get(.1);th.join(1);assert result==[True]
    b.close();assert b.put(tag) is False

def test_real_renderer_stage_expiry_and_rollback():
    import shutil,time,subprocess
    from live_scene import LiveSceneProgram
    if not shutil.which("ffmpeg"):pytest.skip("FFmpeg missing")
    ff=["ffmpeg","-nostdin","-hide_banner","-loglevel","error"]
    def argv(color,size="160x90",channels="2"):
        return ff+["-re","-f","lavfi","-i",f"color={color}:s={size}:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:v","libx264","-threads","1","-preset","ultrafast","-tune","zerolatency","-pix_fmt","yuv420p","-g","50","-c:a","aac","-ac",channels,"-ar","48000","-f","flv","-flvflags","no_duration_filesize","-flush_packets","1","pipe:1"]
    p=LiveSceneProgram(argv("red"),ff+["-f","flv","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c","copy","-f","null","-"])
    original=p.active
    try:
        with pytest.raises(ProgramError):p.prepare(argv("green","320x180"))
        assert p.active is original and p.stage is None and original.process.poll() is None
        with pytest.raises(ProgramError):p.prepare(argv("green",channels="1"))
        assert p.active is original and p.stage is None and original.process.poll() is None
        assert set(p.resource_pids())=={p.egress.pid,original.process.pid}
        stage=p.prepare(argv("blue"))
        assert set(p.resource_pids())=={p.egress.pid,original.process.pid,stage.renderer.process.pid}
        with pytest.raises(ProgramError):p.prepare(argv("red"))
        assert stage.completed.wait(4) and stage.cancelled
        with pytest.raises(ProgramError):p.activate(stage)
        assert p.active is original and p.stage is None and not p.closed.is_set()
        assert stage.renderer.process.poll() is not None
        good=p.prepare(argv("blue"));p.activate(good)
        assert p.active is good.renderer and good.accepted and not p.closed.is_set()
    finally:p.close()
    assert p.egress.poll() is not None and original.process.poll() is not None and p.active.process.poll() is not None
    assert p.resource_pids()==()

def test_candidate_timeout_does_not_stop_program(monkeypatch):
    import shutil, sys
    from live_scene import LiveSceneProgram,Renderer
    if not shutil.which("ffmpeg"):pytest.skip("FFmpeg missing")
    ff=["ffmpeg","-nostdin","-hide_banner","-loglevel","error"]
    source=ff+["-re","-f","lavfi","-i","color=red:s=160x90:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:v","libx264","-threads","1","-preset","ultrafast","-tune","zerolatency","-pix_fmt","yuv420p","-g","50","-c:a","aac","-ac","2","-ar","48000","-f","flv","-flvflags","no_duration_filesize","pipe:1"]
    p=LiveSceneProgram(source,ff+["-f","flv","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c","copy","-f","null","-"])
    active=p.active;original_prepare=Renderer.prepare;cleaned=[]
    def fast_timeout(self):return original_prepare(self,timeout=.25)
    monkeypatch.setattr(Renderer,"prepare",fast_timeout)
    try:
        fake=[sys.executable,"-u","-c","import time,sys;sys.stdout.buffer.write("+repr(FLV_HEADER)+");sys.stdout.flush();time.sleep(10)","pipe:1"]
        with pytest.raises(ProgramError):p.prepare(fake,cleanup=lambda:cleaned.append("timeout"))
        assert cleaned==["timeout"] and p.stage is None
        with pytest.raises(OSError):p.prepare(["/nonexistent-test-ffmpeg","pipe:1"],cleanup=lambda:cleaned.append("spawn"))
        assert cleaned==["timeout","spawn"]
        assert active is p.active and active.process.poll() is None and p.egress.poll() is None and not p.closed.is_set()
    finally:p.close()


def test_partial_cut_reports_program_failure_and_reaps(monkeypatch):
    import shutil
    from live_scene import LiveSceneProgram, ProgramOutputError
    if not shutil.which("ffmpeg"):pytest.skip("FFmpeg missing")
    ff=["ffmpeg","-nostdin","-hide_banner","-loglevel","error"]
    def source(color):
        return ff+["-re","-f","lavfi","-i",f"color={color}:s=160x90:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:v","libx264","-threads","1","-preset","ultrafast","-tune","zerolatency","-pix_fmt","yuv420p","-g","50","-c:a","aac","-ac","2","-ar","48000","-f","flv","-flvflags","no_duration_filesize","pipe:1"]
    p=LiveSceneProgram(source("red"),ff+["-f","flv","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c","copy","-f","null","-"])
    orig=p.active;candidate=p.prepare(source("blue"));send=p._send
    def interrupted(tag,deadline=None):
        if candidate.cut_started:
            raise ProgramError("synthetic write failure")
        return send(tag,deadline)
    monkeypatch.setattr(p,"_send",interrupted)
    try:
        with pytest.raises(ProgramOutputError):p.activate(candidate)
        assert p.closed.is_set() and p.failure=="ProgramOutputError" and not candidate.accepted
    finally:p.close()
    assert p.resource_pids()==() and orig.process.poll() is not None and candidate.renderer.process.poll() is not None


def test_close_waits_for_asynchronous_retiring_renderer(monkeypatch):
    """Deterministically pause an actual retiring FFmpeg before process kill.

    LiveSceneProgram.close must not report completion while old FFmpeg is alive.
    This is the race from release validation, independent of OS scheduling.
    """
    import shutil
    import threading
    import live_scene
    from live_scene import LiveSceneProgram
    if not shutil.which("ffmpeg"):pytest.skip("FFmpeg missing")
    ff=["ffmpeg","-nostdin","-hide_banner","-loglevel","error"]
    def source(color):
        return ff+["-re","-f","lavfi","-i",f"color={color}:s=160x90:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-c:v","libx264","-threads","1","-preset","ultrafast","-tune","zerolatency","-pix_fmt","yuv420p","-g","50","-c:a","aac","-ac","2","-ar","48000","-f","flv","-flvflags","no_duration_filesize","-flush_packets","1","pipe:1"]
    p=LiveSceneProgram(source("red"),ff+["-f","flv","-i","pipe:0","-map","0:v:0","-map","0:a:0","-c","copy","-f","null","-"])
    original=p.active
    entered=threading.Event();release=threading.Event();finished=threading.Event()
    kill=live_scene._kill;errors=[];closer=None
    def paused_kill(proc):
        if proc is original.process:
            entered.set()
            if not release.wait(15):raise RuntimeError("test gate timed out")
        return kill(proc)
    monkeypatch.setattr(live_scene,"_kill",paused_kill)
    def close():
        try:p.close()
        except BaseException as exc:errors.append(exc)
        finally:finished.set()
    try:
        stage=p.prepare(source("blue"));p.activate(stage)
        assert entered.wait(5)
        assert original.process.poll() is None
        closer=threading.Thread(target=close);closer.start()
        assert not finished.wait(3), "close returned before retiring FFmpeg was reaped"
    finally:
        release.set()
        if closer:closer.join(10)
        p.close()
    assert not errors and finished.is_set() and original.process.poll() is not None
    assert p.active.process.poll() is not None and p.egress.poll() is not None
    assert p.resource_pids()==()
