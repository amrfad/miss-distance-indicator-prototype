# Test Case — Uji Integrasi Hardware & Software Sisi Udara (Drone Unit)

Dokumen ini berisi daftar test case terstruktur untuk memverifikasi integrasi hardware dan software pada subsistem **Udara (`udara/drone_system`)** secara mandiri (**tanpa modul komunikasi SIYI / Ground Station**).

---

## 1. Informasi Lingkungan & Ruang Lingkup

| Item | Nilai / Referensi |
| :--- | :--- |
| **Subsistem Diuji** | Udara (`udara/drone_system`) |
| **Komponen Hardware** | Raspberry Pi, Audio Interface (Zoom H8 / H6E via USB), Array 6 Mikrofon (4 XLR + 2 Capsule) |
| **Di Luar Ruang Lingkup** | Komunikasi serial RF / SIYI, Ground Control Station (`darat/`) |
| **Akses Perangkat** | `ssh pi@raspberrypi` *(gunakan kredensial login Raspberry Pi)* |
| **Direktori Kerja di Raspi** | `/home/pi/Documents/mdi-drone/udara` |
| **Python Venv** | `/home/pi/Documents/mdi-drone/udara/.venv/bin/python` |
| **Systemd Service** | `mdi_drone.service` |
| **Config Override** | `udara/drone_system/config/drone_config_override.json` |
| **Default Audio Profile** | `H8` (`12 ch`, `S24_3LE`, `48000 Hz`, `take_indices = (4, 5, 6, 7, 8, 9)` → `mic0..mic5`) |

---

## 2. Profil Kondisi Hardware (*Hardware State Profiles*)

Karena mikrofon sering dilepas saat tidak digunakan, setiap test case mencantumkan **Minimum Hardware State** yang dibutuhkan agar pengujian parsial tetap bisa dilakukan tanpa menunggu seluruh mikrofon terpasang:

| Kode | Kondisi Hardware | Contoh Pengujian yang Bisa Dijalankan |
| :---: | :--- | :--- |
| **`[H0]`** | **Raspberry Pi saja** (Zoom H8 tidak terhubung) | Cek OS/storage/suhu, REST API lokal, *negative test* saat audio interface tidak terpasang. |
| **`[H1]`** | **Raspi + Zoom H8 (Tanpa Mic terpasang)** | Deteksi USB & `arecord`, validasi `hw-params`, cek daya/undervoltage, streaming pipe, pemisahan channel WAV (berisi *noise floor* preamp), *start-stop lifecycle*, *soak test* CPU, *fault handling* cabut USB. |
| **`[H2]`** | **Raspi + Zoom H8 + 6 Mikrofon terpasang lengkap** | Uji *dead mic* & *noise floor* fisik, verifikasi *channel mapping* (ketuk per mic), *dynamic range / clipping*, sinkronisasi waktu antar-mic, deteksi event akustik, validasi fisika TDOA (ECCCT/GCC-PHAT). |

---

## 3. Matriks Ringkasan Test Case (6 Fase Alur Lapangan — 26 TC)

> **Source of Truth Eksekusi:** [udara_hw_sw_integration_test_cases.xlsx](udara_hw_sw_integration_test_cases.xlsx) (dijalankan via `python tools/mdi_test_runner/main.py`). Urutan fase disusun `H0 → H1 → H2 → Destructive → H3` agar bebas cabut-colok USB berulang.

