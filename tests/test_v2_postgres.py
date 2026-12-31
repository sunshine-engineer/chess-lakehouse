"""Real historical PostgreSQL, Python multiprocessing and Spark integration."""

import json
import os
from dataclasses import replace
from uuid import uuid4

import pytest

pytest.importorskip("psycopg")
import psycopg
from psycopg import sql
from test_v2_storage import source_settings

from chess_lakehouse.optimized import warehouse
from chess_lakehouse.optimized.migrate import admin_connect, migrate
from chess_lakehouse.optimized.storage import iter_games
from chess_lakehouse.optimized.workflow import run

pytestmark = pytest.mark.skipif(not os.environ.get("PGHOST"), reason="run Docker Compose tests")


@pytest.fixture
def database(monkeypatch):
    admin = admin_connect()
    admin.autocommit = True
    name = "chess_v2_test_" + uuid4().hex[:12]
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with monkeypatch.context() as env:
            env.setenv("PGDATABASE", name)
            migrate()
            env.setenv("PGUSER", "chess_loader")
            env.setenv("PGPASSWORD", os.environ["LOADER_PASSWORD"])
            yield name
    finally:
        admin.execute(sql.SQL("DROP DATABASE {} WITH(FORCE)").format(sql.Identifier(name)))
        admin.close()


@pytest.mark.parametrize("engine", ["python", "python_mp", "spark"])
def test_engine_typed_parquet_and_historical_model(database, tmp_path, engine):
    archive, settings = source_settings(tmp_path)
    report = run(engine, settings, tmp_path / "reports", archive=archive)
    assert (
        report["input_games"],
        report["accepted_games"],
        report["rejected_games"],
        report["duplicate_games"],
    ) == (5, 2, 2, 1)
    assert report["duplicate_pct"] == 20 and report["missing_rating_games"] == 1
    assert report["within_month_duplicates"] == 1 and report["cross_month_collisions"] == 0
    assert report["accepted_unknown_player_games"] == 0
    assert report["rejects_by_reason"] == {
        "rating outside 0..4000": 1,
        "PGN parse error: IllegalMoveError": 1,
    }
    with warehouse.connect() as conn:
        schema = warehouse.schema_for(engine)
        assert (
            conn.execute(
                sql.SQL("SELECT count(*) FROM {}.fact_game").format(sql.Identifier(schema))
            ).fetchone()[0]
            == 2
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM pg_constraint WHERE conrelid=%s::regclass AND contype='f' AND convalidated",
                (schema + ".fact_game",),
            ).fetchone()[0]
            == 7
        )
        assert (
            conn.execute(
                "SELECT data_type FROM information_schema.columns WHERE table_schema=%s AND table_name='dim_player' AND column_name='player_sk'",
                (schema,),
            ).fetchone()[0]
            == "bigint"
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM control.run_shards WHERE run_id=%s", (report["run_id"],)
            ).fetchone()[0]
            > 1
        )
        assert (
            conn.execute("SELECT to_regclass(%s)", ("staging." + report["run_id"],)).fetchone()[0]
            is None
        )
    manifest = json.loads(
        (settings.data_root / "runs-v2" / report["run_id"] / "silver" / "manifest.json").read_text()
    )
    assert manifest["complete"] and all(s["files"] for s in manifest["shards"])


def publish_records(tmp_path, games, month="2013-01", **limits):
    archive, settings = source_settings(
        tmp_path, "\n\n".join(g.strip() for g in games).encode(), month=month, expected=len(games)
    )
    return run("python", replace(settings, **limits), tmp_path / "reports", archive=archive)


def published_state():
    with warehouse.connect() as conn:
        return (
            conn.execute("SELECT * FROM warehouse_python.fact_game ORDER BY game_id").fetchall(),
            conn.execute(
                "SELECT * FROM warehouse_python.game_identity ORDER BY game_id"
            ).fetchall(),
            conn.execute(
                "SELECT * FROM warehouse_python.rejected_game ORDER BY source_month,record_number"
            ).fetchall(),
            conn.execute(
                "SELECT * FROM control.month_publications ORDER BY source_month"
            ).fetchall(),
        )


