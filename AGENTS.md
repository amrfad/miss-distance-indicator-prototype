# AGENTS.md — AI Agent Reference Guide
## Miss Distance Indicator Prototype

> Dokumen ini adalah acuan utama untuk AI agent (Copilot, Antigravity, dsb.) yang akan
> memodifikasi, memperluas, atau debug codebase ini. Baca sebelum membuat perubahan apapun.

---

## 1. Gambaran Sistem

Sistem ini terdiri dari **dua subsistem** yang berjalan di perangkat terpisah:

| Subsistem | Direktori | Platform | Fungsi |
|-----------|-----------|----------|--------|
| **Darat (Ground Unit)** | `darat/` | Windows/Linux | GUI PyQt6 untuk konfigurasi (REST/Serial), command kontrol, pemrosesan TDOA, dan visualisasi |
| **Udara (Drone Unit)** | `udara/` | Linux (Raspberry Pi) | Merekam audio multi-channel, mendeteksi event, menghitung TDOA, mengirim ke ground |

Kedua subsistem berkomunikasi via **serial port** (UART) menggunakan protokol START/END marker.

### Alur Data Keseluruhan
```
[Drone] Audio Recording (arecord)
      ↓
[Drone] Channel Extraction + Noise Reduction (AudioProcessor)
      ↓
[Drone] Event Detection via RMS fusion (EventDetector)
      ↓
[Drone] TDOA Calculation GCC-PHAT (calculate_all_tdoa)
      ↓
[Drone] Serial TX → JSON dengan [START]/[END] marker (SerialCommunicator)
      ↓
[Ground] Serial RX → JSON buffering (JsonReceiver)
      ↓
[Ground] Bucher-Misra 3D + Clustering (process_event_tdoa)
      ↓
[Ground] 3D/2D Visualization (visualize_3d, visualize_2d_projections)
```

---

## 2. Struktur Direktori

