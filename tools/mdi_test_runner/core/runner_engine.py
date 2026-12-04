"""
Background QThread Workers for MDI Integration Test Runner.

Memisahkan eksekusi SSH/REST dari GUI thread:
- BatchAutoWorker: menjalankan daftar TC otomatis secara berurutan, otomatis melewati
  TC yang tidak sesuai profil HW aktif, dan berhenti untuk menyerahkan kendali ke
  antrean interaktif ketika bertemu TC Semi-Manual / Manual.
- SingleActionWorker: menjalankan 1 eksekusi handler (baik otomatis, 1 step tap wizard,
  1 capture semi-manual, maupun sub-action manual monitor) dengan sinyal live log.
- ProbeWorker: memeriksa koneksi SSH, service systemd, ALSA, dan REST API di background.
"""

from __future__ import annotations

import threading
from typing import Any, Optional

from PySide6.QtCore import QThread, Signal

from ..handlers import get_handler_for_spec
from ..handlers.base import HandlerContext
from .models import ConnectionConfig, HandlerOutcome, TestCaseSpec
from .transport import HybridTransport, TestAbortedError


class ProbeWorker(QThread):
    finished_probe = Signal(dict)

    def __init__(self, config: ConnectionConfig, parent=None):
        super().__init__(parent)
        self._config = config

    def run(self) -> None:
        tr = HybridTransport(self._config)
        try:
            info = tr.probe_all()
        except Exception as exc:
            info = {"ssh_ok": False, "ssh_msg": str(exc), "rest_ok": False, "rest_state": "OFFLINE"}
        finally:
            tr.disconnect_ssh()
        self.finished_probe.emit(info)


class SingleActionWorker(QThread):
    log_line = Signal(str)
    progress_text = Signal(str)
    action_done = Signal(str, object)   # (tc_id, HandlerOutcome)
    action_aborted = Signal(str, str)   # (tc_id, reason)

    def __init__(
        self,
        config: ConnectionConfig,
        spec: TestCaseSpec,
        active_hw: str,
        params: Optional[dict[str, Any]] = None,
        abort_event: Optional[threading.Event] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._config = config
        self._spec = spec
        self._active_hw = active_hw
        self._params = params or {}
        self.abort_event = abort_event or threading.Event()

    def request_abort(self) -> None:
        self.abort_event.set()

    def run(self) -> None:
        tr = HybridTransport(self._config, abort_event=self.abort_event)
        handler = get_handler_for_spec(self._spec)
        ctx = HandlerContext(
            transport=tr,
            spec=self._spec,
            active_hw=self._active_hw,
            log_fn=self.log_line.emit,
            progress_fn=self.progress_text.emit,
            params=self._params,
        )
        try:
            outcome = handler.execute(ctx)
            self.action_done.emit(self._spec.tc_id, outcome)
        except TestAbortedError as exc:
            tr.cleanup_remote_temp()
            self.action_aborted.emit(self._spec.tc_id, str(exc))
        except Exception as exc:
            outcome = HandlerOutcome(
                suggested_status="FAIL",
                actual_summary=f"Exception: {exc}",
                raw_log=str(exc),
            )
            self.action_done.emit(self._spec.tc_id, outcome)
        finally:
            tr.disconnect_ssh()


class BatchAutoWorker(QThread):
    """
    Menjalankan antrean TestCaseSpec yang auto-capable secara berurutan.
    Menggunakan satu koneksi HybridTransport bersama agar efisien, serta
    mengembalikan daftar TC interaktif (semi-manual/manual) yang perlu dilanjutkan
    secara operator-paced setelah batch otomatis selesai.
    """
    tc_started = Signal(str)                 # tc_id
    log_line = Signal(str, str)              # tc_id, line
    progress_text = Signal(str, str)         # tc_id, progress
    tc_finished = Signal(str, object)        # tc_id, HandlerOutcome
    tc_skipped_hw = Signal(str, str)         # tc_id, reason
    batch_completed = Signal(list, bool)     # (remaining_interactive_tc_ids, was_aborted)

    def __init__(
        self,
        config: ConnectionConfig,
        specs: list[TestCaseSpec],
        active_hw: str,
        skip_incompatible_hw: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._config = config
        self._specs = specs
        self._active_hw = active_hw
        self._skip_incompatible_hw = skip_incompatible_hw
        self.abort_event = threading.Event()

    def request_abort(self) -> None:
        self.abort_event.set()

    def run(self) -> None:
        tr = HybridTransport(self._config, abort_event=self.abort_event)
        interactive_queue: list[str] = []
        aborted = False

        try:
            for spec in self._specs:
                if self.abort_event.is_set():
                    aborted = True
                    break

                handler = get_handler_for_spec(spec)
                compatible, reason = handler.check_hw(self._active_hw, spec)
                if not compatible and self._skip_incompatible_hw:
                    self.tc_skipped_hw.emit(spec.tc_id, reason)
                    continue

                if not handler.is_auto_capable:
                    interactive_queue.append(spec.tc_id)
                    continue

                self.tc_started.emit(spec.tc_id)
                ctx = HandlerContext(
                    transport=tr,
                    spec=spec,
                    active_hw=self._active_hw,
                    log_fn=lambda msg, tid=spec.tc_id: self.log_line.emit(tid, msg),
                    progress_fn=lambda txt, tid=spec.tc_id: self.progress_text.emit(tid, txt),
                )
                try:
                    outcome = handler.execute(ctx)
                    self.tc_finished.emit(spec.tc_id, outcome)
                except TestAbortedError:
                    aborted = True
                    tr.cleanup_remote_temp()
                    break
                except Exception as exc:
                    self.tc_finished.emit(
                        spec.tc_id,
                        HandlerOutcome(
                            suggested_status="FAIL",
                            actual_summary=f"Exception: {exc}",
                            raw_log=str(exc),
                        ),
                    )
        finally:
            tr.disconnect_ssh()

        self.batch_completed.emit(interactive_queue, aborted)
