"""
Tests for RaspiConfigPanel conditional visibility (SDR vs ONLINE/Serial vs OFFLINE).
"""

import sys
import os
import unittest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

app = QApplication.instance() or QApplication(sys.argv)

from darat.ui.config_raspi import RaspiConfigPanel


class TestRaspiConfigPanelConditionalUI(unittest.TestCase):
    def setUp(self):
        self.panel = RaspiConfigPanel()

    def test_visibility_sdr_mode(self):
        self.panel.operation_mode.setCurrentText("SDR")
        self.assertFalse(self.panel._sdr_section.isHidden())
        self.assertTrue(self.panel._serial_container.isHidden())

    def test_visibility_online_serial_mode(self):
        self.panel.operation_mode.setCurrentText("ONLINE")
        self.assertTrue(self.panel._sdr_section.isHidden())
        self.assertFalse(self.panel._serial_container.isHidden())

    def test_visibility_offline_mode(self):
        self.panel.operation_mode.setCurrentText("OFFLINE")
        self.assertTrue(self.panel._sdr_section.isHidden())
        self.assertTrue(self.panel._serial_container.isHidden())

    def test_visibility_updated_via_set_config(self):
        self.panel.set_config({"operation_mode": "ONLINE"})
        self.assertTrue(self.panel._sdr_section.isHidden())
        self.assertFalse(self.panel._serial_container.isHidden())

        self.panel.set_config({"operation_mode": "SDR"})
        self.assertFalse(self.panel._sdr_section.isHidden())
        self.assertTrue(self.panel._serial_container.isHidden())

    def test_debug_timing_toggle_and_roundtrip_without_restart(self):
        """IT-GUI-05: Debug timing mode toggles path input and round-trips without restart."""
        self.assertFalse(self.panel.debug_timing_log.isChecked())
        self.assertFalse(self.panel.debug_timing_csv_path.isEnabled())

        self.panel.debug_timing_log.setChecked(True)
        self.assertTrue(self.panel.debug_timing_csv_path.isEnabled())

        self.panel.set_config({
            "debug_timing_log": True,
            "debug_timing_csv_path": "/home/pi/env_45c.csv",
        })
        self.assertTrue(self.panel.debug_timing_log.isChecked())
        self.assertTrue(self.panel.debug_timing_csv_path.isEnabled())
        self.assertEqual(self.panel.debug_timing_csv_path.text(), "/home/pi/env_45c.csv")
        self.assertTrue(self.panel._restart_banner.isHidden())

        values = self.panel._get_values_from_ui()
        self.assertTrue(values["debug_timing_log"])
        self.assertEqual(values["debug_timing_csv_path"], "/home/pi/env_45c.csv")

    def test_patch_response_preserves_existing_ui_state_and_shows_restart_banner(self):
        """IT-GUI-06: ConfigPage._on_drone_config_updated merges updated keys without resetting UI."""
        from darat.ui.pages.config_page import ConfigPage

        page = ConfigPage(rest_client=None)
        page.raspi_config.set_config({"debug_timing_log": True, "chunk_duration_sec": 8.0})

        page._on_drone_config_updated({
            "updated": {"chunk_duration_sec": 10.0},
            "requires_restart": True,
            "restart_params": ["chunk_duration_sec"],
            "message": "RESTART REQUIRED",
        })

        self.assertTrue(page.raspi_config.debug_timing_log.isChecked())
        self.assertEqual(page.raspi_config.chunk_duration_sec.value(), 10.0)
        self.assertFalse(page.raspi_config._restart_banner.isHidden())

    def test_save_emits_only_changed_keys_without_false_restart_banner(self):
        """IT-GUI-07: Toggling only debug_timing_log and saving emits only that diff."""
        self.panel.set_config(self.panel._get_values_from_ui())
        emitted = []
        self.panel.config_save_requested.connect(emitted.append)
        self.panel.debug_timing_log.setChecked(True)
        self.panel._save()

        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0], {"debug_timing_log": True})
        self.assertTrue(self.panel._restart_banner.isHidden())


if __name__ == "__main__":
    unittest.main(verbosity=2)
