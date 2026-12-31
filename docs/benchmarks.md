# Choosing an execution engine

[Project overview](../README.md) · Run commands from the repository root.

- [Benchmark findings](#benchmark-findings)
- [Earlier experiments](#earlier-experiments)
- [Compare repeated runs](#compare-repeated-runs)
- [Repeat a benchmark](#repeat-a-benchmark)

## Benchmark findings

**Multiprocessing finished first in all six rounds.** At 100K it saved
38.64 seconds per run versus serial Python at the median (30.4% less time).
Serial Python used the least CPU and memory. Spark throughput improved with
scale, but its fastest 100K run still took longer than the slowest serial run.

### Current three-engine comparison

| Games | Engine | Processing s, median [min, max] | Wall s | Games/s | CPU s | Peak MiB |
|---:|---|---:|---:|---:|---:|---:|
| 10K | Python | 13.10 [12.37, 14.85] | 16.47 | 763 | 11.45 | 117 |
| 10K | Multiprocessing | 10.97 [10.73, 12.00] | 13.80 | 911 | 18.44 | 202 |
| 10K | Spark | 34.94 [33.14, 39.28] | 37.85 | 286 | 63.23 | 723 |
| 100K | Python | 126.93 [123.67, 127.41] | 130.84 | 788 | 112.09 | 194 |
| 100K | Multiprocessing | 88.29 [87.27, 97.41] | 91.70 | 1,133 | 149.12 | 224 |
| 100K | Spark | 153.62 [149.49, 154.04] | 157.11 | 651 | 271.33 | 928 |

Each metric is the median of three runs. Throughput uses input games and
processing time. CPU and peak memory cover the client only. The
[10K samples](../experiments/engines/10k.json) and [100K samples](../experiments/engines/100k.json)
include the source hashes, engine order, phase times and Parquet bytes.
Regenerate the tables offline from the repository root.

```powershell
py -3.12 benchmark.py --summarize experiments/engines/10k.json experiments/engines/100k.json
```

**Controls.** Both suites used the [updated parser](spark.md#pgn-parser-microbenchmark)
and [duplicate check](reliability.md#million-game-duplicate-validation), January 2025
synthetic archives (seed 42, 512 move sequences), an Intel Core i5-13420H
(8 cores, 12 threads), Docker under WSL2, Python 3.12.16, PyArrow 26.0.1,
Spark 3.5.10 in `local[2]` and PostgreSQL 16.16. Each fresh client had
two CPUs and 3 GiB. Multiprocessing used two workers. The three
[rotating rounds](#repeat-a-benchmark) retained OS caches and reused a
database per size. No trials were discarded. Shared framing took 0.64 s
and 5.78 s respectively, outside trial timing.

**What drove the difference?** At 100K, median transformation took 73.43 s
with multiprocessing, 110.06 s with Python and 131.73 s with Spark.
Publication took 13.47–13.78 s across engines. Spark startup took 5.09 s,
so removing startup alone would leave most of its gap to multiprocessing.
Choose multiprocessing for elapsed time on this host or serial Python
when CPU and memory are scarce. Use Spark to study partitioning and
distributed execution. Three local trials per engine cannot establish
a cluster crossover point.

**Correctness.** Every 10K run published 9,880 games with 20 rejects and
100 duplicates. At 100K the counts were 98,800, 200 and 1,000. Both final
warehouse comparisons passed all 22 checks. A separate
[negative test](../tests/test_v2_postgres.py) changed one Spark move count
without changing row counts and confirmed the comparison rejected it.

## Earlier experiments

The 2K pilot and partition experiments used Spark 3.5.7. The separate
[1M Spark comparison](../experiments/spark4/README.md#startup-at-scale)
predates the parser and SQL optimizations and omitted the Python baselines.

### Pilot with 2,000 games

Serial Python finished fastest and used the least client CPU and memory in
this single run per engine. All engines read the same January 2025 archive
(seed 705, catalogue 32) and produced 1,976 accepted games, 4 rejects and
20 duplicates. All 12 original warehouse comparisons passed. The pilot
predates the grouped SQL checks.

| Engine | Processing s | Input games/s | CPU s | Peak MiB | Speedup vs Python |
|---|---:|---:|---:|---:|---:|
| Python | 4.383 | 456.3 | 3.31 | 85.1 | 1.00× |
| Multiprocessing | 6.538 | 305.9 | 11.70 | 164.1 | 0.67× |
| Spark | 38.519 | 51.9 | 66.48 | 643.5 | 0.11× |

The host used an Intel Core i5-13420H (8 cores, 12 threads). Each Docker
client had 2 CPUs and 3 GiB. Software included Python 3.12.16, Spark 3.5.7
in `local[2]` mode and PostgreSQL 16.

Multiprocessing saved 0.59 s during publication but spent 2.80 s more than
Python on startup and transformation combined. Spark spent 36.83 s of
38.52 s in that combined phase. The pilot cannot isolate JVM startup cost.

## Compare repeated runs

Generate each missing archive first using the [generator](analytics.md#generate-larger-datasets)
settings for the corresponding run. Keep the same catalogue, host and CPU
limits. Run each suite separately, then substitute the printed report paths.

```powershell
py -3.12 benchmark.py --games 10000 --seed 42 --trials 3
py -3.12 benchmark.py --games 100000 --seed 42 --trials 3
py -3.12 benchmark.py --summarize reports/<project-10k>/samples.json reports/<project-100k>/samples.json
```

The offline summary prints Markdown tables for each size. New suites require
22 checks, including all five [analytical queries](../sql/analytics/) compared
against Python for both other engines. Older reports show their original
check count. Speedup divides median Python processing time by the engine's
median at the same size. Values above 1 indicate faster processing.
Inspect the minimum and maximum alongside each median. If ranges overlap,
repeat with more rounds before claiming a consistent advantage.

## Repeat a benchmark

Use the existing seed-42 archive from [the generator](analytics.md#generate-larger-datasets).
The [host runner](../benchmark.py) needs Python 3.11+ and Docker Compose. No host
Python packages are required. On Linux or macOS replace `py -3.12` with
`python3`. Preview the selected archive, SHA-256 and trial order first.

```powershell
py -3.12 benchmark.py --games 10000 --seed 42 --trials 3 --dry-run
```

Close other intensive workloads, then run the suite with one command.

```powershell
py -3.12 benchmark.py --games 10000 --seed 42 --trials 3
```

Each invocation creates its own Compose project. It builds the runner, starts
PostgreSQL, migrates the schema and frames the archive before timing any engine.
The three rounds rotate the starting position so each engine runs first, second
and last once. Choose a multiple of three to preserve that balance. For a
multi-month dataset, add `--month 2025-01` and keep the total size in `--games`.

Each sample uses a new two-CPU, 3 GiB client container. The database and
framed input persist within the suite. OS and database caches can warm up.
All rounds count, including the first publication into each empty schema.
The runner checks source bytes, image, runtime, settings and limits, then
compares the final warehouse contents across all three engines.

### Read the measurements

Open the printed `reports/<project>/samples.json`. Check `status` before
interpreting results. A failed suite preserves its earlier samples.

| Field | What it measures |
| --- | --- |
| `shared_preparation.seconds` | One-time input framing, outside timed trials |
| `phases.preparation_seconds` | Per-run archive verification and reuse of framed shards |
| `phases.startup_seconds` | Spark session creation or Python process pool startup. Serial Python has no worker startup |
| `phases.transform_seconds` | Transformation, Parquet writes and engine shutdown, excluding startup |
| `phases.load_seconds`, `phases.publish_seconds` | Staging loads and publication SQL before commit |
| `elapsed_seconds` | Pipeline processing through publication SQL. Includes startup, excludes preparation and final verification |
| `end_to_end_seconds` | Host elapsed time for the complete trial command including container launch, validation and removal |
| `container_cpu_seconds`, `container_peak_memory_mib` | Client CPU during processing and client container lifetime peak memory. PostgreSQL runs separately |
| `parquet_bytes` | Total transformed Parquet bytes |

Use `comparison.summary` for processing medians. Compare individual samples
by trial and position before interpreting throughput. Do not sum every timer.
For example, `parse_seconds` already includes startup and transformation.

The runner prints the project-specific shutdown command. Named volumes remain
available for inspection. Each additional suite consumes more disk space.
