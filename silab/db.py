"""SQLite database initialization, password hashing, and seed data for SILAB-Kampus."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "silab.db"


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Return (salt, hex_digest) using PBKDF2-HMAC-SHA256."""
    actual_salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), actual_salt.encode("utf-8"), 120_000
    ).hex()
    return actual_salt, digest


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    """Verify a plaintext password against its stored salt and PBKDF2 hash."""
    _, candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, expected_hash)


def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Create a configured SQLite connection with row dictionary access."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: str | Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success and rolls back on exception."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | Path = DEFAULT_DB_PATH, seed: bool = True) -> None:
    """Create tables if needed and optionally populate realistic initial records."""
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nim_nip TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'peminjam')),
                prodi TEXT NOT NULL DEFAULT 'Teknik Informatika',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS labs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                location TEXT NOT NULL,
                capacity INTEGER NOT NULL CHECK (capacity > 0),
                facilities TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('Tersedia', 'Pemeliharaan'))
            );

            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                lab_id INTEGER,
                total_stock INTEGER NOT NULL CHECK (total_stock >= 0),
                condition TEXT NOT NULL CHECK (condition IN ('Baik', 'Rusak Ringan', 'Perlu Servis')),
                FOREIGN KEY (lab_id) REFERENCES labs(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_code TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                lab_id INTEGER,
                item_id INTEGER,
                item_qty INTEGER NOT NULL DEFAULT 0 CHECK (item_qty >= 0),
                loan_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                purpose TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('Menunggu', 'Disetujui', 'Ditolak', 'Dibatalkan', 'Dikembalikan')
                ),
                admin_note TEXT NOT NULL DEFAULT '',
                return_condition TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (lab_id) REFERENCES labs(id) ON DELETE SET NULL,
                FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE SET NULL
            );
            """
        )

        if seed and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            _seed_initial_data(conn)


def _seed_initial_data(conn: sqlite3.Connection) -> None:
    """Populate realistic university laboratory data for demonstration."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    today = datetime.now().date()
    tomorrow = (today + timedelta(days=1)).isoformat()
    next_two_days = (today + timedelta(days=2)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()

    users_seed = [
        ("1989031201", "Rina Kusuma, M.Kom.", "admin@kampus.ac.id", "admin123", "admin", "Laboratorium Terpadu"),
        ("2304111001", "Ahmad Fauzi", "budi@mhs.kampus.ac.id", "mhs123", "peminjam", "Teknik Informatika"),
        ("2304111014", "Siti Rahmawati", "siti@mhs.kampus.ac.id", "mhs123", "peminjam", "Sistem Informasi"),
    ]
    for nim_nip, name, email, raw_pw, role, prodi in users_seed:
        salt, pw_hash = hash_password(raw_pw)
        conn.execute(
            """
            INSERT INTO users (nim_nip, name, email, password_hash, salt, role, prodi, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (nim_nip, name, email, pw_hash, salt, role, prodi, now),
        )

    labs_seed = [
        ("LAB-RPL", "Laboratorium Rekayasa Perangkat Lunak", "Gedung Teknik Lt. 2", 36, "36 PC, Proyektor 4K, AC, Papan Tulis Kaca", "Tersedia"),
        ("LAB-JAR", "Laboratorium Jaringan & Keamanan Siber", "Gedung Teknik Lt. 3", 30, "30 PC, Rack Cisco Router/Switch, Fiber Tester", "Tersedia"),
        ("LAB-AI", "Laboratorium Kecerdasan Buatan", "Gedung Riset Lt. 1", 24, "24 Workstation GPU, Smart TV 75\", Server Lokal", "Tersedia"),
        ("LAB-MM", "Laboratorium Multimedia & Desain", "Gedung Kreatif Lt. 2", 28, "28 iMac, Drawing Tablet, Studio Audio", "Pemeliharaan"),
    ]
    conn.executemany(
        "INSERT INTO labs (code, name, location, capacity, facilities, status) VALUES (?, ?, ?, ?, ?, ?)",
        labs_seed,
    )

    items_seed = [
        ("ALT-001", "Proyektor Epson EB-X500", "Presentasi", 1, 5, "Baik"),
        ("ALT-002", "Router Cisco 2911", "Jaringan", 2, 8, "Baik"),
        ("ALT-003", "Kit Mikrokontroler ESP32 + Sensor", "IoT & Hardware", 2, 15, "Baik"),
        ("ALT-004", "Kamera DSLR Canon EOS 90D", "Multimedia", 4, 3, "Baik"),
        ("ALT-005", "Drawing Tablet Wacom Intuos", "Multimedia", 4, 10, "Rusak Ringan"),
        ("ALT-006", "Kabel HDMI 10 Meter + Splitter", "Aksesoris", 1, 12, "Baik"),
    ]
    conn.executemany(
        "INSERT INTO items (code, name, category, lab_id, total_stock, condition) VALUES (?, ?, ?, ?, ?, ?)",
        items_seed,
    )

    loans_seed = [
        ("PJM-2026-001", 2, 1, 1, 1, tomorrow, "09:00", "11:00", "Workshop UI/UX Himpunan Mahasiswa", "Disetujui", "Disetujui Kalab, ambil kunci di loket.", "", now, now),
        ("PJM-2026-002", 3, 2, 3, 4, tomorrow, "13:00", "15:30", "Praktikum Mandiri IoT & MQTT", "Menunggu", "", "", now, now),
        ("PJM-2026-003", 2, None, 4, 1, next_two_days, "10:00", "14:00", "Dokumentasi Video Demo Tugas Akhir", "Menunggu", "", "", now, now),
        ("PJM-2026-004", 3, 3, None, 0, yesterday, "08:00", "10:00", "Pengujian Model Computer Vision", "Dikembalikan", "Selesai tepat waktu.", "Ruangan bersih dan rapi", now, now),
        ("PJM-2026-005", 2, 4, 5, 2, tomorrow, "08:00", "10:00", "Latihan Desain Poster Lomba", "Ditolak", "Lab Multimedia sedang dalam pemeliharaan rutin.", "", now, now),
    ]
    conn.executemany(
        """
        INSERT INTO loans (
            loan_code, user_id, lab_id, item_id, item_qty, loan_date,
            start_time, end_time, purpose, status, admin_note,
            return_condition, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        loans_seed,
    )
