"""
Handler Registry Initialization & Lookup.
"""

from __future__ import annotations

from ..core.models import TestCaseSpec
from .base import BaseTestHandler, list_registered_handlers
from .generic_manual import GenericManualHandler

# Import seluruh modul handler agar decorator @register_handler tereksekusi
from . import hw_os as _hw_os  # noqa: F401
from . import mic_channel as _mic_channel  # noqa: F401
from . import pipeline as _pipeline  # noqa: F401
from . import stress_fault as _stress_fault  # noqa: F401
from . import e2e_transceiver as _e2e_transceiver  # noqa: F401

_FALLBACK_MANUAL = GenericManualHandler()


def get_handler_for_spec(spec: TestCaseSpec) -> BaseTestHandler:
    """
    Ambil handler terdaftar untuk spec.tc_id.
    Jika tidak ada (mis. test case baru ditambahkan di Excel), otomatis
    kembalikan GenericManualHandler agar langsung bisa dijalankan secara manual!
    """
    reg = list_registered_handlers()
    return reg.get(spec.tc_id.strip().upper(), _FALLBACK_MANUAL)
