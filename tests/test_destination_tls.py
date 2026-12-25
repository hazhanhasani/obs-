"""Verify actual FFmpeg RTMPS trust behavior without a real destination/key."""
import socket
import ssl
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from destinations import DestinationSupervisor


def command_for(url):
    manager = DestinationSupervisor(lambda: None, "x" * 64, lambda _: {}, ".")
    row = {
        "channel_id": "main",
        "server_url": url,
        "encrypted_key": manager.crypt.encrypt(b"synthetic-test-key").decode(),
    }
    return manager.command(row)


def test_rtmps_requires_peer_verification_plain_rtmp_unchanged():
    tls = command_for("rtmps://example.com/live")
    assert tls[tls.index("-tls_verify") + 1] == "1"
    assert tls[tls.index("-ca_file") + 1] == "/etc/ssl/certs/ca-certificates.crt"
    assert tls.index("-tls_verify") > tls.index("-i")
    assert tls.index("-ca_file") < len(tls) - 1
    plain = command_for("rtmp://example.com/live")
    assert "-tls_verify" not in plain
    assert "-ca_file" not in plain
    assert plain[plain.index("-c:v") + 1] == "copy"


@pytest.fixture(scope="module")
def tls_fixture(tmp_path_factory):
    root = tmp_path_factory.mktemp("relay-tls")
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=root, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key",
            "-out", "ca.pem", "-days", "2", "-subj", "/CN=StreamCore isolated test CA")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr",
            "-subj", "/CN=localhost")
    for cert, san in (("good", "IP:127.0.0.1,DNS:localhost"), ("wrong", "DNS:wrong.example")):
        ext = root / f"{cert}.ext"
        ext.write_text(f"subjectAltName={san}\nextendedKeyUsage=serverAuth\n")
        openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "2", "-out", f"{cert}.pem", "-extfile", str(ext))
    media = root / "test.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc2=size=64x64:rate=5", "-t", "1", "-c:v", "libx264",
                    "-threads", "1", str(media)], check=True, timeout=15)
    return root, media


@pytest.mark.parametrize(("cert", "trusted", "expected_rtmp"), [
    ("good", False, False),
    ("good", True, True),
    ("wrong", True, False),
])
def test_real_ffmpeg_tls_rejects_untrusted_and_wrong_host(tls_fixture, cert, trusted, expected_rtmp):
    root, media = tls_fixture
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(root / f"{cert}.pem", root / "server.key")
    result = {}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(8)
        port = listener.getsockname()[1]
        def serve():
            try:
                raw, _ = listener.accept()
                result["accepted"] = True
                with raw:
                    raw.settimeout(5)
                    with context.wrap_socket(raw, server_side=True) as tls:
                        # The RTMP handshake follows TLS; certificate failures
                        # must prevent all application data from being sent.
                        result["rtmp_bytes"] = len(tls.recv(4096))
            except (OSError, ssl.SSLError):
                result["rtmp_bytes"] = 0
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        url = f"rtmps://127.0.0.1:{port}/live"
        # Local loopback is deliberately isolated and blocked by production
        # URL validation; bypass that boundary only in this test fixture.
        with patch("destinations.validate_server", return_value=url):
            command = command_for(url)
        command[command.index("-i")+1] = str(media)
        if trusted and "-ca_file" in command:
            command[command.index("-ca_file")+1] = str(root / "ca.pem")
        # The fake server only observes initial RTMP handshake bytes, then
        # closes. No streaming, remote credentials, or external service used.
        subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
        thread.join(timeout=9)
    assert not thread.is_alive()
    assert result.get("accepted") is True
    assert (result.get("rtmp_bytes", 0) > 0) == expected_rtmp, result
