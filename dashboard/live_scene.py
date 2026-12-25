"""Scene-only persistent stream-copy output; no external URL or renderer command generation.

Controller supplies validated FFmpeg argv. A single continuous FLV stream is sent to
one persistent FFmpeg process. Stage a candidate off-air; accept only matching
H.264 AVCDecoderConfigurationRecord and 48kHz stereo AAC configuration plus IDR.
No arbitrary codecs, filters or external commands are accepted from the media.
"""
from __future__ import annotations
import collections
import os
import select
import signal
import subprocess
import threading
import time

FLV_HEADER = b"FLV\x01\x05\x00\x00\x00\x09\x00\x00\x00\x00"
MAX_TAG = 2 * 1024 * 1024
MAX_BUFFER = 8 * 1024 * 1024
MAX_TAG_COUNT = 128
READY_TIMEOUT = 8.0
STAGE_LIFETIME = 2.0
IO_TIMEOUT = 4.0

class ProgramError(RuntimeError):
    """Safe diagnostic without paths, stream keys or subprocess output."""

class ProgramOutputError(ProgramError):
    """Cutover began, so caller must treat output as failed and recover."""

class FLVTag:
    __slots__ = ("kind","timestamp","body")
    def __init__(self,kind,timestamp,body):
        self.kind=kind; self.timestamp=timestamp; self.body=body
    def encode(self,offset=0):
        ts=self.timestamp+offset
        if not 0 <= ts <= 0xFFFFFFFF or len(self.body)>MAX_TAG:
            raise ProgramError("FLV timestamp or tag size out of range")
        return bytes([self.kind])+len(self.body).to_bytes(3,"big")+(ts&0xFFFFFF).to_bytes(3,"big")+bytes([ts>>24])+b"\0\0\0"+self.body+(11+len(self.body)).to_bytes(4,"big")

def read_tags(stream):
    if stream.read(13)!=FLV_HEADER:
        raise ProgramError("Expected FLV version 1 containing audio and video")
    while True:
        h=stream.read(11)
        if not h: return
        if len(h)!=11 or h[0] not in (8,9,18) or h[8:]!=b"\0\0\0":
            raise ProgramError("Invalid FLV tag")
        n=int.from_bytes(h[1:4],"big")
        if not 0<n<=MAX_TAG:
            raise ProgramError("FLV tag exceeds size budget")
        body=stream.read(n);prev=stream.read(4)
        if len(body)!=n or len(prev)!=4 or int.from_bytes(prev,"big")!=n+11:
            raise ProgramError("Truncated FLV tag")
        ts=int.from_bytes(h[4:7],"big")+(h[7]<<24)
        yield FLVTag(h[0],ts,body)

def avc_config_length(tag):
    b=tag.body
    # FLV video header + AVC packet type/configuration record.
    if tag.kind!=9 or len(b)<13 or b[:5]!=b"\x17\0\0\0\0" or b[5]!=1:
        raise ProgramError("Unsupported AVC configuration")
    length=(b[9]&3)+1
    if length not in (1,2,4):raise ProgramError("Invalid AVC length size")
    pos=11
    for count in [b[10]&31]:
        if count<1:raise ProgramError("Missing AVC SPS")
        for _ in range(count):
            n=int.from_bytes(b[pos:pos+2],"big");pos+=2
            if n<2 or pos+n>len(b) or b[pos]&31!=7:raise ProgramError("Invalid AVC SPS")
            pos+=n
    if pos>=len(b):raise ProgramError("Missing AVC PPS")
    count=b[pos];pos+=1
    if not count:raise ProgramError("Missing AVC PPS")
    for _ in range(count):
        n=int.from_bytes(b[pos:pos+2],"big");pos+=2
        if n<1 or pos+n>len(b) or b[pos]&31!=8:raise ProgramError("Invalid AVC PPS")
        pos+=n
    return length

def aac_stereo_48k(tag):
    b=tag.body
    if tag.kind!=8 or len(b)<4 or b[:2]!=b"\xaf\0":return False
    asc=int.from_bytes(b[2:4],"big")
    return asc>>11==2 and (asc>>7)&15==3 and (asc>>3)&15==2

def is_idr(tag,nal_length):
    b=tag.body
    if tag.kind!=9 or len(b)<5 or b[:2]!=b"\x17\x01":return False
    i=5; found=False
    while i<len(b):
        if i+nal_length>len(b):return False
        n=int.from_bytes(b[i:i+nal_length],"big");i+=nal_length
        if n<1 or i+n>len(b):return False
        if b[i]&31==5:found=True
        i+=n
    return found