def test_quality_policy_conflicts_and_corrections(database, tmp_path):
    archive, _ = source_settings(tmp_path)
    game, other, bad, *_ = iter_games(archive, 8192)
    publish_records(tmp_path, [game, other, bad])
    before = published_state()
    corrected = game.replace('WhiteElo "1600"', 'WhiteElo "1700"')
    for conflict in (corrected, game.replace("e4 e5", "d4 d5")):
        with pytest.raises(ValueError, match="conflicting.*test0001"):
            publish_records(tmp_path, [game, conflict])
        assert published_state() == before
    result = publish_records(tmp_path, [corrected, corrected, corrected])
    assert result["accepted_games"] == 1 and result["within_month_duplicates"] == 2
    assert result["duplicate_pct"] == 66.67
    with warehouse.connect() as conn:
        assert conn.execute(
            "SELECT game_id,white_rating,source_record_number FROM warehouse_python.fact_game"
        ).fetchall() == [("test0001", 1700, 1)]
        assert conn.execute("SELECT count(*) FROM warehouse_python.rejected_game").fetchone() == (
            0,
        )


def test_duplicate_conflict_reports_lowest_id_and_checks_late_nulls(database, tmp_path):
    archive, _ = source_settings(tmp_path)
    first, second, *_ = iter_games(archive, 8192)
    missing = first.replace('WhiteElo "1600"', 'WhiteElo "?"')
    changed = second.replace('BlackElo "1605"', 'BlackElo "1700"')
    result = publish_records(tmp_path, [missing, missing])
    assert result["accepted_games"] == result["within_month_duplicates"] == 1
    before = published_state()
    with pytest.raises(ValueError, match="conflicting.*test0001"):
        publish_records(tmp_path, [second, changed, missing, missing, first])
    assert published_state() == before


def test_quality_policy_collision_only_and_all_invalid(database, tmp_path):
    archive, _ = source_settings(tmp_path)
    jan, feb, bad, *_ = iter_games(archive, 8192)
    publish_records(tmp_path, [feb], "2013-02")
    publish_records(tmp_path, [jan])
    before = published_state()
    for replacement in ([feb], [bad]):
        with pytest.raises(ValueError, match="no accepted games"):
            publish_records(tmp_path, replacement, max_reject_ratio=1)
        assert published_state() == before
    report = publish_records(tmp_path, [jan, feb, feb])
    assert report["within_month_duplicates"] == report["cross_month_collisions"] == 1
    assert report["duplicate_games"] == 2 and report["accepted_games"] == 1
    assert report["total_history_games"] == 2


def test_quality_policy_gate_boundaries(database, tmp_path):
    archive, _ = source_settings(tmp_path)
    game, other, bad, *_ = iter_games(archive, 8192)
    unknown = game.replace('[White "Alice"]', '[White "?"]')
    records = [unknown, other, bad, unknown]
    result = publish_records(tmp_path, records, max_unknown_player_ratio=0.5, max_reject_ratio=0.25)
    assert result["unknown_player_games"] == 2
    assert result["accepted_unknown_player_games"] == result["missing_rating_games"] == 1
    before = published_state()
    for threshold, message in [
        ({"max_unknown_player_ratio": 0.49}, "unknown-player ratio"),
        ({"max_reject_ratio": 0.24}, "rejection ratio"),
    ]:
        with pytest.raises(ValueError, match=message):
            publish_records(tmp_path, records, **threshold)
        assert published_state() == before
    strict = publish_records(tmp_path, [unknown, other], missing_player_policy="reject")
    assert strict["rejects_by_reason"] == {"missing player": 1}
    assert strict["accepted_unknown_player_games"] == 0


