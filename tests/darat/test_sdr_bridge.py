"""
[IT-COM-05..07] Integration tests for ground_unit_headless.py TCP IPC in --mock mode.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from darat.ui.services.sdr_bridge import SdrBridge

pytestmark = pytest.mark.integration
REPO_ROOT = Path(__file__).resolve().parents[2]


def _resolve_sdr_python() -> str:
    detected = SdrBridge._detect_radioconda_python()
    if detected and os.path.isfile(detected):
        return detected
    try:
        import PyQt5  # noqa: F401
        return sys.executable
    except ImportError:
        pytest.skip("Radioconda / PyQt5 tidak tersedia untuk menjalankan ground_unit_headless.py")
        return sys.executable


def _wait_for_port(host: str, port: int, proc: subprocess.Popen, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            stderr_txt = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            pytest.fail(f"ground_unit_headless exited early (rc={proc.returncode}):\n{stderr_txt}")
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.05)
    pytest.fail(f"Timed out waiting {timeout}s for SDR headless IPC on {host}:{port}")


def _send_and_expect(sock: socket.socket, action: dict, expected_event: str, timeout: float = 3.0) -> dict:
    sock.sendall((json.dumps(action) + "\n").encode("utf-8"))
    sock.settimeout(0.3)
    buf = ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            chunk = sock.recv(4096).decode("utf-8", errors="replace")
        except socket.timeout:
            continue
        if not chunk:
            break
        buf += chunk
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("event") == expected_event:
                return msg
    pytest.fail(f"Did not receive event '{expected_event}' within {timeout}s (buffer={buf!r})")


@pytest.fixture(scope="module")
def sdr_headless_port(tmp_path_factory):
    py_bin = _resolve_sdr_python()
    out_dir = tmp_path_factory.mktemp("mdi-sdr-test")
    script = REPO_ROOT / "sdr-mdi" / "ground_unit_headless.py"

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    env = os.environ.copy()
    rc_root = os.path.dirname(os.path.abspath(py_bin))
    env["PATH"] = ";".join(
        [
            rc_root,
            os.path.join(rc_root, "Library", "bin"),
            os.path.join(rc_root, "Library", "mingw-w64", "bin"),
            os.path.join(rc_root, "Scripts"),
            env.get("PATH", ""),
        ]
    )

    proc = subprocess.Popen(
        [
            py_bin,
            "-u",
            str(script),
            "--ipc-port",
            str(port),
            "--output-dir",
            str(out_dir),
            "--metrics-dir",
            str(out_dir / "metrics"),
            "--mock",
        ],
        cwd=str(script.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        _wait_for_port("127.0.0.1", port, proc, timeout=10.0)
        yield port
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()


def test_when_ping_sent_to_headless_daemon_then_replies_pong(sdr_headless_port):
    """IT-COM-05: Mock SDR Ground daemon replies PONG to PING IPC heartbeat."""
    with socket.create_connection(("127.0.0.1", sdr_headless_port), timeout=2.0) as sock:
        resp = _send_and_expect(sock, {"action": "PING"}, "PONG")
    assert resp["event"] == "PONG"


def test_when_connect_start_stop_disconnect_sequence_sent_then_acknowledges_each_state(sdr_headless_port):
    """IT-COM-06: Mock SDR Ground daemon transitions through CONNECT -> START -> STOP -> DISCONNECT."""
    with socket.create_connection(("127.0.0.1", sdr_headless_port), timeout=2.0) as sock:
        assert _send_and_expect(sock, {"action": "CONNECT"}, "CONNECTED")["event"] == "CONNECTED"
        assert _send_and_expect(sock, {"action": "START"}, "START_SENT")["event"] == "START_SENT"
        assert _send_and_expect(sock, {"action": "STOP"}, "STOP_SENT")["event"] == "STOP_SENT"
        assert _send_and_expect(sock, {"action": "DISCONNECT"}, "DISCONNECTED")["event"] == "DISCONNECTED"
