# Benchmark Eksperimen Variasi Durasi Chunk (2026-12-21)

Dokumen ini merangkum hasil eksperimen lengkap variasi durasi chunk pada sistem **Miss Distance Indicator** (Raspberry Pi 5 Unit Udara + SDR Full-Duplex LoRa Link + Unit Darat) pada tanggal **21 Desember 2026**, beserta seluruh data mentah aslinya di folder [`raw/`](raw/).

---

## 1. Ringkasan Hasil Utama (Variabel Dependen vs Durasi Chunk)

*Kontrol: 6 mikrofon aktif, filter `spectral_gating`, TDOA `eccct`, LoRa FDD `copies=3` (`frame_size=96 B`), `tx_gain=0.75`, `rx_gain=0.75`.*

| Sesi (Step / Window) | n | Event | Sys CPU | Drone CPU | Drone RAM (Max) | Proc Time Mean (Med) | RTF Mean (Med) | Payload Mean (Kompresi) | `q_wait` Med | TX→GND Latency* Mean (Med) | CPU Temp Mean (Max) | Throttling | Event Recovery |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **5 s** (`5,0 s` / `6,0 s`) | 10 | 14 | 13,2% | 35,7% | 393,9 MB (429,9) | **2.293,6 ms** (2.128,9) | **0,388** (0,355) | **1,63 KB** (6.207×) | **893,5 ms** | **7.283,3 ms** (7.204,2) | 64,9°C (68,1°C) | `OK (0x0)` | **100,0%** (14/14) |
| **8 s** (`8,0 s` / `10,0 s`) | 10 | 21 | 13,7% | 36,1% | 403,0 MB (537,4) | **3.438,3 ms** (3.457,4) | **0,352** (0,355) | **1,70 KB** (9.945×) | **12,5 ms** | **7.416,4 ms** (7.238,7) | 68,5°C (71,9°C) | `OK (0x0)` | **95,2%** (20/21) |
| **10 s** (`10,0 s` / `12,0 s`) | 9 | 39 | 15,1% | 42,1% | 436,3 MB (648,9) | **4.888,4 ms** (4.913,0) | **0,411** (0,409) | **1,91 KB** (10.623×) | **14,0 ms** | **8.108,3 ms** (7.933,7) | 74,1°C (79,0°C) | `OK (0x0)` | **84,6%** (33/39) |
| **15 s** (`15,0 s` / `17,0 s`) | 6 | 33 | 16,7% | 48,4% | 584,0 MB (806,5) | **6.775,5 ms** (8.091,8) | **0,442** (0,476) | **2,02 KB** (14.233×) | **12,0 ms** | **8.630,5 ms** (9.062,7) | 74,3°C (79,6°C) | `OK (0x0)` | **93,9%** (31/33) |

*\*TX→GND Latency telah dikoreksi terhadap selisih jam NTP terukur (`516,30 ms`, lihat Bagian 3). Rasio kompresi dibandingkan terhadap audio mentah 12-channel 48 kHz 24-bit (`1,728 MB/s`).*

---

## 2. Breakdown Processing Time per Tahap (`ms`, Mean)

| Sesi | `t_io` | `t_mic_health` | `t_extract` | `t_filter` | `t_detect` | `t_clip` | `t_tdoa` | `t_json` | TDOA / Event (Mean / Med) | `queue_depth` Max |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **5 s** (`101147`) | 314,0 | 19,2 | 180,1 | **896,9** | 286,2 | 83,6 | 513,1 | 0,5 | 378,9 / 369,8 ms | 1 |
| **8 s** (`102752`) | 531,9 | 30,6 | 282,1 | **1.427,0** | 159,6 | 129,5 | 877,1 | 0,6 | 414,7 / 456,8 ms | 1 |
| **10 s** (`105720`) | 638,7 | 39,8 | 356,3 | **1.714,0** | 193,9 | 260,6 | 1.684,5 | 0,7 | 393,9 / 383,8 ms | 1 |
| **15 s** (`104840`) | 778,9 | 47,3 | 413,9 | **2.870,4** | 70,4 | 345,4 | 2.248,5 | 0,7 | 412,8 / 405,2 ms | 2 |

