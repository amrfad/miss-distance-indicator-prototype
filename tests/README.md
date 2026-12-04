# Testing Guide — MDI Prototype

Pengujian di repositori ini dibagi menjadi **2 tier yang terpisah tegas**:

1. **Automated Suite (`tests/`)** — Dijalankan via `pytest` di mesin pengembangan/CI tanpa hardware fisik.
2. **HIL & Field Acceptance Runner (`tools/mdi_test_runner/`)** — Aplikasi desktop PySide6 untuk pengujian Hardware-in-the-Loop (Raspberry Pi + Zoom H8 + 6 Mic) berbasis workbook kanonik `docs/testing/udara_hw_sw_integration_test_cases.xlsx`.

---

## Menjalankan Automated Tests (`pytest`)

Konfigurasi terpusat berada di [`pyproject.toml`](../pyproject.toml) (`testpaths = ["tests"]`, `pythonpath = [".", "udara"]`), sehingga **tidak perlu** mengatur `PYTHONPATH` secara manual:

```powershell
# Seluruh automated suite
pytest -v

# Fast feedback loop (unit & protokol murni, tanpa GUI offscreen / IPC subprocess)
pytest -m "not gui and not integration"

# Per subsistem / modul
pytest tests/udara/ -v
pytest tests/darat/ -v
pytest tests/tools/ -v
```

### Menjalankan HIL & Semi-Manual Field Runner
```powershell
$env:MDI_TEST_SSH_PASS = "<password_ssh_raspi>"   # opsional
python tools/mdi_test_runner/main.py
```

---

## Peta Kategori Non-Redundan (Siap Dicatat ke Excel)

Setiap test memiliki ID kategori terstruktur pada docstring-nya agar mudah direkap ke Excel:

| Kode ID | Layer | Kategori | Subsistem | File Target |
| :---: | :---: | :--- | :---: | :--- |
| `UT-DSP-xx` | L1 Unit | Audio DSP, Noise Filter, & Event Detection | Udara | `tests/udara/test_audio_processor.py`, `tests/udara/test_filters.py`, `tests/udara/test_event_detector.py` |
| `UT-TDOA-xx` | L1 Unit | Estimasi TDOA (GCC-PHAT & ECCCT) | Udara | `tests/udara/test_tdoa.py`, `tests/udara/test_eccct.py` |
| `UT-SSL-xx` | L1 Unit | Sound Source Localization & Kalibrasi Geometri | Darat | `tests/darat/test_ssl_solvers.py`, `tests/darat/test_calibration.py` |
| `UT-CFG-xx` | L1 Unit | Manajemen Konfigurasi | Udara & Darat | `tests/udara/test_drone_config.py`, `tests/darat/test_ground_config.py` |
| `UT-IO-xx` | L2 Protocol | Protokol Serial, File Transfer, JSON Framing, & Session Merge | Udara & Darat | `tests/udara/test_serial_protocol.py`, `tests/darat/test_file_transfer.py`, `tests/darat/test_json_receiver.py`, `tests/darat/test_session_merger.py` |
| `IT-COM-xx` | L2 Integration | Integrasi Komunikasi (Air/Ground SDR IPC & Pipeline Darat) | Udara & Darat | `tests/udara/test_air_sdr_link.py`, `tests/darat/test_sdr_bridge.py`, `tests/darat/test_integration_darat.py` |
| `IT-GUI-xx` | L2 GUI | Antarmuka Desktop PySide6 (Offscreen) | Darat | `tests/darat/test_ui_command_page.py`, `tests/darat/test_ui_config_panel.py`, `tests/darat/test_ui_visualize_2d.py` |
| `IT-TOOL-xx` | L2 Tooling | Validasi Test Runner & Katalog Excel | Tools | `tests/tools/test_mdi_test_runner.py` |
| `TC-HW/MIC/INT/STR` | L3 HIL | Integrasi HW-SW Raspi + Zoom H8 + 6 Mic | Udara (HW) | `tools/mdi_test_runner/` + `docs/testing/udara_hw_sw_integration_test_cases.xlsx` |

---

## Aturan Anti-Slop Saat Menambah Test Baru

1. **Uji kontrak publik (Black-Box)**, bukan method/atribut privat (`_helper` atau `_cache`).
2. **Jangan gunakan `time.sleep()`** untuk sinkronisasi IPC/thread — gunakan `threading.Event.wait(timeout=...)` atau polling ber-timeout (`time.monotonic()`).
3. **Wajib deterministic**: gunakan `np.random.default_rng(<seed>)` atau factory di `tests/helpers/` (`signal_factories.py`, `tdoa_factories.py`, `chunk_factories.py`).
4. **Isolasi disk & state**: gunakan `tmp_path` Pytest dan fixture reset untuk singleton (seperti `get_global_config_manager()`).
5. **Padatkan variasi input** menggunakan `@pytest.mark.parametrize` dan beri marker `unit`, `integration`, atau `gui`.
