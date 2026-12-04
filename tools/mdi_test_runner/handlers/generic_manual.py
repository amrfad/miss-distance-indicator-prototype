"""
Fallback Generic Manual Handler.
Otomatis menangani TC bertipe Manual murni maupun TC baru yang ditambahkan di Excel.
"""

from __future__ import annotations

from ..core.models import HandlerOutcome
from .base import BaseTestHandler, HandlerContext


class GenericManualHandler(BaseTestHandler):
    ui_mode = "manual_generic"
    service_mode = "any"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        return HandlerOutcome(
            suggested_status="NOT RUN",
            actual_summary="",
            raw_log="Manual test case — dieksekusi & dinilai langsung oleh operator.",
        )
