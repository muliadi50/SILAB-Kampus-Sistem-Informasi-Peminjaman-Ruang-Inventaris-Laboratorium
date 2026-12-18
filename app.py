"""Entry point to launch SILAB-Kampus locally."""

from __future__ import annotations

import os
from silab.server import create_server


def main() -> None:
    host = os.environ.get("SILAB_HOST", "127.0.0.1")
    port = int(os.environ.get("SILAB_PORT", "8000"))
    server = create_server(host=host, port=port)
    print(f"SILAB-Kampus berjalan di http://{host}:{port}")
    print("Akun Demo Admin    : admin@kampus.ac.id / admin123")
    print("Akun Demo Mahasiswa: budi@mhs.kampus.ac.id / mhs123")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
