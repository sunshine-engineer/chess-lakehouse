"""Spark checkpoints and publication recovery in a disposable PostgreSQL database."""

import json
import os
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from test_v2_postgres import database as database
from test_v2_storage import source_settings

from chess_lakehouse.optimized import engines, warehouse
from chess_lakehouse.optimized.comparison import comparison_queries
from chess_lakehouse.optimized.records import SCHEMA
from chess_lakehouse.optimized.storage import write_parquet
from chess_lakehouse.optimized.workflow import run


def test_recorded_spark_shard_requires_success(tmp_path):
    _, settings = source_settings(tmp_path)
    batch = tmp_path / "spark-batch-0"
    entry = write_parquet(batch / "shard_id=0" / "part.parquet", [], SCHEMA)
    manifest = dict(
        engine="spark", fingerprint=settings.fingerprint(), shards=[dict(shard_id=0, files=[entry])]
    )
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="_SUCCESS"):
        engines.transform_shards("spark", {"shards": [{"shard_id": 0}]}, settings, tmp_path)


def test_unrecorded_spark_output_is_rebuilt_even_with_marker(tmp_path):
    _, settings = source_settings(tmp_path)
    batch = tmp_path / "spark-batch-0"
    batch.mkdir()
    (batch / "_SUCCESS").touch()
    write_parquet(batch / "shard_id=0" / "part.parquet", [], SCHEMA)

    class Reader:
        def parquet(self, *paths):
            assert not batch.exists()
            raise InterruptedError("restarted from source")

    class Spark:
        read = Reader()

    with pytest.raises(InterruptedError, match="restarted from source"):
        engines._spark_batch(Spark(), [dict(shard_id=0, rows=0, path="source")], settings, tmp_path)


def publication():
    with warehouse.connect() as conn:
        ((owner,),) = conn.execute(
            "SELECT run_id FROM control.month_publications WHERE engine='spark'"
        ).fetchall()
        results = {}
        for name, query in comparison_queries().items():
            statement = query.format(s="warehouse_spark", engine="'spark'")
            results[name] = sorted(conn.execute(statement).fetchall(), key=repr)
        assert len(results) == 11
        return owner, results


def checkpoints(run_id):
    with warehouse.connect() as conn:
        return conn.execute(
            "SELECT shard_id, checksum, row_count, loaded_at FROM control.run_shards "
            "WHERE run_id=%s ORDER BY shard_id",
            (run_id,),
        ).fetchall()


