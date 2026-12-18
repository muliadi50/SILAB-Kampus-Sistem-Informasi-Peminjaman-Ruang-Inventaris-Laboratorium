"""Business logic and domain services for SILAB-Kampus."""

from __future__ import annotations

import csv
import io
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from silab.db import DEFAULT_DB_PATH, db_session, hash_password, verify_password

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ACTIVE_BOOKING_STATUSES = ("Menunggu", "Disetujui")


class DomainError(Exception):
    """Raised when a domain rule or validation fails."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def register_user(
    payload: dict[str, Any], db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Register a new borrower account (peminjam)."""
    nim_nip = str(payload.get("nim_nip", "")).strip()
    name = str(payload.get("name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", ""))
    prodi = str(payload.get("prodi", "Teknik Informatika")).strip() or "Teknik Informatika"

    if not nim_nip or not name or not email or len(password) < 6:
        raise DomainError("NIM/NIP, nama, email wajib diisi, dan password minimal 6 karakter.")

    salt, pw_hash = hash_password(password)
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ? OR nim_nip = ?", (email, nim_nip)
        ).fetchone()
        if existing:
            raise DomainError("Email atau NIM/NIP sudah terdaftar.", 409)

        cur = conn.execute(
            """
            INSERT INTO users (nim_nip, name, email, password_hash, salt, role, prodi, created_at)
            VALUES (?, ?, ?, ?, ?, 'peminjam', ?, ?)
            """,
            (nim_nip, name, email, pw_hash, salt, prodi, _now_str()),
        )
        user = conn.execute(
            "SELECT id, nim_nip, name, email, role, prodi, created_at FROM users WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
    return _row_to_dict(user)


def login_user(
    email: str, password: str, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Authenticate a user and create an expiring session token."""
    clean_email = email.strip().lower()
    if not clean_email or not password:
        raise DomainError("Email dan password wajib diisi.", 400)

    with db_session(db_path) as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE email = ?", (clean_email,)
        ).fetchone()
        if not user or not verify_password(password, user["salt"], user["password_hash"]):
            raise DomainError("Email atau password tidak sesuai.", 401)

        token = secrets.token_urlsafe(32)
        expires_at = (datetime.now() + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user["id"], expires_at),
        )

    return {
        "token": token,
        "user": {
            "id": user["id"],
            "nim_nip": user["nim_nip"],
            "name": user["name"],
            "email": user["email"],
            "role": user["role"],
            "prodi": user["prodi"],
        },
    }


def get_user_by_token(
    token: str | None, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any] | None:
    """Resolve an active session token into a user dict, or None if invalid/expired."""
    if not token:
        return None
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT u.id, u.nim_nip, u.name, u.email, u.role, u.prodi, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] < _now_str():
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return {
            "id": row["id"],
            "nim_nip": row["nim_nip"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
            "prodi": row["prodi"],
        }


def logout_token(token: str | None, db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Delete an active session token."""
    if not token:
        return
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def list_labs(
    search: str = "", status: str = "", db_path: str | Path = DEFAULT_DB_PATH
) -> list[dict[str, Any]]:
    """Return laboratories filtered optionally by keyword and status."""
    query = "SELECT * FROM labs WHERE 1=1"
    params: list[Any] = []
    if search.strip():
        like = f"%{search.strip()}%"
        query += " AND (code LIKE ? OR name LIKE ? OR location LIKE ? OR facilities LIKE ?)"
        params.extend([like, like, like, like])
    if status.strip():
        query += " AND status = ?"
        params.append(status.strip())
    query += " ORDER BY code ASC"
    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def save_lab(
    payload: dict[str, Any], lab_id: int | None = None, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Create or update a laboratory record."""
    code = str(payload.get("code", "")).strip().upper()
    name = str(payload.get("name", "")).strip()
    location = str(payload.get("location", "")).strip()
    facilities = str(payload.get("facilities", "")).strip()
    status = str(payload.get("status", "Tersedia")).strip()
    try:
        capacity = int(payload.get("capacity", 0))
    except (TypeError, ValueError) as exc:
        raise DomainError("Kapasitas laboratorium harus berupa angka bulat.") from exc

    if not code or not name or not location or capacity <= 0:
        raise DomainError("Kode, nama, lokasi, dan kapasitas (>0) wajib diisi.")
    if status not in ("Tersedia", "Pemeliharaan"):
        raise DomainError("Status lab harus 'Tersedia' atau 'Pemeliharaan'.")

    with db_session(db_path) as conn:
        if lab_id is None:
            dup = conn.execute("SELECT id FROM labs WHERE code = ?", (code,)).fetchone()
            if dup:
                raise DomainError(f"Kode lab {code} sudah digunakan.", 409)
            cur = conn.execute(
                """
                INSERT INTO labs (code, name, location, capacity, facilities, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (code, name, location, capacity, facilities, status),
            )
            target_id = cur.lastrowid
        else:
            existing = conn.execute("SELECT id FROM labs WHERE id = ?", (lab_id,)).fetchone()
            if not existing:
                raise DomainError("Laboratorium tidak ditemukan.", 404)
            dup = conn.execute(
                "SELECT id FROM labs WHERE code = ? AND id != ?", (code, lab_id)
            ).fetchone()
            if dup:
                raise DomainError(f"Kode lab {code} sudah digunakan.", 409)
            conn.execute(
                """
                UPDATE labs
                SET code = ?, name = ?, location = ?, capacity = ?, facilities = ?, status = ?
                WHERE id = ?
                """,
                (code, name, location, capacity, facilities, status, lab_id),
            )
            target_id = lab_id

        row = conn.execute("SELECT * FROM labs WHERE id = ?", (target_id,)).fetchone()
    return _row_to_dict(row)


def delete_lab(lab_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Delete a laboratory if it has no active approved/pending loans."""
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT id FROM labs WHERE id = ?", (lab_id,)).fetchone()
        if not existing:
            raise DomainError("Laboratorium tidak ditemukan.", 404)
        active = conn.execute(
            "SELECT COUNT(*) FROM loans WHERE lab_id = ? AND status IN ('Menunggu', 'Disetujui')",
            (lab_id,),
        ).fetchone()[0]
        if active > 0:
            raise DomainError("Lab tidak dapat dihapus karena masih memiliki peminjaman aktif.", 409)
        conn.execute("DELETE FROM labs WHERE id = ?", (lab_id,))


def list_items(
    search: str = "", category: str = "", db_path: str | Path = DEFAULT_DB_PATH
) -> list[dict[str, Any]]:
    """Return equipment items along with active reserved count and available stock."""
    query = """
        SELECT
            i.*,
            COALESCE(l.name, '-') AS lab_name,
            COALESCE((
                SELECT SUM(ln.item_qty)
                FROM loans ln
                WHERE ln.item_id = i.id AND ln.status IN ('Menunggu', 'Disetujui')
            ), 0) AS reserved_stock
        FROM items i
        LEFT JOIN labs l ON l.id = i.lab_id
        WHERE 1=1
    """
    params: list[Any] = []
    if search.strip():
        like = f"%{search.strip()}%"
        query += " AND (i.code LIKE ? OR i.name LIKE ? OR i.category LIKE ?)"
        params.extend([like, like, like])
    if category.strip():
        query += " AND i.category = ?"
        params.append(category.strip())
    query += " ORDER BY i.code ASC"

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    result = []
    for row in rows:
        item = _row_to_dict(row)
        item["available_stock"] = max(0, item["total_stock"] - item["reserved_stock"])
        result.append(item)
    return result


def save_item(
    payload: dict[str, Any], item_id: int | None = None, db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Create or update an equipment item record."""
    code = str(payload.get("code", "")).strip().upper()
    name = str(payload.get("name", "")).strip()
    category = str(payload.get("category", "")).strip()
    condition = str(payload.get("condition", "Baik")).strip()
    raw_lab_id = payload.get("lab_id")
    lab_id = int(raw_lab_id) if raw_lab_id not in (None, "", 0, "0") else None

    try:
        total_stock = int(payload.get("total_stock", 0))
    except (TypeError, ValueError) as exc:
        raise DomainError("Jumlah stok harus berupa angka bulat.") from exc

    if not code or not name or not category or total_stock < 0:
        raise DomainError("Kode, nama, kategori, dan stok (>=0) wajib diisi.")
    if condition not in ("Baik", "Rusak Ringan", "Perlu Servis"):
        raise DomainError("Kondisi alat tidak valid.")

    with db_session(db_path) as conn:
        if lab_id is not None:
            lab = conn.execute("SELECT id FROM labs WHERE id = ?", (lab_id,)).fetchone()
            if not lab:
                raise DomainError("Laboratorium penempatan tidak ditemukan.", 404)

        if item_id is None:
            dup = conn.execute("SELECT id FROM items WHERE code = ?", (code,)).fetchone()
            if dup:
                raise DomainError(f"Kode alat {code} sudah digunakan.", 409)
            cur = conn.execute(
                """
                INSERT INTO items (code, name, category, lab_id, total_stock, condition)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (code, name, category, lab_id, total_stock, condition),
            )
            target_id = cur.lastrowid
        else:
            existing = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
            if not existing:
                raise DomainError("Alat tidak ditemukan.", 404)
            dup = conn.execute(
                "SELECT id FROM items WHERE code = ? AND id != ?", (code, item_id)
            ).fetchone()
            if dup:
                raise DomainError(f"Kode alat {code} sudah digunakan.", 409)
            conn.execute(
                """
                UPDATE items
                SET code = ?, name = ?, category = ?, lab_id = ?, total_stock = ?, condition = ?
                WHERE id = ?
                """,
                (code, name, category, lab_id, total_stock, condition, item_id),
            )
            target_id = item_id

        row = conn.execute("SELECT * FROM items WHERE id = ?", (target_id,)).fetchone()
    return _row_to_dict(row)


def delete_item(item_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Delete an equipment item if it has no active loans."""
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
        if not existing:
            raise DomainError("Alat tidak ditemukan.", 404)
        active = conn.execute(
            "SELECT COUNT(*) FROM loans WHERE item_id = ? AND status IN ('Menunggu', 'Disetujui')",
            (item_id,),
        ).fetchone()[0]
        if active > 0:
            raise DomainError("Alat tidak dapat dihapus karena masih sedang dipinjam/diajukan.", 409)
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))


def _validate_loan_schedule(loan_date: str, start_time: str, end_time: str) -> None:
    if not DATE_RE.match(loan_date):
        raise DomainError("Format tanggal peminjaman harus YYYY-MM-DD.")
    try:
        datetime.strptime(loan_date, "%Y-%m-%d")
    except ValueError as exc:
        raise DomainError("Tanggal peminjaman tidak valid.") from exc

    if not TIME_RE.match(start_time) or not TIME_RE.match(end_time):
        raise DomainError("Format jam mulai/selesai harus HH:MM (24 jam).")
    if start_time >= end_time:
        raise DomainError("Jam selesai harus lebih akhir daripada jam mulai.")


def create_loan(
    user: dict[str, Any], payload: dict[str, Any], db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Create a loan request with automatic schedule conflict and stock validation."""
    raw_lab_id = payload.get("lab_id")
    raw_item_id = payload.get("item_id")
    lab_id = int(raw_lab_id) if raw_lab_id not in (None, "", 0, "0") else None
    item_id = int(raw_item_id) if raw_item_id not in (None, "", 0, "0") else None
    try:
        item_qty = int(payload.get("item_qty", 0)) if item_id else 0
    except (TypeError, ValueError) as exc:
        raise DomainError("Jumlah alat harus berupa angka bulat.") from exc

    loan_date = str(payload.get("loan_date", "")).strip()
    start_time = str(payload.get("start_time", "")).strip()
    end_time = str(payload.get("end_time", "")).strip()
    purpose = str(payload.get("purpose", "")).strip()

    if lab_id is None and item_id is None:
        raise DomainError("Pilih minimal satu Ruang Lab atau Alat Laboratorium untuk dipinjam.")
    if item_id is not None and item_qty <= 0:
        raise DomainError("Jumlah unit alat yang dipinjam minimal 1.")
    if len(purpose) < 5:
        raise DomainError("Keperluan peminjaman wajib diisi (minimal 5 karakter).")

    _validate_loan_schedule(loan_date, start_time, end_time)

    with db_session(db_path) as conn:
        if lab_id is not None:
            lab = conn.execute("SELECT * FROM labs WHERE id = ?", (lab_id,)).fetchone()
            if not lab:
                raise DomainError("Ruang laboratorium tidak ditemukan.", 404)
            if lab["status"] != "Tersedia":
                raise DomainError(
                    f"Ruang {lab['name']} sedang berstatus '{lab['status']}' sehingga tidak dapat dipinjam.",
                    409,
                )

            conflict = conn.execute(
                """
                SELECT loan_code, start_time, end_time, status
                FROM loans
                WHERE lab_id = ?
                  AND loan_date = ?
                  AND status IN ('Menunggu', 'Disetujui')
                  AND start_time < ?
                  AND end_time > ?
                LIMIT 1
                """,
                (lab_id, loan_date, end_time, start_time),
            ).fetchone()
            if conflict:
                raise DomainError(
                    f"Jadwal bentrok dengan peminjaman {conflict['loan_code']} "
                    f"({conflict['start_time']}–{conflict['end_time']}, status {conflict['status']}).",
                    409,
                )

        if item_id is not None:
            item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if not item:
                raise DomainError("Alat laboratorium tidak ditemukan.", 404)
            if item["condition"] == "Perlu Servis":
                raise DomainError(
                    f"Alat '{item['name']}' sedang dalam status Perlu Servis.", 409
                )

            used_qty = conn.execute(
                """
                SELECT COALESCE(SUM(item_qty), 0)
                FROM loans
                WHERE item_id = ?
                  AND loan_date = ?
                  AND status IN ('Menunggu', 'Disetujui')
                  AND start_time < ?
                  AND end_time > ?
                """,
                (item_id, loan_date, end_time, start_time),
            ).fetchone()[0]
            remaining = item["total_stock"] - used_qty
            if item_qty > remaining:
                raise DomainError(
                    f"Stok '{item['name']}' pada jadwal tersebut tidak mencukupi "
                    f"(tersedia {max(0, remaining)} unit, diminta {item_qty} unit).",
                    409,
                )

        seq = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM loans").fetchone()[0]
        loan_code = f"PJM-{datetime.now().year}-{seq:03d}"
        now = _now_str()
        cur = conn.execute(
            """
            INSERT INTO loans (
                loan_code, user_id, lab_id, item_id, item_qty, loan_date,
                start_time, end_time, purpose, status, admin_note,
                return_condition, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Menunggu', '', '', ?, ?)
            """,
            (
                loan_code,
                user["id"],
                lab_id,
                item_id,
                item_qty,
                loan_date,
                start_time,
                end_time,
                purpose,
                now,
                now,
            ),
        )
        created_id = cur.lastrowid

    return get_loan_by_id(created_id, db_path)


def get_loan_by_id(loan_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Fetch a single enriched loan record."""
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                ln.*,
                u.name AS user_name,
                u.nim_nip AS user_nim,
                u.prodi AS user_prodi,
                COALESCE(l.code, '-') AS lab_code,
                COALESCE(l.name, '-') AS lab_name,
                COALESCE(i.code, '-') AS item_code,
                COALESCE(i.name, '-') AS item_name
            FROM loans ln
            JOIN users u ON u.id = ln.user_id
            LEFT JOIN labs l ON l.id = ln.lab_id
            LEFT JOIN items i ON i.id = ln.item_id
            WHERE ln.id = ?
            """,
            (loan_id,),
        ).fetchone()
    if not row:
        raise DomainError("Data peminjaman tidak ditemukan.", 404)
    return _row_to_dict(row)


def list_loans(
    user: dict[str, Any], status: str = "", search: str = "", db_path: str | Path = DEFAULT_DB_PATH
) -> list[dict[str, Any]]:
    """List loans; borrowers see their own requests, admins see all."""
    query = """
        SELECT
            ln.*,
            u.name AS user_name,
            u.nim_nip AS user_nim,
            u.prodi AS user_prodi,
            COALESCE(l.code, '-') AS lab_code,
            COALESCE(l.name, '-') AS lab_name,
            COALESCE(i.code, '-') AS item_code,
            COALESCE(i.name, '-') AS item_name
        FROM loans ln
        JOIN users u ON u.id = ln.user_id
        LEFT JOIN labs l ON l.id = ln.lab_id
        LEFT JOIN items i ON i.id = ln.item_id
        WHERE 1=1
    """
    params: list[Any] = []
    if user["role"] != "admin":
        query += " AND ln.user_id = ?"
        params.append(user["id"])
    if status.strip():
        query += " AND ln.status = ?"
        params.append(status.strip())
    if search.strip():
        like = f"%{search.strip()}%"
        query += (
            " AND (ln.loan_code LIKE ? OR ln.purpose LIKE ? OR u.name LIKE ? "
            "OR COALESCE(l.name, '') LIKE ? OR COALESCE(i.name, '') LIKE ?)"
        )
        params.extend([like, like, like, like, like])
    query += " ORDER BY ln.loan_date DESC, ln.start_time DESC, ln.id DESC"

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def update_loan_status(
    loan_id: int,
    action: str,
    actor: dict[str, Any],
    payload: dict[str, Any],
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Transition a loan status according to role permissions and valid state machine."""
    note = str(payload.get("admin_note", "")).strip()
    return_condition = str(payload.get("return_condition", "")).strip()

    with db_session(db_path) as conn:
        loan = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
        if not loan:
            raise DomainError("Data peminjaman tidak ditemukan.", 404)

        current_status = loan["status"]
        if action == "cancel":
            if actor["role"] != "admin" and loan["user_id"] != actor["id"]:
                raise DomainError("Anda tidak berhak membatalkan pengajuan ini.", 403)
            if current_status != "Menunggu":
                raise DomainError("Hanya pengajuan berstatus 'Menunggu' yang dapat dibatalkan.", 409)
            new_status = "Dibatalkan"
        elif action in ("approve", "reject"):
            if actor["role"] != "admin":
                raise DomainError("Hanya Admin/Laboran yang dapat menyetujui atau menolak.", 403)
            if current_status != "Menunggu":
                raise DomainError("Hanya pengajuan berstatus 'Menunggu' yang dapat diproses.", 409)
            if action == "reject" and not note:
                raise DomainError("Mohon sertakan alasan penolakan pada catatan admin.")
            new_status = "Disetujui" if action == "approve" else "Ditolak"
        elif action == "return":
            if actor["role"] != "admin":
                raise DomainError("Hanya Admin/Laboran yang dapat memverifikasi pengembalian.", 403)
            if current_status != "Disetujui":
                raise DomainError("Hanya peminjaman berstatus 'Disetujui' yang dapat dikembalikan.", 409)
            new_status = "Dikembalikan"
            return_condition = return_condition or "Baik dan lengkap"
        else:
            raise DomainError(f"Aksi '{action}' tidak dikenali.")

        conn.execute(
            """
            UPDATE loans
            SET status = ?,
                admin_note = CASE WHEN ? != '' THEN ? ELSE admin_note END,
                return_condition = CASE WHEN ? != '' THEN ? ELSE return_condition END,
                updated_at = ?
            WHERE id = ?
            """,
            (new_status, note, note, return_condition, return_condition, _now_str(), loan_id),
        )

    return get_loan_by_id(loan_id, db_path)


def get_dashboard_stats(
    user: dict[str, Any], db_path: str | Path = DEFAULT_DB_PATH
) -> dict[str, Any]:
    """Compute summary KPIs and breakdowns for the dashboard."""
    with db_session(db_path) as conn:
        total_labs = conn.execute("SELECT COUNT(*) FROM labs").fetchone()[0]
        available_labs = conn.execute(
            "SELECT COUNT(*) FROM labs WHERE status = 'Tersedia'"
        ).fetchone()[0]
        total_item_units = conn.execute(
            "SELECT COALESCE(SUM(total_stock), 0) FROM items"
        ).fetchone()[0]

        where_user = "" if user["role"] == "admin" else "WHERE user_id = ?"
        params: tuple[Any, ...] = () if user["role"] == "admin" else (user["id"],)

        status_rows = conn.execute(
            f"SELECT status, COUNT(*) AS cnt FROM loans {where_user} GROUP BY status",
            params,
        ).fetchall()
        status_counts = {r["status"]: r["cnt"] for r in status_rows}

        lab_rows = conn.execute(
            """
            SELECT l.code, l.name, COUNT(ln.id) AS total_loans
            FROM labs l
            LEFT JOIN loans ln ON ln.lab_id = l.id
            GROUP BY l.id
            ORDER BY total_loans DESC, l.code ASC
            """
        ).fetchall()

    return {
        "total_labs": total_labs,
        "available_labs": available_labs,
        "total_item_units": total_item_units,
        "pending_loans": status_counts.get("Menunggu", 0),
        "approved_loans": status_counts.get("Disetujui", 0),
        "returned_loans": status_counts.get("Dikembalikan", 0),
        "rejected_loans": status_counts.get("Ditolak", 0),
        "status_breakdown": status_counts,
        "lab_usage": [_row_to_dict(r) for r in lab_rows],
    }


def export_loans_csv(user: dict[str, Any], db_path: str | Path = DEFAULT_DB_PATH) -> str:
    """Serialize visible loans into UTF-8 CSV format."""
    loans = list_loans(user, db_path=db_path)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Kode Peminjaman",
            "Peminjam",
            "NIM/NIP",
            "Prodi",
            "Ruang Lab",
            "Alat",
            "Jumlah",
            "Tanggal",
            "Jam Mulai",
            "Jam Selesai",
            "Keperluan",
            "Status",
            "Catatan Admin",
            "Kondisi Kembali",
        ]
    )
    for ln in loans:
        writer.writerow(
            [
                ln["loan_code"],
                ln["user_name"],
                ln["user_nim"],
                ln["user_prodi"],
                ln["lab_name"],
                ln["item_name"],
                ln["item_qty"],
                ln["loan_date"],
                ln["start_time"],
                ln["end_time"],
                ln["purpose"],
                ln["status"],
                ln["admin_note"],
                ln["return_condition"],
            ]
        )
    return buf.getvalue()
