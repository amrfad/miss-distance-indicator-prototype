# darat/ui/services/sdr_bridge.py
"""
SdrBridge — Service bridge between MDI PySide6 GUI and headless SDR ground daemon.
Drop-in replacement for SerialBridge when operating via Software Defined Radio (USRP B210).
Communicates with sdr-mdi/ground_unit_headless.py via local TCP IPC on 127.0.0.1:5005.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QThread

from ...core.config_manager import get_global_config_manager


class _SdrConnectWorker(QThread):
    finished_signal = Signal(bool, str)

    def __init__(self, bridge: "SdrBridge"):
        super().__init__()
        self._bridge = bridge

    def run(self):
        success, port = self._bridge.connect_auto()
        self.finished_signal.emit(success, port)


class SdrBridge(QObject):
    """
    SDR communication bridge providing the exact same Qt signal/slot interface
    as SerialBridge, but routing commands and TDOA records through the headless
    SDR daemon over local IPC.
    """

    # Identical signals to SerialBridge
    connection_changed = Signal(bool, str)  # (connected: bool, port_name: str)
    message_received   = Signal(str)        # Log or status message
    data_received      = Signal(bytes)      # Raw data bytes (if needed by file router)
    command_sent       = Signal(str)        # Command echo
    json_saved         = Signal(str)        # Absolute path to received JSON
    _embedded_start_req = Signal(object, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._connected = False
        self._connect_failed = False
        self._port_name = "USRP B210 (1.4 GHz)"
        self._socket: socket.socket | None = None
        self._socket_lock = threading.Lock()
        self._rx_thread: threading.Thread | None = None
        self._rx_running = False
        self._connect_thread: _SdrConnectWorker | None = None
        self._daemon_process: subprocess.Popen | None = None
        self._stop_pending = False
        self._embedded_mode = False
        self._embedded_radio = None
        self._embedded_controller = None

        cfg = get_global_config_manager().get_config()
        self._ipc_host = cfg.get("sdr_ipc_host", "127.0.0.1")
        self._ipc_port = int(cfg.get("sdr_ipc_port", 5005))
        self._embedded_start_req.connect(self._on_embedded_start_req)

    # ── Public API (100% compatible with SerialBridge) ──────────────────────────

    def is_connected(self) -> bool:
        return self._connected

    def get_available_ports(self) -> list[dict]:
        return [
            {
                "port": "SDR:USRP_B210",
                "description": "Software Defined Radio Link (USRP B210)",
                "hwid": "SDR",
            }
        ]

    def get_port_info(self) -> dict | None:
        if self._connected:
            return {
                "port": self._port_name,
                "description": "Full-Duplex LoRa SDR Link",
                "baud_rate": "125kHz LoRa",
            }
        return None

    def connect_auto(self) -> tuple[bool, str]:
        """Synchronous connect to the SDR Ground daemon (or embedded non-GPL engine)."""
        if self._connected:
            return True, self._port_name

        cfg = get_global_config_manager().get_config()
        if self._use_embedded_mode(cfg):
            return self._connect_embedded(cfg)

        self._ipc_host = cfg.get("sdr_ipc_host", "127.0.0.1")
        self._ipc_port = int(cfg.get("sdr_ipc_port", 5005))

        # 1. Check if daemon is already running; if not, spawn it
        if not self._check_ipc_open():
            self.message_received.emit("[SDR] Spawning background SDR Ground daemon...")
            spawned = self._spawn_daemon()
            if not spawned:
                self.message_received.emit("[SDR] Failed to spawn SDR Ground daemon")
                return False, ""
            # Wait for socket to become available
            ready = False
            for _ in range(25):
                time.sleep(0.3)
                if self._check_ipc_open():
                    ready = True
                    break
                if self._daemon_process and self._daemon_process.poll() is not None:
                    err_out = self._daemon_process.stderr.read() if self._daemon_process.stderr else ""
                    self.message_received.emit(f"[SDR ERROR] Daemon exited prematurely (code {self._daemon_process.returncode}): {err_out.strip()}")
                    return False, ""
            if not ready:
                self.message_received.emit("[SDR] Timeout waiting for SDR IPC server")
                return False, ""

        # 2. Connect to IPC socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.connect((self._ipc_host, self._ipc_port))
            self._socket = s
        except Exception as exc:
            self.message_received.emit(f"[SDR] Failed to connect to IPC socket: {exc}")
            return False, ""

        # 3. Start receiver thread
        self._rx_running = True
        self._rx_thread = threading.Thread(
            target=self._ipc_receive_loop,
            daemon=True,
            name="SdrBridge-IPC-Receiver",
        )
        self._rx_thread.start()

        # 4. Send CONNECT command
        self._connect_failed = False
        self._send_ipc_message({"action": "CONNECT"})
        self.message_received.emit("[SDR] Initializing USRP B210 hardware & radio endpoint (loading FPGA/firmware, please wait)...")

        # Wait for USRP FPGA and RF frontend initialization
        connect_timeout = float(cfg.get("sdr_connect_timeout", 35.0))
        iterations = max(1, int(connect_timeout / 0.1))
        for i in range(iterations):
            time.sleep(0.1)
            if self._connected:
                break
            if self._connect_failed:
                break
            if self._daemon_process and self._daemon_process.poll() is not None:
                err_out = self._daemon_process.stderr.read() if self._daemon_process.stderr else ""
                self.message_received.emit(f"[SDR ERROR] Daemon exited prematurely: {err_out.strip()}")
                break
            if i > 0 and i % 30 == 0:
                self.message_received.emit(f"[SDR] Still initializing USRP B210... ({i // 10}s)")

        if self._connected:
            self.connection_changed.emit(True, self._port_name)
            return True, self._port_name
        else:
            self.disconnect()
            return False, ""

    def connect_auto_async(self, callback=None):
        """Asynchronous connect worker."""
        if self._connect_thread is not None:
            try:
                if self._connect_thread.isRunning():
                    return
            except RuntimeError:
                self._connect_thread = None

        thread = _SdrConnectWorker(self)
        self._connect_thread = thread

        def _cleanup():
            if self._connect_thread is thread:
                self._connect_thread = None
            thread.deleteLater()

        if callback:
            thread.finished_signal.connect(callback)
        thread.finished.connect(_cleanup)
        thread.start()

    def connect_to_port(self, port: str) -> bool:
        success, _ = self.connect_auto()
        return success

    def connect_to_port_async(self, port: str, callback=None):
        self.connect_auto_async(callback=callback)

    def disconnect(self):
        """Disconnect and stop SDR radio endpoint."""
        if self._embedded_mode:
            if self._embedded_controller is not None:
                try:
                    self._embedded_controller.shutdown()
                except Exception:
                    pass
                self._embedded_controller = None
            if self._embedded_radio is not None:
                try:
                    self._embedded_radio.close()
                except Exception:
                    pass
                self._embedded_radio = None
            self._embedded_mode = False
            self._connected = False
            self._stop_pending = False
            self.connection_changed.emit(False, "")
            self.message_received.emit("[SDR] Disconnected from SDR Radio Link.")
            return

        if self._connected and self._socket:
            self._send_ipc_message({"action": "DISCONNECT"})

        if self._daemon_process:
            try:
                if self._daemon_process.poll() is None:
                    self._daemon_process.terminate()
            except Exception:
                pass
            self._daemon_process = None

        self._rx_running = False
        with self._socket_lock:
            if self._socket:
                try:
                    self._socket.close()
                except Exception:
                    pass
                self._socket = None

        self._connected = False
        self._stop_pending = False
        if self._daemon_process is not None:
            if self._daemon_process.poll() is None:
                self._daemon_process.terminate()
                try:
                    self._daemon_process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._daemon_process.kill()
            self._daemon_process = None
        self.connection_changed.emit(False, "")
        self.message_received.emit("[SDR] Disconnected from SDR Radio Link.")

    def send_command(self, command: str) -> bool:
        """Translate MDI text command to SDR action."""
        cmd = command.strip().upper()
        if not self._connected:
            self.message_received.emit("[ERROR] SDR not connected — cannot send command")
            return False

        if self._embedded_mode and self._embedded_controller is not None:
            return self._send_embedded_command(cmd)

        if cmd == "START_REC":
            self.message_received.emit("[SDR] Transmitting START command to Air Unit...")
            if not self._send_ipc_message({"action": "START"}):
                return False
            self.command_sent.emit("START_REC")
            return True

        elif cmd == "STOP_REC":
            self.message_received.emit("[SDR] Transmitting STOP command to Air Unit...")
            if not self._send_ipc_message({"action": "STOP"}):
                return False
            self._stop_pending = True
            self.command_sent.emit("STOP_REC")
            return True

        elif cmd == "STATUS":
            self.message_received.emit("[SDR] Requesting system status...")
            if not self._send_ipc_message({"action": "STATUS"}):
                return False
            self.command_sent.emit("STATUS")
            return True

        elif cmd == "RESTART":
            self.message_received.emit("[SDR] Transmitting RESTART command to Air Unit...")
            if not self._send_ipc_message({"action": "RESTART"}):
                return False
            self._stop_pending = False
            self.command_sent.emit("RESTART")
            return True

        else:
            self.message_received.emit(f"[SDR WARN] Unknown command: {command}")
            return False

    def send_set_config(self, runtime_config: dict) -> bool:
        """SET_CONFIG: In SDR mode, warn that RF does not support 1.5KB dumps."""
        self.message_received.emit(
            "[SDR NOTICE] System configuration should be applied via REST API (LAN/WiFi) "
            "prior to flight, as SDR RF bandwidth is reserved for telemetry & commands."
        )
        return True

    # ── Daemon Process & IPC Management ─────────────────────────────────────────

    def _check_ipc_open(self) -> bool:
        try:
            with socket.create_connection((self._ipc_host, self._ipc_port), timeout=0.2):
                return True
        except (OSError, socket.timeout):
            return False

    @staticmethod
    def _detect_radioconda_python() -> str | None:
        candidates = [
            os.path.join(os.path.expanduser("~"), "radioconda", "python.exe"),
            r"C:\radioconda\python.exe",
            r"D:\radioconda\python.exe",
            r"D:\Software\Radioconda\python.exe",
            os.path.join(os.path.expanduser("~"), "Miniconda3", "envs", "radioconda", "python.exe"),
            os.path.join(os.path.expanduser("~"), "Anaconda3", "envs", "radioconda", "python.exe"),
            os.path.join(os.path.expanduser("~"), "AppData", "Local", "radioconda", "python.exe"),
            r"C:\ProgramData\radioconda\python.exe",
        ]
        for c in candidates:
            if os.path.isfile(c):
                return c
        return None

    def _spawn_daemon(self) -> bool:
        """Spawn ground_unit_headless.py in a separate background process."""
        cfg = get_global_config_manager().get_config()
        # Find Python executable
        python_bin = cfg.get("sdr_python_path", "").strip()
        if not python_bin or not os.path.isfile(python_bin):
            detected = self._detect_radioconda_python()
            if detected:
                python_bin = detected
                self.message_received.emit(f"[SDR] Auto-detected Radioconda Python at: {python_bin}")
            else:
                python_bin = sys.executable
                if not cfg.get("sdr_mock_mode", False):
                    self.message_received.emit(
                        f"[SDR WARN] Radioconda not detected. Falling back to {python_bin}. "
                        "If using USRP B210 hardware, please set SDR Python Path in Config."
                    )

        # Find ground_unit_headless.py
        root_dir = Path(__file__).resolve().parents[3]
        script_path = root_dir / "sdr-mdi" / "ground_unit_headless.py"
        output_dir = root_dir / "drone_recordings"

        if not script_path.exists():
            self.message_received.emit(f"[SDR ERROR] Script not found: {script_path}")
            return False

        args = [
            str(script_path),
            "--ipc-host", str(self._ipc_host),
            "--ipc-port", str(self._ipc_port),
            "--output-dir", str(output_dir),
            "--metrics-dir", str(root_dir / "drone_recordings" / "sdr_metrics"),
        ]

        if cfg.get("sdr_mock_mode", False):
            args.append("--mock")

        cmd = [python_bin, "-u"] + args
        self.message_received.emit(f"[SDR] Launching: {python_bin} {script_path.name}")

        # Configure environment so Radioconda GNU Radio DLLs load properly on Windows
        env = os.environ.copy()
        if sys.platform == "win32":
            radioconda_root = os.path.dirname(os.path.abspath(python_bin))
            lib_bin = os.path.join(radioconda_root, "Library", "bin")
            mingw_bin = os.path.join(radioconda_root, "Library", "mingw-w64", "bin")
            scripts_dir = os.path.join(radioconda_root, "Scripts")
            env["PATH"] = f"{radioconda_root};{lib_bin};{mingw_bin};{scripts_dir};" + env.get("PATH", "")

        try:
            self._daemon_process = subprocess.Popen(
                cmd,
                cwd=str(script_path.parent),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )

            def _drain_stream(stream, tag):
                try:
                    for line in iter(stream.readline, ''):
                        stripped = line.strip()
                        if stripped:
                            # Forward relevant logs to GUI log console
                            if any(k in stripped for k in ["[HEADLESS GROUND", "[COMMAND_TX", "[CONFIG]", "error", "Error", "ERROR"]):
                                self.message_received.emit(f"[SDR DAEMON] {stripped}")
                except Exception:
                    pass
                finally:
                    try:
                        stream.close()
                    except Exception:
                        pass

            threading.Thread(target=_drain_stream, args=(self._daemon_process.stdout, "OUT"), daemon=True).start()
            threading.Thread(target=_drain_stream, args=(self._daemon_process.stderr, "ERR"), daemon=True).start()

            return True
        except Exception as exc:
            self.message_received.emit(f"[SDR ERROR] Failed to spawn SDR daemon: {exc}")
            return False

    def _send_ipc_message(self, msg: dict) -> bool:
        with self._socket_lock:
            if not self._socket:
                return False
            try:
                line = (json.dumps(msg) + "\n").encode("utf-8")
                self._socket.sendall(line)
                return True
            except Exception as exc:
                self.message_received.emit(f"[SDR IPC] Send error: {exc}")
                return False

    def _ipc_receive_loop(self) -> None:
        buf = ""
        while self._rx_running and self._socket:
            try:
                data = self._socket.recv(4096)
                if not data:
                    break
                buf += data.decode("utf-8", errors="replace")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if line:
                        self._handle_ipc_incoming(line)
            except socket.timeout:
                continue
            except (OSError, ConnectionResetError):
                break

        if self._connected:
            self._connected = False
            self.connection_changed.emit(False, "")
            self.message_received.emit("[SDR] IPC connection closed by daemon.")

    def _handle_ipc_incoming(self, raw_line: str) -> None:
        try:
            event_data = json.loads(raw_line)
        except json.JSONDecodeError:
            return

        ev_type = event_data.get("event", "")

        if ev_type == "CONNECTED":
            self._connected = True
            self._port_name = event_data.get("port", "USRP B210")
            self.connection_changed.emit(True, self._port_name)
            self.message_received.emit(f"[SDR] Connected: {self._port_name}")

        elif ev_type == "CONNECT_FAILED":
            self._connected = False
            self._connect_failed = True
            msg = event_data.get("message", "Unknown error")
            self.connection_changed.emit(False, "")
            self.message_received.emit(f"[SDR ERROR] Connect failed: {msg}")

        elif ev_type == "DISCONNECTED":
            self._connected = False
            self.connection_changed.emit(False, "")
            self.message_received.emit("[SDR] Radio link disconnected")

        elif ev_type == "DATA_RECEIVED":
            path = event_data.get("path", "")
            summary = event_data.get("summary", "")
            self.message_received.emit(f"[SDR RX] Data received: {os.path.basename(path)} ({summary})")
            if path and os.path.exists(path):
                self.json_saved.emit(path)

        elif ev_type == "STATE_CHANGED":
            state = event_data.get("state", "UNKNOWN")
            self.message_received.emit(f"[SDR STATUS] Drone state changed to: {state}")
            if state == "IDLE" and self._stop_pending:
                self._stop_pending = False
                self.message_received.emit("OK:Recording stopped and processed")

        elif ev_type == "LOG":
            msg = event_data.get("message", "")
            self.message_received.emit(f"[SDR] {msg}")

        elif ev_type == "STATUS":
            self._emit_status_event(event_data)

        elif ev_type == "START_SENT":
            sess = event_data.get("session_id", "")
            self.message_received.emit(f"[SDR] START command sent over RF (Session: {sess})")

        elif ev_type == "STOP_SENT":
            self.message_received.emit("[SDR] STOP command sent over RF")

        elif ev_type == "RESTART_SENT":
            self.message_received.emit("[SDR] RESTART command sent over RF")

        elif ev_type == "ERROR":
            err_msg = event_data.get("message", "Unknown error")
            self.message_received.emit(f"[SDR ERROR] {err_msg}")

    # ── Embedded Non-GPL Mode (2-process: MDI_Ground + uhd_fdd_shim) ───────────

    @staticmethod
    def _use_embedded_mode(cfg: dict) -> bool:
        return bool(
            getattr(sys, "frozen", False)
            or cfg.get("sdr_embedded", False)
            or os.environ.get("MDI_SDR_EMBEDDED", "").lower() in ("1", "true", "yes")
        )

    @staticmethod
    def _resolve_runtime_base() -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parents[3]

    def _ensure_non_gpl_importable(self, cfg: dict) -> Path | None:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        custom = str(cfg.get("sdr_non_gpl_path", "")).strip()
        candidates = [Path(custom)] if custom else []
        repo_root = Path(__file__).resolve().parents[3]
        candidates.append(repo_root.parent.parent / "sdr" / "sdr-mdi-non-gpl")
        for cand in candidates:
            if (cand / "ground_unit" / "controller.py").is_file():
                resolved = str(cand.resolve())
                if resolved not in sys.path:
                    sys.path.insert(0, resolved)
                return cand.resolve()
        return None

    def _on_shim_stderr(self, line: str) -> None:
        if any(k in line for k in ("FDD READY", "[WARN]", "[ERROR]", "Traceback", "RuntimeError")):
            self.message_received.emit(f"[SDR SHIM] {line}")

    def _connect_embedded(self, cfg: dict) -> tuple[bool, str]:
        non_gpl_dir = self._ensure_non_gpl_importable(cfg)
        if non_gpl_dir is None:
            self.message_received.emit("[SDR ERROR] sdr-mdi-non-gpl modules not found")
            return False, ""

        try:
            from radio.config import RadioConfig
            from radio.full_duplex import InMemoryFullDuplexRadio, PersistentRadioEndpoint
        except Exception as exc:
            self.message_received.emit(f"[SDR ERROR] Failed to import non-GPL SDR modules: {exc}")
            return False, ""

        base_runtime = self._resolve_runtime_base()
        env_path = base_runtime / "config" / ".env"
        if not env_path.is_file():
            env_path = base_runtime / ".env"
        if not env_path.is_file():
            env_path = non_gpl_dir / ".env"
        radio_cfg = RadioConfig.load(env_path)
        if cfg.get("sdr_shim_path"):
            radio_cfg.fdd_shim_path = str(cfg["sdr_shim_path"])

        mock_mode = bool(cfg.get("sdr_mock_mode", False))
        try:
            if mock_mode:
                radio = InMemoryFullDuplexRadio(auto_complete=True)
                self._port_name = "Mock SDR (Embedded)"
                self.message_received.emit("[SDR] Starting embedded Mock SDR endpoint...")
            else:
                shim_path = radio_cfg.resolve_shim_path()
                self.message_received.emit(
                    f"[SDR] Initializing USRP B210 via {shim_path.name} "
                    f"(TX {radio_cfg.uplink_freq/1e6:.1f}MHz [{radio_cfg.uplink_modulation.upper()}], "
                    f"RX {radio_cfg.downlink_freq/1e6:.1f}MHz [{radio_cfg.downlink_modulation.upper()}])..."
                )
                radio = PersistentRadioEndpoint(
                    tx_freq=radio_cfg.uplink_freq,
                    rx_freq=radio_cfg.downlink_freq,
                    rx_gain=radio_cfg.rx_gain,
                    tx_gain=radio_cfg.tx_gain,
                    config=radio_cfg,
                    role="ground",
                    shim_path=shim_path,
                    on_stderr_line=self._on_shim_stderr,
                )
                self._port_name = f"USRP B210 ({radio_cfg.uplink_modulation.upper()}/{radio_cfg.downlink_modulation.upper()})"
            # Perform potentially slow USRP FPGA boot off the GUI thread before wiring Qt timers.
            radio.start(lambda _frame: None)
        except Exception as exc:
            self.message_received.emit(f"[SDR ERROR] Connect failed: {exc}")
            return False, ""

        base_dir = self._resolve_runtime_base()
        out_dir = base_dir / "drone_recordings"
        done_event = threading.Event()
        state_box: dict = {"ok": False, "error": ""}
        self._embedded_start_req.emit(radio, (out_dir, radio_cfg), (done_event, state_box))
        if not done_event.wait(timeout=10.0) or not state_box["ok"]:
            err = state_box.get("error") or "Timed out starting embedded GroundUnitController"
            self.message_received.emit(f"[SDR ERROR] {err}")
            try:
                radio.close()
            except Exception:
                pass
            return False, ""

        self._embedded_mode = True
        self._connected = True
        self.connection_changed.emit(True, self._port_name)
        self.message_received.emit(f"[SDR] Connected: {self._port_name}")
        return True, self._port_name

    def _on_embedded_start_req(self, radio, args_tuple, sync_tuple) -> None:
        out_dir, radio_cfg = args_tuple
        done_event, state_box = sync_tuple
        try:
            from ground_unit.controller import GroundUnitController

            class _EmbeddedGroundController(GroundUnitController):
                def _next_output_path(self) -> Path:
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    self._save_sequence += 1
                    self.output_directory.mkdir(parents=True, exist_ok=True)
                    return self.output_directory / f"tdoa_received_{stamp}_{self._save_sequence}.json"

            controller = _EmbeddedGroundController(
                radio,
                output_directory=out_dir,
                metrics_directory=out_dir / "sdr_metrics",
                collector_timeout_seconds=radio_cfg.collector_timeout_seconds,
                command_interval_seconds=radio_cfg.command_interval_seconds,
            )
            controller.logger.on_event = self._on_embedded_logger_event
            controller.air_state_changed.connect(self._on_embedded_air_state)
            controller.status_received.connect(self._emit_status_event)
            controller.data_received.connect(self._on_embedded_data_received)
            controller.progress_updated.connect(lambda msg: self.message_received.emit(f"[SDR] {msg}"))
            controller.error.connect(lambda msg: self.message_received.emit(f"[SDR ERROR] Controller: {msg}"))
            controller.radio_error.connect(lambda msg: self.message_received.emit(f"[SDR ERROR] Radio: {msg}"))
            controller.start()
            self._embedded_radio = radio
            self._embedded_controller = controller
            state_box["ok"] = True
        except Exception as exc:
            state_box["error"] = str(exc)
        finally:
            done_event.set()

    def _on_embedded_logger_event(self, event_name: str, record: dict) -> None:
        if event_name in ("COMMAND_TX", "COMMAND_TX_COMPLETE") or (
            event_name == "DATA" and record.get("status") == "frame_received"
        ):
            summary = " ".join(f"{k}={v}" for k, v in record.items() if k not in ("event", "timestamp", "role"))
            self.message_received.emit(f"[SDR DAEMON] [{event_name}] {summary}")

    def _on_embedded_air_state(self, state: str) -> None:
        self.message_received.emit(f"[SDR STATUS] Drone state changed to: {state}")
        if state == "IDLE" and self._stop_pending:
            self._stop_pending = False
            self.message_received.emit("OK:Recording stopped and processed")

    def _on_embedded_data_received(self, path: str, summary: str) -> None:
        self.message_received.emit(f"[SDR RX] Data received: {os.path.basename(path)} ({summary})")
        if path and os.path.exists(path):
            self.json_saved.emit(path)

    def _emit_status_event(self, event_data: dict) -> None:
        des = event_data.get("desired_state", "")
        obs = event_data.get("observed_state", "")
        sess = event_data.get("session_id", "")
        age = event_data.get("age_seconds")
        stale = event_data.get("link_stale", False)
        ack = event_data.get("acknowledged")
        age_str = f"{age:.1f}s" if isinstance(age, (int, float)) else "never"
        if ack == "RESTART":
            self.message_received.emit(f"OK:Air Unit soft-restarted (State: {obs} | Session: {sess})")
        elif stale:
            self.message_received.emit(
                f"[SDR WARN] Air link STALE (last RX: {age_str}) | Desired: {des} | Last Observed: {obs} | Session: {sess}"
            )
        else:
            tag = "LIVE ACK" if ack == "STATUS" else f"Age: {age_str}"
            self.message_received.emit(
                f"OK:[SDR STATUS] Desired: {des} | Observed: {obs} | Session: {sess} | {tag}"
            )

    def _send_embedded_command(self, cmd: str) -> bool:
        ctrl = self._embedded_controller
        if ctrl is None:
            return False
        if cmd == "START_REC":
            self.message_received.emit("[SDR] Transmitting START command to Air Unit...")
            sess = ctrl.request_start()
            self.command_sent.emit("START_REC")
            self.message_received.emit(f"[SDR] START command sent over RF (Session: {sess:08x})")
            return True
        if cmd == "STOP_REC":
            self.message_received.emit("[SDR] Transmitting STOP command to Air Unit...")
            ctrl.request_stop()
            self._stop_pending = True
            self.command_sent.emit("STOP_REC")
            self.message_received.emit("[SDR] STOP command sent over RF")
            return True
        if cmd == "STATUS":
            self.message_received.emit("[SDR] Requesting system status...")
            ctrl.request_status()
            age = ctrl.status_age_seconds()
            obs = getattr(ctrl, "_observed_state", None)
            self._emit_status_event({
                "desired_state": ctrl._desired_state.name,
                "observed_state": obs.name if obs is not None else "UNKNOWN",
                "session_id": f"{ctrl._session_id:08x}",
                "age_seconds": age,
                "link_stale": (age is None or age > 5.0),
            })
            self.command_sent.emit("STATUS")
            return True
        if cmd == "RESTART":
            self.message_received.emit("[SDR] Transmitting RESTART command to Air Unit...")
            ctrl.request_restart()
            self._stop_pending = False
            self.command_sent.emit("RESTART")
            self.message_received.emit("[SDR] RESTART command sent over RF")
            return True
        self.message_received.emit(f"[SDR WARN] Unknown command: {cmd}")
        return False