```
Prototype/
├── AGENTS.md                     ← dokumen ini
├── darat/                        ← Ground Unit (working version)
│   ├── __init__.py
│   ├── main.py                   ← Entry point: python darat/main.py (PySide6 launcher)
│   ├── visualize_results.py      ← Matplotlib visualization
│   ├── core/                     ← Konfigurasi & state management
│   │   ├── config.py             ← Konstanta Ground Unit
│   │   ├── config_manager.py     ← Konfigurasi dinamis
│   │   └── file_transfer.py      ← Penerimaan & perutean berkas serial
│   ├── io/                       ← Komunikasi serial & I/O
│   │   ├── serial_manager.py     ← Driver Serial port
│   │   └── json_receiver.py      ← Parser data JSON [START]/[END]
│   ├── localization/                      ← Algoritma Sound Source Localization (SSL)
│   │   ├── process_json_tdoa.py  ← Orchestrator TDOA solver
│   │   ├── ssl_registry.py       ← Registry plugin SSL
│   │   └── builtin_ssl/          ← Implementasi solver (Bucher-Misra, Consensus, dll)
│   ├── api/                      ← Jaringan & REST Daemon
│   │   ├── config_api.py         ← REST API untuk konfigurasi UI
│   │   └── network_setup.py      ← Automasi Static IP Adapter
│   └── ui/                       ← Package antarmuka pengguna (PySide6)
│       ├── main.py
│       ├── dashboard.py          ← Main window & tab coordinator
│       ├── pages/                ← Layar-layar utama (Config, Command, Process, Visualize)
│       ├── services/             ← Bridge layer (SerialBridge, RestClient)
│       ├── widgets/              ← Komponen UI (StatusPanel, LogPanel, dll)
│       └── styles/               ← File .qss untuk tema antarmuka
├── udara/
│   ├── run_drone_system.py       ← Entry point drone
│   └── drone_system/
│       ├── main.py               ← Orchestrator online/offline mode
│       ├── config_api.py         ← REST API untuk konfigurasi drone
│       ├── network_setup.py      ← Konfigurasi IP drone
│       ├── core/                 ← Konfigurasi & pengendali utama
│       │   ├── config.py         ← Konstanta Drone Unit
│       │   ├── config_manager.py ← Konfigurasi dinamis
│       │   └── controller.py     ← Pipeline: record→process→detect→TDOA→send
│       ├── audio/                ← Audio capture & digital signal processing
│       │   ├── recorder.py       ← arecord subprocess + device probing
│       │   ├── processor.py      ← Channel extraction
│       │   ├── detector.py       ← RMS-based event detection
│       │   └── logger.py         ← JSON/CSV persistence
│       ├── io/                   ← Serial I/O
│       │   ├── serial_handler.py ← Read/write serial command
│       │   └── comms.py          ← File transfer via serial
│       └── tdoa/                 ← Pemrosesan matematika TDOA
│           ├── tdoa.py           ← GCC-PHAT + cross-correlation
│           ├── filter_registry.py← Registry filter noise reduction
│           ├── base_filter.py    ← Kelas dasar plugin filter audio
│           ├── builtin_filters/  ← Filter bawaan (Spectral Gating, Wiener, dll)
│           └── custom_filters/   ← Filter kustom eksternal
├── pyproject.toml                ← Konfigurasi terpusat pytest (testpaths, pythonpath, markers)
├── docs/testing/                 ← Workbook Excel & dokumentasi test kanonik
│   ├── automated_test_cases.xlsx                 ← Katalog automated tests (hasil generator)
│   ├── udara_hw_sw_integration_test_cases.xlsx   ← Katalog 19 TC HIL Udara (Source of Truth)
│   └── udara_hw_sw_integration_test_cases.md
├── tools/
│   ├── export_automated_tests_excel.py           ← Generator Excel dari AST tests/ + pytest junitxml
│   └── mdi_test_runner/                          ← Aplikasi desktop PySide6 HIL & Semi-Manual Runner
└── tests/                        ← SATU-SATUNYA rumah automated tests (pytest)
    ├── README.md                 ← Panduan 2-tier testing & peta 8 kategori
    ├── conftest.py               ← Fixture global (librosa fallback, qapp offscreen, fixtures_dir)
    ├── fixtures/                 ← Static read-only fixtures (sample_tdoa.json, sample_results.txt)
    ├── helpers/                  ← Factories deterministik (signal, tdoa, chunk)
    ├── darat/                    ← Unit, SSL, IO, IPC, & GUI offscreen Darat
    ├── udara/                    ← Unit, DSP, TDOA, config, serial, & Air SDR Link Udara
    └── tools/                    ← Automated tests untuk mdi_test_runner
```

---

## 3. Aturan WAJIB Sebelum Memodifikasi Kode

### 3.1 Konfigurasi — Selalu via Config File

**Darat:** Semua konstanta ada di `darat/core/config.py`
- Posisi mikrofon → `MIC_POSITIONS`
- Command strings → `CMD_STANDBY`, `CMD_START_RECORD`, dst.
- Serial parameters → `BAUD_RATE`, `SERIAL_TIMEOUT`

**Udara:** Semua konstanta ada di `udara/drone_system/core/config.py`
- Device profiles → `DEVICE_PROFILES`, `ACTIVE_PROFILE`
- Audio parameters → `SAMPLE_RATE`, `HOP_LENGTH`, dst.
- Detection thresholds → `DETECT_RATIO`, `FILTER_RATIO`, `MIN_DURATION`

> [!WARNING]
> **JANGAN hardcode konstanta di dalam method/function.** Selalu referensikan dari core/config.py.

### 3.2 Protokol Komunikasi Serial

**Ground → Drone:** Text command (e.g., `"START_REC\n"`)
**Drone → Ground (file JSON):** Binary dengan marker:
```
[START]\n
<json content bytes>
\n[END]\n
```

> [!IMPORTANT]
> Jangan ubah format marker tanpa mengupdate **kedua sisi** sekaligus:
> - Pengirim: `udara/drone_system/io/comms.py` (START_MARKER, END_MARKER)
> - Penerima: `darat/io/json_receiver.py` (deteksi marker `[START]` dan `[END]`)

### 3.3 Working Directory — Jangan `os.chdir()`

