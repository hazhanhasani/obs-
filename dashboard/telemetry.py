"""Lightweight FFmpeg -progress collector for channel-local encoder health.

FFmpeg writes key=value records to a pipe consumed by a daemon thread.  The
collector keeps just the latest bounded in-memory sample (no files or secrets).
It measures local encoder progress, NOT remote RTMP/HLS availability.
"""
from __future__ import annotations

import math
import re
import threading
import time


def _finite_number(value, low=0.0, high=1000000.0):
    try:
        number = float(str(value).strip().rstrip("x"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not low <= number <= high:
        return None
    return round(number, 2)


def _mux_byte_count(value):
    raw = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,16}", raw):
        return None
    count = int(raw)
    return count if count <= 2**53 - 1 else None


def decode_progress(fields):
    """Whitelist parsed metrics; never expose raw FFmpeg output or paths."""
    fps = _finite_number(fields.get("fps"), high=1000)
    speed = _finite_number(fields.get("speed"), high=50)
    frame = _finite_number(fields.get("frame"), high=1000000000000)
    return {
        "fps": fps,
        "speed": speed,
        "frame": int(frame) if frame is not None else None,
    }


class ProgressTracker:
    STALE_SECONDS = 20
    STARTUP_SECONDS = 25

    def __init__(self, clock=None):
        self.clock = clock or time.monotonic
        self.lock = threading.Lock()
        self.channels = {}

    def attach(self, channel, process):
        """Initialize metrics and begin draining FFmpeg's progress stdout."""
        with self.lock:
            self.channels[channel] = {
                "pid": process.pid,
                "started": self.clock(),
                "received": None,
                "advanced": self.clock(),
                "last_frame": None,
                "sample": None,
                "slow_count": 0,
                "pace_samples": [],
                "pace_deficit_seconds": None,
                "mux_samples": [],
                "mux_bytes": None,
                "mux_bitrate_kbps": None,
            }
        if process.stdout is not None:
            thread = threading.Thread(
                target=self._consume, args=(channel, process.pid, process.stdout),
                daemon=True, name="progress-" + channel
            )
            thread.start()

    def _consume(self, channel, pid, stream):
        fields = {}
        try:
            for raw in stream:
                if isinstance(raw, bytes):
                    line = raw.decode("ascii", errors="replace").strip()
                else:
                    line = str(raw).strip()
                name, separator, value = line.partition("=")
                if not separator:
                    continue
                if name == "progress":
                    self.record(channel, pid, fields)
                    fields = {}
                elif name in ("fps", "speed", "frame", "out_time_us", "total_size"):
                    # Prevent malicious or malformed output from growing memory.
                    fields[name] = value[:64]
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def record(self, channel, pid, fields):
        sample = decode_progress(fields)
        with self.lock:
            item = self.channels.get(channel)
            if not item or item["pid"] != pid:
                return
            now=self.clock()
            # Relative media progress, not the timestamp itself or remote lag.
            # Keep only an 8–15 second window (bounded to 16 reports).
            value=_finite_number(fields.get("out_time_us"),high=1e15)
            history=item["pace_samples"]
            item["pace_deficit_seconds"]=None
            if value is None:
                history.clear()
            else:
                seconds=value/1e6
                if history:
                    before_time,before_media=history[-1]
                    elapsed=now-before_time
                    delta=seconds-before_media
                    if elapsed<=0 or elapsed>20 or delta<0 or delta>3*elapsed+2:
                        history.clear()
                history.append((now,seconds))
                history[:]=[(t,m) for t,m in history[-16:] if now-t<=15]
                candidates=[(t,m) for t,m in history if 8<=now-t<=15]
                if candidates:
                    t,m=min(candidates,key=lambda pair:abs((now-pair[0])-10))
                    item["pace_deficit_seconds"]=round(max(0,(now-t)-(seconds-m)),2)
            # FFmpeg total_size is a local muxer byte count, not network ACKs
            # or viewer traffic. Use elapsed monotonic time rather than media PTS.
            count = _mux_byte_count(fields.get("total_size"))
            samples = item["mux_samples"]
            item["mux_bytes"] = count
            item["mux_bitrate_kbps"] = None
            if count is None:
                samples.clear()
            else:
                if samples:
                    previous_time, previous_count = samples[-1]
                    elapsed = now - previous_time
                    if elapsed <= 0 or elapsed > 20 or count < previous_count:
                        samples.clear()
                samples.append((now, count))
                samples[:] = [(t,b) for t,b in samples[-16:] if now-t <= 15]
                candidates = [(t,b) for t,b in samples if 8 <= now-t <= 15]
                if candidates:
                    t,b = min(candidates, key=lambda pair: abs((now-pair[0])-10))
                    rate = (count-b)*8 / ((now-t)*1000)
                    if 0 <= rate <= 10000000:
                        item["mux_bitrate_kbps"] = round(rate, 1)
            frame = sample["frame"]
            if frame is not None and frame > (item["last_frame"] or 0):
                item["advanced"] = self.clock()
            if frame is not None:
                item["last_frame"] = max(frame, item["last_frame"] or 0)
            item["sample"] = sample
            item["received"] = self.clock()
            speed = sample["speed"]
            item["slow_count"] = item["slow_count"] + 1 if (
                speed is not None and speed < 0.85
            ) else 0

    def detach(self, channel, pid=None):
        with self.lock:
            item = self.channels.get(channel)
            if item and (pid is None or item["pid"] == pid):
                self.channels.pop(channel, None)

    def snapshot(self, channel, pid, running):
        if not running:
            return {
                "state": "stopped", "fps": None, "speed": None,
                "frame": None, "age_seconds": None,
                "mux_bytes": None, "mux_bitrate_kbps": None,
            }
        with self.lock:
            item = self.channels.get(channel)
            item = item.copy() if item and item["pid"] == pid else None
        if item is None:
            return {
                "state": "starting", "fps": None, "speed": None,
                "frame": None, "age_seconds": None,
                "mux_bytes": None, "mux_bitrate_kbps": None,
            }
        now = self.clock()
        received = item["received"]
        if received is None:
            stage = "starting" if now - item["started"] < self.STARTUP_SECONDS else "no-data"
            return {
                "state": stage, "fps": None, "speed": None,
                "frame": None, "age_seconds": None,
                "mux_bytes": None, "mux_bitrate_kbps": None,
            }
        age = max(0, round(now - received))
        frozen = (item["last_frame"] is not None and
                  now - item["advanced"] > self.STALE_SECONDS)
        stage = "stalled" if age > self.STALE_SECONDS or frozen else (
            "slow" if item["slow_count"] >= 2 else "healthy"
        )
        return {"state": stage, "age_seconds": age, **item["sample"],
                "pace_deficit_seconds":item["pace_deficit_seconds"] if age<=self.STALE_SECONDS and not frozen else None,
                "mux_bytes":item["mux_bytes"] if stage in {"healthy", "slow"} else None,
                "mux_bitrate_kbps":item["mux_bitrate_kbps"] if stage in {"healthy", "slow"} else None}
