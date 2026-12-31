"""Single-process benchmark inside the demo image. CSV goes to stdout."""

import csv
import json
import sys
from pathlib import Path
from time import perf_counter, process_time
from unittest.mock import patch

import chess

from chess_lakehouse.checksums import sha256_file
from chess_lakehouse.optimized import records
from chess_lakehouse.optimized.storage import iter_games
from demo.generate import catalogue


def datasets():
    folder = Path("/input/games-10000-seed-42")
    archive = folder / "2025-01.pgn.zst"
    (item,) = json.loads((folder / "manifest.json").read_text())["archives"]
    if sha256_file(archive) != item["sha256"]:
        raise ValueError("Archive checksum mismatch")
    frames = [
        dict(record_number=i, pgn=pgn) for i, pgn in enumerate(iter_games(archive, 8388608), 1)
    ]
    if len(frames) != 10000:
        raise ValueError("Expected 10K frames")
    yield "archive", frames

    # Preserve the original mix of headers, replacing only result and move text.
    distinct = []
    seen = set()
    for _, _, result, moves in catalogue(73, 2200):
        line = moves.rsplit(" ", 1)[0]
        if line in seen:
            continue
        seen.add(line)
        frame = frames[len(distinct)]
        header = frame["pgn"].split("\n\n", 1)[0]
        old = header.split('[Result "')[1].split('"')[0]
        header = header.replace(f'[Result "{old}"]', f'[Result "{result}"]')
        distinct.append(dict(record_number=frame["record_number"], pgn=f"{header}\n\n{moves}\n\n"))
        if len(distinct) == 2000:
            break
    if len(distinct) != 2000:
        raise ValueError("Insufficient distinct mainlines")
    yield "distinct", distinct


def run():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        [
            "dataset",
            "games",
            "pair",
            "position",
            "visitor",
            "wall_s",
            "cpu_s",
            "rejects",
            "cache_hits",
            "cache_misses",
        ]
    )
    visitors = (records.RecordVisitor, records.FilteredVisitor)
    print(sys.version, chess.__version__, file=sys.stderr)
    for label, frames in datasets():
        reference = None
        for pair in range(5):
            order = visitors if pair in (0, 1, 4) else visitors[::-1]
            for position, visitor in enumerate(order, 1):
                records._san_masks.cache_clear()
                with patch.object(records, "FilteredVisitor", visitor):
                    start, cpu = perf_counter(), process_time()
                    rows = [records.parse_base(frame, "2025-01") for frame in frames]
                    elapsed, used = perf_counter() - start, process_time() - cpu
                if reference is None:
                    reference = rows
                if reference != rows:
                    raise ValueError(f"Parser mismatch in {label} pair {pair}")
                cache = records._san_masks.cache_info()
                writer.writerow(
                    [
                        label,
                        len(rows),
                        pair,
                        position,
                        visitor.__name__,
                        round(elapsed, 6),
                        round(used, 6),
                        sum(r["reason"] is not None for r in rows),
                        cache.hits,
                        cache.misses,
                    ]
                )
                sys.stdout.flush()
                del rows


if __name__ == "__main__":
    run()
