"""Check generator output independently using the pipeline's real parser."""

import json
import subprocess
import sys
from dataclasses import replace

import pytest

from chess_lakehouse.checksums import sha256_file
from chess_lakehouse.optimized.records import parse_base
from chess_lakehouse.optimized.storage import iter_games


def generate(root, seed):
    subprocess.run(
        [
            sys.executable,
            "demo/generate.py",
            "--output",
            str(root),
            "--games",
            "1001",
            "--months",
            "2024-12",
            "2025-01",
            "--seed",
            str(seed),
            "--catalogue",
            "16",
            "--players",
            "20",
            "--skew",
            "1",
        ],
        check=True,
    )
    directory = root / f"games-1001-seed-{seed}"
    return directory, json.loads((directory / "manifest.json").read_text())


def test_seeded_monthly_archives(tmp_path):
    root, manifest = generate(tmp_path, 42)
    assert manifest == generate(tmp_path / "repeat", 42)[1]
    other = generate(tmp_path, 43)[1]
    assert manifest["archives"][0]["sha256"] != other["archives"][0]["sha256"]
    identities = set()
    assert [a["input"] for a in manifest["archives"]] == [501, 500]
    for item in manifest["archives"]:
        path = root / item["file"]
        assert sha256_file(path) == item["sha256"]
        month = path.name[:7]
        games = {}
        invalid = duplicate = missing = 0
        for i, pgn in enumerate(iter_games(path, 8192), 1):
            assert '[White "Player_000000"]' in pgn
            assert '[Black "Player_000000"]' not in pgn
            row = parse_base(dict(pgn=pgn, record_number=i), month)
            key = row["game_id"]
            if key in games:
                assert games[key] == pgn
                duplicate += 1
                continue
            assert key and key not in identities
            identities.add(key)
            games[key] = pgn
            if row["reason"]:
                assert row["reason"] == "rating outside 0..4000"
                invalid += 1
            else:
                assert row["game_date"].strftime("%Y-%m") == month
                assert row["ply_count"] > 0
                missing += row["white_rating"] is None
        assert invalid == item["rejected"] == 1
        assert duplicate == item["duplicates"] == 5
        assert missing == item["missing_ratings"] == 10
        assert len(games) - invalid == item["accepted"]


def test_cli_preflight(tmp_path):
    from demo.datasets import select_archive
    from demo.engines_cli import arguments

    for argv in (
        ["process", "--games", "0"],
        ["process", "--games", "1", "--engine", "bad"],
        ["compare", "--games", "1001", "--engine", "python"],
    ):
        with pytest.raises(SystemExit):
            arguments(argv)

    root, _ = generate(tmp_path, 42)
    args = arguments(["process", "--games", "1001"])
    assert args.engine == "spark"
    with pytest.raises(ValueError, match="Select --month"):
        select_archive(args, tmp_path, tmp_path)
    args.month = "2024-12"
    archive, settings, expected, group = select_archive(args, tmp_path, tmp_path)
    assert archive == root / "2024-12.pgn.zst"
    assert settings.source.expected_games == expected["input"] == 501
    assert args.month in group
    archive.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="checksum"):
        select_archive(args, tmp_path, tmp_path)


def test_independent_spark_layout(tmp_path):
    from demo.datasets import select_archive
    from demo.engines_cli import arguments

    generate(tmp_path, 42)

    def layout(*options):
        args = arguments(["process", "--games", "1001", "--month", "2024-12", *options])
        return select_archive(args, tmp_path, tmp_path)[1]

    base = layout()
    assert (base.spark_input_partitions, base.spark_output_partitions, base.spark_batch_width) == (
        2,
        2,
        2,
    )
    assert base == layout(
        "--input-partitions", "2", "--output-partitions", "2", "--batch-width", "2"
    )
    custom = layout("--input-partitions", "4", "--output-partitions", "8", "--batch-width", "3")
    assert custom == replace(
        base, spark_input_partitions=4, spark_output_partitions=8, spark_batch_width=3
    )
    assert custom.spark_partitions == 2
    for flag, value, field, expected in (
        ("--input-partitions", "keep", "spark_input_partitions", None),
        ("--output-partitions", "8", "spark_output_partitions", 8),
        ("--batch-width", "3", "spark_batch_width", 3),
    ):
        changed = layout(flag, value)
        assert changed == replace(base, **{field: expected})
        assert changed.fingerprint() != base.fingerprint()
        with pytest.raises(ValueError):
            replace(base, **{field: 0})


@pytest.mark.parametrize(
    "options",
    [
        "process --input-partitions 0",
        "process --input-partitions invalid",
        "process --input-partitions 10001",
        "process --output-partitions -1",
        "process --output-partitions 10001",
        "process --batch-width 0",
        "process --batch-width 17",
        "process --engine python --batch-width 2",
        "process --engine python_mp --input-partitions keep",
        "prepare --output-partitions 2",
        "compare --batch-width 2",
    ],
)
def test_invalid_spark_layout(options):
    from demo.engines_cli import arguments

    with pytest.raises(SystemExit) as error:
        arguments([*options.split(), "--games", "10000"])
    assert error.value.code == 2
