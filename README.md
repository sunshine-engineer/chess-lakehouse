# Chess Lakehouse

[![Spark demo](https://github.com/sunshine-engineer/chess-lakehouse/actions/workflows/spark-demo.yml/badge.svg?branch=main)](https://github.com/sunshine-engineer/chess-lakehouse/actions/workflows/spark-demo.yml)
[![Dependency and image security](https://github.com/sunshine-engineer/chess-lakehouse/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/sunshine-engineer/chess-lakehouse/actions/workflows/security.yml)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

A batch pipeline that turns chess game archives into monthly activity reports.
It validates moves, removes duplicates and publishes queryable PostgreSQL tables.
The same workload runs in Python, multiprocessing or PySpark.

**How many games should an analyst count for January?** The sample archive
contains five records. Two are invalid, one is a duplicate and one game was
played in December. The warehouse keeps both valid games. Only **one** counts
toward January activity.

[Run the demo](#run-the-demo) · [Pipeline diagram](docs/pipeline.md#how-a-game-reaches-the-warehouse) · [Data model](docs/pipeline.md#dimensional-model) · [Benchmark results](#which-engine-was-fastest)

## Engineering results

| Question | Verified result |
|---|---|
| How much data did the pipeline process? | [One million synthetic games](docs/reliability.md#million-game-duplicate-validation) in a local Spark run. PostgreSQL published 988,000 games, with 2,000 rejects and 10,000 duplicates accounted for. |
| What happens if a load fails? | [Recovery tests](tests/test_v2_spark_recovery.py) killed the Spark driver and interrupted database writes. The previous report stayed available while the pipeline resumed from verified checkpoints. |
| Do the engines agree? | [18 controlled runs](docs/benchmarks.md#current-three-engine-comparison) covered two dataset sizes. Both final comparisons passed 22 checks, including all five SQL reports. |
| Can another developer reproduce the demo? | [GitHub Actions](https://github.com/sunshine-engineer/chess-lakehouse/actions/runs/52882368785) published the sample twice, checked the warehouse and passed 95 pipeline tests on `0cdc280`. |

## Run the demo

From the repository root, run Docker Compose v2 or later with Linux containers
and about 6 GB of Docker memory. The five-game fixture is included.

```sh
docker compose -f compose.demo.yaml run --build --rm spark-demo
```

The first build downloads dependencies. Look for this summary and a verified run ID.

```text
5 input games = 2 published + 2 rejected + 1 duplicate
```

PostgreSQL stays running. [Query the two games](docs/demo.md#explore-the-two-games)
to see why the play date matters. Repeat the command to create a new run
without doubling the totals. Use `docker compose -f compose.demo.yaml down`
to stop the services and retain the data.

## How it works

The pipeline assigns a source position to each game before splitting the archive
into Parquet files. This makes duplicate handling deterministic even when
workers finish out of order. PySpark parses games and derives ratings, speed
and results. A Python loader stages the output with PostgreSQL `COPY`.

**Recovery happens one shard at a time. Publication happens one month at a time.**
PostgreSQL commits the facts, rejects and current publication together.
If that transaction fails, readers can still query the last successful publication.

[Follow a game through the pipeline](docs/pipeline.md#how-a-game-reaches-the-warehouse) · [Inspect the transaction boundaries](docs/architecture.md#what-commits-together) · [Review the recovery experiment](docs/reliability.md#spark-recovery-and-idempotency)

## Which engine was fastest?

Multiprocessing won all six rounds on this machine. At 100K games it took
**30.4% less time than serial Python**. Spark spent about five seconds starting
up and 132 seconds transforming games. Parsing was the better place to investigate.

| Synthetic games | Python | Multiprocessing | PySpark |
|---:|---:|---:|---:|
| 10,000 | 13.10 s | **10.97 s** | 34.94 s |
| 100,000 | 126.93 s | **88.29 s** | 153.62 s |

Values are median processing times across three trials per engine and size.
Each client had two CPUs and 3 GiB of memory. Spark ran in `local[2]`.
Shared input preparation was timed separately. The million-game run was a
separate Spark verification. These results do not establish how a cluster would scale.

[Reproduce the comparison](docs/benchmarks.md#repeat-a-benchmark) · [Inspect the Spark profile](docs/spark.md#where-the-million-game-transformation-spent-its-time)

## Explore the project

| Goal | Start here |
|---|---|
| Understand the warehouse | [Dimensional model](docs/pipeline.md#dimensional-model) · [Data dictionary](docs/data-dictionary.md) · [Five SQL reports](sql/analytics/) |
| Work with larger datasets | [Generate games and run two months of SQL](docs/analytics.md) · [Compare engines](docs/benchmarks.md) |
| Investigate failures | [Quality rules and recovery](docs/reliability.md) · [Troubleshooting](docs/troubleshooting.md) |
| Tune Spark | [Partitioning, History Server and parser profiling](docs/spark.md) · [Spark 4 experiment](experiments/spark4/README.md) |
| Review the implementation | [Source map](docs/pipeline.md#repository-layout) · [Design trade-offs](docs/architecture.md) · [Tests and linting](docs/development.md) |

Use trusted synthetic inputs and event logs on a local machine. The
[security checks](docs/development.md#dependency-and-image-security) track
[known dependency risks](docs/critical-risk-review.md). Review these before
considering hosted use or image redistribution.

## License and data provenance

The original code in this repository is free software. You may redistribute
and modify it under the GNU General Public License as published by the Free
Software Foundation, either version 3 or, at your option, any later version
(`GPL-3.0-or-later`). It comes without warranty, including implied warranties
of merchantability or fitness for a particular purpose. See [LICENSE](LICENSE).

The [five-game fixture](tests/fixtures/games.pgn) and [generator](demo/generate.py)
use synthetic records. Lichess-style URLs supply test identifiers. The demo
does not fetch real games. External datasets and third-party packages retain
their own terms. See the [dependency inventory](THIRD_PARTY_NOTICES.md),
[image components](docs/image-inventory.csv) and [release checklist](docs/release-audit.md)
before sharing a build or dataset.
