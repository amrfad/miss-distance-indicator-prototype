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


if __name__ == "__main__":
    unittest.main(verbosity=2)
