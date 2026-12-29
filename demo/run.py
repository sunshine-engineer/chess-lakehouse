"""Bootstrap a local warehouse and run the five-game Spark exercise."""

import json
import os
from pathlib import Path
import secrets
import sys

import zstandard as zstd

from chess_lakehouse.optimized import warehouse
from chess_lakehouse.optimized.migrate import migrate
from chess_lakehouse.optimized.settings import Settings, Source
from chess_lakehouse.optimized.workflow import run
from chess_lakehouse.pipeline import sha256_file

DATA = Path("/data")
REPORTS = Path("/reports")
ADMIN = Path("/admin/password")
LOADER = Path("/loader/password")
READER = Path("/admin/reader")
DATABASE = "chess_synthetic_demo"


def initialize():
    for directory in (DATA, REPORTS):
        os.chown(directory, 10001, 10001)
    for path in (ADMIN, LOADER, READER):
        if not path.exists():
            temporary = path.with_suffix(".tmp")
            temporary.write_text(secrets.token_hex(32))
            temporary.chmod(0o600)
            os.chown(temporary, 10001, 10001)
            temporary.replace(path)


def prepare():
    fixture = Path("tests/fixtures/games.pgn").read_bytes()
    packed = zstd.ZstdCompressor().compress(fixture)
    archive = DATA / "games.pgn.zst"
    if not archive.exists() or archive.read_bytes() != packed:
        archive.write_bytes(packed)
    source = Source("2013-01", sha256_file(archive), 5, 1_000_000, "fixture")
    return archive, Settings(
        source, data_root=DATA, frame_target_bytes=600, max_record_bytes=8192,
        parse_batch_rows=2, copy_batch_rows=2, max_reject_ratio=0.5,
    )


def validate(report):
    keys = ("input_games", "accepted_games", "rejected_games", "duplicate_games")
    counts = tuple(report[key] for key in keys)
    if counts != (5, 2, 2, 1):
        raise ValueError(f"Unexpected input, accepted, rejected and duplicate counts: {counts}")
    with warehouse.connect() as conn:
        games = conn.execute("""
            SELECT game_id, result, speed, move_count, run_id
            FROM warehouse_spark.fact_game
            WHERE source_month = DATE '2013-01-01' ORDER BY game_id
        """).fetchall()
        rejects = conn.execute("""
            SELECT record_number, reason, run_id FROM warehouse_spark.rejected_game
            WHERE source_month = DATE '2013-01-01' ORDER BY record_number
        """).fetchall()
        publication = conn.execute("""
            SELECT run_id, accepted_games FROM control.month_publications
            WHERE engine = 'spark' AND source_month = DATE '2013-01-01'
        """).fetchone()
    current = report["run_id"]
    if publication != (current, 2) or games != [
        ("test0001", "1-0", "blitz", 2, current),
        ("test0002", "1/2-1/2", "unknown", 1, current),
    ]:
        raise ValueError(f"Unexpected publication or games: {publication}, {games}")
    if [(n, rid) for n, _, rid in rejects] != [(3, current), (5, current)]:
        raise ValueError(f"Unexpected rejects: {rejects}")
    print("\nChess Lakehouse | January 2013 | Spark local[2]")
    print("5 input games = 2 published + 2 rejected + 1 duplicate")
    for game, result, speed, moves, _ in games:
        unit = "move" if moves == 1 else "moves"
        print(f"  {game}  {result:<7}  {speed:<8}  {moves} {unit}")
    for number, reason, _ in rejects:
        print(f"  Record {number} rejected: {reason}")
    print(f"Verified PostgreSQL publication {current} in {report['elapsed_seconds']:.2f}s")


def main(action):
    if action == "init":
        initialize()
        return
    if os.environ["PGDATABASE"] != DATABASE or os.environ["PGHOST"] != "postgres":
        raise RuntimeError("Use the dedicated chess_synthetic_demo database")
    if action in ("migrate", "tests"):
        os.environ.update(PGPASSWORD=ADMIN.read_text(), PGADMIN_USER="chess_demo_admin",
                          PGADMIN_PASSWORD=ADMIN.read_text(), LOADER_PASSWORD=LOADER.read_text(),
                          READER_PASSWORD=READER.read_text())
        if action == "tests":
            os.execv(sys.executable, [
                sys.executable, "-m", "pytest", "-q", "-ra", "-o", "cache_dir=/tmp/pytest",
            ])
        migrate()
        return
    if action != "run":
        raise ValueError(action)
    os.environ["PGPASSWORD"] = LOADER.read_text()
    with warehouse.connect() as conn:
        identity = conn.execute("SELECT current_database(), current_user").fetchone()
        if identity != (DATABASE, "chess_loader"):
            raise RuntimeError(f"Unexpected connection: {identity}")
    archive, settings = prepare()
    report = run("spark", settings, REPORTS, group="synthetic-demo", archive=archive)
    validate(json.loads((REPORTS / f"{report['run_id']}.json").read_text()))


if __name__ == "__main__":
    main(sys.argv[1])
