# Pefindo Gateway simulator

Service Python mandiri (tanpa dependency pip), terpisah dari package Creatio. Menggunakan companyresponse.json untuk CORPORATE dan individuresponse.json untuk PERSONAL. Seluruh report dan scoring dikembalikan persis dari fixture, hanya event_id respons disesuaikan dengan event request. Identitas di Search mengikuti input agar alur Creatio dapat memilih kandidat; identitas dan fasilitas dalam report tetap data sample, bukan hasil pemeriksaan identitas yang dikirim.

## Jalankan lokal

```sh
python3 server.py --host 127.0.0.1 --port 8091
```

Untuk Creatio di Docker Desktop, alamat host adalah `http://host.docker.internal:8091/`, tetapi akses ke service loopback harus diuji sesuai konfigurasi Docker. Service yang dijalankan sesi ini hanya listen di 127.0.0.1; akses jaringan/container belum diaktifkan.
Base URL untuk Postman di Mac yang sama: `http://localhost:8091/`.
Untuk Creatio di server lain, service harus dijalankan pada host yang dapat dijangkau server tersebut; gunakan `http://HOST_SERVICE:8091/`.

Tidak perlu mengubah endpoint setup:

- GET `api/v1/ping`
- POST `api/v1/search`
- POST `api/v1/generate-report`
- GET `api/v1/report/{event_id}`

Health check: GET `/health`.

API key opsional melalui environment `PEFINDO_MOCK_API_KEY`. Jika tidak diisi, header API key yang sudah ada di setup Creatio diterima tanpa validasi. Tidak ada API key asli yang disimpan dalam source.

State inquiry/event disimpan dalam file JSON dan tetap tersedia setelah restart selama file database yang sama dipakai. Opsi `--state /path/state.json` atau environment DATABASE menentukan lokasinya.

## Docker

```sh
docker compose up -d --build
```

Fixture sudah disalin dari file yang diberikan user ke folder fixtures. File fixture dan state tidak ikut Git; sertakan kedua fixture saat memindahkan service atau membangun Docker image di host lain. Docker menyimpan state pada named volume.

## Alur request

Search: `{ "type": "PERSONAL", "id_type": "KTP", "id_no": "1234567890123456", "name": "TEST", "date_of_birth": "1980-01-01" }`.
Untuk badan usaha pakai type CORPORATE, id_type NPWP. Semua identitas nonkosong dipetakan ke fixture jenis pihak tersebut. Gate simulasi selalu allow=true dengan similarity 100.

Generate report: `{ "inquiry_id": 1, "event_id": "UUID", "ids": [{ "id_type": "KTP", "id_no": "1234567890123456", "id_pefindo": "ID_DARI_SEARCH" }], "language": "01" }`.

Inquiry dan identity harus sesuai hasil Search. event_id opsional (dibuat jika tidak dikirim); jika dikirim akan dipertahankan. Retry dengan inquiry/event sama idempotent, event yang dipakai inquiry lain menghasilkan HTTP409. Tidak ada panggilan ke Pefindo asli atau billing.

Get Report mengambil fixture lengkap. Event tak dikenal menghasilkan code31; event valid langsung siap, tanpa delay polling buatan. Header X-Pefindo-Simulator:true menandai semua respons. Payload identitas dan laporan tidak dicetak ke log.

## Tes

```sh
python3 -m unittest discover -s . -v
```

Tes HTTP mencakup PERSONAL/CORPORATE, kesamaan penuh fixture report/scoring, persistensi state, retry, konflik event, mismatch identity, API key, dan request invalid.

## Pembacaan scoring oleh Creatio

Parser Creatio sekarang membaca scoring[].risk_grade berdasarkan id_pefindo pihak terpilih dan period terbaru. Dua karakter terakhir dipakai sebagai rating (RRC3 menjadi C3) dan masuk mapping A1–E3 yang sudah dikonfigurasi. Simulator tetap mengembalikan JSON fixture tanpa mengubah rating. Jika array scoring kosong/tidak ada, parser memakai rating debitur lama sebagai fallback. Cache pemeriksaan lama tidak otomatis dihitung ulang; lakukan pemeriksaan baru untuk mengambil scoring dari respons baru.

## Data uji sintetis

`test-identities.json` dan `test-identities.csv` memuat 30 pihak dummy (15 PERSONAL + 15 CORPORATE), masing-masing meliputi A1 sampai E3. Gunakan id_no, name, jenis pihak, dan date_of_birth dari file untuk input modal Creatio. Identitas ini memicu report sintetis dengan risk_grade, score, kolektabilitas, tunggakan dan fasilitas yang konsisten. Tidak ada perubahan ke service produksi. Numeric score/POD adalah nilai skenario uji, bukan formula/threshold resmi Pefindo.

A = bagus, B = cukup bagus, C = sedang, D = buruk, E = sangat buruk. Hasil tetap untuk identitas yang sama; tidak diacak tiap request. Identitas di luar daftar tetap memakai fixture JSON asli. Inquiry yang dibuat sebelum perubahan ini tetap memakai hasil lama; buat Search baru untuk skenario baru.

Jalankan `python3 make_test_data.py` untuk menghasilkan ulang dataset yang sama. Restart service atau rebuild image Docker setelah memperbarui source/dataset. Fixtures JSON asli masih diperlukan untuk mempertahankan struktur report. Jangan sertakan API key asli pada file data uji.

## Deployment dari GitHub

Repository hanya menyertakan fixture sintetis synthetic-individual.json/synthetic-company.json dan 30 identitas dummy. File respons asli companyresponse.json/individuresponse.json, API key, serta database runtime tidak ikut Git. Jika file respons asli disediakan manual, simulator memakainya; jika tidak, simulator memakai fixture sintetis dengan struktur report/scoring yang sama.

## Server Jamkrida DEV

Kode: `/home/csbh/pefindo-mock`, systemd unit: `pefindo-mock.service`, state: `state.json` (bukan database). Konfigurasi unit contoh ada di pefindo-mock.service. Alamat listen `172.20.0.1:8092` adalah gateway jaringan Docker jamkrida; tidak bind interface publik. Base URL internal Creatio: `http://172.20.0.1:8092/`.

Operasional: `sudo systemctl status pefindo-mock`, `sudo systemctl restart pefindo-mock`, `sudo journalctl -u pefindo-mock -n 50`. Sesudah git pull perubahan server.py, restart service.
