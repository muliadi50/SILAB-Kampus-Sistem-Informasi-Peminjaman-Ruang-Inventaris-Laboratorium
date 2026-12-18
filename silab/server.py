"""HTTP server and REST API router for SILAB-Kampus."""

from __future__ import annotations

import json
import mimetypes
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from silab.db import DEFAULT_DB_PATH, init_db
from silab.services import (
    DomainError,
    create_loan,
    delete_item,
    delete_lab,
    export_loans_csv,
    get_dashboard_stats,
    get_user_by_token,
    list_items,
    list_labs,
    list_loans,
    login_user,
    logout_token,
    register_user,
    save_item,
    save_lab,
    update_loan_status,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
LAB_ID_RE = re.compile(r"^/api/labs/(\d+)$")
ITEM_ID_RE = re.compile(r"^/api/items/(\d+)$")
LOAN_ACTION_RE = re.compile(r"^/api/loans/(\d+)/(approve|reject|return|cancel)$")


class SilabHandler(BaseHTTPRequestHandler):
    """Handles REST JSON API requests and static web assets."""

    server_version = "SILAB-Kampus/1.0"

    @property
    def db_path(self) -> Path:
        return getattr(self.server, "db_path", DEFAULT_DB_PATH)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if getattr(self.server, "quiet", False):
            return
        super().log_message(format, *args)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(
        self, text: str, content_type: str, status: int = 200, filename: str | None = None
    ) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise DomainError("Header Content-Length tidak valid.", 400) from exc
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise DomainError("Format body JSON tidak valid.", 400) from exc
        if not isinstance(data, dict):
            raise DomainError("Payload JSON harus berupa objek.", 400)
        return data

    def _extract_token(self, query: dict[str, list[str]]) -> str | None:
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:].strip()
        token_list = query.get("token")
        if token_list:
            return token_list[0].strip()
        return None

    def _require_user(
        self, query: dict[str, list[str]], admin_only: bool = False
    ) -> dict[str, Any]:
        token = self._extract_token(query)
        user = get_user_by_token(token, self.db_path)
        if not user:
            raise DomainError("Sesi tidak valid atau telah berakhir. Silakan login kembali.", 401)
        if admin_only and user["role"] != "admin":
            raise DomainError("Akses ditolak: fitur ini khusus Admin/Laboran.", 403)
        return user

    def _serve_static(self, req_path: str) -> None:
        rel = "index.html" if req_path in ("", "/") else req_path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        static_root = STATIC_DIR.resolve()
        if not target.is_relative_to(static_root) or not target.is_file():
            self._send_json({"error": "Berkas tidak ditemukan."}, 404)
            return
        mime, _ = mimetypes.guess_type(str(target))
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_exception(self, exc: Exception) -> None:
        if isinstance(exc, DomainError):
            self._send_json({"error": exc.message}, exc.status_code)
            return
        self._send_json({"error": f"Terjadi kesalahan internal: {exc}"}, 500)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if not path.startswith("/api/"):
            self._serve_static(path)
            return

        try:
            if path == "/api/health":
                self._send_json({"status": "ok", "app": "SILAB-Kampus"})
            elif path == "/api/auth/me":
                user = self._require_user(query)
                self._send_json({"user": user})
            elif path == "/api/dashboard":
                user = self._require_user(query)
                self._send_json(get_dashboard_stats(user, self.db_path))
            elif path == "/api/labs":
                self._require_user(query)
                search = query.get("q", [""])[0]
                status = query.get("status", [""])[0]
                self._send_json({"items": list_labs(search, status, self.db_path)})
            elif path == "/api/items":
                self._require_user(query)
                search = query.get("q", [""])[0]
                category = query.get("category", [""])[0]
                self._send_json({"items": list_items(search, category, self.db_path)})
            elif path == "/api/loans":
                user = self._require_user(query)
                status = query.get("status", [""])[0]
                search = query.get("q", [""])[0]
                self._send_json({"items": list_loans(user, status, search, self.db_path)})
            elif path == "/api/loans/export.csv":
                user = self._require_user(query)
                csv_text = export_loans_csv(user, self.db_path)
                self._send_text(
                    csv_text,
                    "text/csv; charset=utf-8",
                    200,
                    filename="laporan_peminjaman_silab.csv",
                )
            else:
                self._send_json({"error": "Endpoint tidak ditemukan."}, 404)
        except Exception as exc:  # noqa: BLE001
            self._handle_exception(exc)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            body = self._read_json_body()
            if path == "/api/auth/register":
                created = register_user(body, self.db_path)
                self._send_json({"user": created}, 201)
            elif path == "/api/auth/login":
                result = login_user(
                    str(body.get("email", "")), str(body.get("password", "")), self.db_path
                )
                self._send_json(result)
            elif path == "/api/auth/logout":
                logout_token(self._extract_token(query), self.db_path)
                self._send_json({"ok": True})
            elif path == "/api/labs":
                self._require_user(query, admin_only=True)
                self._send_json({"item": save_lab(body, db_path=self.db_path)}, 201)
            elif path == "/api/items":
                self._require_user(query, admin_only=True)
                self._send_json({"item": save_item(body, db_path=self.db_path)}, 201)
            elif path == "/api/loans":
                user = self._require_user(query)
                self._send_json({"item": create_loan(user, body, self.db_path)}, 201)
            else:
                match = LOAN_ACTION_RE.match(path)
                if match:
                    user = self._require_user(query)
                    loan_id = int(match.group(1))
                    action = match.group(2)
                    updated = update_loan_status(loan_id, action, user, body, self.db_path)
                    self._send_json({"item": updated})
                else:
                    self._send_json({"error": "Endpoint tidak ditemukan."}, 404)
        except Exception as exc:  # noqa: BLE001
            self._handle_exception(exc)

    def do_PUT(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            body = self._read_json_body()
            lab_match = LAB_ID_RE.match(path)
            if lab_match:
                self._require_user(query, admin_only=True)
                self._send_json(
                    {"item": save_lab(body, lab_id=int(lab_match.group(1)), db_path=self.db_path)}
                )
                return

            item_match = ITEM_ID_RE.match(path)
            if item_match:
                self._require_user(query, admin_only=True)
                self._send_json(
                    {"item": save_item(body, item_id=int(item_match.group(1)), db_path=self.db_path)}
                )
                return

            self._send_json({"error": "Endpoint tidak ditemukan."}, 404)
        except Exception as exc:  # noqa: BLE001
            self._handle_exception(exc)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            lab_match = LAB_ID_RE.match(path)
            if lab_match:
                self._require_user(query, admin_only=True)
                delete_lab(int(lab_match.group(1)), self.db_path)
                self._send_json({"ok": True})
                return

            item_match = ITEM_ID_RE.match(path)
            if item_match:
                self._require_user(query, admin_only=True)
                delete_item(int(item_match.group(1)), self.db_path)
                self._send_json({"ok": True})
                return

            self._send_json({"error": "Endpoint tidak ditemukan."}, 404)
        except Exception as exc:  # noqa: BLE001
            self._handle_exception(exc)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: str | Path = DEFAULT_DB_PATH,
    quiet: bool = False,
) -> ThreadingHTTPServer:
    """Initialize SQLite storage and instantiate a configured ThreadingHTTPServer."""
    init_db(db_path)
    srv = ThreadingHTTPServer((host, port), SilabHandler)
    srv.db_path = Path(db_path)  # type: ignore[attr-defined]
    srv.quiet = quiet  # type: ignore[attr-defined]
    return srv