| Fase | ID | Nama Test Case | Min. HW | Tipe | Prioritas |
| :--- | :--- | :--- | :---: | :--- | :---: |
| **1. Pre-Flight & OS** | [TC-HW-04](#tc-hw-04) | Kesiapan Environment (`.venv`, 7 Deps, Storage, Suhu, & Izin Tulis) | `[H0]` | Otomatis | High |
| **1. Pre-Flight & OS** | [TC-INT-06A](#tc-int-06) | Live REST API (`GET`, `PATCH` IDLE Runtime+File, & Negative `400`) | `[H0]` | Otomatis | High |
| **1. Pre-Flight & OS** | `TC-HW-05` | Pre-Flight Diagnostics Endpoint (`POST /diagnostics/run`) | `[H0]` | Otomatis | Medium |
| **1. Pre-Flight & OS** | [TC-STR-02](#tc-str-02) | Fault Handling: Device Audio Tidak Terhubung (`exact H0`) | `[H0]` | Semi-Manual | High |
| **1. Pre-Flight & OS** | [TC-STR-04](#tc-str-04) | Auto-Start & Recovery `mdi_drone.service` (Cold Reboot) | `[H0]` | Semi-Manual | Medium |
| **2. Audio Interface & Streaming** | [TC-HW-01](#tc-hw-01) | Deteksi Perangkat Audio di OS, Config Match, & `dmesg` | `[H1]` | Otomatis | Critical |
| **2. Audio Interface & Streaming** | [TC-HW-02](#tc-hw-02) | Validasi Parameter Hardware Audio (`hw-params`) | `[H1]` | Otomatis | Critical |
| **2. Audio Interface & Streaming** | [TC-HW-03](#tc-hw-03) | Stabilitas Daya & Delta Undervoltage Raspi (Beban 10s) | `[H1]` | Otomatis | High |
| **2. Audio Interface & Streaming** | [TC-MIC-01](#tc-mic-01) | Perekaman 5s, Ukuran File, & Ekstraksi 6 Channel `PCM_24` | `[H1]` | Otomatis | Critical |
| **2. Audio Interface & Streaming** | [TC-INT-01](#tc-int-01) | Continuous Streaming Pipe & Chunking Overlap (20s) | `[H1]` | Otomatis | Critical |
| **2. Audio Interface & Streaming** | [TC-INT-05](#tc-int-05) | Siklus Start–Stop Berulang (*Session Lifecycle* & Zombie Check) | `[H1]` | Otomatis | High |
| **2. Audio Interface & Streaming** | [TC-INT-06B](#tc-int-06) | Live HTTP `409 DRONE_BUSY` saat Sedang `RECORDING` | `[H1]` | Otomatis | High |
| **3. Kalibrasi Array Mikrofon** | [TC-MIC-02](#tc-mic-02) | Uji Hening (*Dead Mic*, *Noise Floor*, DC Offset, & Hum 50Hz) | `[H2]` | Semi-Manual | Critical |
| **3. Kalibrasi Array Mikrofon** | [TC-MIC-03](#tc-mic-03) | Verifikasi Mapping Fisik Channel (`mic0`–`mic5` Tap Wizard) | `[H2]` | Semi-Manual | Critical |
| **3. Kalibrasi Array Mikrofon** | [TC-MIC-04](#tc-mic-04) | Uji Dynamic Range, 2 Impuls, & Anti-Clipping | `[H2]` | Semi-Manual | High |
| **3. Kalibrasi Array Mikrofon** | [TC-MIC-05](#tc-mic-05) | Sinkronisasi Waktu Antar-Channel (*Envelope Cross-Correlation*) | `[H2]` | Semi-Manual | High |
| **4. Pipeline Akustik E2E** | [TC-INT-02](#tc-int-02) | Preservasi Impuls Pasca-Filter (`spectral_gating`, `comb_notch`, `passthrough`) | `[H2]` | Semi-Manual | High |
| **4. Pipeline Akustik E2E** | [TC-INT-03](#tc-int-03) | Event Detection (Uji Positif 3 Tepukan & Uji Negatif Hening) | `[H2]` | Semi-Manual | Critical |
| **4. Pipeline Akustik E2E** | [TC-INT-04](#tc-int-04) | Kalkulasi TDOA, Batas Fisika, & *Loop Closure Error* | `[H2]` | Semi-Manual | Critical |
| **5. Soak & Destructive Faults** | [TC-STR-01](#tc-str-01) | Real-Time Processing Budget, RAM Stability, & Thermal Soak (90s) | `[H1]` | Otomatis | Critical |
| **5. Soak & Destructive Faults** | [TC-STR-03](#tc-str-03) | Fault Handling: USB Audio Terlepas Saat Rekam (*Destructive*) | `[H1]` | Manual | High |
| **6. Integrasi E2E & Transceiver** | `TC-E2E-01` | Deteksi Perangkat Transceiver (Udara & Darat) | `[H3]` | Otomatis | Critical |
| **6. Integrasi E2E & Transceiver** | `TC-E2E-02` | Remote Command Control via Transceiver (`STATUS`, `START_REC`, `STOP_REC`) | `[H3]` | Otomatis | Critical |
| **6. Integrasi E2E & Transceiver** | `TC-E2E-03` | Transmisi Paket TDOA Udara → Darat & Integritas Data | `[H3]` | Semi-Manual | Critical |
| **6. Integrasi E2E & Transceiver** | `TC-E2E-04` | Full Pipeline Akustik hingga Lokalisasi 3D/2D di Darat | `[H3]` | Semi-Manual | Critical |
| **6. Integrasi E2E & Transceiver** | `TC-E2E-05` | Command `RESTART` Drone via Transceiver & Service Recovery | `[H3]` | Otomatis | Medium |

---

## 4. Detail Test Case

### Kategori A — Kesiapan Hardware Murni & Lingkungan OS

---

#### <a id="tc-hw-01"></a>TC-HW-01 — Deteksi Perangkat Audio di OS & `arecord`
- **Prioritas:** Critical
- **Tipe Eksekusi:** Otomatis (via CLI)
- **Minimum Hardware State:** `[H1]` (Raspi + Zoom H8, mikrofon boleh dilepas)
- **Preconditions:**
  1. Raspberry Pi menyala dan dapat diakses via SSH (`ssh pi@raspberrypi`).
  2. Zoom H8/H6E terhubung ke port USB Raspberry Pi, menyala, dan diset pada mode **Audio Interface (Multi Track / PC/Mac)**.
  3. Service `mdi_drone.service` boleh berhenti atau berjalan (tidak sedang merekam).
- **Test Steps:**
  1. Jalankan perintah `lsusb` di terminal Raspberry Pi.
  2. Jalankan perintah `arecord -l` untuk melihat daftar *capture hardware devices*.
  3. Periksa nilai `"arecord_device"` di `udara/drone_system/config/drone_config_override.json` (default: `"hw:2,0"`).
  4. *(Opsional fisik)* Goyangkan/sentuh ringan konektor kabel USB di sisi Raspi dan Zoom H8, lalu jalankan `dmesg | tail -n 15`.
- **Expected Result (Kriteria PASS):**
  1. Perangkat Zoom H8/H6E muncul di output `lsusb`.
  2. Perangkat muncul di `arecord -l` dengan nomor `card X, device 0`.
  3. Nomor `hw:X,0` pada `arecord -l` **cocok** dengan nilai `arecord_device` di config (atau dicatat untuk diperbarui di config jika indeks USB bergeser).
  4. Tidak ada pesan `USB disconnect` atau `reset high-speed USB device` di `dmesg`.
- **Catatan / Troubleshooting:** Jika nomor card berubah (misal menjadi `hw:1,0` atau `hw:3,0`), update `arecord_device` di `drone_config_override.json` atau via `PATCH /config`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-hw-02"></a>TC-HW-02 — Validasi Parameter Hardware Audio (`hw-params`)
- **Prioritas:** Critical
- **Tipe Eksekusi:** Otomatis (via CLI)
- **Minimum Hardware State:** `[H1]` (Raspi + Zoom H8, mikrofon boleh dilepas)
- **Preconditions:**
  1. **TC-HW-01** berstatus PASS dan nilai `hw:X,0` sudah diketahui.
  2. Tidak ada proses `arecord` lain yang sedang mengunci perangkat audio (`pgrep -a arecord` kosong).
- **Test Steps:**
  1. Jalankan:
     ```bash
     arecord -D hw:2,0 --dump-hw-params -d 1 /dev/null
     ```
     *(sesuaikan `hw:2,0` dengan hasil TC-HW-01)*.
  2. Amati bagian `FORMAT`, `CHANNELS`, dan `RATE` pada output.
- **Expected Result (Kriteria PASS):**
  1. Untuk profil **H8**: mendukung format `S24_3LE`, `CHANNELS: 12`, dan `RATE: 48000`.
  2. Untuk profil **H6E**: mendukung format `S32_LE`, `CHANNELS: 6`, dan `RATE: 48000`.
  3. Tidak muncul error `Device or resource busy` atau `No such file or directory`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-hw-03"></a>TC-HW-03 — Stabilitas Daya & Deteksi Undervoltage Raspi
- **Prioritas:** High
- **Tipe Eksekusi:** Otomatis (via CLI)
- **Minimum Hardware State:** `[H1]` (lebih akurat lagi pada `[H2]` jika phantom power 48V aktif)
- **Preconditions:**
  1. Raspberry Pi menggunakan catu daya yang akan dipakai saat operasi (baterai/BEC/adaptor).
  2. Zoom H8 terhubung via USB (dan jika memakai mic condenser dengan phantom power, aktifkan phantom power).
- **Test Steps:**
  1. Jalankan `vcgencmd get_throttled` saat idle.
  2. Jalankan perekaman dummy selama 10 detik untuk membebani USB & CPU:
     ```bash
     arecord -D hw:2,0 -f S24_3LE -r 48000 -c 12 -d 10 /tmp/power_test.wav
     ```
  3. Jalankan kembali `vcgencmd get_throttled` dan `dmesg | grep -i -E "voltage|throttl|usb" | tail -n 15`.
  4. Hapus file uji `/tmp/power_test.wav`.
- **Expected Result (Kriteria PASS):**
  1. Output `vcgencmd get_throttled` adalah `throttled=0x0` (tidak ada bit undervoltage/throttling aktif maupun historis).
  2. Tidak ada log `Under-voltage detected!` di `dmesg`.
  3. Perekaman 10 detik selesai tanpa *buffer overrun/underrun* atau USB disconnect.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-hw-04"></a>TC-HW-04 — Kesiapan Storage, Izin Tulis, & Suhu Awal
- **Prioritas:** High
- **Tipe Eksekusi:** Otomatis (via CLI)
- **Minimum Hardware State:** `[H0]` (Raspi saja cukup)
- **Preconditions:**
  1. Raspberry Pi menyala dan dapat diakses via SSH.
- **Test Steps:**
  1. Cek sisa ruang disk: `df -h /home/pi/Documents/mdi-drone/udara`.
  2. Cek suhu CPU: `vcgencmd measure_temp`.
  3. Cek ketersediaan binary & dependensi Python utama:
     ```bash
     which arecord
     /home/pi/Documents/mdi-drone/udara/.venv/bin/python -c "import numpy, scipy, soundfile, librosa, noisereduce, fastapi, serial; print('DEPS_OK')"
     ```
  4. Cek izin tulis direktori output: `touch /home/pi/Documents/mdi-drone/udara/drone_recordings/.write_test && rm /home/pi/Documents/mdi-drone/udara/drone_recordings/.write_test`.
- **Expected Result (Kriteria PASS):**
  1. Sisa storage minimal **2 GB** (atau cukup untuk kebutuhan sesi rekaman).
  2. Suhu CPU saat idle **< 65°C**.
  3. `arecord` ditemukan dan perintah Python mencetak `DEPS_OK` tanpa `ImportError`.
  4. Operasi buat & hapus file di `drone_recordings/` berhasil tanpa `Permission denied`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

### Kategori B — Integritas Mikrofon, Channel, & Kualitas Sinyal Fisik

---

#### <a id="tc-mic-01"></a>TC-MIC-01 — Perekaman, Penyimpanan, & Pemisahan Channel WAV
- **Prioritas:** Critical
- **Tipe Eksekusi:** Otomatis (via CLI / Python)
- **Minimum Hardware State:** `[H1]` (bisa diuji tanpa mic untuk memvalidasi mekanisme rekam & pisah channel; jika `[H2]` sekaligus memverifikasi sinyal mic)
- **Preconditions:**
  1. **TC-HW-01** dan **TC-HW-02** berstatus PASS.
  2. Service `mdi_drone.service` dihentikan sementara (`sudo systemctl stop mdi_drone.service`) agar tidak bentrok mengakses `arecord`.
  3. `keep_audio_files` diset `true` (jika menguji lewat `DroneAudioSystem`), atau jalankan `AudioProcessor.extract_channels()` langsung.
- **Test Steps:**
  1. Rekam 5 detik multi-channel dari Zoom H8 ke file temporer:
     ```bash
     mkdir -p /tmp/test_mic01
     arecord -D hw:2,0 -f S24_3LE -r 48000 -c 12 -d 5 /tmp/test_mic01/raw_12ch.wav
     ```
  2. Jalankan ekstraksi channel menggunakan `AudioProcessor` (sesuai `take_indices` H8 = `(4, 5, 6, 7, 8, 9)`):
     ```bash
     cd /home/pi/Documents/mdi-drone/udara
     .venv/bin/python -c "
     from drone_system.audio.processor import AudioProcessor
     from drone_system.core.config import get_take_indices
     import soundfile as sf
     p = AudioProcessor(output_format='S24_3LE')
     files, data, sr, dur = p.extract_channels('/tmp/test_mic01/raw_12ch.wav', '/tmp/test_mic01', channel_indices=get_take_indices('H8', 6))
     print('Extracted:', len(files), 'dur:', round(dur, 2), 'sr:', sr)
     for f in files:
         info = sf.info(f)
         print(f, info.channels, info.samplerate, info.subtype, round(info.duration, 2))
     "
     ```
  3. Periksa daftar file di `/tmp/test_mic01/`.
- **Expected Result (Kriteria PASS):**
  1. File `raw_12ch.wav` berhasil direkam dan berukuran > 0 byte (sekitar ~8.6 MB untuk 12 ch, 24-bit, 48 kHz, 5 detik).
  2. Terbentuk tepat **6 file terpisah**: `mic0_original.wav` s/d `mic5_original.wav`.
  3. Masing-masing file memiliki: `channels = 1` (mono), `samplerate = 48000`, `subtype = PCM_24`, dan `duration ≈ 5.0s` (±0.1s).
  4. Tidak ada exception saat membaca kembali seluruh file dengan `soundfile`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-mic-02"></a>TC-MIC-02 — Uji Hening (*Dead Mic*, *Noise Floor*, DC Offset, & Hum)
- **Prioritas:** Critical
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H2]` (**Wajib** seluruh 6 mikrofon terpasang ke Zoom H8)
- **Preconditions:**
  1. **TC-MIC-01** berstatus PASS.
  2. Semua 6 mikrofon terpasang dengan benar ke input Zoom H8 (4 XLR + 2 Capsule), tombol *gain* fisik di Zoom H8 diset pada level operasional yang seragam (bukan posisi 0/mute).
  3. Ruangan dalam kondisi relatif hening (tidak ada yang berbicara/mengetuk selama 5 detik perekaman).
- **Test Steps:**
  1. Rekam 5 detik kondisi hening dan ekstrak ke `/tmp/test_mic02/mic0_original.wav` s/d `mic5_original.wav` (sama seperti langkah TC-MIC-01).
  2. Hitung statistik per channel (RMS, Peak, DC mean):
     ```bash
     cd /home/pi/Documents/mdi-drone/udara
     .venv/bin/python -c "
     import glob, numpy as np, soundfile as sf
     for f in sorted(glob.glob('/tmp/test_mic02/mic*_original.wav')):
         y, sr = sf.read(f)
         rms = np.sqrt(np.mean(y**2))
         rms_db = 20*np.log10(rms + 1e-12)
         peak = np.max(np.abs(y))
         dc = np.mean(y)
         print(f'{f.split(\"/\")[-1]:20s} | RMS={rms:.6f} ({rms_db:6.1f} dBFS) | Peak={peak:.4f} | DC={dc:+.6f}')
     "
     ```
- **Expected Result (Kriteria PASS):**
  1. **Tidak ada mic mati (*dead mic*):** Semua 6 channel memiliki `RMS > 1e-5` (bukan 0.0 / flat line).
  2. **Tidak ada *clipping* saat hening:** Semua channel `Peak < 0.5` (normalnya < 0.1 di ruangan hening).
  3. **DC Offset rendah:** `|DC| < 0.01` pada semua channel.
  4. **Keseragaman *noise floor*:** Selisih RMS antar mikrofon tidak jomplang ekstrem (umumnya dalam rentang ±10 dB; jika ada 1 channel jauh lebih bising, cek kabel XLR / *ground loop* 50 Hz).
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-mic-03"></a>TC-MIC-03 — Verifikasi Mapping Fisik Channel (`mic0`–`mic5`)
- **Prioritas:** Critical
- **Tipe Eksekusi:** Semi-Manual (butuh aksi fisik mengetuk/berbicara dekat tiap mic)
- **Minimum Hardware State:** `[H2]` (**Wajib** seluruh 6 mikrofon terpasang)
- **Preconditions:**
  1. **TC-MIC-02** berstatus PASS.
  2. Posisi fisik dan label `mic0` s/d `mic5` di airframe/meja uji sudah diketahui sesuai koordinat di `darat/core/config.py`.
- **Test Steps:**
  1. Untuk setiap mikrofon $k \in \{0, 1, 2, 3, 4, 5\}$:
     - Mulai rekam 3 detik dari Zoom H8 lalu ekstrak menjadi `mic0..mic5`.
     - Selama 3 detik tersebut, **ketuk pelan badan/angin-anginkan/jentikkan jari** tepat di depan mikrofon fisik `mic{k}` (jarak ~5–10 cm).
     - Cek channel mana yang memiliki nilai `Peak` / `RMS` tertinggi.
  2. Catat pasangan: `Mikrofon fisik diketuk` vs `Channel dengan energi tertinggi`.
- **Expected Result (Kriteria PASS):**
  1. Saat mengetuk mikrofon fisik `mic0`, energi tertinggi muncul di `mic0_original.wav` (channel index 4 pada H8).
  2. Pola yang sama berlaku 1-ke-1 secara akurat untuk `mic1` (ch 5), `mic2` (ch 6), `mic3` (ch 7), `mic4` (ch 8), dan `mic5` (ch 9).
  3. Tidak ada kabel/channel yang tertukar.
- **Catatan / Troubleshooting:** Jika ada yang tertukar, perbaiki pemasangan fisik kabel XLR/capsule atau sesuaikan `take_indices_6mic` di `udara/drone_system/core/config.py`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-mic-04"></a>TC-MIC-04 — Uji Dynamic Range & Anti-Clipping
- **Prioritas:** High
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H2]` (**Wajib** seluruh 6 mikrofon terpasang)
- **Preconditions:**
  1. **TC-MIC-03** berstatus PASS.
  2. Gain fisik Zoom H8 sudah diset ke level target operasional.
- **Test Steps:**
  1. Rekam 5 detik dan ekstrak menjadi `mic0..mic5`.
  2. Pada detik ke-2 dan ke-4, berikan suara impuls keras (tepukan tangan keras atau *clicker*) pada jarak ~1 meter dari pusat array.
  3. Cek nilai `Peak` maksimum dan jumlah sample yang mencapai saturasi (`|y| >= 0.99`) di tiap channel.
- **Expected Result (Kriteria PASS):**
  1. Impuls terekam jelas di seluruh 6 channel (Peak deutlich di atas *noise floor*, misal SNR > 15 dB).
  2. Tidak terjadi *hard clipping* (`Peak < 0.99` atau jumlah sample tersaturasi = 0).
  3. Jika terjadi clipping, turunkan gain fisik Zoom H8 dan ulangi hingga lolos.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-mic-05"></a>TC-MIC-05 — Sinkronisasi Waktu Antar-Channel (*No Sample Slip*)
- **Prioritas:** High
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H2]` (**Wajib** seluruh 6 mikrofon terpasang)
- **Preconditions:**
  1. **TC-MIC-04** berstatus PASS.
  2. Mikrofon diletakkan pada posisi simetris / jarak yang terukur dari satu titik sumber suara.
- **Test Steps:**
  1. Rekam 5 detik dan berikan 1 tepukan tajam tepat di titik tengah (jarak sama ke semua mic, atau jarak yang diketahui).
  2. Ekstrak 6 channel dan cari indeks sample puncak impuls (`argmax(abs(y))`) pada masing-masing channel.
  3. Hitung selisih waktu antar-channel: $\Delta t = (\text{idx}_i - \text{idx}_j) / 48000$.
- **Expected Result (Kriteria PASS):**
  1. Jika jarak ke semua mic sama, selisih kedatangan antar-channel mendekati **0 ms** (toleransi geometri tangan ±1–2 ms).
  2. Tidak ada offset konstan besar (mis. > 10 ms) yang menandakan *sample slip* atau ketidaksinkronan ADC antar-channel.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

### Kategori C — Integrasi Pipeline Software (`drone_system`)

---

#### <a id="tc-int-01"></a>TC-INT-01 — Continuous Streaming Pipe & Chunking Overlap
- **Prioritas:** Critical
- **Tipe Eksekusi:** Otomatis / Semi-Manual
- **Minimum Hardware State:** `[H1]` (bisa dijalankan tanpa mic; lebih baik dengan `[H2]`)
- **Preconditions:**
  1. **TC-HW-01** dan **TC-HW-02** berstatus PASS.
  2. `operation_mode` pada `drone_config_override.json` diset ke `"OFFLINE"`.
  3. `chunk_duration_sec` = `8.0`, `chunk_overlap_sec` = `2.0` (atau nilai uji yang diketahui, mis. `5.0` & `1.0`).
  4. `keep_audio_files` diset ke `true` sementara agar isi folder `chunks/` dapat diinspeksi.
  5. `mdi_drone.service` dimatikan agar bisa dijalankan interaktif di terminal.
- **Test Steps:**
  1. Jalankan aplikasi secara interaktif:
     ```bash
     cd /home/pi/Documents/mdi-drone/udara
     .venv/bin/python run_drone_system.py
     ```
  2. Ketik `s` + Enter untuk `START_REC`.
  3. Biarkan rekaman berjalan selama **20 detik** (cukup untuk menghasilkan minimal 2 chunk penuh + 1 chunk sisa akhir).
  4. Ketik `p` + Enter untuk `STOP_REC`.
  5. Inspeksi log terminal dan isi folder `drone_recordings/session_<timestamp>/chunks/`.
- **Expected Result (Kriteria PASS):**
  1. Log menampilkan `[STREAM] Chunk: ...` dan `[RECORDING] Running: arecord ... (→ stdout pipe)` tanpa error.
  2. Terbentuk minimal 2 subfolder chunk penuh (`chunk_000`, `chunk_001`, ...) ditambah 1 chunk sisa buffer saat `STOP_REC`.
  3. Tidak ada error `Pipe EOF` dini sebelum `STOP_REC`, dan tidak ada warning `Worker queue is FULL`.
  4. Aplikasi kembali ke status `IDLE` secara bersih setelah `STOP_REC`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-int-02"></a>TC-INT-02 — Pipeline Filtering (`AudioProcessor.filter_channels`)
- **Prioritas:** High
- **Tipe Eksekusi:** Otomatis
- **Minimum Hardware State:** `[H1]` (untuk cek bebas crash); `[H2]` (untuk cek sinyal impuls tidak ikut terhapus)
- **Preconditions:**
  1. **TC-INT-01** berstatus PASS dengan `keep_audio_files = true`.
  2. Uji untuk metode filter yang dipakai operasional (minimal `spectral_gating` dan `comb_notch`, serta `passthrough`).
- **Test Steps:**
  1. Pilih `filter_method` di config (atau ubah via `PATCH /config`).
  2. Jalankan 1 sesi rekaman singkat (10 detik, jika `[H2]` berikan 1–2 tepukan).
  3. Periksa file `mic0_filtered.wav` s/d `mic5_filtered.wav` di dalam folder chunk terbaru.
  4. Cek jumlah sample dan nilai `NaN`/`Inf` pada seluruh file filtered.
- **Expected Result (Kriteria PASS):**
  1. Semua 6 file `micX_filtered.wav` terbentuk tanpa error/skip.
  2. Panjang sample antar 6 file `*_filtered.wav` **identik** (sinkron).
  3. Tidak ada nilai `NaN` atau `Inf` pada audio hasil filter.
  4. *(Khusus `[H2]`)* Puncak impuls tepukan masih terlihat jelas setelah filtering (tidak ikut teredam habis).
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-int-03"></a>TC-INT-03 — Event Detection (Uji Positif & Negatif)
- **Prioritas:** Critical
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H2]` (**Wajib** mikrofon terpasang)
- **Preconditions:**
  1. **TC-MIC-03** dan **TC-INT-02** berstatus PASS.
  2. Parameter deteksi (`detect_ratio`, `filter_ratio`, `min_duration`, `ignore_time`) sesuai konfigurasi aktif.
- **Test Steps:**
  1. **Uji Positif:** Mulai rekaman (`s`), tunggu 2 detik, lakukan **3 kali tepuk tangan** berjarak masing-masing ~2 detik, lalu stop (`p`).
  2. Periksa log `[DETECT] Found X valid events` dan file `session_events.json` / `detected_events.csv` di folder chunk.
  3. **Uji Negatif:** Mulai rekaman (`s`) selama 10 detik dalam kondisi ruangan **hening total** (tanpa impuls), lalu stop (`p`).
  4. Periksa jumlah event yang terdeteksi pada sesi hening.
- **Expected Result (Kriteria PASS):**
  1. **Uji Positif:** Terdeteksi tepat **3 event** (atau seluruh tepukan terdeteksi pada chunk yang sesuai), masing-masing memiliki `event_abs_start_sec` dan `event_abs_end_sec` yang valid dan berjarak ~2 detik.
  2. **Uji Negatif:** Tidak memicu *false positive* beruntun (idealnya 0 event, atau bila `global_max` kecil akibat normalisasi relatif, catat kebutuhan tuning threshold/noise gate).
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-int-04"></a>TC-INT-04 — Kalkulasi TDOA & Sanity Check Fisika
- **Prioritas:** Critical
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H2]` (**Wajib** 6 mikrofon terpasang dengan jarak fisik terukur)
- **Preconditions:**
  1. **TC-INT-03** berstatus PASS.
  2. `tdoa_method` diset ke `"eccct"` (default) dan juga dapat diulang untuk `"gcc_phat"` sebagai pembanding.
  3. Jarak terjauh antar-mikrofon ($d_{\max}$) di setup uji diketahui (misal $d_{\max} \approx 3.2\text{ m} \Rightarrow \tau_{\max} = d_{\max}/343 \approx 9.3\text{ ms}$).
- **Test Steps:**
  1. Mulai rekaman (`s`), tunggu 2 detik, berikan **2 tepukan tangan tajam** di dekat **`mic0`** (jarak ~0.5–1 m dari `mic0`), lalu stop (`p`).
  2. Buka file `tdoa.json` (atau `session_tdoa.json`) di folder chunk yang menangkap event tersebut.
  3. Periksa struktur JSON, jumlah pasangan TDOA, tanda (`+`/`-`) pasangan `mic0-micX`, batas magnitudo $|\tau_{ij}|$, dan hitung *loop closure error* $|\tau_{01} + \tau_{12} - \tau_{02}|$.
- **Expected Result (Kriteria PASS):**
  1. File JSON valid dan berisi seluruh **15 pasangan** $C(6,2)$ (`mic0-mic1` s/d `mic4-mic5`), tanpa nilai `null`/`NaN`.
  2. **Batas Fisika:** Untuk semua pasangan, $|\tau_{ij}| \le d_{\max} / 343.0$ (+ margin kecil ~0.5 ms).
  3. **Konsistensi Arah:** Tanda TDOA menunjukkan `mic0` adalah mikrofon yang menerima suara paling awal dibanding mic lain yang lebih jauh.
  4. **Loop Closure Error:** $|\tau_{ij} + \tau_{jk} - \tau_{ik}| < 0.5\text{ ms}$ (terutama jika `do_closure_tuning = true`).
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-int-05"></a>TC-INT-05 — Siklus Start–Stop Berulang (*Session Lifecycle*)
- **Prioritas:** High
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H1]` (bisa tanpa mic)
- **Preconditions:**
  1. Aplikasi `run_drone_system.py` berjalan dalam mode `OFFLINE` interaktif.
- **Test Steps:**
  1. Ketik `t` (`STATUS`) → catat respons.
  2. Ketik `s` (`START_REC`) → tunggu 5 detik → ketik `t` (`STATUS`).
  3. Ketik `p` (`STOP_REC`) → tunggu hingga selesai → ketik `t` (`STATUS`).
  4. Di terminal SSH kedua, jalankan `pgrep -a arecord`.
  5. Ulangi langkah 2–4 sekali lagi untuk **sesi kedua**.
  6. Ketik `q` (`QUIT`) untuk keluar bersih.
- **Expected Result (Kriteria PASS):**
  1. Transisi status konsisten: `IDLE` → `RECORDING (x.xs)` → `IDLE`.
  2. Setelah `STOP_REC`, `pgrep -a arecord` **kosong** (tidak ada *zombie process* `arecord`).
  3. Sesi pertama dan sesi kedua menghasilkan 2 folder `session_<timestamp>_<uid>` berbeda di `drone_recordings/` tanpa saling menimpa.
  4. Perintah `q` menutup aplikasi dengan bersih tanpa *hang*.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-int-06"></a>TC-INT-06 — Konfigurasi & Status Lokal via REST API (Port 5000)
- **Prioritas:** High
- **Tipe Eksekusi:** Otomatis (via `curl` di lokal Raspi)
- **Minimum Hardware State:** `[H0]` (untuk GET/PATCH saat IDLE); `[H1]` (untuk menguji penolakan `409 DRONE_BUSY` saat RECORDING)
- **Preconditions:**
  1. `run_drone_system.py` sedang berjalan (baik interaktif maupun via `mdi_drone.service`).
- **Test Steps:**
  1. Uji `GET /system/status`:
     ```bash
     curl -s http://127.0.0.1:5000/system/status
     ```
  2. Uji `GET /config` dan `GET /filter-schemas`:
     ```bash
     curl -s http://127.0.0.1:5000/config
     curl -s http://127.0.0.1:5000/filter-schemas
     ```
  3. Uji `PATCH /config` saat `IDLE` (ubah parameter runtime, mis. `detect_ratio` ke `0.25`, lalu cek ulang `GET /config` dan file `drone_config_override.json`, lalu kembalikan ke `0.20`):
     ```bash
     curl -s -X PATCH http://127.0.0.1:5000/config -H "Content-Type: application/json" -d '{"detect_ratio": 0.25}'
     ```
  4. *(Khusus `[H1]`)* Mulai rekaman (`START_REC`), lalu kirim `PATCH /config` yang sama saat sedang `RECORDING`.
- **Expected Result (Kriteria PASS):**
  1. Semua endpoint `GET` mengembalikan HTTP `200` dengan `"success": true`.
  2. `PATCH /config` saat `IDLE` mengembalikan HTTP `200`, nilai berubah di memory runtime maupun tersimpan di `drone_config_override.json`.
  3. `PATCH /config` saat `RECORDING` ditolak dengan HTTP **`409`** dan kode error **`DRONE_BUSY`**.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

### Kategori D — Performa, Ketahanan, & *Fault Handling*

---

#### <a id="tc-str-01"></a>TC-STR-01 — Real-Time Processing Budget (*Soak Test* 1–2 Menit)
- **Prioritas:** Critical
- **Tipe Eksekusi:** Otomatis / Semi-Manual
- **Minimum Hardware State:** `[H1]` (atau `[H2]` untuk simulasi beban deteksi+TDOA penuh)
- **Preconditions:**
  1. **TC-INT-01** berstatus PASS.
  2. Konfigurasi sesuai rencana operasional (mis. `chunk_duration_sec = 8.0`, `filter_method = "spectral_gating"` atau `"comb_notch"`, `tdoa_method = "eccct"`).
- **Test Steps:**
  1. Jalankan rekaman kontinu selama **2 menit** (sekitar 15 chunk). *(Jika `[H2]`, beri tepukan sesekali di tiap chunk agar pipeline TDOA benar-benar tereksekusi).*
  2. Di terminal kedua, pantau pemakaian CPU/RAM (`top -b -n 1 | head -n 15`) dan suhu (`vcgencmd measure_temp`) setiap ~30 detik.
  3. Hentikan rekaman (`p`) dan cek seluruh log selama 2 menit.
- **Expected Result (Kriteria PASS):**
  1. Waktu pemrosesan 1 chunk **selalu < `chunk_duration_sec`** (Real-Time Factor < 1.0).
  2. **0 kali** muncul pesan `[WARNING] Worker queue is FULL ... Dropping chunk`.
  3. Suhu CPU tetap di bawah batas throttling (< 80°C) dan `vcgencmd get_throttled` tetap `0x0`.
  4. Pemakaian RAM stabil (tidak terus menanjak per chunk).
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-str-02"></a>TC-STR-02 — Fault Handling: Device Audio Tidak Terhubung
- **Prioritas:** High
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H0]` (**Wajib** Zoom H8 dicabut / dimatikan)
- **Preconditions:**
  1. Zoom H8 **tidak terhubung** atau dalam keadaan mati.
  2. Aplikasi `run_drone_system.py` dijalankan dalam mode `OFFLINE`.
- **Test Steps:**
  1. Verifikasi aplikasi tetap bisa startup tanpa crash meskipun Zoom H8 belum tercolok.
  2. Ketik `s` (`START_REC`).
  3. Amati respons terminal, lalu ketik `t` (`STATUS`).
- **Expected Result (Kriteria PASS):**
  1. Aplikasi tetap menyala dan REST API tetap bisa diakses.
  2. `START_REC` gagal secara terkelola dengan pesan `ERROR:Failed to start recording` (bukan *unhandled exception* / crash).
  3. Status tetap `IDLE` dan tidak ada proses `arecord` menggantung.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-str-03"></a>TC-STR-03 — Fault Handling: USB Audio Terlepas Saat Rekam
- **Prioritas:** High
- **Tipe Eksekusi:** Manual (aksi cabut kabel USB)
- **Minimum Hardware State:** `[H1]` (Raspi + Zoom H8, mikrofon boleh dilepas)
- **Preconditions:**
  1. **TC-INT-01** berstatus PASS.
  2. Aplikasi berjalan interaktif dan sedang dalam status `RECORDING`.
- **Test Steps:**
  1. Jalankan `START_REC` (`s`) dan tunggu ~5 detik hingga streaming berjalan.
  2. **Cabut kabel USB Zoom H8** secara fisik dari Raspberry Pi.
  3. Amati log aplikasi dan pemakaian CPU (`top`) selama 10 detik.
  4. Ketik `p` (`STOP_REC`) atau `t` (`STATUS`).
- **Expected Result (Kriteria PASS):**
  1. Proses `arecord` mati dan thread `_stream_processor_thread` keluar dari loop (tidak terjebak *infinite loop* 100% CPU).
  2. Aplikasi utama tetap responsif menerima perintah `STATUS` / `STOP_REC` / `QUIT`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

#### <a id="tc-str-04"></a>TC-STR-04 — Auto-Start & Recovery `mdi_drone.service` (`systemd`)
- **Prioritas:** Medium
- **Tipe Eksekusi:** Semi-Manual
- **Minimum Hardware State:** `[H1]` (atau `[H0]` jika hanya menguji autostart service)
- **Preconditions:**
  1. File `udara/mdi_drone.service` sudah terpasang dan di-enable di `systemd` (`sudo systemctl enable mdi_drone.service`).
- **Test Steps:**
  1. Lakukan reboot Raspberry Pi (`sudo reboot`).
  2. Setelah Raspi menyala kembali dan SSH tersambung, jalankan:
     ```bash
     sudo systemctl status mdi_drone.service --no-pager
     journalctl -u mdi_drone.service -n 30 --no-pager
     curl -s http://127.0.0.1:5000/system/status
     ```
- **Expected Result (Kriteria PASS):**
  1. Status service `active (running)` tanpa loop restart berulang.
  2. Log `journalctl` tidak menunjukkan error fatal saat inisialisasi.
  3. Endpoint `http://127.0.0.1:5000/system/status` merespons HTTP `200` dengan status `IDLE`.
- **Actual Result & Status:** `[ ] PASS  [ ] FAIL  [ ] BLOCKED  [ ] SKIPPED` — Catatan: `________________`

---

## 5. Log Eksekusi Pengujian

| Tanggal | Penguji | Hardware State (`H0`/`H1`/`H2`) | Commit / Branch | Total PASS | Total FAIL | Ringkasan Temuan |
| :--- | :--- | :---: | :--- | :---: | :---: | :--- |
| `YYYY-MM-DD` | | | | | | |