def is_media(tag):
    b=tag.body
    return len(b)>=2 and ((tag.kind==9 and b[0]&15==7 and b[1]==1) or (tag.kind==8 and b[0]>>4==10 and b[1]==1))
def is_config(tag):
    b=tag.body
    return len(b)>=2 and b[1]==0 and ((tag.kind==9 and b[0]&15==7) or (tag.kind==8 and b[0]>>4==10))

class TagBuffer:
    def __init__(self):
        self.cv=threading.Condition();self.data=collections.deque();self.bytes=0;self.closed=False
    def put(self,tag):
        size=len(tag.body)+15
        with self.cv:
            while not self.closed and (self.bytes+size>MAX_BUFFER or len(self.data)>=MAX_TAG_COUNT):
                self.cv.wait(.1)
            if self.closed:return False
            self.data.append(tag);self.bytes+=size;self.cv.notify_all();return True
    def get(self,timeout):
        end=time.monotonic()+timeout
        with self.cv:
            while not self.data:
                if self.closed:raise ProgramError("Scene renderer ended")
                delay=end-time.monotonic()
                if delay<=0:raise TimeoutError("No scene data")
                self.cv.wait(delay)
            tag=self.data.popleft();self.bytes-=len(tag.body)+15;self.cv.notify_all()
            return tag
    def close(self):
        with self.cv:self.closed=True;self.cv.notify_all()

def _kill(process):
    if process is None:return
    if process.poll() is None:
        try:os.killpg(process.pid,signal.SIGTERM);process.wait(timeout=2)
        except ProcessLookupError:pass
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=2)
            except ProcessLookupError:pass

class Renderer:
    def __init__(self,argv,stderr=None,cleanup=None):
        # argv is built by scene_command, never derived from parsing media.
        if not argv or argv[-1]!="pipe:1":raise ProgramError("Scene renderer must use local pipe output")
        try:
            self.process=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                stderr=stderr if stderr is not None else subprocess.DEVNULL,start_new_session=True,close_fds=True)
        except BaseException:
            if cleanup is not None:
                try:cleanup()
                except OSError:pass
            raise
        self.buffer=TagBuffer();self.config={};self.key=None;self.ready_at=None;self.prefetch=[]
        self.cleanup=cleanup;self.closed=False;self.nal_length=None
        self.stop_lock=threading.Lock()
        self.reader=threading.Thread(target=self._read,daemon=True,name="scene-renderer")
        self.reader.start()
    def _read(self):
        try:
            for t in read_tags(self.process.stdout):
                if not self.buffer.put(t):break
        except (OSError,ProgramError):pass
        finally:self.buffer.close()
    def prepare(self,timeout=READY_TIMEOUT):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            try:tag=self.buffer.get(max(.01,end-time.monotonic()))
            except TimeoutError:break
            if is_config(tag):
                if tag.kind==9:
                    self.nal_length=avc_config_length(tag)
                elif not aac_stereo_48k(tag):raise ProgramError("AAC must be LC stereo at 48 kHz")
                self.config[tag.kind]=tag
            elif set(self.config)=={8,9} and is_idr(tag,self.nal_length):
                self.key=tag
                have={9:False,8:False}
                total=0;last={9:tag.timestamp}
                while time.monotonic()<end:
                    try:after=self.buffer.get(max(.01,end-time.monotonic()))
                    except TimeoutError:break
                    if is_config(after):
                        if after.body!=self.config[after.kind].body:raise ProgramError("Candidate changed its codec")
                        continue
                    if not is_media(after) or after.timestamp<self.key.timestamp:continue
                    if after.timestamp<=last.get(after.kind,-1):raise ProgramError("Candidate media timestamps are invalid")
                    last[after.kind]=after.timestamp
                    total+=len(after.body)+15
                    if total>MAX_BUFFER//4 or len(self.prefetch)>=MAX_TAG_COUNT:raise ProgramError("Candidate preflight exceeds buffer budget")
                    self.prefetch.append(after);have[after.kind]=True
                    if all(have.values()):
                        self.ready_at=time.monotonic();return
                raise ProgramError("Candidate lacks advancing audio/video after IDR")
        raise ProgramError("Candidate did not provide a valid keyframe in time")
    def compatible(self,other):
        return {k:t.body for k,t in self.config.items()}=={k:t.body for k,t in other.config.items()}
    def stop(self):
        # Retirement and expiry cancellation can run concurrently with the
        # controller's explicit close. A second caller must wait for full
        # process reaping, not merely observe that teardown has started.
        with self.stop_lock:
            if self.closed:return
            self.buffer.close()
            _kill(self.process);self.reader.join(timeout=2)
            if self.process.stdout is not None:self.process.stdout.close()
            if self.cleanup is not None:
                try:self.cleanup()
                except OSError:pass
            self.closed=True

