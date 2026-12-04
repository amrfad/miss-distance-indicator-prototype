"""
[IT-COM-01..05] Integration tests for udara AirSdrLink over in-process TCP IPC.
"""

import json
import socket
import threading
import time
from typing import Callable
from unittest.mock import patch

import pytest

from drone_system.io.air_sdr_link import AirSdrLink

pytestmark = pytest.mark.integration


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0, step: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return False


class FakeDaemon:
    """Minimal in-process TCP server simulating air_unit_headless.py IPC."""

    def __init__(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self.port = self._sock.getsockname()[1]
        self.received: list[dict] = []
        self._clients: list[socket.socket] = []
        self._lock = threading.Lock()
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self):
        while self._running:
            try:
                client, _ = self._sock.accept()
            except OSError:
                break
            with self._lock:
                self._clients.append(client)
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket):
        client.settimeout(0.2)
        buffer = ""
        while self._running:
            try:
                data = client.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            buffer += data.decode("utf-8", errors="replace")
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self.received.append(message)
                self._reply(client, message)
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)
        try:
            client.close()
        except OSError:
            pass

    def _reply(self, client: socket.socket, message: dict) -> None:
        action = message.get("action")
        if action == "CONNECT":
            self._send(client, {"event": "CONNECTED", "port": "Mock SDR (Air)"})
        elif action == "SOURCE":
            self._send(client, {"event": "SOURCE_SET", "path": message.get("path", "")})
        elif action == "STATUS":
            self._send(client, {"event": "STATUS", "state": "IDLE", "recording": False})
        elif action == "DISCONNECT":
            self._send(client, {"event": "DISCONNECTED"})

    @staticmethod
    def _send(client: socket.socket, event: dict) -> None:
        try:
            client.sendall((json.dumps(event) + "\n").encode("utf-8"))
        except OSError:
            pass

    def push(self, event: dict) -> None:
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            self._send(client, event)

    def stop(self):
        self._running = False
        with self._lock:
            for client in self._clients:
                try:
                    client.close()
                except OSError:
                    pass
            self._clients.clear()
        try:
            self._sock.close()
        except OSError:
            pass


@pytest.fixture
def air_sdr_env(tmp_path):
    daemon = FakeDaemon()
    links: list[AirSdrLink] = []
    with patch("drone_system.io.air_sdr_link.get_global_config_manager") as manager:
        manager.return_value.get_config.return_value = {
            "sdr_ipc_host": "127.0.0.1",
            "sdr_air_ipc_port": daemon.port,
            "sdr_mock_mode": True,
            "sdr_python_path": "",
            "base_output_dir": str(tmp_path / "drone_recordings"),
            "sdr_air_input_file": "",
        }

        def make_link(on_start=None, on_stop=None) -> AirSdrLink:
            link = AirSdrLink(on_start=on_start, on_stop=on_stop, log=lambda *_: None)
            links.append(link)
            return link

        yield daemon, make_link

    for link in links:
        link.disconnect()
    daemon.stop()


def test_when_connect_called_then_sends_connect_and_source_commands(air_sdr_env):
    """IT-COM-01: AirSdrLink sends CONNECT and SOURCE handshake messages upon connecting."""
    daemon, make_link = air_sdr_env
    link = make_link()

    assert link.connect() is True
    assert link.is_connected() is True
    assert _wait_until(lambda: {"CONNECT", "SOURCE"}.issubset({m.get("action") for m in daemon.received}))


def test_when_status_requested_then_daemon_receives_status_command(air_sdr_env):
    """IT-COM-02: request_status transmits STATUS command over active IPC socket."""
    daemon, make_link = air_sdr_env
    link = make_link()
    link.connect()

    link.request_status()

    assert _wait_until(lambda: "STATUS" in [m.get("action") for m in daemon.received])


@pytest.mark.parametrize("event_name,cb_kwarg", [("START_REC", "on_start"), ("STOP_REC", "on_stop")])
def test_when_daemon_pushes_record_event_then_fires_matching_callback(air_sdr_env, event_name, cb_kwarg):
    """IT-COM-03: Unsolicited START_REC/STOP_REC events trigger registered callbacks."""
    daemon, make_link = air_sdr_env
    done = threading.Event()
    link = make_link(**{cb_kwarg: done.set})
    link.connect()

    daemon.push({"event": event_name})

    assert done.wait(timeout=2.0)


def test_when_unknown_daemon_event_received_then_connection_remains_healthy(air_sdr_env):
    """IT-COM-04: Unrecognized events are ignored without dropping connection; subsequent STATUS works."""
    daemon, make_link = air_sdr_env
    link = make_link()
    link.connect()

    daemon.push({"event": "SOMETHING_ELSE", "detail": 1})
    daemon.push({"event": "LOG", "message": "hello"})
    link.request_status()

    assert _wait_until(lambda: "STATUS" in [m.get("action") for m in daemon.received])
    assert link.is_connected() is True
