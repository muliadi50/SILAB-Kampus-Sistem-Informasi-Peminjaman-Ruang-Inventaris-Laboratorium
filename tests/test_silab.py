"""Automated unit and HTTP API integration tests for SILAB-Kampus."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from silab.db import init_db
from silab.server import create_server


class SilabApiTestCase(unittest.TestCase):
    """End-to-end API tests covering auth, RBAC, CRUD, conflict detection, and workflow."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_silab.db"
        init_db(self.db_path, seed=True)
        self.server = create_server(host="127.0.0.1", port=0, db_path=self.db_path, quiet=True)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp_dir.cleanup()

    def request_json(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        token: str | None = None,
    ) -> tuple[int, dict]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def login(self, email: str, password: str) -> str:
        status, body = self.request_json(
            "POST", "/api/auth/login", {"email": email, "password": password}
        )
        self.assertEqual(status, 200)
        return body["token"]

    def test_health_and_auth_login_register(self) -> None:
        status, health = self.request_json("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")

        # Register new borrower
        status, reg = self.request_json(
            "POST",
            "/api/auth/register",
            {
                "nim_nip": "2304111999",
                "name": "Dewi Lestari",
                "email": "dewi@mhs.kampus.ac.id",
                "password": "password123",
                "prodi": "Teknik Informatika",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(reg["user"]["role"], "peminjam")

        # Login with registered user
        token = self.login("dewi@mhs.kampus.ac.id", "password123")
        status, me = self.request_json("GET", "/api/auth/me", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(me["user"]["nim_nip"], "2304111999")

        # Invalid password rejected
        status, _ = self.request_json(
            "POST", "/api/auth/login", {"email": "dewi@mhs.kampus.ac.id", "password": "wrong"}
        )
        self.assertEqual(status, 401)

    def test_rbac_protects_admin_crud(self) -> None:
        mhs_token = self.login("budi@mhs.kampus.ac.id", "mhs123")
        admin_token = self.login("admin@kampus.ac.id", "admin123")

        new_lab = {
            "code": "LAB-IOT",
            "name": "Laboratorium Internet of Things",
            "location": "Gedung Teknik Lt. 4",
            "capacity": 20,
            "facilities": "20 Workbench, Logic Analyzer",
            "status": "Tersedia",
        }

        # Borrower cannot create lab
        status, _ = self.request_json("POST", "/api/labs", new_lab, token=mhs_token)
        self.assertEqual(status, 403)

        # Admin creates, updates, and deletes lab
        status, created = self.request_json("POST", "/api/labs", new_lab, token=admin_token)
        self.assertEqual(status, 201)
        lab_id = created["item"]["id"]

        status, updated = self.request_json(
            "PUT",
            f"/api/labs/{lab_id}",
            {**new_lab, "capacity": 25},
            token=admin_token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["item"]["capacity"], 25)

        status, _ = self.request_json("DELETE", f"/api/labs/{lab_id}", token=admin_token)
        self.assertEqual(status, 200)

    def test_schedule_conflict_and_stock_validation(self) -> None:
        budi_token = self.login("budi@mhs.kampus.ac.id", "mhs123")
        siti_token = self.login("siti@mhs.kampus.ac.id", "mhs123")

        # First booking succeeds on Lab 1 (2026-12-20 09:00-11:00)
        status, first = self.request_json(
            "POST",
            "/api/loans",
            {
                "lab_id": 1,
                "item_id": 4,
                "item_qty": 2,
                "loan_date": "2026-12-20",
                "start_time": "09:00",
                "end_time": "11:00",
                "purpose": "Workshop Pengembangan Web",
            },
            token=budi_token,
        )
        self.assertEqual(status, 201)
        self.assertEqual(first["item"]["status"], "Menunggu")

        # Overlapping booking on same Lab 1 (10:00-12:00) is blocked (409)
        status, conflict = self.request_json(
            "POST",
            "/api/loans",
            {
                "lab_id": 1,
                "loan_date": "2026-12-20",
                "start_time": "10:00",
                "end_time": "12:00",
                "purpose": "Kuliah Tamu Informatika",
            },
            token=siti_token,
        )
        self.assertEqual(status, 409)
        self.assertIn("bentrok", conflict["error"].lower())

        # Overlapping booking for item 4 (total_stock=3, 2 already reserved) requesting 2 fails
        status, stock_err = self.request_json(
            "POST",
            "/api/loans",
            {
                "item_id": 4,
                "item_qty": 2,
                "loan_date": "2026-12-20",
                "start_time": "10:00",
                "end_time": "12:00",
                "purpose": "Liputan Acara Kampus",
            },
            token=siti_token,
        )
        self.assertEqual(status, 409)
        self.assertIn("stok", stock_err["error"].lower())

        # Booking Lab 4 (status Pemeliharaan) fails
        status, maint_err = self.request_json(
            "POST",
            "/api/loans",
            {
                "lab_id": 4,
                "loan_date": "2026-12-21",
                "start_time": "09:00",
                "end_time": "10:00",
                "purpose": "Editing Video Profil",
            },
            token=budi_token,
        )
        self.assertEqual(status, 409)
        self.assertIn("pemeliharaan", maint_err["error"].lower())

    def test_loan_approval_return_and_csv_export(self) -> None:
        budi_token = self.login("budi@mhs.kampus.ac.id", "mhs123")
        admin_token = self.login("admin@kampus.ac.id", "admin123")

        # Create loan
        status, created = self.request_json(
            "POST",
            "/api/loans",
            {
                "lab_id": 3,
                "item_id": 6,
                "item_qty": 2,
                "loan_date": "2026-12-22",
                "start_time": "13:00",
                "end_time": "15:00",
                "purpose": "Demo Aplikasi Kecerdasan Buatan",
            },
            token=budi_token,
        )
        self.assertEqual(status, 201)
        loan_id = created["item"]["id"]

        # Borrower cannot approve own request
        status, _ = self.request_json(
            "POST", f"/api/loans/{loan_id}/approve", {}, token=budi_token
        )
        self.assertEqual(status, 403)

        # Admin approves -> Disetujui
        status, approved = self.request_json(
            "POST",
            f"/api/loans/{loan_id}/approve",
            {"admin_note": "Silakan gunakan sesuai jadwal."},
            token=admin_token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(approved["item"]["status"], "Disetujui")

        # Admin marks returned -> Dikembalikan
        status, returned = self.request_json(
            "POST",
            f"/api/loans/{loan_id}/return",
            {"return_condition": "Lengkap dan bersih"},
            token=admin_token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(returned["item"]["status"], "Dikembalikan")
        self.assertEqual(returned["item"]["return_condition"], "Lengkap dan bersih")

        # CSV Export succeeds
        req = Request(
            f"http://127.0.0.1:{self.port}/api/loans/export.csv?token={admin_token}",
            method="GET",
        )
        with urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            csv_body = resp.read().decode("utf-8")
            self.assertIn("Kode Peminjaman", csv_body)
            self.assertIn("Demo Aplikasi Kecerdasan Buatan", csv_body)


if __name__ == "__main__":
    unittest.main()