def test_quality_policy_report_counts_only_published_games(database, tmp_path):
    from chess_lakehouse.optimized.comparison import comparison_queries

    archive, _ = source_settings(tmp_path)
    game, other, bad, *_ = iter_games(archive, 8192)
    # An invalid observation cannot claim a valid ID. An unknown player
    # repeated twice is one accepted game, even with a missing rating.
    invalid = bad.replace("test0003", "test0001")
    missing = other.replace('[Black "Alice"]', '[Black "?"]')
    report = publish_records(tmp_path, [invalid, game, missing, missing])
    query = comparison_queries()["05_data_quality"].format(s="warehouse_python", engine="'python'")
    with warehouse.connect() as conn:
        assert conn.execute(
            "SELECT source_record_number FROM warehouse_python.fact_game WHERE game_id='test0001'"
        ).fetchone() == (2,)
        cursor = conn.execute(query)
        values = dict(zip([column.name for column in cursor.description], cursor.fetchone()))
    assert values["reconciled"] and values["duplicate_pct"] == values["reject_pct"] == 25
    assert values["unknown_player_games"] == values["missing_ratings"] == 1
    assert (
        values["rejects_by_reason"] == report["rejects_by_reason"] == {"rating outside 0..4000": 1}
    )
    assert values["within_month_duplicates"] == 1 and values["cross_month_collisions"] == 0


def test_history_rerun_corrections_and_global_identity(database, tmp_path):
    archive, settings = source_settings(tmp_path)
    run("python", settings, tmp_path / "reports", archive=archive)
    game = next(iter_games(archive, 8192))
    feb = (
        game.replace("test0001", "test0005")
        .replace("2012.12.31", "2013.02.15")
        .replace("[WhiteElo", '[WhiteTitle "GM"]\n[WhiteElo')
    )
    b_archive, b_settings = source_settings(
        tmp_path, (feb + "\n" + game).encode(), month="2013-02", expected=2
    )
    second = run("python", b_settings, tmp_path / "reports", archive=b_archive)
    assert second["accepted_games"] == 1 and second["duplicate_games"] == 1
    again = run("python", settings, tmp_path / "reports", archive=archive)
    assert again["total_history_games"] == 3
    with admin_connect() as admin:
        assert admin.execute("SELECT count(*) FROM python_current.fact_game").fetchone()[0] == 3
    with warehouse.connect() as conn:
        assert (
            conn.execute("SELECT count(*) FROM warehouse_python.game_identity").fetchone()[0] == 3
        )
        assert (
            conn.execute(
                "SELECT latest_title FROM warehouse_python.dim_player WHERE player_hash=decode(%s,'hex')",
                (__import__("hashlib").sha256(b"alice").hexdigest(),),
            ).fetchone()[0]
            == "GM"
        )
        plan = conn.execute(
            "EXPLAIN(FORMAT JSON,COSTS OFF) SELECT * FROM warehouse_python.fact_game WHERE source_month=DATE '2013-01-01'"
        ).fetchone()[0]
        assert "fact_game_2013_01" in json.dumps(plan) and "fact_game_2013_02" not in json.dumps(
            plan
        )
    corrected = feb.replace('[WhiteTitle "GM"]\n', "") + "\n" + game
    c_archive, c_settings = source_settings(
        tmp_path, corrected.encode(), month="2013-02", expected=2
    )
    run("python", c_settings, tmp_path / "reports", archive=c_archive)
    with warehouse.connect() as conn:
        assert conn.execute("SELECT count(*) FROM warehouse_python.fact_game").fetchone()[0] == 3
        assert (
            conn.execute(
                "SELECT latest_title FROM warehouse_python.dim_player WHERE player_hash=decode(%s,'hex')",
                (__import__("hashlib").sha256(b"alice").hexdigest(),),
            ).fetchone()[0]
            is None
        )


