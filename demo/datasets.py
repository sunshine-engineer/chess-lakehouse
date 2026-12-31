"""Prepare the small fixture or resolve a generated monthly archive and its settings."""

import json
from datetime import date
from pathlib import Path

import zstandard as zstd

from chess_lakehouse.checksums import sha256_file
from chess_lakehouse.optimized.settings import Settings, Source


def prepare_fixture(data):
    fixture = (Path(__file__).resolve().parents[1] / "tests/fixtures/games.pgn").read_bytes()
    packed = zstd.ZstdCompressor().compress(fixture)
    archive = data / "games.pgn.zst"
    if not archive.exists() or archive.read_bytes() != packed:
        archive.write_bytes(packed)
    source = Source("2013-01", sha256_file(archive), 5, 1_000_000, "fixture")
    return archive, Settings(
        source,
        data_root=data,
        frame_target_bytes=600,
        max_record_bytes=8192,
        parse_batch_rows=2,
        copy_batch_rows=2,
        max_reject_ratio=0.5,
    )


def select_archive(args, data, inputs=Path("/input")):
    folder = inputs / f"games-{args.games}-seed-{args.seed}"
    manifest = json.loads((folder / "manifest.json").read_text())
    config = manifest["settings"]
    items = manifest["archives"]
    if (
        manifest["version"] != 1
        or config["games"] != args.games
        or config["seed"] != args.seed
        or sum(a["input"] for a in items) != args.games
    ):
        raise ValueError("Dataset manifest does not match the requested version, size or seed")
    months = config["months"]
    month = args.month or (months[0] if len(months) == 1 else None)
    if month not in months or date.fromisoformat(month + "-01").strftime("%Y-%m") != month:
        raise ValueError(f"Select --month from {months}")
    archive = folder / f"{month}.pgn.zst"
    matches = [item for item in items if item["file"] == archive.name]
    if len(matches) != 1:
        raise ValueError(f"Expected one entry for {archive.name}")
    item = matches[0]
    if archive.stat().st_size != item["bytes"] or sha256_file(archive) != item["sha256"]:
        raise ValueError("Archive size or checksum differs from the manifest")
    if item["input"] != item["accepted"] + item["rejected"] + item["duplicates"]:
        raise ValueError("Manifest counts do not reconcile")
    source = Source(month, item["sha256"], item["input"], item["bytes"], "synthetic")
    # Small shards expose parallelism for the 10K lab. Bound shard count on larger inputs.
    settings = Settings(
        source,
        data_root=data,
        frame_target_bytes=max(512 * 1024, item["bytes"] // 2),
        **args.layout,
    )
    group = f"generated-{args.games}-{args.seed}-{month}-{source.sha256[:16]}"
    return archive, settings, item, group