Metrik **Real-Time Factor (RTF)** dihitung dari $\text{RTF} = T_{\text{proc}} / T_{\text{chunk}}$, di mana $T_{\text{proc}}$ (`t_proc_total_ms`) adalah jumlah 8 tahap di atas (menggunakan `time.perf_counter()`). Seluruh konfigurasi mempertahankan **RTF < 0,5** (2×–3× lebih cepat daripada durasi audio masuk).

---

## 3. Kalibrasi Clock Offset NTP (`n = 100` Sampel per Device)

Untuk menghitung *one-way transmission latency* antara Raspi dan Laptop secara akurat, dilakukan pengukuran offset jam terhadap `time.google.com` masing-masing sebanyak **100 sampel** (0 error):

- **Laptop (Windows, `w32tm /stripchart`):**
  $$\Delta t_{\text{NTP, Win}} \sim \mathcal{N}(\mu = -551{,}84\text{ ms},\ \sigma^2 = 513{,}05\text{ ms}^2) \quad (\sigma = 22{,}65\text{ ms},\ \text{95\% CI} = \pm 4{,}44\text{ ms})$$
- **Raspberry Pi (SNTP UDP/123):**
  $$\Delta t_{\text{NTP, Raspi}} \sim \mathcal{N}(\mu = -35{,}55\text{ ms},\ \sigma^2 = 315{,}64\text{ ms}^2) \quad (\sigma = 17{,}77\text{ ms},\ \text{95\% CI} = \pm 3{,}48\text{ ms})$$
- **Selisih Jam Gabungan (Windows − Raspi):** **`516,30 ± 5,64 ms`** *(95% CI, $\sigma_{\text{gabungan}} = 28{,}79\text{ ms}$)* — jam Windows lebih cepat `516,30 ms` dari jam Raspi, sehingga setiap selisih mentah `t_ground - t_air` dikurangi `516,30 ms`.

---

## 4. Network Bandwidth & Throughput (SDR LoRa Link)

*Konfigurasi RF channel bandwidth = **125 kHz** (LoRa, `copies=3`, `frame_size=96 B`). Sebagai pembanding, streaming audio mentah 12-channel 48 kHz 24-bit membutuhkan **13.824 kbps (13,82 Mbps)**.*

| Durasi Chunk (`step`) | Required Bandwidth ($\text{Payload} / \text{step}$) | On-Air TX Throughput ($\text{Bytes}_{\text{tx}} / T_{\text{tx}}$) | Effective Goodput ($\text{Bytes}_{\text{rx}} / T_{\text{tx}}$) | Status Kanal |
| :--- | :---: | :---: | :---: | :--- |
| **5 s** | **334,1 B/s (2,67 kbps)** | 279,3 B/s (2,23 kbps) | 264,8 B/s (2,12 kbps) | **Overload** (`req > link`, pemicu `q_wait = 893,5 ms`) |
| **8 s** | **217,2 B/s (1,74 kbps)** | 272,7 B/s (2,18 kbps) | 256,9 B/s (2,06 kbps) | **Stabil** (`req < link`, `q_wait = 12,5 ms`) |
| **10 s** | **195,2 B/s (1,56 kbps)** | 269,4 B/s (2,16 kbps) | 235,8 B/s (1,89 kbps) | **Stabil** (`req < link`, `q_wait = 14,0 ms`) |
| **15 s** | **137,6 B/s (1,10 kbps)** | 267,6 B/s (2,14 kbps) | 243,5 B/s (1,95 kbps) | **Stabil** (`req < link`, paling hemat) |

Kapasitas efektif link LoRa `copies=3` adalah **~2,14–2,23 kbps**, sehingga kebutuhan **2,67 kbps** pada `5 s` melampaui kapasitas link dan menimbulkan antrean TX (`q_wait`), sedangkan `8 s` (**1,74 kbps**) ke atas berada di bawah kapasitas link.

