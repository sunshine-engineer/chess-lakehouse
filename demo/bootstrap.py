"""Initialize volumes and scope database credentials to the Compose action."""

import os
import secrets
from pathlib import Path

from chess_lakehouse.optimized import warehouse

DATA = Path("/data")
REPORTS = Path("/reports")
ADMIN = Path("/admin/password")
LOADER = Path("/loader/password")
READER = Path("/admin/reader")
DATABASE = "chess_synthetic_demo"


def initialize():
    (DATA / "spark-events").mkdir(exist_ok=True)
    for directory in (DATA, REPORTS, DATA / "spark-events"):
        os.chown(directory, 10001, 10001)
    for path in (ADMIN, LOADER, READER):
        if not path.exists():
            temporary = path.with_suffix(".tmp")
            temporary.write_text(secrets.token_hex(32))
            temporary.chmod(0o600)
            os.chown(temporary, 10001, 10001)
            temporary.replace(path)


def require_demo_database():
    if os.environ.get("PGDATABASE") != DATABASE or os.environ.get("PGHOST") != "postgres":
        raise RuntimeError("Use the dedicated chess_synthetic_demo database")


def configure_admin():
    os.environ.update(
        PGPASSWORD=ADMIN.read_text(),
        PGADMIN_USER="chess_demo_admin",
        PGADMIN_PASSWORD=ADMIN.read_text(),
        LOADER_PASSWORD=LOADER.read_text(),
        READER_PASSWORD=READER.read_text(),
    )


def configure_loader():
    os.environ["PGPASSWORD"] = LOADER.read_text()
    with warehouse.connect() as conn:
        identity = conn.execute("SELECT current_database(), current_user").fetchone()
        if identity != (DATABASE, "chess_loader"):
            raise RuntimeError(f"Unexpected connection: {identity}")
