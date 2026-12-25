"""Bounded local output-byte rates, never remote viewer or network counters."""
import io
from types import SimpleNamespace

from telemetry import ProgressTracker


def test_local_mux_rate_from_monotonic_byte_delta():
    now = [100.0]
    t = ProgressTracker(clock=lambda: now[0])
    t.attach("relay", SimpleNamespace(pid=1, stdout=None))
    for i, value in enumerate([100000, 725000, 1350000]):
        now[0] = 100 + i * 5
        t.record("relay", 1, {"frame": str(10+i), "total_size": str(value)})
    s = t.snapshot("relay", 1, True)
    assert s["mux_bytes"] == 1350000
    assert s["mux_bitrate_kbps"] == 1000.0
    now[0] += 21
    s = t.snapshot("relay", 1, True)
    assert s["mux_bitrate_kbps"] is None
    assert s["mux_bytes"] is None


def test_reset_bad_counter_or_new_process_does_not_invent_rate():
    now = [0.0]
    t = ProgressTracker(clock=lambda: now[0])
    t.attach("relay", SimpleNamespace(pid=1, stdout=None))
    for i, value in enumerate(["0", "1000000", "N/A", "50", "20", "999999999999999999999", "rtmp://secret/path"]):
        now[0] = i * 10
        t.record("relay", 1, {"frame": str(i+1), "total_size": value})
        info = t.snapshot("relay", 1, True)
        if i == 1:
            assert info["mux_bitrate_kbps"] == 800.0
        else:
            assert info["mux_bitrate_kbps"] is None
        if i in [2, 5, 6]:
            assert info["mux_bytes"] is None
        assert "secret" not in str(info)
    t.attach("relay", SimpleNamespace(pid=2, stdout=None))
    t.record("relay", 1, {"frame":"1000", "total_size":"123"})
    assert t.snapshot("relay", 2, True).get("mux_bitrate_kbps") is None


def test_actual_progress_reader_whitelists_total_size():
    t = ProgressTracker(clock=lambda: 0)
    t.attach("relay", SimpleNamespace(pid=7, stdout=None))
    t._consume("relay", 7, io.BytesIO(b"frame=2\ntotal_size=12345\nurl=SECRET\nprogress=continue\n"))
    s = t.snapshot("relay", 7, True)
    assert s["mux_bytes"] == 12345
    assert s["mux_bitrate_kbps"] is None
    assert "SECRET" not in str(s)
