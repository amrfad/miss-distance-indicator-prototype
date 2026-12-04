"""
[IT-GUI-04..09] Offscreen PySide6 tests for LaptopConfigPanel and serial port classification helpers.
"""

from types import SimpleNamespace

import pytest
import serial.tools.list_ports

from darat.io.serial_manager import format_port_label, is_bluetooth_port, is_usb_port
from darat.ui.config_laptop import LaptopConfigPanel

pytestmark = pytest.mark.gui


def _mock_port(device: str, description: str = "", hwid: str = "", vid=None, pid=None):
    return SimpleNamespace(
        device=device,
        description=description,
        hwid=hwid,
        vid=vid,
        pid=pid,
        manufacturer="",
    )


def test_when_panel_created_then_serial_port_combobox_is_editable(qapp):
    """IT-GUI-04: LaptopConfigPanel allows manual serial port entry via editable QComboBox."""
    panel = LaptopConfigPanel()
    assert panel.serial_port.isEditable() is True


def test_when_refresh_serial_ports_called_then_returns_non_empty_selection(qapp):
    """IT-GUI-05: Refreshing serial ports produces a valid string selection."""
    panel = LaptopConfigPanel()
    panel.refresh_serial_ports()
    val = panel._get_serial_port_value()
    assert isinstance(val, str) and len(val) > 0


def test_when_set_config_and_custom_port_applied_then_ui_reflects_values(qapp):
    """IT-GUI-06: Config values and custom typed ports round-trip through UI widgets."""
    panel = LaptopConfigPanel()
    panel.set_config({"serial_port": "COM15", "baud_rate": 115200, "serial_timeout": 2.0})
    ui_vals = panel._get_values_from_ui()
    assert ui_vals["serial_port"] == "COM15"
    assert ui_vals["baud_rate"] == 115200
    assert ui_vals["serial_timeout"] == 2.0

    panel.serial_port.setCurrentText("/dev/ttyUSB9")
    assert panel._get_serial_port_value() == "/dev/ttyUSB9"


def test_when_bluetooth_and_usb_ports_classified_then_helpers_distinguish_cleanly():
    """IT-GUI-07: Port helpers identify Bluetooth vs USB UART bridges and format readable labels."""
    bt_port = _mock_port("COM4", "Standard Serial over Bluetooth link", "BTHMODEM\\...")
    usb_port = _mock_port("COM3", "Silicon Labs CP210x USB to UART Bridge", "USB VID:PID=10C4:EA60", vid=0x10C4, pid=0xEA60)

    assert is_bluetooth_port(bt_port) is True
    assert is_bluetooth_port(usb_port) is False
    assert is_usb_port(usb_port) is True
    assert is_usb_port(bt_port) is False
    assert format_port_label(usb_port) == "COM3 — Silicon Labs CP210x USB to UART Bridge"


def test_when_comports_populated_then_bluetooth_filtered_and_usb_labeled(qapp, monkeypatch):
    """IT-GUI-08: Default port list filters out Bluetooth COM ports and selects labeled USB port."""
    bt_port = _mock_port("COM4", "Standard Serial over Bluetooth link", "BTHMODEM\\...")
    usb_port = _mock_port("COM3", "Silicon Labs CP210x USB to UART Bridge", "USB VID:PID=10C4:EA60", vid=0x10C4, pid=0xEA60)
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda: [bt_port, usb_port])

    panel = LaptopConfigPanel()
    panel.serial_port.clear()
    panel._update_serial_port_selection("COM3")

    item_data = [panel.serial_port.itemData(i) for i in range(panel.serial_port.count())]
    assert "COM3" in item_data
    assert "COM4" not in item_data
    assert panel.serial_port.currentText() == "COM3 — Silicon Labs CP210x USB to UART Bridge"
    assert panel._get_serial_port_value() == "COM3"


def test_when_comm_backend_toggled_then_sdr_and_serial_containers_switch_visibility(qapp):
    """IT-GUI-09: Toggling comm_backend between SERIAL and SDR switches container visibility."""
    panel = LaptopConfigPanel()
    assert panel._sdr_container.isHidden() is True
    assert panel._serial_container.isHidden() is False

    panel.comm_backend.setCurrentText("SDR")
    assert panel._sdr_container.isHidden() is False
    assert panel._serial_container.isHidden() is True

    panel.set_config({"comm_backend": "SERIAL"})
    assert panel._sdr_container.isHidden() is True
    assert panel._serial_container.isHidden() is False


def test_when_sdr_and_multilat_schema_fields_set_then_ui_roundtrips_values(qapp):
    """IT-GUI-10: SDR and multilateration config fields round-trip cleanly through LaptopConfigPanel."""
    panel = LaptopConfigPanel()
    panel.set_config({
        "comm_backend": "SDR",
        "sdr_ipc_host": "127.0.0.2",
        "sdr_connect_timeout": 45.0,
        "multilat_aggregate": "mean",
        "multilat_max_norm": 350.0,
    })
    ui_vals = panel._get_values_from_ui()
    assert ui_vals["sdr_ipc_host"] == "127.0.0.2"
    assert ui_vals["sdr_connect_timeout"] == 45.0
    assert ui_vals["multilat_aggregate"] == "mean"
    assert ui_vals["multilat_max_norm"] == 350.0
