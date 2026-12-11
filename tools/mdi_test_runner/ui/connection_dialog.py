"""
Connection Settings Dialog for Raspberry Pi Target (SSH + REST).
Memindahkan form konfigurasi koneksi yang jarang diubah keluar dari Top Bar
agar area kerja utama tetap lega dan tenang.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.models import ConnectionConfig


class ConnectionSettingsDialog(QDialog):
    def __init__(self, config: ConnectionConfig, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Pengaturan Koneksi Target (Raspberry Pi)")
        self.setMinimumWidth(460)
        self._config = ConnectionConfig(
            host=config.host,
            ssh_port=config.ssh_port,
            username=config.username,
            password=config.password,
            remote_dir=config.remote_dir,
            rest_port=config.rest_port,
            systemd_service=config.systemd_service,
            sdr_systemd_service=config.sdr_systemd_service,
            d_max_meters=config.d_max_meters,
            link_type=config.link_type,
            ground_serial_port=config.ground_serial_port,
            ground_baudrate=config.ground_baudrate,
        )
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        subtitle = QLabel("Koneksi SSH digunakan untuk kontrol OS/ALSA/systemd; REST port 5000 untuk API konfigurasi.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 500;")
        root.addWidget(subtitle)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._txt_host = QLineEdit(self._config.host)
        self._txt_host.setPlaceholderText("raspberrypi atau 192.168.x.x")

        self._txt_user = QLineEdit(self._config.username)

        self._txt_pass = QLineEdit(self._config.password)
        self._txt_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._txt_pass.setPlaceholderText("Password SSH (tidak disimpan ke disk)")

        self._txt_rdir = QLineEdit(self._config.remote_dir)

        ports_row = QHBoxLayout()
        ports_row.setSpacing(10)
        self._spn_ssh_port = QSpinBox()
        self._spn_ssh_port.setRange(1, 65535)
        self._spn_ssh_port.setValue(int(self._config.ssh_port))
        self._spn_rest_port = QSpinBox()
        self._spn_rest_port.setRange(1, 65535)
        self._spn_rest_port.setValue(int(self._config.rest_port))
        ports_row.addWidget(QLabel("SSH:"))
        ports_row.addWidget(self._spn_ssh_port)
        ports_row.addSpacing(8)
        ports_row.addWidget(QLabel("REST:"))
        ports_row.addWidget(self._spn_rest_port)
        ports_row.addStretch()

        self._txt_svc = QLineEdit(self._config.systemd_service)
        self._txt_sdr_svc = QLineEdit(self._config.sdr_systemd_service)
        self._txt_sdr_svc.setPlaceholderText("Opsional, mis. sdr_non_gpl.service")

        self._cmb_link = QComboBox()
        self._cmb_link.addItems(["SIYI", "SDR"])
        idx = self._cmb_link.findText(self._config.link_type.upper())
        if idx >= 0:
            self._cmb_link.setCurrentIndex(idx)

        self._txt_gport = QLineEdit(self._config.ground_serial_port)
        self._txt_gport.setPlaceholderText("Kosong = auto-detect (mis. COM5)")

        self._spn_baud = QSpinBox()
        self._spn_baud.setRange(9600, 921600)
        self._spn_baud.setValue(int(self._config.ground_baudrate))

        form.addRow("Host / IP:", self._txt_host)
        form.addRow("Username:", self._txt_user)
        form.addRow("SSH Password:", self._txt_pass)
        form.addRow("Remote Dir:", self._txt_rdir)
        form.addRow("Port:", ports_row)
        form.addRow("Systemd Unit:", self._txt_svc)
        form.addRow("SDR Systemd Unit:", self._txt_sdr_svc)
        form.addRow("Link E2E (H3):", self._cmb_link)
        form.addRow("COM Port Darat:", self._txt_gport)
        form.addRow("Baudrate SIYI:", self._spn_baud)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setText("Simpan & Tes Koneksi")
            ok_btn.setStyleSheet(
                "QPushButton { background-color: #2563eb; color: #ffffff; border-radius: 6px; padding: 6px 14px; font-weight: 600; }"
                "QPushButton:hover { background-color: #1d4ed8; }"
            )
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn:
            cancel_btn.setText("Batal")

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def get_config(self) -> ConnectionConfig:
        self._config.host = self._txt_host.text().strip() or "raspberrypi"
        self._config.username = self._txt_user.text().strip() or "pi"
        self._config.password = self._txt_pass.text()
        self._config.remote_dir = self._txt_rdir.text().strip() or "/home/pi/Documents/mdi-drone/udara"
        self._config.ssh_port = int(self._spn_ssh_port.value())
        self._config.rest_port = int(self._spn_rest_port.value())
        self._config.systemd_service = self._txt_svc.text().strip() or "mdi_drone_non_gpl.service"
        self._config.sdr_systemd_service = self._txt_sdr_svc.text().strip()
        self._config.link_type = self._cmb_link.currentText().strip() or "SIYI"
        self._config.ground_serial_port = self._txt_gport.text().strip()
        self._config.ground_baudrate = int(self._spn_baud.value())
        return self._config