Aplikasi PyQt6 menggunakan widget dengan _internal state_ untuk *working directory* masing-masing, bukan variabel global:

```python
# ✅ BENAR (refactored pattern)
json_files = glob.glob(os.path.join(self._working_dir, "*.json"))

# ❌ SALAH (jangan lakukan ini)
os.chdir(directory)
json_files = glob.glob("*.json")
```

### 3.4 Relative Imports di Paket Darat

`darat/` adalah Python package. Gunakan relative imports:
```python
# ✅ BENAR
from .config import MIC_POSITIONS
from .file_transfer import FileTransferManager

# ❌ SALAH
from config import MIC_POSITIONS
import file_transfer
```

---

## 4. Menambah Screen Baru (GUI PyQt6)

1. Buat file `darat/ui/pages/nama_page.py`
2. Buat class yang inherit dari `QWidget`:
```python
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel

class NamaPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Ini Halaman Baru"))
```
3. Export di `darat/ui/pages/__init__.py`
4. Daftarkan di `MainDashboard` (`darat/ui/dashboard.py`):
    - Instansiasi objek *page* tersebut (misal: `self._page_nama = NamaPage()`)
    - Tambahkan ke `QStackedWidget` (`self._stack.addWidget(self._page_nama)`)
    - Tambahkan tombol navigasinya di `_build_sidebar()`
5. Pastikan menggunakan *signal* dan *slot* untuk interaksi dengan proses backend. Gunakan `SerialBridge` atau `RestClient` dari `services/` untuk komunikasi eksternal.

---

## 5. Menambah Command Serial Baru

1. Tambahkan konstanta di `darat/core/config.py`:
```python
CMD_NEW_COMMAND = "NEW_CMD"
```
2. Tambahkan handler di `darat/ui/pages/command_page.py`:
```python
def _new_command(self):
    self._serial.send_command(CMD_NEW_COMMAND)
    self._set_status(f"Status: ... ({CMD_NEW_COMMAND} sent)")
    self.log_message.emit("...", "INFO")
```
3. Tambahkan tombol di array `buttons` dalam `CommandPage._build_ui()`
4. Tambahkan handler di **drone side** `udara/drone_system/main.py` fungsi `process_command()`:
```python
elif command == "NEW_CMD":
    # handle command
    response = "OK:done"
```

---

## 6. Menambah Mikrofon / Mengubah Posisi Mikrofon

Edit `darat/core/config.py`:
```python
MIC_POSITIONS = {
    "mic0": np.array([x, y, z]),
    # ... tambah mic baru
}
```

Edit juga `udara/drone_system/core/config.py`:
- `NUM_MICS_H8` — jumlah mic yang digunakan
- `DEVICE_PROFILES["H8"]["take_indices_6mic"]` — channel indices

---

## 7. Menambah Format File yang Didukung

Edit `darat/core/config.py`:
```python
SUPPORTED_EXTENSIONS = [".mp4", ".wav", ".txt", ".json", ".new_ext"]
```

Edit `darat/core/file_transfer.py` — fungsi `get_file_type()`:
```python
mapping = {
    ".mp4": "Video",
    ".wav": "Audio",
    ".txt": "Text",
    ".json": "JSON",
    ".new_ext": "NewType",  # tambahkan di sini
}
```

---

## 8. Testing — Arsitektur 2-Tier & Standar Anti-Slop

### 8.1 Perbedaan `tests/` vs `tools/mdi_test_runner/`

Pengujian di repositori ini dibagi menjadi **2 tier yang terpisah tegas**. **JANGAN** membuat folder test baru (misal `tests_automated/`) dan **JANGAN** mencampur keduanya:

| Aspek | `tests/` (Automated Suite) | `tools/mdi_test_runner/` (HIL & Field Runner) |
|-------|----------------------------|-----------------------------------------------|
| **Tujuan** | Verifikasi cepat logika software, DSP, SSL, protokol, IPC, & GUI offscreen | Pengujian integrasi **Hardware-in-the-Loop (HIL)** & *field acceptance* di Raspberry Pi + Zoom H8 + 6 Mic |
| **Runner** | `pytest` (konfigurasi di `pyproject.toml`) | Aplikasi desktop PySide6 (`python tools/mdi_test_runner/main.py`) |
| **Ketergantungan HW** | **Nol** (berjalan di Windows/Linux/CI tanpa Raspi & tanpa mic fisik) | Membutuhkan Raspberry Pi via SSH + REST API port 5000 (`H0` / `H1` / `H2`) |
| **Interaksi Manusia** | Sepenuhnya otomatis & non-interaktif | Otomatis + Semi-Manual + Assisted Manual (wizard ketuk mic 0..5, cabut USB, live 6-ch meter, verdict operator) |
| **Katalog Excel** | `docs/testing/automated_test_cases.xlsx` (dibangkitkan dari kode via `tools/export_automated_tests_excel.py`) | `docs/testing/udara_hw_sw_integration_test_cases.xlsx` (*Excel as Source of Truth*, writeback hasil uji) |

### 8.2 Menjalankan Tests & Sinkronisasi Excel

Berkat `pyproject.toml` (`testpaths = ["tests"]`, `pythonpath = [".", "udara"]`), **`pytest` dijalankan langsung dari root tanpa perlu set `PYTHONPATH` manual**:

```powershell
# Seluruh automated suite (unit, protokol, integrasi, GUI offscreen)
pytest -v

# Fast feedback loop (hanya unit & protokol, tanpa GUI / subprocess IPC)
pytest -m "not gui and not integration"

# Per subsistem
pytest tests/udara/ -v
pytest tests/darat/ -v
pytest tests/tools/ -v

# Generate / update workbook Excel automated test cases + status PASS/FAIL terbaru
python tools/export_automated_tests_excel.py

# Jalankan HIL & Semi-Manual Field Runner (ke Raspberry Pi)
python tools/mdi_test_runner/main.py
```

### 8.3 Cara Membuat Test Case yang Baik (Aturan Wajib Anti-Slop)

Saat menambah atau memodifikasi test di `tests/`, ikuti aturan **Contract-First / Anti-Slop** berikut agar terhindar dari *tautological tests* ("data leak" dari implementasi):

1. **Uji Kontrak Publik & Invariant Fisika (Black-Box), Bukan Implementasi Internal:**
   - Panggil API publik (misal `EventDetector.detect_events()`, `JsonReceiver.receive_json()`, `process_event_tdoa()`) dan verifikasi *observable output* (return value, callback, file di disk).
   - **Hindari** menguji method/atribut privat (`_merge_events`, `_buffer`, `_dedup_cache`) kecuali untuk fungsi matematika murni yang memang menjadi kontrak solver.
2. **Dilarang Menulis Test Tautologis atau Toleransi Karet:**
   - **Jangan** membuat test yang hanya mengecek tipe return (`assertIsInstance(x, float)`) jika fungsi itu sudah punya test akurasi numerik.
   - **Jangan** mengakali input agar test selalu lulus (misal memanggil `get_file_type(".MP4".lower())` yang hanya mengetes `.lower()` milik Python).
   - **Jangan** memberi toleransi longgar yang tidak masuk akal secara fisika (misal `+ 0.1` detik pada TDOA = toleransi 34 meter). Gunakan batas fisika nyata (misal `3 / FS` untuk GCC-PHAT atau `< 0.05 m` untuk SSL).
   - **Mutation Mental Check:** Tanyakan *"Jika tanda minus dibalik, threshold digeser, atau state lupa di-reset, apakah test ini benar-benar FAIL?"* Jika tetap PASS, perbaiki assertion-nya.
3. **Wajib Deterministik & Terisolasi:**
   - Gunakan `np.random.default_rng(<seed>)` atau factory di `tests/helpers/` (`signal_factories.py`, `tdoa_factories.py`, `chunk_factories.py`) — **jangan** `np.random.randn()` tanpa seed.
   - Gunakan fixture `tmp_path` untuk file sementara — **jangan** menulis ke `tempfile.gettempdir()` global.
   - Reset singleton (seperti `get_global_config_manager()`) menggunakan fixture `autouse=True` dengan `yield`.
