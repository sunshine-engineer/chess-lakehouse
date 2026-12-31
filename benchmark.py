"""Schedule isolated Docker Compose trials from the host. Python 3.11+, stdlib only."""

import argparse
import hashlib
import json
import subprocess
import time
from datetime import date
from pathlib import Path
from statistics import median
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
ENGINES = ("python", "python_mp", "spark")


def schedule(trials):
    if trials < 3:
        raise ValueError("Use at least three trials per engine")
    for i in range(trials):
        start = i % len(ENGINES)
        yield ENGINES[start:] + ENGINES[:start]


def dataset(games, seed, month):
    folder = ROOT / "data" / "synthetic" / f"games-{games}-seed-{seed}"
    manifest = json.loads((folder / "manifest.json").read_text())
    months = manifest["settings"]["months"]
    if month is None and len(months) == 1:
        month = months[0]
    if month not in months or date.fromisoformat(month + "-01").strftime("%Y-%m") != month:
        raise ValueError(f"Specify --month from {months}")
    name = f"{month}.pgn.zst"
    (item,) = [a for a in manifest["archives"] if a["file"] == name]
    with (folder / name).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
            raise ValueError("Archive differs from its manifest")
    return month, item


def docker(*args):
    result = subprocess.run(
        ["docker", *args], cwd=ROOT, text=True, encoding="utf-8", stdout=subprocess.PIPE
    )
    if result.returncode:
        raise RuntimeError(f"Docker exited with {result.returncode}: {result.stdout[-1500:]}")
    return result.stdout.strip()


def event(output, name):
    for line in reversed(output.splitlines()):
        if line.startswith("{"):
            data = json.loads(line)
            if data.get("event") == name:
                return data
    raise ValueError(f"Missing {name} event")


def check_sample(sample, engine, item, image, first):
    if (
        sample["engine"] != engine
        or sample["source_sha256"] != item["sha256"]
        or sample["image_id"] != image
        or sample["input_games"] != item["input"]
        or sample["resumed"]
    ):
        raise ValueError("Unexpected engine, archive, image, count or resumed run")
    for key in (
        "cpu_limit",
        "memory_limit_mib",
        "container_cpu_seconds",
        "container_peak_memory_mib",
    ):
        if sample[key] is None:
            raise ValueError(f"Missing {key}. Check Docker cgroup v2 accounting.")
    for phase in ("preparation", "startup", "transform", "load", "publish"):
        if sample["phases"].get(phase + "_seconds", -1) < 0:
            raise ValueError(f"Missing or negative {phase} duration")
    if first:
        for key in (
            "config_hash",
            "code_hash",
            "cpu_limit",
            "memory_limit_mib",
            "runtime",
            "benchmark_group",
        ):
            if first[key] != sample[key]:
                raise ValueError(f"Incompatible trial: {key} changed")


def save(path, record):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def execute(plan, out):
    project = plan["project"]
    compose = ("compose", "-p", project, "-f", "compose.demo.yaml")
    options = ("--games", str(plan["games"]), "--seed", str(plan["seed"]), "--month", plan["month"])
    result = {"plan": plan, "status": "running", "samples": []}
    save(out, result)
    try:
        print("Building the image and preparing shared input shards...", flush=True)
        prepared = docker(
            *compose, "run", "--rm", "--build", "-T", "benchmark", "prepare", *options
        )
        result["shared_preparation"] = event(prepared, "frames_ready")
        if result["shared_preparation"]["rows"] != plan["archive"]["input"]:
            raise ValueError("Framed input differs from the selected archive")
        tag = f"{project}-benchmark"
        image = docker("image", "inspect", "--format", "{{.Id}}", tag)
        command = (
            *compose,
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "-e",
            f"CHESS_IMAGE_ID={image}",
            "benchmark",
        )
        samples = result["samples"]
        for trial, order in enumerate(plan["order"], 1):
            for position, engine in enumerate(order, 1):
                print(f"Round {trial}, position {position}: {engine}", flush=True)
                if docker("image", "inspect", "--format", "{{.Id}}", tag) != image:
                    raise ValueError("Runner image changed")
                start = time.perf_counter()
                output = docker(*command, "process", *options, "--engine", engine)
                wall = time.perf_counter() - start
                sample = event(output, "run_complete")
                check_sample(
                    sample, engine, plan["archive"], image, samples[0] if samples else None
                )
                sample.update(
                    trial=trial,
                    position=position,
                    end_to_end_seconds=wall,
                    end_to_end_games_per_second=sample["input_games"] / wall,
                )
                samples.append(sample)
                save(out, result)
                print(f"  Processing {sample['elapsed_seconds']:.2f}s, end to end {wall:.2f}s")
        output = docker(*command, "compare", *options)
        comparison = event(output, "comparison_complete")
        if (
            len(comparison["equality"]) != 22
            or not all(comparison["equality"].values())
            or any(comparison["summary"][e]["samples"] != len(plan["order"]) for e in ENGINES)
        ):
            raise ValueError("Comparison or sample counts failed")
        result.update(status="complete", comparison=comparison)
        print(output.split("# Optimized historical pipeline comparison")[-1])
    except (Exception, KeyboardInterrupt) as error:
        result.update(status="failed", error=str(error))
        raise
    finally:
        save(out, result)
        print(
            f"Results: {out}\nStop with: docker compose -p {project} -f compose.demo.yaml --profile tools down"
        )