@pytest.mark.usefixtures("database")
def test_spark_recovery_through_publication(tmp_path, monkeypatch):
    if os.environ.get("CHESS_RECOVERY_10K") == "1":
        from demo.datasets import select_archive
        from demo.engines_cli import arguments

        subprocess.run(
            [
                sys.executable,
                "demo/generate.py",
                "--games",
                "10000",
                "--seed",
                "42",
                "--output",
                str(tmp_path),
            ],
            check=True,
        )
        args = arguments(["process", "--games", "10000", "--seed", "42"])
        archive, settings, _, _ = select_archive(args, tmp_path / "data", tmp_path)
        counts = (10000, 9880, 20, 100)
    else:
        archive, settings = source_settings(tmp_path)
        counts = (5, 2, 2, 1)
    settings = replace(settings, db_writers=1)
    reports = tmp_path / "reports"
    clean = run("spark", settings, reports, archive=archive)
    previous = publication()
    assert previous[0] == clean["run_id"]
    (frame_path,) = (settings.data_root / "framed").glob("*/manifest.json")
    frames = json.loads(frame_path.read_text())
    shard_count = len(frames["shards"])
    assert shard_count >= 3
    config_path = tmp_path / "settings.json"
    config_path.write_text(json.dumps(settings.snapshot()))

    # Only the child driver and its JVM run in the new process group.
    child = """
import json, os, signal, sys
from pathlib import Path
from chess_lakehouse.optimized import workflow
from chess_lakehouse.optimized.settings import Settings, Source
root = Path(sys.argv[1])
values = json.loads((root / "settings.json").read_text())
values.pop("transform_version")
values["source"] = Source(**values["source"])
values["data_root"] = Path(values["data_root"])
emit = workflow.event
def stop_after_batch(name, **fields):
    emit(name, **fields)
    if name == 'shard_transformed' and fields['shard_id'] == 1:
        assert os.getpgrp() == os.getpid()
        os.killpg(os.getpid(), signal.SIGKILL)
workflow.event = stop_after_batch
workflow.run('spark', Settings(**values), root/'reports', archive=Path(sys.argv[2]))
"""
    stopped = subprocess.run(
        [sys.executable, "-c", child, str(tmp_path), str(archive)],
        start_new_session=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=240,
    )
    assert stopped.returncode == -signal.SIGKILL, stopped.stdout
    (run_id,) = [
        json.loads(line)["run_id"]
        for line in stopped.stdout.splitlines()
        if line.startswith("{") and json.loads(line)["event"] == "run_started"
    ]
    with warehouse.connect() as conn:
        assert conn.execute(
            "SELECT status FROM control.pipeline_runs WHERE run_id=%s", (run_id,)
        ).fetchone() == ("running",)
    assert publication() == previous

    def resume(config=settings, **kwargs):
        return run("spark", config, reports, archive=archive, resume=run_id, **kwargs)

    silver = settings.data_root / "runs-v2" / run_id / "silver"
    first = json.loads((silver / "manifest.json").read_text())["shards"]
    assert [s["shard_id"] for s in first] == [0, 1]
    with pytest.raises(ValueError, match="does not match"):
        resume(replace(settings, spark_output_partitions=4))
    assert publication() == previous

    # Restore only the known-good bytes captured from this disposable run.
    part = Path(first[0]["files"][0]["path"])
    marker = part.parent.parent / "_SUCCESS"
    backup = marker.read_bytes()
    marker.unlink()
    with pytest.raises(ValueError, match="_SUCCESS"):
        resume()
    assert publication() == previous
    marker.write_bytes(backup)
    backup = part.read_bytes()
    part.write_bytes(backup[:16])
    with pytest.raises(ValueError, match="checksum"):
        resume()
    assert publication() == previous
    part.write_bytes(backup)

    # Leave an unfinished next batch on disk and interrupt the subsequent load.
    pending = silver / ("spark-batch-2-3" if shard_count > 3 else "spark-batch-2")
    pending.mkdir()
    partial = pending / "partial.parquet"
    partial.write_bytes(b"PAR1")
    with pytest.raises(InterruptedError, match="load interruption"):
        resume(interrupt_after_load=1)
    assert not partial.exists() and (pending / "_SUCCESS").is_file()
    complete = json.loads((silver / "manifest.json").read_text())
    assert complete["complete"] and complete["shards"][:2] == first
    loaded = checkpoints(run_id)
    assert len(loaded) == 1 and publication() == previous

    publish = warehouse.publish

    def rollback(*args):
        publish(*args)
        raise InterruptedError("before commit")

    with monkeypatch.context() as patch:
        patch.setattr(warehouse, "publish", rollback)
        with pytest.raises(InterruptedError, match="before commit"):
            resume()
    staged = checkpoints(run_id)
    assert len(staged) == shard_count and staged[:1] == loaded and publication() == previous
    assert sum(row[2] for row in staged) == counts[0]
    recovered = resume()
    assert recovered["resumed"] and recovered["phases"]["startup_seconds"] == 0
    assert checkpoints(run_id) == staged
    assert publication() == (run_id, previous[1])
    with pytest.raises(ValueError, match="immutable"):
        resume()
    replay = run("spark", settings, reports, archive=archive)
    assert replay["run_id"] != run_id and publication() == (replay["run_id"], previous[1])
    assert (
        replay["input_games"],
        replay["accepted_games"],
        replay["rejected_games"],
        replay["duplicate_games"],
    ) == counts
