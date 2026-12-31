"""Generate reproducible PGN archives without downloading player data."""

import argparse
import calendar
import json
import random
import resource
import tempfile
import time
from collections import Counter
from datetime import date
from pathlib import Path

import chess
import zstandard as zstd

from chess_lakehouse.checksums import sha256_file
from chess_lakehouse.optimized.records import parse_base
from chess_lakehouse.optimized.storage import iter_games

OPENINGS = (
    ("C20", "King's Pawn Game", "e4 e5"),
    ("B20", "Sicilian Defense", "e4 c5"),
    ("D06", "Queen's Gambit", "d4 d5 c4"),
    ("A10", "English Opening", "c4"),
)
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def game_id(month, index):
    # YY + month letter + five base-36 digits. Index is local to the archive.
    digits = ""
    for _ in range(5):
        index, digit = divmod(index, 36)
        digits = ALPHABET[digit] + digits
    return f"{month.year % 100:02d}{chr(64 + month.month)}{digits}"


def catalogue(seed, size):
    rng = random.Random(f"moves-{seed}")
    lines = []
    for i in range(size):
        eco, opening, prefix = OPENINGS[i % len(OPENINGS)]
        board = chess.Board()
        moves = []
        for ply in range(rng.randint(12, 80)):
            tokens = prefix.split()
            move = (
                board.parse_san(tokens[ply])
                if ply < len(tokens)
                else rng.choice(list(board.legal_moves))
            )
            if board.turn:
                moves.append(f"{board.fullmove_number}.")
            moves.append(board.san(move))
            board.push(move)
            if board.is_game_over():
                break
        result = board.result() if board.is_game_over() else rng.choice(("1-0", "0-1", "1/2-1/2"))
        lines.append((eco, opening, result, " ".join(moves) + " " + result))
    return lines


def generate_month(path, month, count, args, lines):
    rng = random.Random(f"records-{args.seed}-{month}")
    days = calendar.monthrange(month.year, month.month)[1]
    duplicates, invalid, missing = (
        count * rate // 10000 for rate in (args.duplicates, args.invalid, args.missing)
    )
    normal = count - duplicates - invalid - missing
    if normal < 1:
        raise ValueError("Each month needs at least one clean record")
    quotas = [duplicates, invalid, missing, normal]
    last_clean = None
    with path.open("wb") as raw, zstd.ZstdCompressor(level=3).stream_writer(raw) as out:
        for i in range(count):
            # Reserve a clean first row so duplicates always have a valid source.
            draw = rng.randrange(count - i) if i else count - 1
            for category, remaining in enumerate(quotas):
                if draw < remaining:
                    break
                draw -= remaining
            quotas[category] -= 1
            if category == 0:
                out.write(last_clean)
                continue
            white = 0 if rng.random() < args.skew else rng.randrange(1, args.players)
            black = rng.randrange(args.players - 1)
            black += black >= white
            wr = 900 + white * 37 % 1600
            br = 900 + black * 37 % 1600
            if category == 1:
                wr = 9000
            elif category == 2:
                wr = "?"
            eco, opening, result, moves = rng.choice(lines)
            clock = rng.choice(("60+0", "180+2", "300+2", "600+0", "1800+0"))
            record = (
                f'[Event "Synthetic game"]\n[Site "https://lichess.org/{game_id(month, i)}"]\n'
                f'[UTCDate "{month:%Y.%m}.{rng.randint(1, days):02d}"]\n'
                f'[White "Player_{white:06d}"]\n[Black "Player_{black:06d}"]\n'
                f'[WhiteElo "{wr}"]\n[BlackElo "{br}"]\n[Result "{result}"]\n'
                f'[TimeControl "{clock}"]\n[ECO "{eco}"]\n[Opening "{opening}"]\n\n'
                f"{moves}\n\n"
            ).encode()
            if category == 3:
                last_clean = record
            out.write(record)
    return dict(
        input=count,
        accepted=normal + missing,
        rejected=invalid,
        duplicates=duplicates,
        missing_ratings=missing,
    )