def describe(path):
    """Check a saved suite and generate a Markdown table from individual trials."""
    suite = json.loads(path.read_text(encoding="utf-8"))
    if suite["status"] != "complete":
        raise ValueError(f"{path}: incomplete suite")
    plan, samples = suite["plan"], suite["samples"]
    checks = suite["comparison"]["equality"]
    if len(checks) not in (12, 22) or not all(checks.values()):
        raise ValueError(f"{path}: missing or failed equality checks")
    order = list(schedule(len(plan["order"])))
    expected = [(i, j, e) for i, row in enumerate(order, 1) for j, e in enumerate(row, 1)]
    actual = [(s["trial"], s["position"], s["engine"]) for s in samples]
    if actual != expected or len({s["run_id"] for s in samples}) != len(expected):
        raise ValueError(f"{path}: missing, repeated or out-of-order samples")
    first = samples[0]
    for sample in samples:
        check_sample(sample, sample["engine"], plan["archive"], first["image_id"], first)
        if sample["elapsed_seconds"] <= 0 or sample["end_to_end_seconds"] <= 0:
            raise ValueError("Expected positive durations")
    groups = {e: [s for s in samples if s["engine"] == e] for e in ENGINES}
    baseline = median(s["elapsed_seconds"] for s in groups["python"])
    label = "including grouped SQL" if len(checks) == 22 else "row-level checks only"
    lines = [
        f"### {first['input_games']:,} games, {plan['month']}, seed {plan['seed']}",
        f"{len(order)} trials per engine · {len(checks)} checks passed ({label}) · "
        f"{first['cpu_limit']} CPUs · {first['memory_limit_mib']} MiB per client",
        "",
        "| Engine | Processing s (median [min, max]) | Wall s | Games/s | CPU s | Peak MiB | Speedup |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for engine, rows in groups.items():
        times = [s["elapsed_seconds"] for s in rows]
        med = median(times)
        metrics = (
            "end_to_end_seconds",
            "input_games_per_second",
            "container_cpu_seconds",
            "container_peak_memory_mib",
        )
        cells = " | ".join(f"{median(s[key] for s in rows):.2f}" for key in metrics)
        lines.append(
            f"| {engine} | {med:.2f} [{min(times):.2f}, {max(times):.2f}] "
            f"| {cells} | {baseline / med:.2f}x |"
        )
    lines.extend(
        [
            "",
            "| Median seconds | Startup | Transform | Load | Publish |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for engine, rows in groups.items():
        values = [
            median(s["phases"][k + "_seconds"] for s in rows)
            for k in ("startup", "transform", "load", "publish")
        ]
        lines.append(f"| {engine} | " + " | ".join(f"{v:.3f}" for v in values) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--month")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--summarize",
        nargs="+",
        type=Path,
        metavar="SAMPLES_JSON",
        help="Read saved reports without starting Docker",
    )
    args = parser.parse_args()
    try:
        if args.summarize:
            print("\n\n".join(describe(path) for path in args.summarize))
            return
        order = list(schedule(args.trials))
        month, item = dataset(args.games, args.seed, args.month)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    project = "chessbench" + uuid4().hex[:10]
    plan = dict(
        project=project,
        games=args.games,
        seed=args.seed,
        month=month,
        archive=item,
        order=order,
        cache_policy="Shared preframed input, fresh client "
        "containers, persistent database per suite, OS caches retained, no discarded trials",
    )
    print(json.dumps(plan, indent=2))
    if not args.dry_run:
        out = ROOT / "reports" / project / "samples.json"
        out.parent.mkdir(parents=True)
        execute(plan, out)


if __name__ == "__main__":
    main()