class Stage:
    def __init__(self,renderer):
        self.renderer=renderer;self.completed=threading.Event();self.accepted=False;self.cancelled=False;self.timer=None;self.reaping=False;self.cut_started=False

class LiveSceneProgram:
    """One persistent muxer, one active renderer, at most one staged renderer.

    Caller serializes controller lifecycle. Prepare off-air using candidate scene
    graph and its independent temporary text path. Activate only after successful
    DB validation/transaction. Close explicitly on real channel stop. If activate
    fails before accepted, the old renderer remains active; caller restores DB.
    """
    def __init__(self,renderer_argv,egress_argv,*,stderr=None,cleanup=None,frame_interval_ms=40):
        if not isinstance(frame_interval_ms,int) or not 15<=frame_interval_ms<=100:raise ProgramError("Invalid fixed frame interval")
        self.frame_interval_ms=frame_interval_ms
        self.lock=threading.RLock();self.close_lock=threading.Lock();self.closed=threading.Event();self.active=None
        self.stage=None;self.pending=None;self.failure=None;self.egress=None;self.retiring=None
        self.thread=None;self.offset=0;self.last={};self.last_global=-1
        try:
            self.active=Renderer(renderer_argv,stderr,cleanup)
            self.active.prepare()
            # Command must contain the local FLV pipe input, and remote output
            # must be the caller's trusted existing MediaMTX publishing path.
            if "pipe:0" not in egress_argv:raise ProgramError("Egress must consume local FLV pipe")
            self.egress=subprocess.Popen(egress_argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr if stderr is not None else subprocess.DEVNULL,start_new_session=True,close_fds=True)
            os.set_blocking(self.egress.stdin.fileno(),False)
            self.thread=threading.Thread(target=self._run,daemon=True,name="live-scene-mux")
            self.thread.start()
        except BaseException:
            self.close();raise
    def _write(self,data,deadline=None):
        fd=self.egress.stdin.fileno();view=memoryview(data);deadline=deadline if deadline is not None else time.monotonic()+IO_TIMEOUT
        while view:
            if self.closed.is_set():raise ProgramError("Program stopped")
            delay=deadline-time.monotonic()
            if delay<=0:raise ProgramError("Program egress is blocked")
            _,w,_=select.select([], [fd], [], min(delay,.1))
            if not w:continue
            try:n=os.write(fd,view)
            except BlockingIOError:continue
            if n<=0:raise ProgramError("Program egress closed")
            view=view[n:]
    def _send(self,tag,deadline=None):
        ts=tag.timestamp+self.offset
        if tag.kind in self.last and ts<=self.last[tag.kind]:
            raise ProgramError("Renderer generated non-monotonic timestamps")
        self._write(tag.encode(self.offset),deadline);self.last[tag.kind]=ts
        self.last_global=max(self.last_global,ts)
    def _run(self):
        try:
            self._write(FLV_HEADER)
            for kind in (9,8):self._write(self.active.config[kind].encode())
            self._send(self.active.key)
            for tag in self.active.prefetch:self._send(tag)
            self.active.prefetch.clear()
            # Some encoders emit initial AAC packets before video IDR; omit only
            # packets predating a staged cutover's keyframe.
            min_ts=self.active.key.timestamp
            while not self.closed.is_set():
                old=None
                with self.lock:
                    req=self.pending
                    if req is not None:
                        self.pending=None
                        if req.cancelled or time.monotonic()-req.renderer.ready_at>STAGE_LIFETIME or not self.active.compatible(req.renderer) or req.renderer.process.poll() is not None or req.renderer.buffer.closed:
                            req.cancelled=True;req.completed.set()
                        else:
                            # Preserve a true frame interval at scene boundary; a
                            # one-ms bump could round both frames to the same PTS
                            # in downstream decoders. Caller constrains fps/profile.
                            old=self.active
                            min_ts=req.renderer.key.timestamp
                            self.offset=max(self.last_global+1,self.last.get(9,-1)+self.frame_interval_ms)-min_ts
                            self.active=req.renderer
                            self.retiring=old
                            # After entering the output write, this is an actual
                            # cutover: failures are surfaced as program failure,
                            # not falsely reported as a successful rollback.
                            req.cut_started=True
                            deadline=time.monotonic()+IO_TIMEOUT
                            try:
                                self._send(req.renderer.key,deadline)
                                for tag in req.renderer.prefetch:self._send(tag,deadline)
                                req.renderer.prefetch.clear()
                            except BaseException:
                                # Mark fail-closed before signalling caller: an
                                # incomplete cut cannot be described as preserved.
                                self.failure="ProgramOutputError";self.closed.set()
                                req.completed.set();raise
                            req.accepted=True;req.completed.set()
                    current=self.active
                if old is not None:
                    # Avoid delaying next frame on a child shutdown.
                    threading.Thread(target=self._retire,args=(old,),daemon=True).start()
                try:tag=current.buffer.get(.1)
                except TimeoutError:continue
                if is_config(tag):
                    if tag.body!=current.config[tag.kind].body:raise ProgramError("Unexpected mid-stream codec change")
                    continue
                if not is_media(tag) or tag.timestamp<min_ts:continue
                self._send(tag)
        except (OSError,ValueError,ProgramError) as ex:
            if not self.closed.is_set():self.failure=type(ex).__name__
        finally:
            if self.egress and self.egress.stdin:
                try:self.egress.stdin.close()
                except OSError:pass
            self.closed.set()
            with self.lock:
                if self.pending is not None:self.pending.completed.set()
    def _retire(self,renderer):
        renderer.stop()
        with self.lock:
            if self.retiring is renderer:self.retiring=None
    def prepare(self,argv,*,stderr=None,cleanup=None):
        # Acquire a slot before creating an expensive process. No permanent
        # second renderer; caller must cancel or activate this staged handle.
        with self.lock:
            if self.closed.is_set() or self.stage is not None or self.retiring is not None:raise ProgramError("Program unavailable or candidate already pending")
            renderer=Renderer(argv,stderr,cleanup);stage=Stage(renderer);self.stage=stage
        try:
            renderer.prepare()
            with self.lock:
                if self.closed.is_set() or not self.active.compatible(renderer):raise ProgramError("Candidate codec configuration differs; prior program preserved")
                stage.timer=threading.Timer(STAGE_LIFETIME,self.cancel,args=(stage,));stage.timer.daemon=True;stage.timer.start()
            return stage
        except BaseException:
            self.cancel(stage);raise
    def cancel(self,stage):
        with self.lock:
            if self.stage is not stage:return
            if stage.timer:stage.timer.cancel()
            if stage.accepted:
                self.stage=None;return
            if stage.reaping:return
            stage.cancelled=True;stage.reaping=True
            if self.pending is stage:self.pending=None
        try:stage.renderer.stop()
        finally:
            with self.lock:
                if self.stage is stage:self.stage=None
                stage.completed.set()
    def activate(self,stage):
        with self.lock:
            if self.closed.is_set() or self.stage is not stage or stage.cancelled:raise ProgramError("Candidate no longer available")
            if stage.timer:stage.timer.cancel()
            self.pending=stage
        if not stage.completed.wait(IO_TIMEOUT+1):
            with self.lock:
                if stage.cut_started and not stage.accepted:
                    self.failure="ProgramOutputError";self.closed.set()
                    raise ProgramOutputError("Cutover failed after output changed; recovery required")
                if not stage.accepted:
                    stage.cancelled=True
        if not stage.accepted:
            if stage.cut_started:
                raise ProgramOutputError("Cutover failed after output changed; recovery required")
            self.cancel(stage);raise ProgramError("Program rejected candidate before cut")
        with self.lock:
            if self.stage is stage:self.stage=None
    def resource_pids(self):
        """Bounded deduplicated alive PID tuple: muxer, active, staging/retiring."""
        with self.lock:
            processes=[self.egress]
            for renderer in (self.active,self.stage.renderer if self.stage else None,self.retiring):
                if renderer is not None:processes.append(renderer.process)
            return tuple(dict.fromkeys(p.pid for p in processes if p is not None and p.poll() is None))
    def close(self):
        self.closed.set()
        # Serialize explicit close calls as well: the first may detach a
        # candidate before it has been reaped.
        with self.close_lock:
            with self.lock:
                stage=self.stage;self.stage=None
                if stage is not None:
                    stage.cancelled=True;stage.completed.set()
                    if stage.timer:stage.timer.cancel()
                active=self.active;retiring=self.retiring
            if stage and stage.renderer is not active:stage.renderer.stop()
            if active:active.stop()
            if retiring and retiring is not active:retiring.stop()
            _kill(self.egress)
            if self.thread is not None and self.thread is not threading.current_thread():self.thread.join(timeout=IO_TIMEOUT+1)