def verify(path, month, expected, lines):
    """Scan every record. Replay each distinct movetext once with the real parser."""
    seen_moves = set()
    totals = Counter()
    last_clean = None
    for i, record in enumerate(iter_games(path, 8192)):
        totals["input"] += 1
        if record == last_clean:
            totals["duplicates"] += 1
            continue
        if f'[Site "https://lichess.org/{game_id(month, i)}"]' not in record:
            raise ValueError(f"Unexpected ID at record {i + 1}")
        moves = record.split("\n\n", 1)[1].strip()
        if moves not in seen_moves:
            clean = record.replace('[WhiteElo "9000"]', '[WhiteElo "1600"]')
            row = parse_base(dict(record_number=i + 1, pgn=clean), month.strftime("%Y-%m"))
            if row["reason"] or row["ply_count"] == 0:
                raise ValueError(f"Invalid game at record {i + 1}: {row['reason']}")
            seen_moves.add(moves)
            if len(seen_moves) > len(lines):
                raise ValueError("Unexpected move sequence")
        if '[WhiteElo "9000"]' in record:
            totals["rejected"] += 1
        else:
            totals["accepted"] += 1
            if '[WhiteElo "?"]' in record:
                totals["missing_ratings"] += 1
            else:
                last_clean = record
    if totals != Counter(expected):
        raise ValueError(f"Archive reconciliation failed: {totals} vs {expected}")
    return len(seen_moves)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, default=10000)
    parser.add_argument("--months", nargs="+", default=["2025-01"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--players", type=int, default=50000)
    parser.add_argument(
        "--skew", type=float, default=0.0, help="Share of White games for player zero"
    )
    parser.add_argument("--catalogue", type=int, default=512)
    for name, rate in (("duplicates", 100), ("invalid", 20), ("missing", 200)):
        parser.add_argument("--" + name, type=int, default=rate, help="Records per 10,000")
    parser.add_argument("--output", type=Path, default=Path("/output"))
    args = parser.parse_args()
    months = [date.fromisoformat(value + "-01") for value in args.months]
    rates = (args.duplicates, args.invalid, args.missing)
    if not len(months) <= args.games <= 1_000_000 or not 2 <= args.players <= 1_000_000:
        parser.error("Use 1 to 1M games, at least one per month, and 2 to 1M players")
    if len(set(months)) != len(months) or any(not 2000 <= m.year < 2100 for m in months):
        parser.error("Use distinct months from 2000 through 2099")
    if (
        min(rates) < 0
        or sum(rates) >= 10000
        or not 0 <= args.skew <= 1
        or not 1 <= args.catalogue <= 10000
    ):
        parser.error("Check fault quotas, skew (0 to 1) and catalogue size (1 to 10000)")

    started = time.perf_counter()
    settings = vars(args).copy()
    output = settings.pop("output")
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"games-{args.games}-seed-{args.seed}"
    if target.exists():
        parser.error(f"{target} already exists. Choose a new --output directory.")
    lines = catalogue(args.seed, args.catalogue)
    archives = []
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        for i, month in enumerate(months):
            count = args.games // len(months) + (i < args.games % len(months))
            path = Path(tmp) / f"{month:%Y-%m}.pgn.zst"
            expected = generate_month(path, month, count, args, lines)
            distinct = verify(path, month, expected, lines)
            archives.append(
                dict(
                    file=path.name,
                    sha256=sha256_file(path),
                    bytes=path.stat().st_size,
                    distinct_movetexts=distinct,
                    **expected,
                )
            )
            print(archives[-1], flush=True)
        manifest = dict(version=1, settings=settings, archives=archives)
        (Path(tmp) / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        metrics = dict(
            seconds=round(time.perf_counter() - started, 2),
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
        (Path(tmp) / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
        Path(tmp).rename(target)
    print(target, metrics)


if __name__ == "__main__":
    main()
