"""Paired Spark comparison. Run from the repo root with python -m experiments.spark4.compare."""

import argparse
import csv
import hashlib
import json
from statistics import median
from time import perf_counter
from uuid import uuid4

from benchmark import ROOT, check_sample, dataset, docker, event

VERSIONS = ("3.5.10", "4.3.0")
# Stream a deterministic, duplicate-preserving result even at one million rows.
DIGESTS = """
import hashlib,json
from demo import bootstrap
from chess_lakehouse.optimized import warehouse
from chess_lakehouse.optimized.comparison import comparison_queries
bootstrap.configure_loader()
checks={}
with warehouse.connect() as conn:
    for name, query in comparison_queries().items():
        statement=query.format(s="warehouse_spark",engine="'spark'")
        digest=hashlib.sha256()
        with conn.cursor(name="result_rows") as cur:
            cur.execute('SELECT row_to_json(r)::text AS line FROM (' + statement
                        + ') r ORDER BY 1')
            for (line,) in cur:
                digest.update(line.encode()+bytes([10]))
        checks[name]=digest.hexdigest()
print(json.dumps(checks,sort_keys=True))
"""


def compose(project, version):
    dc = ("compose", "-p", project, "-f", "compose.demo.yaml")
    if version == VERSIONS[1]:
        dc += ("-f", "compose.spark4.yaml")
    return dc


def prepare(project, dc, options, games):
    print("Preparing", project, flush=True)
    output = docker(*dc, "run", "--build", "--rm", "-T", "benchmark", "prepare", *options)
    if event(output, "frames_ready")["rows"] != games:
        raise ValueError("Unexpected input size")
    tag = project + "-benchmark"
    image = docker("image", "inspect", "--format", "{{.Id}}", tag)
    return dc, tag, image


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, default=10000)
    parser.add_argument("--spark-only", action="store_true")
    parser.add_argument(
        "--avoid-nested-loops",
        action="store_true",
        help="Discourage PostgreSQL nested loops for benchmark sessions only",
    )
    args = parser.parse_args()
    planner = ("-e", "PGOPTIONS=-c enable_nestloop=off") if args.avoid_nested_loops else ()
    options = ("--games", str(args.games), "--seed", "42")
    locks = [ROOT / "requirements.lock", ROOT / "experiments/spark4/requirements.lock"]
    pins = []
    for lock, version in zip(locks, VERSIONS, strict=True):
        lines = {line.split("#")[0].strip() for line in lock.read_text().splitlines()}
        lines.remove(f"pyspark=={version}")
        pins.append(lines - {""})
    if pins[0] != pins[1]:
        raise ValueError("Non-Spark dependency pins differ")
    _, item = dataset(args.games, 42, None)
    prefix = "chesspair" + uuid4().hex[:8]
    out = ROOT / "reports" / prefix
    out.mkdir(parents=True)
    cases = {}
    projects = []
    rows = []
    reference = None
    try:
        for version in VERSIONS:
            project = prefix + "v" + version[0]
            projects.append(compose(project, version))
            cases[version] = prepare(project, projects[-1], options, args.games)
            dc, _, image = cases[version]
            if args.spark_only:
                continue
            for engine in ("python", "python_mp"):
                docker(
                    *dc,
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "-e",
                    f"CHESS_IMAGE_ID={image}",
                    *planner,
                    "benchmark",
                    "process",
                    *options,
                    "--engine",
                    engine,
                )
        # One excluded warm-up, then four counterbalanced pairs.
        first = {}
        for trial in range(5):
            order = VERSIONS if trial in (0, 1, 4) else VERSIONS[::-1]
            for position, version in enumerate(order, 1):
                dc, tag, image = cases[version]
                if docker("image", "inspect", "--format", "{{.Id}}", tag) != image:
                    raise ValueError("Image changed during comparison")
                command = (*dc, "run", "--rm", "--no-deps", "-T", "-e", f"CHESS_IMAGE_ID={image}")
                command += planner
                start = perf_counter()
                output = docker(*command, "benchmark", "process", *options, "--engine", "spark")
                wall = perf_counter() - start
                sample = event(output, "run_complete")
                (out / f"{trial}-{version}.json").write_text(
                    json.dumps(sample, indent=2), encoding="utf-8"
                )
                check_sample(sample, "spark", item, image, first.get(version))
                first.setdefault(version, sample)
                if sample["runtime"]["packages"]["pyspark"] != version:
                    raise ValueError("Unexpected PySpark version")
                if len(first) == 2:
                    for key in (
                        "code_hash",
                        "config_hash",
                        "cpu_limit",
                        "memory_limit_mib",
                        "source_sha256",
                    ):
                        if first[VERSIONS[0]][key] != first[VERSIONS[1]][key]:
                            raise ValueError(f"Cross-version mismatch: {key}")
                if not args.spark_only:
                    comparison = event(
                        docker(*command, "benchmark", "compare", *options), "comparison_complete"
                    )
                    if len(comparison["equality"]) != 22 or not all(
                        comparison["equality"].values()
                    ):
                        raise ValueError("Engine comparison failed")
                fingerprints = docker(
                    *command, "--entrypoint", "python", "benchmark", "-c", DIGESTS
                )
                if reference is None:
                    reference = fingerprints
                    (out / "reference.json").write_text(reference, encoding="utf-8")
                if reference != fingerprints:
                    raise ValueError("Cross-version publication mismatch")
                rows.append(
                    dict(
                        version=version,
                        games=args.games,
                        avoid_nested_loops=args.avoid_nested_loops,
                        trial=trial,
                        startup_pct=100
                        * sample["phases"]["startup_seconds"]
                        / sample["elapsed_seconds"],
                        position=position,
                        run_id=sample["run_id"],
                        image=image,
                        source=sample["source_sha256"],
                        seconds=sample["elapsed_seconds"],
                        wall_s=round(wall, 3),
                        cpu_s=round(sample["container_cpu_seconds"], 3),
                        peak_mib=sample["container_peak_memory_mib"],
                        parquet_bytes=sample["parquet_bytes"],
                        **sample["phases"],
                        result_sha256=hashlib.sha256(reference.encode()).hexdigest(),
                    )
                )
                with (out / "trials.csv").open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
                    writer.writeheader()
                    writer.writerows(rows)
                print(trial, version, sample["elapsed_seconds"], flush=True)
        for version in VERSIONS:
            print(
                version,
                median(r["seconds"] for r in rows if r["version"] == version and r["trial"]),
            )
    finally:
        print("Evidence:", out, flush=True)
        for dc in projects:
            docker(*dc, "--profile", "tools", "down")


if __name__ == "__main__":
    run()
