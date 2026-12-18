# SILAB-Kampus — Sistem Informasi Peminjaman Ruang & Inventaris Laboratorium

Aplikasi web manajemen peminjaman ruang laboratorium dan inventaris peralatan kampus yang dibangun dengan pendekatan **Agile (Scrum)** untuk mata kuliah **Workshop Perangkat Lunak**.

## Fitur Utama
1. **Autentikasi & Hak Akses Berbasis Peran (RBAC)**: Login & registrasi akun Peminjam (Mahasiswa/Dosen) serta akun Admin/Laboran dengan hashing `PBKDF2-HMAC-SHA256`.
2. **Manajemen Ruang Laboratorium (CRUD)**: Kelola kode, lokasi, kapasitas, fasilitas, dan status (`Tersedia` / `Pemeliharaan`).
3. **Manajemen Inventaris Alat (CRUD)**: Pantau stok total, stok sedang dipinjam/dipesan, sisa stok tersedia real-time, dan kondisi alat (`Baik`, `Rusak Ringan`, `Perlu Servis`).
4. **Pengajuan Peminjaman & Deteksi Bentrok Jadwal Otomatis**: Validasi otomatis bentrok jam pada ruang lab yang sama dan pengecekan sisa stok alat pada rentang jam tersebut.
5. **Alur Persetujuan (*Approval Workflow*) & Pengembalian**: Admin dapat menyetujui, menolak (dengan alasan), dan memverifikasi pengembalian beserta catatan kondisi; peminjam dapat membatalkan pengajuan berstatus `Menunggu`.
6. **Dashboard Analitik & Ekspor CSV**: KPI real-time, grafik utilisasi ruang laboratorium, dan ekspor riwayat peminjaman ke format `.csv`.

## Cara Menjalankan Aplikasi
Pastikan **Python 3.10+** terpasang (tanpa perlu instalasi library eksternal):

```bash
python app.py
```

Kemudian buka browser ke `http://127.0.0.1:8000`.

### Akun Demo
- **Admin / Laboran**: `admin@kampus.ac.id` / `admin123`
- **Mahasiswa (Peminjam)**: `budi@mhs.kampus.ac.id` / `mhs123`

## Cara Menjalankan Pengujian Otomatis
```bash
python -m unittest discover -s tests -v
```

## Struktur Direktori
- `app.py` — Entry point server HTTP aplikasi
- `silab/` — Backend (`db.py`, `services.py`, `server.py`)
- `static/` — Frontend (`index.html`, `styles.css`, `app.js`)
- `tests/` — Suite pengujian unit & integrasi API (`test_silab.py`)
- `run.bat` — Pintasan menjalankan server di Windows
