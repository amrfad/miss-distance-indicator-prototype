"""
Base classes & plugin registry for Test Case Handlers.

Setiap handler dihubungkan ke ID test case (mis. 'TC-HW-01').
Jika di masa depan pengguna menambahkan baris TC baru di Excel yang belum
memiliki kode handler, get_handler_for_spec() otomatis mengembalikan
GenericManualHandler sehingga TC baru tetap bisa dijalankan secara terpandu.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Type

from ..core.models import HandlerOutcome, TestCaseSpec, check_hw_compatibility
from ..core.transport import HybridTransport


@dataclass
class HandlerContext:
    """Konteks eksekusi yang diteruskan ke setiap handler."""
    transport: HybridTransport
    spec: TestCaseSpec
    active_hw: str
    log_fn: Callable[[str], None] = lambda _msg: None
    progress_fn: Callable[[str], None] = lambda _msg: None
    params: dict[str, Any] = field(default_factory=dict)

    def log(self, message: str) -> None:
        self.log_fn(message)

    def progress(self, text: str) -> None:
        self.progress_fn(text)


class BaseTestHandler:
    """
    Kelas dasar untuk seluruh handler pengujian.

    ui_mode menentukan tampilan interaktif di panel kanan:
      - "auto"                 : Eksekusi langsung otomatis tanpa jeda aksi fisik.
      - "semi_acoustic"        : Countdown visual + rekam 5s + 6-Channel Mic Meter (TC-MIC-02/04/05).
      - "semi_tap_wizard"      : Wizard 6 langkah ketuk mic0..mic5 satu per satu (TC-MIC-03).
      - "semi_pipeline_detect" : Wizard 2 tahap Uji Positif & Negatif EventDetector (TC-INT-03).
      - "semi_tdoa_sanity"     : Tepukan dekat mic referensi + cek fisika tdoa.json (TC-INT-04).
      - "semi_missing_device"  : Precondition Zoom H8 dicabut + verifikasi fault (TC-STR-02).
      - "semi_reboot"          : Konfirmasi sudo reboot + auto reconnect & cek systemd (TC-STR-04).
      - "manual_usb_unplug"    : Assisted Manual cabut USB saat rekam + live monitor (TC-STR-03).
      - "manual_generic"       : Checklist manual universal (fallback untuk TC baru di Excel).
    """

    tc_id: str = ""
    ui_mode: str = "manual_generic"
    service_mode: str = "any"          # "any" | "stopped" | "running"
    needs_config_backup: bool = False
    exact_hw: Optional[str] = None     # Diisi "H0" khusus TC yang mewajibkan device dilepas
    prompt_banner: str = ""            # Instruksi singkat saat rekaman berlangsung
    record_duration_sec: int = 5

    @property
    def is_auto_capable(self) -> bool:
        return self.ui_mode == "auto"

    def check_hw(self, active_hw: str, spec: TestCaseSpec) -> tuple[bool, str]:
        return check_hw_compatibility(active_hw, spec.min_hw, exact_hw=self.exact_hw)

    def execute(self, ctx: HandlerContext) -> HandlerOutcome:
        """Wrapper standar yang mengaktifkan guardrail service & backup config."""
        logs: list[str] = []
        orig_log = ctx.log_fn

        def _tee_log(msg: str) -> None:
            logs.append(msg)
            orig_log(msg)

        ctx.log_fn = _tee_log
        try:
            if self.service_mode in ("stopped", "running") or self.needs_config_backup:
                ok, conn_msg = ctx.transport.connect_ssh()
                if not ok:
                    return HandlerOutcome(
                        suggested_status="BLOCKED",
                        actual_summary=conn_msg,
                        raw_log="\n".join(logs + [conn_msg]),
                    )

            with ctx.transport.ensure_service_mode(self.service_mode, log_cb=_tee_log):
                if self.needs_config_backup:
                    with ctx.transport.config_backup_guard(log_cb=_tee_log):
                        outcome = self.run(ctx)
                else:
                    outcome = self.run(ctx)

            if not outcome.raw_log:
                outcome.raw_log = "\n".join(logs)
            else:
                outcome.raw_log = "\n".join(logs) + "\n" + outcome.raw_log
            return outcome
        finally:
            ctx.log_fn = orig_log

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        raise NotImplementedError


_HANDLER_REGISTRY: dict[str, BaseTestHandler] = {}


def register_handler(tc_id: str) -> Callable[[Type[BaseTestHandler]], Type[BaseTestHandler]]:
    """Decorator untuk mendaftarkan class handler ke ID Test Case tertentu."""
    def _decorator(cls: Type[BaseTestHandler]) -> Type[BaseTestHandler]:
        cls.tc_id = tc_id
        _HANDLER_REGISTRY[tc_id.upper()] = cls()
        return cls
    return _decorator


def list_registered_handlers() -> dict[str, BaseTestHandler]:
    return dict(_HANDLER_REGISTRY)