---

## 5. Temuan Kunci untuk Paper

1. **Titik Optimal Bebas Antrean TX (`8 s` ke atas):**
   Pada `5 s`, interval kedatangan chunk (5 s) lebih cepat daripada waktu kirim LoRa `copies=3` (~7,3 s), menyebabkan antrean TX menumpuk (`q_wait` median **893,5 ms**). Mulai step **`8 s`**, `q_wait` langsung turun drastis ke **12,0–13,0 ms** (nol penumpukan antrean).
2. **Trade-off Resource & Termal (`5 s` → `15 s`):**
   Memperbesar durasi chunk dari `5 s` ke `15 s` menaikkan Drone CPU (`35,7% → 48,4%`), RAM (`393,9 → 584,0 MB`, puncak `806,5 MB`), dan suhu CPU (`64,9°C → 74,3°C`, puncak `79,6°C`), namun status Raspberry Pi 5 tetap **`OK (0x0)`** tanpa *thermal throttling* maupun *under-voltage*.
3. **Efisiensi Bandwidth & Keandalan Link:**
   Encoding biner SMDI mereduksi payload dari **10,37–29,38 MB** audio mentah menjadi hanya **1,63–2,02 KB** per chunk (kompresi **6.207× – 14.233×**), dengan *event recovery* **84,6%–100%** dan **100% transfer** selesai via `end_marker`.

---

## 6. Daftar File Data Mentah (`raw/`)

| File Lokal | Sumber Asli |
| :--- | :--- |
| [`raw/chunk_timing_5s_101147.csv`](raw/chunk_timing_5s_101147.csv) | Raspi: `udara/drone_recordings/session_20261221_101147_fe940f/chunk_timing.csv` |
| [`raw/chunk_timing_8s_102752.csv`](raw/chunk_timing_8s_102752.csv) | Raspi: `udara/drone_recordings/session_20261221_102752_e2e038/chunk_timing.csv` |
| [`raw/chunk_timing_10s_105720.csv`](raw/chunk_timing_10s_105720.csv) | Raspi: `udara/drone_recordings/session_20261221_105720_cea560/chunk_timing.csv` |
| [`raw/chunk_timing_15s_104840.csv`](raw/chunk_timing_15s_104840.csv) | Raspi: `udara/drone_recordings/session_20261221_104840_cb41ec/chunk_timing.csv` |
| [`raw/env_logs/rpi_environment_5s_101137.csv`](raw/env_logs/rpi_environment_5s_101137.csv) | Raspi: `/home/pi/log/rpi_environment_20261221_101137.csv` |
| [`raw/env_logs/rpi_environment_8s_102643.csv`](raw/env_logs/rpi_environment_8s_102643.csv) | Raspi: `/home/pi/log/rpi_environment_20261221_102643.csv` |
| [`raw/env_logs/rpi_environment_10s_105649.csv`](raw/env_logs/rpi_environment_10s_105649.csv) | Raspi: `/home/pi/log/rpi_environment_20261221_105649.csv` |
| [`raw/env_logs/rpi_environment_15s_104724.csv`](raw/env_logs/rpi_environment_15s_104724.csv) | Raspi: `/home/pi/log/rpi_environment_20261221_104724.csv` |
| [`raw/full-duplex-metrics-20261221-air.jsonl`](raw/full-duplex-metrics-20261221-air.jsonl) | Raspi: `/home/pi/sdr-mdi-non-gpl/experiments/2026-12-21/full-duplex-metrics-20261221-air.jsonl` |
| [`raw/full-duplex-metrics-20261221-ground.jsonl`](raw/full-duplex-metrics-20261221-ground.jsonl) | Laptop: `sdr-mdi-non-gpl/experiments/2026-12-21/full-duplex-metrics-20261221-ground.jsonl` |
