# MDI Integration Test Runner

Aplikasi desktop PySide6 khusus untuk menjalankan, memandu, dan mendokumentasikan pengujian integrasi **Hardware & Software Subsistem Udara** berbasis workbook `udara_hw_sw_integration_test_cases.xlsx`.

## Cara Menjalankan

Dari root repository:

```powershell
python tools/mdi_test_runner/main.py
```

Opsional (agar tidak perlu mengetik ulang password SSH setiap membuka aplikasi):

```powershell
$env:MDI_TEST_SSH_PASS = "<password_ssh_raspi>"
python tools/mdi_test_runner/main.py
```

## Fitur Utama

1. **Excel as Source of Truth (`udara_hw_sw_integration_test_cases.xlsx`)**:
   - Membaca seluruh baris test case secara dinamis. Jika Anda mengedit teks atau menambah test case baru di Excel, klik **Reload** dan UI langsung menyesuaikan (test case baru tanpa kode otomatis ditangani oleh *Generic Manual Guided Stage*).
   - **Simpan ke Excel** & **Save Copy / MD...** menulis balik kolom `Actual Result`, `Status`, dan `Catatan / Tgl Uji` tanpa merusak rumus `=COUNTA` / `=COUNTIF` di baris ringkasan.
2. **Menu Eksekusi Fleksibel**:
   - **1 Test Case tertentu**: Pilih di kiri -> klik tombol jalankan di kanan.
   - **Kelompok / Kategori tertentu**: Centang checkbox pada kategori (mis. `Hardware & OS`) -> klik `▶ Jalankan yang Dicentang`.
   - **Semua Otomatis (Sesuai Profil HW)**: Klik `⚡ Semua Otomatis (HW Cocok)`.
   - **Antrean Interaktif Operator-Paced**: Klik `🧭 Antrean Manual / Semi` (atau centang semua lalu klik `Jalankan yang Dicentang` — otomatis jalan dulu, lalu masuk antrean interaktif satu per satu sesuai kesiapan operator).
3. **Panduan Interaktif Semi-Manual & Assisted Manual**:
   - Countdown visual `3.. 2.. 1.. REKAM` + **6-Channel Mic Meter** (`TC-MIC-02`, `TC-MIC-04`, `TC-MIC-05`).
   - **6-Mic Tap Mapping Wizard** per mikrofon yang bisa diulang satuan (`TC-MIC-03`).
   - **2-Stage Event Detection Wizard** Positif & Negatif (`TC-INT-03`) dan **TDOA Physics Sanity Check** (`TC-INT-04`).
   - **Assisted USB Unplug Monitor** (`TC-STR-03`) dan **Auto Reboot & Systemd Watcher** (`TC-STR-04`).
4. **Auto-Save & Resume Sesi**:
   - Progres tersimpan otomatis di `tools/mdi_test_runner/runs/latest_session.json` sehingga pengujian bisa dicicil lintas hari (`H0` -> `H1` -> `H2`).
