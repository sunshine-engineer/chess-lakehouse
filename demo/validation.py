"""Check the published month against its fixture or generator manifest."""

from datetime import date

from psycopg import sql

from chess_lakehouse.optimized import warehouse
from demo.generate import game_id


def validate_fixture(report):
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


def validate_publication(report, expected):
    engine = report["engine"]
    month = date.fromisoformat(report["source_month"] + "-01")
    run_id = report["run_id"]
    for key in ("input", "accepted", "rejected", "duplicate"):
        target = expected["duplicates" if key == "duplicate" else key]
        if report[key + "_games"] != target:
            raise ValueError(f"{key} count differs from manifest")
    schema = sql.Identifier(warehouse.schema_for(engine))
    with warehouse.connect() as conn:
        publication = conn.execute(
            """
            SELECT run_id, source_sha256, accepted_games FROM control.month_publications
            WHERE engine=%s AND source_month=%s
        """,
            (engine, month),
        ).fetchone()
        if publication != (run_id, expected["sha256"], expected["accepted"]):
            raise ValueError("Publication differs from the requested archive or run")
        for table, ordinal, key in (
            ("fact_game", "source_record_number", "accepted"),
            ("rejected_game", "record_number", "rejected"),
        ):
            query = sql.SQL("SELECT game_id, {}, run_id FROM {}.{} WHERE source_month=%s").format(
                sql.Identifier(ordinal), schema, sql.Identifier(table)
            )
            count = 0
            with conn.cursor(name="check_ids") as rows:
                rows.execute(query, (month,))
                for identifier, number, owner in rows:
                    if owner != run_id or identifier != game_id(month, number - 1):
                        raise ValueError(f"Unexpected {table} identity at record {number}")
                    count += 1
            if count != expected[key]:
                raise ValueError(f"{table} count differs from manifest")