def test_resume_after_parse_and_load_interruption(database, tmp_path):
    archive, settings = source_settings(tmp_path)
    original = run("python", settings, tmp_path / "reports", archive=archive)
    with pytest.raises(InterruptedError):
        run("python", settings, tmp_path / "reports", archive=archive, interrupt_after_transform=1)
    with warehouse.connect() as conn:
        run_id = conn.execute(
            "SELECT run_id FROM control.pipeline_runs WHERE status='failed' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()[0]
        assert (
            conn.execute(
                "SELECT run_id FROM control.month_publications WHERE engine='python'"
            ).fetchone()[0]
            == original["run_id"]
        )
    with pytest.raises(InterruptedError):
        run(
            "python",
            settings,
            tmp_path / "reports",
            archive=archive,
            resume=run_id,
            interrupt_after_load=1,
        )
    with warehouse.connect() as conn:
        checkpoints = conn.execute(
            "SELECT shard_id,checksum,loaded_at FROM control.run_shards WHERE run_id=%s ORDER BY shard_id",
            (run_id,),
        ).fetchall()
        assert checkpoints
    report = run("python", settings, tmp_path / "reports", archive=archive, resume=run_id)
    assert report["resumed"] and report["accepted_games"] == 2
    with warehouse.connect() as conn:
        after = conn.execute(
            "SELECT shard_id,checksum,loaded_at FROM control.run_shards WHERE run_id=%s ORDER BY shard_id",
            (run_id,),
        ).fetchall()
        assert all(row in after for row in checkpoints)


def test_quality_failure_preserves_published_month(database, tmp_path):
    archive, settings = source_settings(tmp_path)
    original = run("python", settings, tmp_path / "reports", archive=archive)
    with pytest.raises(ValueError, match="rejection ratio"):
        run(
            "python",
            replace(settings, max_reject_ratio=0.01),
            tmp_path / "reports",
            archive=archive,
        )
    with warehouse.connect() as conn:
        assert conn.execute("SELECT count(*) FROM warehouse_python.fact_game").fetchone()[0] == 2
        assert (
            conn.execute(
                "SELECT run_id FROM control.month_publications WHERE engine='python'"
            ).fetchone()[0]
            == original["run_id"]
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute("CREATE TABLE warehouse_python.forbidden_loader_table(id INTEGER)")
    reader = psycopg.connect(
        host=os.environ["PGHOST"],
        dbname=database,
        user="chess_reader",
        password=os.environ["READER_PASSWORD"],
    )
    with reader:
        assert reader.execute("SELECT count(*) FROM warehouse_python.fact_game").fetchone()[0] == 2
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with reader.transaction():
                reader.execute("DELETE FROM warehouse_python.fact_game")


def test_all_engines_semantically_equal_and_groups_do_not_mix(database, tmp_path):
    from chess_lakehouse.optimized.comparison import compare

    archive, settings = source_settings(tmp_path)
    for engine in ("python", "python_mp", "spark"):
        run(engine, settings, tmp_path / "reports", group="parity-fixture", archive=archive)
    result = compare("parity-fixture", tmp_path / "reports")
    assert len(result["equality"]) == 22
    assert all(result["equality"].values())
    # Preserve the row count but change the measured value in the disposable test database.
    with warehouse.connect() as conn:
        conn.execute(
            "UPDATE warehouse_spark.fact_game SET move_count=move_count+1 WHERE game_id='test0001'"
        )
    with pytest.raises(ValueError, match="semantic model mismatch: python/spark/fact_game"):
        compare("parity-fixture", tmp_path / "reports")
    with warehouse.connect() as conn:
        conn.execute(
            "UPDATE warehouse_spark.fact_game SET move_count=move_count-1 WHERE game_id='test0001'"
        )
    assert all(
        result["summary"][engine]["samples"] == 1 for engine in ("python", "python_mp", "spark")
    )
    with pytest.raises(ValueError, match="fresh successful sample"):
        compare("different-group", tmp_path / "reports")
    # Changing concurrency settings must never pool samples into the previous experiment.
    run(
        "python",
        replace(settings, python_workers=3),
        tmp_path / "reports",
        group="parity-fixture",
        archive=archive,
    )
    with pytest.raises(ValueError, match="mixes source, code"):
        compare("parity-fixture", tmp_path / "reports")


def test_actual_sigkill_then_resume_logged_checkpoints(database, tmp_path):
    import subprocess
    import sys
    import time

    archive, settings = source_settings(tmp_path)
    source = tmp_path / "child-settings.json"
    source.write_text(json.dumps(settings.snapshot()))
    ready = tmp_path / "ready"
    child_code = """
import json, pathlib, sys, time
from chess_lakehouse.optimized.settings import Settings,Source
from chess_lakehouse.optimized import workflow
values=json.loads(pathlib.Path(sys.argv[1]).read_text()); values.pop('transform_version')
values['source']=Source(**values['source']); values['data_root']=pathlib.Path(values['data_root'])
settings=Settings(**values)
load=workflow.warehouse.load_shards
def paused(*args,**kwargs):
    load(*args,**kwargs)
    pathlib.Path(sys.argv[3]).write_text('ready')
    time.sleep(60)
workflow.warehouse.load_shards=paused
workflow.run('python',settings,pathlib.Path(sys.argv[4]),archive=pathlib.Path(sys.argv[2]))
"""
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            child_code,
            str(source),
            str(archive),
            str(ready),
            str(tmp_path / "reports"),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 20
        while not ready.exists():
            if process.poll() is not None:
                raise AssertionError(process.stderr.read().decode())
            if time.monotonic() > deadline:
                raise AssertionError("child never reached durable load checkpoint")
            time.sleep(0.05)
        process.kill()
        assert process.wait(timeout=5) == -9
        with warehouse.connect() as conn:
            run_id, status = conn.execute(
                "SELECT run_id,status FROM control.pipeline_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            assert status == "running"
            assert (
                conn.execute(
                    "SELECT count(*) FROM control.run_shards WHERE run_id=%s", (run_id,)
                ).fetchone()[0]
                > 0
            )
        resumed = run("python", settings, tmp_path / "reports", resume=run_id, archive=archive)
        assert resumed["accepted_games"] == 2 and resumed["resumed"]
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stderr.close()


def test_retention_protects_current_and_abandon_prevents_resume(database, tmp_path):
    from chess_lakehouse.optimized.maintenance import abandon, cleanup

    archive, settings = source_settings(tmp_path)
    first = run("python", settings, tmp_path / "reports", archive=archive)
    current = run("python", settings, tmp_path / "reports", archive=archive)
    with admin_connect() as admin:
        admin.execute(
            "UPDATE control.pipeline_runs SET finished_at=now()-interval '10 days' WHERE status='complete'"
        )
    assert cleanup(settings, 7) == [first["run_id"]]
    assert (settings.data_root / "runs-v2" / first["run_id"]).exists()
    cleanup(settings, 7, apply=True)
    assert not (settings.data_root / "runs-v2" / first["run_id"]).exists()
    assert (settings.data_root / "runs-v2" / current["run_id"]).exists()
    with pytest.raises(InterruptedError):
        run("python", settings, tmp_path / "reports", archive=archive, interrupt_after_transform=1)
    with warehouse.connect() as conn:
        failed = conn.execute(
            "SELECT run_id FROM control.pipeline_runs WHERE status='failed'"
        ).fetchone()[0]
    abandon(failed, settings)
    with pytest.raises(ValueError, match="abandoned"):
        run("python", settings, tmp_path / "reports", archive=archive, resume=failed)
    with admin_connect() as admin:
        assert admin.execute("SELECT count(*) FROM python_current.fact_game").fetchone()[0] == 2
