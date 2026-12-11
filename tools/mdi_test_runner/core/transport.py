"""
Hybrid Transport Layer (SSH via Paramiko + REST via Requests) & Safety Guardrails.

Menyediakan:
- Eksekusi shell remote di Raspberry Pi dengan live output streaming & dukungan abort.
- Eksekusi snippet Python langsung pada virtualenv udara (.venv/bin/python) via stdin
  agar bebas masalah quoting dan tidak mengotori kode produksi udara/.
- Klien REST API untuk endpoint FastAPI port 5000.
- ServiceStateGuard: otomatis menghentikan sementara / menyalakan kembali mdi_drone.service
  sesuai kebutuhan test case (mencegah error 'Device or resource busy' pada ALSA).
- ConfigSnapshotGuard: backup & restore drone_config_override.json secara otomatis.
"""

from __future__ import annotations

import base64
import json
import shlex
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Optional

import paramiko
import requests

from .models import ConnectionConfig


LogCallback = Optional[Callable[[str], None]]


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_sec: float
    aborted: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.aborted

    @property
    def combined(self) -> str:
        if self.stdout and self.stderr:
            return f"{self.stdout.rstrip()}\n{self.stderr.rstrip()}"
        return (self.stdout or self.stderr or "").rstrip()


class TestAbortedError(RuntimeError):
    """Dilempar ketika operator menekan tombol Abort di tengah pengujian."""


def build_remote_python_command(remote_dir: str, b64_script: str) -> str:
    """Bangun perintah bash remote yang wajib memakai virtualenv udara (tanpa silent fallback)."""
    rdir = shlex.quote(remote_dir)
    py_bin = f"{rdir}/.venv/bin/python"
    return (
        f"PY={py_bin}; "
        f"if [ ! -x \"$PY\" ]; then echo \"VENV_NOT_FOUND:$PY\" >&2; exit 127; fi; "
        f"\"$PY\" -u -c \"import base64; exec(compile(base64.b64decode('{b64_script}').decode('utf-8'), '<mdi_test>', 'exec'))\""
    )