4. **Dilarang `time.sleep()` untuk Sinkronisasi & Dilarang `sys.path.insert()`:**
   - Untuk IPC/thread/subprocess, gunakan `threading.Event.wait(timeout=...)` atau polling loop berbasis `time.monotonic()`.
   - Jangan menambah `sys.path.insert(...)` atau `unittest.TestCase` boilerplate; gunakan `pytest` murni.
5. **Padatkan Variasi Input & Beri Metadata Siap-Excel:**
   - Gabungkan variasi input sejenis dengan `@pytest.mark.parametrize`.
   - Beri marker modul/fungsi (`unit`, `integration`, atau `gui`).
   - Awali docstring fungsi test dengan **ID kategori non-redundan** agar otomatis terpetakan oleh `tools/export_automated_tests_excel.py`:
     - `UT-DSP-xx` (DSP, filter, event detector Udara)
     - `UT-TDOA-xx` (GCC-PHAT & ECCCT Udara)
     - `UT-SSL-xx` (Solver SSL & kalibrasi Darat)
     - `UT-CFG-xx` (ConfigManager Udara & Darat)
     - `UT-IO-xx` (Serial protocol, file transfer, JSON receiver, session merger)
     - `IT-COM-xx` (Integrasi SDR IPC & pipeline end-to-end)
     - `IT-GUI-xx` (PySide6 offscreen GUI Darat)
     - `IT-TOOL-xx` (Validasi `mdi_test_runner` & katalog Excel)
   - Setelah menambah test baru, jalankan `pytest -v` lalu perbarui katalog dengan `python tools/export_automated_tests_excel.py`.

> [!TIP]
> Untuk detail lengkap peta file dan contoh, lihat `tests/README.md`. Untuk menambah test case HIL baru di hardware Raspi, tambahkan baris pada `docs/testing/udara_hw_sw_integration_test_cases.xlsx` (dan opsional buat handler di `tools/mdi_test_runner/handlers/`).

---

## 9. Proses Bisnis yang TIDAK Boleh Diubah

Berikut adalah invariant sistem yang harus dipertahankan:

| Invariant | Lokasi |
|-----------|--------|
| Bucher-Misra membutuhkan tepat 4 stasiun | `darat/localization/process_json_tdoa.py:bucher_misra_3d()` |
| TDOA dihitung untuk semua pasangan C(n,2) | `udara/drone_system/tdoa/tdoa.py:calculate_all_tdoa()` |
| Cluster dipilih berdasarkan ukuran terbesar | `darat/localization/process_json_tdoa.py:process_event_tdoa()` |
| JSON diterima hanya setelah `STOP_REC` command | `command_page.py:_stop_record()` |
| File transfer menggunakan START/END marker | `darat/core/file_transfer.py`, `udara/drone_system/io/comms.py` |
| TDOA default menggunakan ECCCT (Envelope Cross-Correlation) | `udara/drone_system/core/config_manager.py:tdoa_method = "eccct"` |
| Rotating Multilateration membutuhkan minimal 5 stasiun | `darat/localization/builtin_ssl/rotating_multilat.py:solve()` |

---

## 10. Known Limitations & Technical Debt

1. **`darat/io/json_receiver.py`** — Loop blocking dengan polling 100ms. Jika perlu improvement,
   pertimbangkan asyncio atau event-driven approach.

2. **`comms.py` + `serial_handler.py`** — Dua class di `udara/drone_system/io/` yang membuka koneksi serial terpisah
   ke port yang sama. Perlu dikonsolidasi jika ada masalah konflik port.

3. **Clustering EPS hardcoded** — `eps=1.0` meter di `process_event_tdoa()`. Saat ini `CLUSTER_EPS` ada di `config_laptop.py` namun belum sepenuhnya tersambung ke parameter `process_event_tdoa()`. Perlu integrasi argumen lebih lanjut.

4. **Tidak ada logging terstruktur** — `print()` digunakan di seluruh kode udara.
   Pertimbangkan `logging` module jika perlu log level control.