class HybridTransport:
    """Koneksi terpadu SSH + REST ke Raspberry Pi Subsistem Udara."""

    def __init__(self, config: ConnectionConfig, abort_event: Optional[threading.Event] = None):
        self.config = config
        self.abort_event = abort_event or threading.Event()
        self._ssh: Optional[paramiko.SSHClient] = None
        self._lock = threading.Lock()

    def update_config(self, config: ConnectionConfig) -> None:
        self.disconnect_ssh()
        self.config = config

    def check_abort(self) -> None:
        if self.abort_event.is_set():
            raise TestAbortedError("Pengujian dihentikan oleh operator.")

    # ── SSH Connection Management ─────────────────────────────────────

    def is_ssh_connected(self) -> bool:
        with self._lock:
            if self._ssh is None:
                return False
            tr = self._ssh.get_transport()
            return bool(tr and tr.is_active())

    def connect_ssh(self, timeout: float = 8.0) -> tuple[bool, str]:
        with self._lock:
            if self._ssh is not None:
                tr = self._ssh.get_transport()
                if tr and tr.is_active():
                    return True, f"SSH aktif ({self.config.username}@{self.config.host})"
                try:
                    self._ssh.close()
                except Exception:
                    pass
                self._ssh = None

            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                connect_kwargs: dict[str, Any] = {
                    "hostname": self.config.host,
                    "port": int(self.config.ssh_port),
                    "username": self.config.username,
                    "timeout": timeout,
                    "banner_timeout": timeout,
                    "auth_timeout": timeout,
                    "allow_agent": True,
                    "look_for_keys": True,
                }
                if self.config.password:
                    connect_kwargs["password"] = self.config.password

                client.connect(**connect_kwargs)
                tr = client.get_transport()
                if tr:
                    tr.set_keepalive(15)
                self._ssh = client
                return True, f"SSH terhubung ke {self.config.username}@{self.config.host}:{self.config.ssh_port}"
            except Exception as exc:
                try:
                    client.close()
                except Exception:
                    pass
                return False, f"Gagal konek SSH: {exc}"

    def disconnect_ssh(self) -> None:
        with self._lock:
            if self._ssh is not None:
                try:
                    self._ssh.close()
                except Exception:
                    pass
                self._ssh = None

    def _ensure_ssh(self) -> paramiko.SSHClient:
        if not self.is_ssh_connected():
            ok, msg = self.connect_ssh()
            if not ok:
                raise ConnectionError(msg)
        assert self._ssh is not None
        return self._ssh

    # ── Remote Shell & Remote Python Execution ────────────────────────

    def run_ssh(
        self,
        command: str,
        timeout: float = 30.0,
        log_cb: LogCallback = None,
        stdin_data: Optional[str] = None,
    ) -> CommandResult:
        """Jalankan command bash di Raspi dengan live pembacaan stdout/stderr & dukungan abort."""
        self.check_abort()
        client = self._ensure_ssh()

        tr = client.get_transport()
        if tr is None or not tr.is_active():
            ok, msg = self.connect_ssh()
            if not ok:
                raise ConnectionError(msg)
            tr = self._ssh.get_transport()  # type: ignore[union-attr]

        assert tr is not None
        chan = tr.open_session()
        chan.settimeout(0.25)

        t0 = time.monotonic()
        if log_cb:
            preview = command if len(command) <= 140 else command[:137] + "..."
            log_cb(f"$ {preview}")

        chan.exec_command(command)
        if stdin_data is not None:
            chan.sendall(stdin_data.encode("utf-8"))
            chan.shutdown_write()

        out_chunks: list[str] = []
        err_chunks: list[str] = []
        line_buf = ""
        aborted = False

        try:
            while True:
                if self.abort_event.is_set():
                    aborted = True
                    try:
                        chan.close()
                    except Exception:
                        pass
                    break

                if time.monotonic() - t0 > timeout:
                    try:
                        chan.close()
                    except Exception:
                        pass
                    err_chunks.append(f"\n[TIMEOUT] Command melebihi batas {timeout:.1f}s\n")
                    return CommandResult(
                        exit_code=124,
                        stdout="".join(out_chunks),
                        stderr="".join(err_chunks),
                        duration_sec=time.monotonic() - t0,
                        aborted=False,
                    )

                read_any = False
                while chan.recv_ready():
                    chunk = chan.recv(4096).decode("utf-8", errors="replace")
                    out_chunks.append(chunk)
                    read_any = True
                    if log_cb:
                        line_buf += chunk
                        while "\n" in line_buf:
                            ln, line_buf = line_buf.split("\n", 1)
                            if ln.strip():
                                log_cb(f"  {ln.rstrip()}")

                while chan.recv_stderr_ready():
                    chunk = chan.recv_stderr(4096).decode("utf-8", errors="replace")
                    err_chunks.append(chunk)
                    read_any = True
                    if log_cb:
                        for ln in chunk.splitlines():
                            if ln.strip():
                                log_cb(f"  [stderr] {ln.rstrip()}")

                if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                    break

                if not read_any:
                    time.sleep(0.05)

            if log_cb and line_buf.strip():
                log_cb(f"  {line_buf.rstrip()}")

            exit_code = -1 if aborted else chan.recv_exit_status()
        except socket.timeout:
            exit_code = -1
        finally:
            try:
                chan.close()
            except Exception:
                pass

        res = CommandResult(
            exit_code=exit_code,
            stdout="".join(out_chunks),
            stderr="".join(err_chunks),
            duration_sec=time.monotonic() - t0,
            aborted=aborted,
        )
        if aborted:
            raise TestAbortedError("Pengujian dihentikan oleh operator.")
        return res

    def run_sudo(self, subcommand: str, timeout: float = 20.0, log_cb: LogCallback = None) -> CommandResult:
        """Jalankan perintah sudo secara non-interaktif (mendukung NOPASSWD maupun password SSH)."""
        res = self.run_ssh(f"sudo -n {subcommand}", timeout=timeout, log_cb=log_cb)
        if res.exit_code == 0 or not self.config.password:
            return res
        # Jika butuh password sudo, kirim via stdin tanpa menampilkannya di log command
        if log_cb:
            log_cb(f"$ sudo -S {subcommand}")
        return self.run_ssh(
            f"sudo -S -p '' {subcommand}",
            timeout=timeout,
            log_cb=None,
            stdin_data=self.config.password + "\n",
        )

    def run_remote_python(
        self,
        python_code: str,
        timeout: float = 60.0,
        log_cb: LogCallback = None,
        args: Optional[dict[str, Any]] = None,
    ) -> CommandResult:
        """
        Eksekusi script Python menggunakan virtualenv udara (.venv/bin/python).
        Payload dikirim dalam bentuk base64 melalui stdin agar bebas dari isu escaping bash.
        Variabel `ARGS` (dict) otomatis tersedia di dalam script Python.
        """
        args_json = json.dumps(args or {})
        wrapped_script = (
            "import json, os, sys\n"
            f"os.chdir({self.config.remote_dir!r})\n"
            f"if {self.config.remote_dir!r} not in sys.path:\n"
            f"    sys.path.insert(0, {self.config.remote_dir!r})\n"
            f"ARGS = json.loads({args_json!r})\n"
            + python_code
        )
        b64 = base64.b64encode(wrapped_script.encode("utf-8")).decode("ascii")
        cmd = build_remote_python_command(self.config.remote_dir, b64)
        if log_cb:
            log_cb(f"$ [remote-python] executing helper via {self.config.remote_dir}/.venv/bin/python")

        def _filtered_log(line: str) -> None:
            if not log_cb:
                return
            # Sembunyikan baris perintah mentah base64 dan payload besar MDI_JSON:
            if line.startswith("$ PY=") or line.strip().startswith("MDI_JSON:"):
                return
            log_cb(line)

        return self.run_ssh(cmd, timeout=timeout, log_cb=_filtered_log if log_cb else None)

    def extract_json_marker(self, stdout: str, marker: str = "MDI_JSON:") -> dict[str, Any]:
        """Ambil objek JSON yang dicetak helper remote dengan prefix marker tertentu."""
        for line in reversed(stdout.splitlines()):
            s = line.strip()
            if s.startswith(marker):
                payload = s[len(marker):].strip()
                return json.loads(payload)
        raise ValueError(f"Output tidak mengandung marker '{marker}'. Output:\n{stdout[-600:]}")

    # ── REST API Client ───────────────────────────────────────────────

    def rest_request(
        self,
        method: str,
        path: str,
        json_body: Optional[dict[str, Any]] = None,
        timeout: float = 5.0,
    ) -> tuple[int, Any]:
        """Kirim HTTP request ke REST API udara (port 5000). Return (status_code, parsed_json_or_text)."""
        self.check_abort()
        url = f"{self.config.rest_base_url}/{path.lstrip('/')}"
        try:
            resp = requests.request(method=method.upper(), url=url, json=json_body, timeout=timeout)
            try:
                return resp.status_code, resp.json()
            except ValueError:
                return resp.status_code, resp.text
        except requests.RequestException as exc:
            return 0, {"error": str(exc)}

    # ── Quick Probe & Cleanup ─────────────────────────────────────────

    def probe_all(self) -> dict[str, Any]:
        """Cek status koneksi SSH, service systemd, perangkat ALSA, dan REST API sekaligus."""
        info: dict[str, Any] = {
            "ssh_ok": False,
            "ssh_msg": "",
            "service_active": False,
            "alsa_zoom_found": False,
            "alsa_summary": "-",
            "rest_ok": False,
            "rest_state": "OFFLINE",
        }
        ssh_ok, ssh_msg = self.connect_ssh(timeout=5.0)
        info["ssh_ok"] = ssh_ok
        info["ssh_msg"] = ssh_msg

        if ssh_ok:
            svc = shlex.quote(self.config.systemd_service)
            res = self.run_ssh(
                f"systemctl is-active {svc} 2>/dev/null || true; echo '---'; arecord -l 2>/dev/null || true",
                timeout=6.0,
            )
            parts = res.stdout.split("---")
            svc_state = parts[0].strip() if parts else ""
            alsa_out = parts[1].strip() if len(parts) > 1 else ""
            info["service_active"] = svc_state == "active"
            for ln in alsa_out.splitlines():
                if "card " in ln.lower() and ("h8" in ln.lower() or "h6" in ln.lower() or "zoom" in ln.lower()):
                    info["alsa_zoom_found"] = True
                    info["alsa_summary"] = ln.strip()
                    break

        code, body = self.rest_request("GET", "/system/status", timeout=2.5)
        if code == 200 and isinstance(body, dict) and body.get("success"):
            info["rest_ok"] = True
            data = body.get("data") or {}
            info["rest_state"] = "RECORDING" if data.get("is_recording") else "IDLE"

        return info

    def cleanup_remote_temp(self, log_cb: LogCallback = None) -> None:
        """Bersihkan proses arecord uji yang menggantung dan direktori /tmp/mdi_test_*."""
        if not self.is_ssh_connected():
            return
        try:
            self.run_ssh(
                "rm -rf /tmp/mdi_test_* /tmp/power_test.wav /tmp/t_mic01 2>/dev/null || true",
                timeout=6.0,
                log_cb=log_cb,
            )
        except Exception:
            pass

    # ── Guardrails: Service State & Config Backup ─────────────────────

    def is_service_active(self, service_name: Optional[str] = None) -> bool:
        target = service_name or self.config.systemd_service
        svc = shlex.quote(target)
        res = self.run_ssh(f"systemctl is-active {svc} 2>/dev/null || true", timeout=6.0)
        return res.stdout.strip() == "active"

    def set_service_running(
        self,
        should_run: bool,
        log_cb: LogCallback = None,
        service_name: Optional[str] = None,
        wait_rest: bool = True,
    ) -> None:
        target = service_name or self.config.systemd_service
        svc = shlex.quote(target)
        action = "start" if should_run else "stop"
        if log_cb:
            log_cb(f"[Guard] Mengatur {target} -> {action}...")
        self.run_sudo(f"systemctl {action} {svc}", timeout=20.0, log_cb=log_cb)
        if should_run and wait_rest:
            # Tunggu hingga REST API siap merespons (maks 12 detik)
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                self.check_abort()
                code, _ = self.rest_request("GET", "/system/status", timeout=1.5)
                if code == 200:
                    break
                time.sleep(0.8)
        else:
            time.sleep(0.6)

    @contextmanager
    def ensure_service_mode(
        self,
        mode: str,
        log_cb: LogCallback = None,
        service_name: Optional[str] = None,
        wait_rest: bool = True,
    ):
        """
        Context manager untuk memastikan systemd unit berada pada mode yang dibutuhkan:
          - "stopped" : matikan sementara jika sedang aktif, lalu pulihkan setelah blok selesai.
          - "running" : nyalakan jika sedang mati, lalu pulihkan ke kondisi awal bila tadinya mati.
          - "any"     : tidak mengubah state service.
        """
        if mode not in ("stopped", "running"):
            yield
            return

        was_active = self.is_service_active(service_name=service_name)
        changed = False
        try:
            if mode == "stopped" and was_active:
                self.set_service_running(False, log_cb=log_cb, service_name=service_name, wait_rest=wait_rest)
                changed = True
            elif mode == "running" and not was_active:
                self.set_service_running(True, log_cb=log_cb, service_name=service_name, wait_rest=wait_rest)
                changed = True
            yield
        finally:
            if changed:
                try:
                    # Gunakan koneksi walaupun baru selesai; jangan terblokir oleh abort_event saat restore
                    was_aborted = self.abort_event.is_set()
                    self.abort_event.clear()
                    try:
                        self.set_service_running(was_active, log_cb=log_cb, service_name=service_name, wait_rest=wait_rest)
                    finally:
                        if was_aborted:
                            self.abort_event.set()
                except Exception as exc:
                    if log_cb:
                        log_cb(f"[Guard WARN] Gagal memulihkan state service: {exc}")

    @contextmanager
    def config_backup_guard(self, log_cb: LogCallback = None):
        """Backup drone_config_override.json sebelum test dan wajib restore setelah selesai."""
        cfg_file = f"{self.config.remote_dir}/drone_system/config/drone_config_override.json"
        bak_file = f"/tmp/mdi_test_cfg_backup_{int(time.time() * 1000)}.json"
        q_cfg = shlex.quote(cfg_file)

        res = self.run_ssh(
            f"if [ -f {q_cfg} ]; then cp -f {q_cfg} {bak_file} && echo HAD_FILE; else rm -f {bak_file} && echo NO_FILE; fi",
            timeout=6.0,
        )
        had_file = "HAD_FILE" in res.stdout
        if log_cb:
            log_cb(f"[Guard] Snapshot konfigurasi disimpan ({'existing' if had_file else 'clean default'}).")

        try:
            yield
        finally:
            was_aborted = self.abort_event.is_set()
            self.abort_event.clear()
            try:
                if had_file:
                    self.run_ssh(f"if [ -f {bak_file} ]; then cp -f {bak_file} {q_cfg} && rm -f {bak_file}; fi", timeout=6.0)
                else:
                    self.run_ssh(f"rm -f {q_cfg} {bak_file}", timeout=6.0)
                if log_cb:
                    log_cb("[Guard] Konfigurasi drone_config_override.json dipulihkan ke kondisi semula.")
            except Exception as exc:
                if log_cb:
                    log_cb(f"[Guard WARN] Gagal restore konfigurasi: {exc}")
            finally:
                if was_aborted:
                    self.abort_event.set()

    def wait_for_reboot(
        self,
        log_cb: LogCallback = None,
        offline_wait_sec: float = 25.0,
        reconnect_timeout_sec: float = 120.0,
    ) -> tuple[bool, float]:
        """Kirim perintah sudo reboot dan tunggu hingga SSH tersambung kembali."""
        t0 = time.monotonic()
        if log_cb:
            log_cb("[Reboot] Mengirim perintah 'sudo reboot' ke Raspberry Pi...")
        try:
            self.run_sudo("reboot", timeout=6.0, log_cb=log_cb)
        except Exception:
            pass

        self.disconnect_ssh()

        # Tunggu sebentar agar Raspi benar-benar turun
        down_deadline = time.monotonic() + offline_wait_sec
        if log_cb:
            log_cb("[Reboot] Menunggu Raspberry Pi shutdown...")
        time.sleep(5.0)
        while time.monotonic() < down_deadline:
            self.check_abort()
            ok, _ = self.connect_ssh(timeout=2.0)
            if not ok:
                break
            self.disconnect_ssh()
            time.sleep(1.5)

        if log_cb:
            log_cb("[Reboot] Raspberry Pi sedang booting. Mencoba reconnect SSH secara berkala...")

        up_deadline = time.monotonic() + reconnect_timeout_sec
        while time.monotonic() < up_deadline:
            self.check_abort()
            ok, msg = self.connect_ssh(timeout=4.0)
            if ok:
                res = self.run_ssh("uptime -p 2>/dev/null || uptime", timeout=5.0)
                if res.exit_code == 0:
                    elapsed = time.monotonic() - t0
                    if log_cb:
                        log_cb(f"[Reboot] SSH kembali online dalam {elapsed:.1f}s ({res.stdout.strip()}).")
                    return True, elapsed
            time.sleep(3.0)

        return False, time.monotonic() - t0
