# Chess Lakehouse | A Spark pipeline you can query

**Source license** · [GPL-3.0-or-later](LICENSE) for original project code.
See the [third-party notices](THIRD_PARTY_NOTICES.md) and
[source release audit](docs/release-audit.md) for dependency risks and release checks.

**January's archive yielded two valid, unique games. Only one was played in January.**

A product analyst at an online chess platform needs to decide how many games
to include in the monthly activity report. Counting every record in the latest
archive can inflate the total and assign games to the wrong month.

This demo uses five synthetic games in Portable Game Notation (PGN) from
[the bundled fixture](tests/fixtures/games.pgn). PySpark validates the games
and PostgreSQL stores the results. The analyst can answer three questions.

1. How many unique, valid games did the archive contribute?
2. Which of those games belong in the reporting month by play date?
3. How many records were duplicates, and why were others rejected?

**January 2013 example.** Of five records, one repeats a game, one has an
invalid rating and one contains an illegal move. Two games reach the warehouse.
One was played on December 31 and the other on January 2. Count **one game**
from this archive toward January activity. The synthetic examples illustrate
the reporting rule. They cannot establish trends in real player behavior.

[Processing diagram](#how-a-game-reaches-the-warehouse) · [Dimensional model](#dimensional-model)

## Run the demo

Use trusted synthetic inputs and event logs on a local machine. The current
build pairs Spark 3.5.10 with PostgreSQL 16.16. It includes the
[History Server fix](https://github.com/advisories/GHSA-9437-39hj-3c93).

From the repository root, use Docker Compose v2 or later with Linux containers.
Allow Docker about 6 GB of memory. The first build downloads Python, Java,
Spark and PostgreSQL. The games are already in the repository.

```sh
docker compose -f compose.demo.yaml run --build --rm spark-demo
```

Look for the summary at the end of the terminal output.

```text
5 input games = 2 published + 2 rejected + 1 duplicate
  test0001  1-0      blitz     2 moves
  test0002  1/2-1/2  unknown   1 move
```

The final line identifies the verified publication. Copy its run ID if you want
to follow this batch through the database. The Spark container exits and
PostgreSQL stays available for queries.

### Explore the demo

| Question | Guide |
|---|---|
| Which fields should I use for monthly activity? | [Data dictionary and worked SQL example](docs/data-dictionary.md) |
| Where does Python run, and what commits together? | [Architecture and engineering trade-offs](docs/architecture.md) |
| What did the local experiments measure? | [Engine pilot](#benchmark-findings) and [10K partition trials](experiments/partitioning/README.md) |
| What survives an interrupted run? | [Spark recovery walkthrough](#spark-recovery-and-idempotency) |
| What should I check when a run fails? | [Troubleshooting guide](docs/troubleshooting.md) |

## Explore the two games

```sh
docker compose -f compose.demo.yaml exec postgres psql -U chess_demo_admin -d chess_synthetic_demo
```

Paste these queries into the PostgreSQL prompt.

```sql
SELECT source_month, count(*) AS published,
       count(*) FILTER (
           WHERE date_key >= source_month
             AND date_key < source_month + INTERVAL '1 month'
       ) AS played_in_month
FROM warehouse_spark.fact_game
GROUP BY source_month
ORDER BY source_month;

SELECT game_id, date_key, source_month, result, average_rating, speed
FROM warehouse_spark.fact_game ORDER BY game_id;

SELECT record_number, reason
FROM warehouse_spark.rejected_game ORDER BY record_number;

SELECT run_id, status, report->>'duplicate_games' AS duplicates
FROM control.pipeline_runs ORDER BY started_at;
```

The first query returns `published = 2` and `played_in_month = 1`. It checks
each archive separately. For a full monthly activity report, filter by
`date_key` across all archives so late arrivals count in the month of play.
Use `source_month` to track which archive to reload after a correction.

The second game has no white rating. Its
average stays null instead of counting the missing rating as zero.

Type `\q` to exit. For a full check, run the following from PowerShell.

```powershell
Get-Content demo/check.sql | docker compose -f compose.demo.yaml exec -T postgres psql -U chess_demo_admin -d chess_synthetic_demo
```

In Bash, use the same command with `cat` in place of `Get-Content`.
The script prints the games, rejection reasons and run history. It exits
with an error if the stored counts or publication disagree.

## What happens on a rerun?

Repeat the first command. You should see a new run ID, two games and one
current January publication. Spark reads the saved input shards. PostgreSQL
replaces the month in one transaction, so a second run keeps the totals stable.

## Repository layout

Start with [Compose](compose.demo.yaml). The runner executes `python -m demo.run`
and imports the source tree directly through `PYTHONPATH`. The
[Dockerfile](demo/Dockerfile) uses [build tools](requirements-build.lock) to
install [runtime dependencies](requirements.lock). Only the tests target adds
[pytest and its dependencies](requirements-test.lock).

| Responsibility | Where to look |
| --- | --- |
| Dispatch the fixture or benchmark commands | [run.py](demo/run.py) and [engines_cli.py](demo/engines_cli.py) |
| Initialize volumes and select database credentials | [bootstrap.py](demo/bootstrap.py) |
| Select a fixture or generated archive and configure the run | [datasets.py](demo/datasets.py) and [pipeline.toml](config/pipeline.toml) |
| Process games and publish to PostgreSQL | [optimized](src/chess_lakehouse/optimized/) and [migrations](src/chess_lakehouse/migrations/) |
| Check the published results | [validation.py](demo/validation.py) and [check.sql](demo/check.sql) |
| Query the warehouse | [SQL examples](sql/analytics/) |

Python, multiprocessing and Spark share the PostgreSQL workflow. The
[SQLite pipeline](src/chess_lakehouse/pipeline.py) and its schema remain in
the Docker `tests` target for regression coverage. The demo image includes
the small PGN fixture and leaves out the SQLite implementation and test modules.

## How a game reaches the warehouse

[Docker Compose](compose.demo.yaml) runs `init-volume` to prepare storage and
credentials, starts `postgres`, then waits for the database to accept connections.
After `migrate` creates the tables and roles, `spark-demo` connects as the loader.

Follow the solid arrows to see where the five records go. Dashed arrows mark
checkpoints that survive the processing container.

```mermaid
flowchart TD
    A["5 synthetic PGN records<br/>Zstandard compression"] --> B["Verify size and checksum<br/>Frame complete games"]
    B --> C["Input Parquet shards"]
    C --> D["PySpark · local[2]<br/>Parse moves and enrich"]
    D --> E["Validated Parquet<br/>Games and reject reasons"]
    C -.-> M["Shard manifests<br/>Checksums and counts"]
    E -.-> M
    E --> F["PostgreSQL COPY<br/>Stage all 5 records"]
    F -.-> N["Committed loads<br/>control.run_shards"]
    F --> G{"Row count and quality<br/>thresholds pass?"}
    G -->|No| H["Roll back publication<br/>Keep prior January data"]
    G -->|Yes| I["Deduplicate by game ID<br/>Exclude 1 repeat"]
    I --> J["Atomic January update<br/>2 facts and 2 rejects"]
    J --> K["Save JSON report<br/>Verify games and run ID"]

    classDef checkpoint fill:#eff6ff,stroke:#2563eb,color:#172554
    classDef published fill:#ecfdf5,stroke:#047857,color:#064e3b
    classDef rollback fill:#fff7ed,stroke:#c2410c,color:#7c2d12
    class M,N checkpoint
    class J published
    class H rollback
```

**Where does Spark hand off to PostgreSQL?** Python workers parse moves.
Spark SQL derives ratings, game speed and the winner. Spark writes the
results to Parquet. A Python loader reads the files in batches
and uses PostgreSQL `COPY` to stage the records.

**Why can a batch with two rejected games pass?** The [fixture configuration](demo/datasets.py)
raises the reject limit to 50% so the five-game fixture exercises both
paths. The invalid rating and illegal move account for 2 of 5 records (40%).
The valid repeat counts separately under the [quality policy](#duplicate-and-data-quality-policy).

**What survives a failure?** [Spark](src/chess_lakehouse/optimized/engines.py)
writes Parquet to a persistent volume. The [loader](src/chess_lakehouse/optimized/warehouse.py)
commits each staged shard and its checkpoint together. A failed publication
leaves the last successful snapshot for that source month intact. The
[workflow](src/chess_lakehouse/optimized/workflow.py) writes the JSON file
after the database commit, so a report write failure cannot undo that commit.
See the [Spark recovery experiment](#spark-recovery-and-idempotency) for
the failure cases and the checks applied before reuse.

## Duplicate and data quality policy

Python, multiprocessing and Spark share the [parser](src/chess_lakehouse/optimized/records.py)
and [PostgreSQL publication rules](src/chess_lakehouse/optimized/warehouse.py).
Each engine has its own game ID registry. These rules run in order.

| Case | Decision |
|---|---|
| Invalid record | Record the rejection reason. An invalid row cannot claim an ID ahead of a valid row. |
| Equivalent valid rows in one archive | Keep the lowest source record number. Count each additional copy as a within-month duplicate. |
| Conflicting valid rows with one ID | Fail the entire month. Supply a corrected archive with one unambiguous version. |
| ID already owned by another source month | The first published owner keeps it, regardless of play date. Count one cross-month collision per remaining ID. |
| Zero accepted games | Refuse publication, even if every row passed parsing and all IDs belong to other months. |
| Correction to the owning month | A successful full-month replacement can change a game or remove omitted IDs. A failure preserves the previous publication. |

Equivalence compares normalized staging fields, including a SHA-256 digest of
the mainline moves and any starting FEN. Comments, event labels and source
row numbers do not distinguish games. For example, two copies of an ID
already owned by February contribute one repeat and one collision to January.
To transfer ownership, first correct the owning month to release the ID,
then republish the destination month.

### Million-game duplicate validation

The [shared publisher](src/chess_lakehouse/optimized/warehouse.py) keeps the
earliest valid row for each ID and compares every other valid copy with
it using null-safe `IS DISTINCT FROM`. It now selects `MIN(a.game_id)` over
conflicts. A null result means no conflicts. Otherwise the transaction
fails with the lowest conflicting ID, preserving the previous error order.

The old `ORDER BY a.game_id LIMIT 1` encouraged a plan that expected to
find a conflict early. With no conflicts, a nested loop could repeatedly
scan 988,000 accepted rows. The previous attempt was cancelled after
over 17 minutes in that check. On the retained staging data after
`ANALYZE accepted`, the old plan showed a nested loop and the new query
ran a hash join in 12.75 seconds. The new query also passed without
manual statistics collection. No planner settings or indexes are required.

| Fresh verification · Spark 3.5.10 and PostgreSQL 16.16 | Result |
|---|---:|
| Seed 42 input / accepted / rejected / duplicates | 1,000,000 / 988,000 / 2,000 / 10,000 |
| Conflict check inside publication | 3.49 s |
| Entire PostgreSQL publication | 78.33 s |
| Full processing including Spark and publication | 1,382.24 s |
| Warehouse / analytical digests matching the [prior run](experiments/spark4/scale-1m.csv) | 6/6 and 5/5 |

PostgreSQL's `auto_explain` recorded a hash join with zero conflicts and
one scan of the accepted rows. The loader reported `enable_nestloop = on`.
This was a single verification run with other tests running during part of
processing. Timings depend on cache state, statistics and host load.

To repeat with the default planner, [generate the archive](#generate-larger-datasets)
if absent, then run these commands in PowerShell.

```powershell
$dc = @('-p','chess-duplicate-check','-f','compose.demo.yaml')
docker compose @dc run --build --rm benchmark prepare --games 1000000
docker compose @dc run --rm benchmark process --engine spark --games 1000000
docker compose @dc exec -T postgres psql -U chess_demo_admin -d chess_synthetic_demo -c "SHOW enable_nestloop"
docker compose @dc --profile tools down
```

The CLI reports the full publication phase. Individual statement timing
requires PostgreSQL instrumentation. The [regression tests](tests/test_v2_postgres.py)
cover equivalent nulls, late differences, multiple conflicting IDs and rollback.

### Quality gates and reporting

The default reject and unknown-player limits are **1% each**. Each uses all
input records as the denominator and fails only above the limit. The
unknown-player gate counts valid observations with either player missing
before deduplication. The default policy maps missing players to a shared
unknown identity. Setting `missing_player_policy="reject"` rejects them instead.
Missing ratings stay null. Numeric ratings outside 0–4000 are rejected.

The [quality query](sql/analytics/05_data_quality.sql) counts missing ratings
and unknown players once per accepted game. These can overlap. It reports
rejects by reason and computes duplicate percentage as
`100 × (within-month repeats + cross-month collisions) / input`.
The two duplicate components are null for reports created before this change.
In run JSON, `unknown_player_games` is the gate numerator and
`accepted_unknown_player_games` is the count shown by the query.

| Input | Accepted | Repeats / collisions | Duplicate rate | Missing ratings | Accepted games with unknown players | Rejects by reason |
|---|---:|---:|---:|---:|---:|---|
| Five-game demo | 2 | 1 / 0 | 20.00% | 1 | 0 | 1 out-of-range rating, 1 illegal move |
| January 2025, seed 42 | 9,880 | 100 / 0 | 1.00% | 200 | 0 | 20 out-of-range ratings |

On the 10K archive, Python, multiprocessing and Spark agreed on all six
warehouse result sets and five analytical reports (22 pairwise checks).
The 200 missing ratings are included in the 9,880 accepted games. Reconcile
the input as `9,880 + 100 + 20 = 10,000`. Duplicate rate is monitored without
a separate cutoff.

The [policy tests](tests/test_v2_postgres.py) compare the actual facts, ID
ownership, rejects and publication metadata before and after failed updates.
They verified that conflicts, excess rejects, excess unknowns and replacements
with no accepted games left all four unchanged. A corrected archive replaced
the prior rating of 1,600 with 1,700 and kept one fact from three valid copies.
Run them in a disposable database with the command below.

```powershell
docker compose -p chess-quality -f compose.demo.yaml run --build --rm -e "PYTEST_ADDOPTS=-k quality_policy" tests
docker compose -p chess-quality -f compose.demo.yaml --profile tests down
```

## Dimensional model

**Grain: one row in `warehouse_spark.fact_game` represents one accepted game.**
Both players appear on that row. A draw counts as one game, and the same
game cannot contribute a second fact when it appears in another archive.

The diagram shows selected columns. All tables belong to `warehouse_spark`
except `control.pipeline_runs`. PK marks a primary key, FK a foreign key
and UK a unique key. Read the two player links as two roles of one table.

```mermaid
erDiagram
    direction LR
    dim_date ||..o{ fact_game : "play date"
    dim_player ||..o{ fact_game : "White"
    dim_player ||..o{ fact_game : "Black"
    game_identity ||--o| fact_game : "identifies"
    fact_game }o..|| dim_opening : "uses"
    fact_game }o..|| dim_time_control : "clock"
    fact_game }o..|| pipeline_runs : "published by"

    dim_date {
        date date_key PK
        smallint year
        smallint month
    }
    dim_player {
        bigint player_sk PK
        bytea player_hash UK
        text latest_title
    }
    game_identity {
        text game_id PK
        date source_month
    }
    fact_game {
        date source_month PK, FK
        text game_id PK, FK
        date date_key FK
        bigint white_player_sk FK
        bigint black_player_sk FK
        bigint opening_sk FK
        bigint time_control_sk FK
        text run_id FK
        text result
        int move_count
    }
    dim_opening {
        bigint opening_sk PK
        bytea opening_hash UK
        text family
    }
    dim_time_control {
        bigint time_control_sk PK
        text control_code UK
        text speed
    }
    pipeline_runs {
        text run_id PK
        text status
    }
```

**Why two keys for one game?** PostgreSQL partitions facts by
`source_month`. The primary key `(source_month, game_id)` prevents repeats
within a month. Across months, `game_identity` assigns each `game_id` to one
source month. A single composite foreign key requires the game's ID and
month to match that assignment. The identity table is separate for each engine.

**Trace a game.** In the PostgreSQL prompt, join the player dimension twice
and use `tableoid` to inspect the physical partition.

```sql
SELECT f.game_id, d.date_key, f.source_month, f.tableoid::regclass AS partition_name,
       w.player_sk AS white_id, b.player_sk AS black_id,
       o.family, t.control_code, f.result
FROM warehouse_spark.fact_game f
JOIN warehouse_spark.dim_date d USING (date_key)
JOIN warehouse_spark.dim_player w ON w.player_sk = f.white_player_sk
JOIN warehouse_spark.dim_player b ON b.player_sk = f.black_player_sk
JOIN warehouse_spark.dim_opening o USING (opening_sk)
JOIN warehouse_spark.dim_time_control t USING (time_control_sk)
ORDER BY f.game_id;
```

`test0001` was played on December 31, 2012, but its source month is January
2013, so it lives in `fact_game_2013_01`. It opened with the King's Pawn
Game under a `300+2` clock. Compare the player IDs with `test0002` to see
the same players swap colors. Ratings and titles at play stay on the fact
so a later title change does not rewrite a player's history.

See the [warehouse DDL](src/chess_lakehouse/optimized/migrate.py) and
[run history schema](src/chess_lakehouse/migrations/001_history.sql) for the
full definitions.

## Generate larger datasets

Use the optional [generator](demo/generate.py) to create compressed input
for processing experiments. The default Spark demo still uses five records.
From PowerShell, run the following once per dataset size.

```powershell
docker compose -f compose.demo.yaml run --build --rm generate --games 10000
docker compose -f compose.demo.yaml run --rm generate --games 100000
docker compose -f compose.demo.yaml run --rm generate --games 1000000
```

Look in `data/synthetic/games-1000000-seed-42/` for the January 2025 archive,
`manifest.json` (expected counts and checksum) and `metrics.json` (generation
and verification time and peak process memory). Existing datasets are preserved.
Add `--output /output/repeat` to generate a second copy for comparison.
On Linux, make sure the bind mount `data/synthetic` is writable by UID 10001.

Use `--months 2025-01 2025-02` to split the total across months. Set
`--skew 0.4` to give player zero a 40% chance of playing White.
`--duplicates 100 --invalid 20 --missing 200` sets the default counts per
10,000 records, rounded down separately for each month. Missing ratings are
accepted as null. Invalid ratings are rejected.

The generator builds 512 legal move sequences by default and reuses them
across games. It checks every record's identity and replays each distinct
movetext once. Repetition affects compression, so use these archives for
controlled comparisons and real games for questions about player behavior.

## Compare three engines on the same 10,000 games

Generate the 10K dataset above once with seed 42. If the folder already
exists, reuse it. In PowerShell, check the expected counts before running a job.

```powershell
$dataset = Get-Content data/synthetic/games-10000-seed-42/manifest.json -Raw | ConvertFrom-Json
$dataset.archives
```

Use the same project name for every command below. The separate `chess10k`
project keeps the five-game Spark publication out of this comparison. All
three engines read the same local archive, mounted read-only at `/input`.

```powershell
docker compose -p chess10k -f compose.demo.yaml run --build --rm benchmark process --engine python --games 10000 --seed 42
docker compose -p chess10k -f compose.demo.yaml run --rm benchmark process --engine python_mp --games 10000 --seed 42
docker compose -p chess10k -f compose.demo.yaml run --rm benchmark process --engine spark --games 10000 --seed 42
docker compose -p chess10k -f compose.demo.yaml run --rm benchmark compare --games 10000 --seed 42
```

Wait for each job to print `Verified` before starting the next. The default
generator settings give **9,880 accepted + 20 rejected + 100 duplicates**.
The 200 games with missing ratings are included in the accepted count.

The CLI [checks the manifest, size and checksum](demo/datasets.py) before
processing and [verifies the published run, row identities and counts](demo/validation.py) afterward.
Omit `--engine` to use Spark. For multi-month data, pass the total dataset size
and add the same `--month YYYY-MM` to all four commands.

The [comparison](src/chess_lakehouse/optimized/comparison.py) checks the entire
published history of each engine. It compares game facts by business keys,
active dimensions and rejects in both directions. If you replace a month with
another dataset, rerun all three engines against the desired archive.

Read the timing table as a first observation. Spark startup and shutdown are
included. Input generation and shared framing are excluded. Repeated compatible
runs in the same group contribute to the median. To save the latest reports
before another comparison, run these commands from the same directory.

```powershell
New-Item -ItemType Directory -Force reports | Out-Null
docker compose -p chess10k -f compose.demo.yaml run --rm --no-deps -T --entrypoint cat benchmark /reports/comparison-v2.md | Set-Content -Encoding utf8 reports/comparison-10k.md
docker compose -p chess10k -f compose.demo.yaml run --rm --no-deps -T --entrypoint cat benchmark /reports/comparison-v2.json | Set-Content -Encoding utf8 reports/comparison-10k.json
```

Use `docker compose -p chess10k -f compose.demo.yaml down` to stop the lab
while keeping its database and reports.

## Explore two months with SQL

Use the January 10K archive from [the generator](#generate-larger-datasets).
These PowerShell commands create a separate analytics warehouse so loading
February for Spark leaves the three-engine comparison unchanged.

```powershell
docker compose -p chessanalytics -f compose.demo.yaml run --build --rm benchmark process --engine spark --games 10000 --seed 42
docker compose -p chessanalytics -f compose.demo.yaml run --build --rm generate --games 10000 --seed 43 --months 2025-02 --duplicates 200 --invalid 50
docker compose -p chessanalytics -f compose.demo.yaml run --rm benchmark process --engine spark --games 10000 --seed 43 --month 2025-02
```

Generate February only once. The last command can be repeated to test a reload.
Run each statement from the repository root and stop on the first failure.

```powershell
function Invoke-ChessQuery([string]$File) {
    Get-Content -LiteralPath $File -Raw -ErrorAction Stop |
        docker compose -p chessanalytics -f compose.demo.yaml exec -T postgres psql -X -v ON_ERROR_STOP=1 -U chess_demo_admin -d chess_synthetic_demo
    if ($LASTEXITCODE -ne 0) { throw "Query failed in $File" }
}
Invoke-ChessQuery sql/analytics/05_data_quality.sql
Invoke-ChessQuery sql/analytics/01_opening_performance.sql
Invoke-ChessQuery sql/analytics/02_rating_advantage.sql
Invoke-ChessQuery sql/analytics/03_time_control.sql
Invoke-ChessQuery sql/analytics/04_monthly_trends.sql
```

### Check your answers

These are expected counts for the specified synthetic inputs. The first three
checks come from counting the January PGN records directly after removing
repeats and invalid ratings. Use the January rows of each report.

| Query | Check |
| --- | --- |
| [Opening performance](sql/analytics/01_opening_performance.sql) | English Opening has 910 White wins, 702 Black wins and 846 draws. White wins 37.02% of 2,458 games. |
| [Rating advantage](sql/analytics/02_rating_advantage.sql) | The 1–99 point gap has 1,163 games. Favorites earn 576.5 points, or 49.57%. Exclude 11 ties in rating and 200 missing ratings from scoring. |
| [Time controls](sql/analytics/03_time_control.sql) | The 300+2 clock has 1,969 games averaging 22.67 moves. Only 1,935 have both ratings. |
| [Monthly activity](sql/analytics/04_monthly_trends.sql) | Count by play date across archives. January has no prior month in this exercise. February has 130 fewer games, a 1.32% decrease. |
| [Data quality](sql/analytics/05_data_quality.sql) | Each current publication must reconcile with its run report and warehouse rows. Missing ratings are part of the accepted count. |

| Source month | Input | Accepted | Rejected | Duplicates | Missing ratings |
| --- | ---: | ---: | ---: | ---: | ---: |
| January 2025 | 10,000 | 9,880 | 20 | 100 | 200 |
| February 2025 | 10,000 | 9,750 | 50 | 200 | 200 |

Both inputs contain 10,000 records. The higher fault rates explain the entire
drop in accepted games. In these generated files every play date falls in the
source month. The five-game example above shows why that can differ in practice.

## Configure Spark partitioning

Use a separate project for layout experiments so its publications and
configuration hashes stay separate from the three-engine comparison.
With the January 10K seed-42 archive available, run this from the repo root.

```powershell
docker compose -p chesslayout -f compose.demo.yaml run --build --rm benchmark process --engine spark --games 10000 --seed 42 --input-partitions 4 --output-partitions 8 --batch-width 3
```

Each option defaults to 2 and applies only to Spark's `process` operation.

| Option | Effect |
|---|---|
| `--input-partitions` | Repartition into 1–10,000 partitions before parsing. Use `keep` to preserve the Parquet reader's splits. |
| `--output-partitions` | Request 1–10,000 hash partitions by shard ID before writing. Empty tasks are possible, so this count does not predict file count. |
| `--batch-width` | Process 1–16 shards together. Ten shards at width 3 produce batches of 3, 3, 3 and 1. |

The example exercises all three controls. For timing experiments, vary one
at a time. SQL shuffle defaults and core limits stay unchanged. Use the
[History Server](#inspect-completed-spark-jobs) with the same project name
to check parsing and writing task counts. The pipeline saves the settings
in each run report and in `control.pipeline_runs.settings`. The configuration
fingerprint includes all three fields. Start a fresh run after changing
settings or upgrading from an older snapshot.

### How many output partitions for 10K games?

**Keep the default of 2 for two-shard batches.** Spark hashes each batch by
`shard_id` before writing. Only two distinct keys enter a batch, so at most
two tasks can write rows. Both keys can land in the same task. Raising the
partition count from 2 to 16 gave just two more active writers across five
batches and increased median write-stage time on both layouts.

We used the same seed-42 games in the same order. The balanced layout used
the original byte-sized shards. For the skewed layout we split each shard
pair 90/10 by record count. Both used `--input-partitions keep`, batch width
2, Spark 3.5.7 on `local[2]`, 2 CPUs and 3 GiB per client. After one excluded
warm-up per layout, we ran three rounds in varying order, one job at a time.

| Output partitions | Balanced processing s | Skewed processing s | Balanced write s | Skewed write s | Empty writer tasks per run |
|---:|---:|---:|---:|---:|---:|
| 2 | 34.03 (33.36–35.36) | 36.59 (36.44–50.99) | 2.39 | 2.18 | 3 / 10 |
| 4 | 33.49 (33.22–53.58) | 37.76 (36.40–62.09) | 3.40 | 3.66 | 12 / 20 |
| 8 | 37.10 (36.61–53.39) | 39.36 (37.83–51.05) | 4.50 | 4.06 | 32 / 40 |
| 16 | 38.08 (33.92–55.48) | 39.73 (39.65–44.57) | 5.87 | 5.56 | 71 / 80 |

Processing shows the median (min–max), including startup through publication.
Write time is the median sum of the five writer-stage durations per run.
Four partitions had the lowest balanced processing median, but its range
overlapped the two-partition range. Two had the lowest write time on both.

Every run wrote 10 Parquet files. Their sizes stayed at 93,354–112,757 bytes
on balanced input and 28,007–190,530 bytes on skewed input. More partitions
could not split a large shard across writers. Shuffle read and write each
stayed at 1,546,781 bytes (balanced) or 1,546,513 bytes (skewed), with zero
memory or disk spill. All 24 trials matched the reference across six warehouse
checks and five analytical queries.

[Reproduce the experiment](experiments/partitioning/README.md) or inspect
[the trial timings, task durations and file sizes](experiments/partitioning/trials.csv).
Revisit the default if batch width, key distribution or available cores change.

## Repeat a benchmark

Use the existing seed-42 archive from [the generator](#generate-larger-datasets).
The [host runner](benchmark.py) needs Python 3.11+ and Docker Compose. No host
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
[10K samples](experiments/engines/10k.json) and [100K samples](experiments/engines/100k.json)
include the source hashes, engine order, phase times and Parquet bytes.
Regenerate the tables offline from the repository root.

```powershell
py -3.12 benchmark.py --summarize experiments/engines/10k.json experiments/engines/100k.json
```

**Controls.** Both suites used the [updated parser](#pgn-parser-microbenchmark)
and [duplicate check](#million-game-duplicate-validation), January 2025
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
[negative test](tests/test_v2_postgres.py) changed one Spark move count
without changing row counts and confirmed the comparison rejected it.

### Historical context

The 2K pilot and partition experiments used Spark 3.5.7. The separate
[1M Spark comparison](experiments/spark4/README.md#startup-at-scale)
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

### Compare repeated runs

Generate each missing archive first using the [generator](#generate-larger-datasets)
settings for the corresponding run. Keep the same catalogue, host and CPU
limits. Run each suite separately, then substitute the printed report paths.

```powershell
py -3.12 benchmark.py --games 10000 --seed 42 --trials 3
py -3.12 benchmark.py --games 100000 --seed 42 --trials 3
py -3.12 benchmark.py --summarize reports/<project-10k>/samples.json reports/<project-100k>/samples.json
```

The offline summary prints Markdown tables for each size. New suites require
22 checks, including all five [analytical queries](sql/analytics/) compared
against Python for both other engines. Older reports show their original
check count. Speedup divides median Python processing time by the engine's
median at the same size. Values above 1 indicate faster processing.
Inspect the minimum and maximum alongside each median. If ranges overlap,
repeat with more rounds before claiming a consistent advantage.

## Spark 4 migration experiment

**Keep Spark 3.5.10 as the default.** Spark 4.3.0 produced identical
warehouse and analytical results, with fewer JVM advisories. It took
14% longer on this local 10K workload and would fail the current security
gate. The [isolated lab](experiments/spark4/README.md) includes commands
to reproduce the tests, scans and [paired trials](experiments/spark4/trials.csv).

| Check | Spark 3.5.10 | Spark 4.3.0 |
|---|---:|---:|
| Standard tests passed | 80/80 | 80/80 |
| Recovery subset rerun with 10K enabled | 3/3 | 3/3 |
| Median processing time | 22.06 s | 25.14 s |
| Median Spark startup | 2.59 s | 5.39 s |
| Median runner peak memory | 783 MiB | 868 MiB |
| Distinct JVM advisories per image | 137 | 80 |
| Critical / high JVM advisories | 5 / 61 | 2 / 33 |
| Blocked package matches per runner or test image | 0 | 50 |

After one warm-up per version, Spark 3.5.10 finished first in all four
pairs. Startup accounted for most of the gap. Each run used a fresh
container with two CPUs and 3 GiB. All ten runs agreed on 9,880 accepted
games, 20 rejects, 100 duplicates and all five SQL reports.

The [candidate findings](experiments/spark4/jvm.csv) include 14 JVM advisory
IDs absent from the default scan. The [50 blocked matches](experiments/spark4/blocked.csv)
per image represent 33 CVEs. The 10K job loaded Snappy, LZ4 and two Jackson
versions. Review those 20 matches first. Neither the job nor the History
Server trace showed the TLS routing or Derby LDAP paths behind the two
critical findings. Both remain blocked.

Follow the [risk review and promotion checklist](experiments/spark4/risk-review.md)
before changing the default. Keep event logs and temporary storage private,
evaluate an upstream Spark bundle with coordinated fixes, and repeat the
security gate, regression checks and larger benchmark. The default security
baseline remains unchanged.

### How startup changes at one million games

In a [separate scale comparison](experiments/spark4/README.md#startup-at-scale),
Spark 4.3.0 startup fell from **20.07% of processing at 10K to 0.85% at 1M**.
Spark 3.5.10 fell from 12.32% to 0.46%. At 1M, median processing took
20m 07s on Spark 4 and 19m 21s on Spark 3. Both published 988,000 games,
rejected 2,000 and counted 10,000 duplicates. Transformation dominated.
Timing varied across four pairs, so the 4% median gap is descriptive.
This historical comparison used a session-only PostgreSQL planner adjustment.
The [revised duplicate check](#million-game-duplicate-validation) has since
passed at 1M with default planner settings.

## Inspect completed Spark jobs

Use one Compose project name throughout. This example runs the small fixture
and starts the optional viewer after the Spark driver has exited.

```powershell
docker compose -p chessinspect -f compose.demo.yaml run --build --rm spark-demo
docker compose -p chessinspect -f compose.demo.yaml --profile history up -d --build history
```

Open [Spark History Server](http://127.0.0.1:18080) and allow a few seconds
for indexing. Find the application named `chess-historical-<run_id>` using
the ID printed by the driver. Spark assigns its own separate `local-...` ID.
Older logs may show just `chess-historical`. For a benchmark, substitute
its printed project name in the viewer command after timing finishes.

1. Under **Jobs**, open a completed job and expand **DAG Visualization**.
   Follow the stage dependencies across the shuffle boundary.
2. Under **Stages**, compare duration, task count and shuffle read/write.
   The [Spark transformation](src/chess_lakehouse/optimized/engines.py)
   repartitions each batch before parsing by default. Look for a stage writing shuffle
   data followed by one reading it.
3. Open the reading stage. Compare median and maximum task duration and
   bytes read per task. A slow task with much more input suggests skew.
   Check GC time and disk spill before drawing conclusions. Use a larger
   archive for performance analysis. The fixture only verifies replay.

Spark records its own work. Use the pipeline report for PostgreSQL timings
and the total processing time. Check the viewer independently with PowerShell.

```powershell
Invoke-RestMethod http://127.0.0.1:18080/api/v1/applications | ForEach-Object { $_ } | Select-Object id,name
docker compose -p chessinspect -f compose.demo.yaml logs --tail 20 history
docker compose -p chessinspect -f compose.demo.yaml --profile history down
```

The viewer publishes only on loopback and mounts the pipeline volume read-only.
Event logs remain in `/data/spark-events` across shutdowns with no automatic
expiry. Monitor disk usage. Removing the pipeline volume also removes stored
pipeline data. Avoid `down -v` when preserving results.

### Where the million-game transformation spent its time

**Profile Python PGN parsing first.** The [million-game verification](#million-game-duplicate-validation)
spent 1,275.27 of 1,382.24 processing seconds in transformation (92.3%).
Spark History Server replayed application `local-1798675164251` for run
`spark_3bef60acc2cd4beb8f10`. Spark 3.5.10 ran locally with two CPUs,
3 GiB, 27 input shards, two shards per batch and two input and output
partitions. All 56 jobs succeeded. The [97 task records](experiments/partitioning/history-1m.csv)
cover 56 completed stages. Another 42 stage entries were skipped.

| Work across 14 batches | Tasks | Stage wall seconds |
|---|---:|---:|
| Parquet schema discovery | 14 | 2.54 |
| Read and repartition input | 27 | 11.38 |
| Python parsing, row conversion, enrichment and output exchange | 28 | 1,215.27 |
| Final Parquet writes | 28 | 18.39 |
| Outside completed stages | — | 27.68 |

Each stage duration runs from submission to completion. These stages did
not overlap. Count `stage_ms` once per stage ID in the CSV. The remainder
includes work between stages and session shutdown. Spark startup and
PostgreSQL publication are separate. The million intermediate rows include
rejects and duplicates handled later by PostgreSQL.

**Read the evidence in History Server**

1. Sort **Stages** by duration. Stage 17 took 217.00 s. Its tasks each read
   37,996 records and took 216.90 and 216.58 s. Across all 14 parsing stages
   the slowest task in each pair took at most 1.021 times the fastest.
   Similar full batches varied from 41 to 217 s. Regression jobs overlapped
   part of this run, so repeat on an idle host before attributing that
   variation to input content.
2. Follow **SQL → Scan ExistingRDD → Exchange → WriteFiles**.
   A stage labelled `parquet` can execute the upstream
   [Python partition iterator](src/chess_lakehouse/optimized/engines.py).
   Stages reading and writing shuffle data accounted for 95.3% of
   transformation. Ten of 28 final write tasks wrote zero rows because
   partitioning by shard ID can send both shards to one writer. Stage 20
   split 75,992 versus zero. All final writes together took only 1.4%.
3. Check **Tasks** for spill, fetch wait and GC. The two exchanges wrote
   444,362,763 bytes, read locally with zero reported fetch wait, no disk
   or memory spill and 5.81 summed task-seconds of JVM GC. The runner used
   2,570 CPU seconds across two CPUs (93% of its processing-time budget).
   [JVM task metrics](https://spark.apache.org/docs/3.5.10/monitoring.html)
   do not measure Python worker CPU or isolate Python serialization cost.

**Separate Python check.** A local `cProfile` replay of `_spark_rows` used
the first 100 framed rows from each shard, converted to Spark Rows before
timing. Of 7.44 s, [PGN reading](src/chess_lakehouse/optimized/records.py)
took 6.69 s cumulatively, including 3.42 s parsing chess moves in standard
algebraic notation. These nested timings exclude Spark transport. The
sample supports a parser bottleneck but cannot assign all 1,215 s to Python.

**Next experiment.** Repeat the same archive on an idle host, changing
only `--input-partitions 2` to `--input-partitions keep` to measure the
first exchange and any lost parallelism. The profile above predates the
parser change below.

### PGN parser microbenchmark

Python, multiprocessing and Spark use the same [observation parser](src/chess_lakehouse/optimized/records.py).
For a common move such as `Nf3`, each worker caches the notation's piece,
possible source squares and destination. The cache holds up to 4,096
syntax entries. **Every position still goes through legal move generation.**
The visitor accepts a unique ordinary move and defers ambiguous, illegal
or special cases such as castling and promotion to the pinned chess library.
No games, board positions or validation outcomes are cached.

| Synthetic input | Original median | Updated median | Time reduction | Pairs won |
|---|---:|---:|---:|---:|
| 10,000 archive records, seed 42 | 10.060 s | 8.436 s | 16.1% | 3/4 |
| 2,000 distinct mainlines, seed 73 | 2.133 s | 1.890 s | 11.4% | 4/4 |

The archive reuses 512 move sequences. The second workload replaces moves
and results in the first 2,000 headers to test diverse mainlines. Both
are synthetic. The [driver](experiments/parser/bench.py) times single-process
`parse_base` on preloaded frames, excludes one warm-up per visitor, reverses
the order in the middle two pairs and clears the syntax cache before
every pass. [Raw trials](experiments/parser/trials.csv) include wall and CPU
seconds. All observation fields matched the original visitor, including
20 and 3 rejections respectively. One archive pair regressed. These timings
exclude Spark, decompression and PostgreSQL and do not predict a 1M speedup.

Run from PowerShell after [generating the 10K archive](#generate-larger-datasets).
Use an idle host and build separately to keep build output out of the CSV.

```powershell
docker compose -p chesspgn -f compose.demo.yaml build benchmark
docker compose -p chesspgn -f compose.demo.yaml run --rm --no-deps -T -v "./experiments/parser:/bench:ro" --entrypoint python benchmark /bench/bench.py
```

The [differential tests](tests/test_pgn_parser.py) cover changing board
positions, ambiguity, special moves, invalid inputs and both missing-player
policies. Rerun them when upgrading `chess` because the filter depends on
the library's SAN regex groups and visitor hook.

After the change, Spark 3.5.10 and 4.3.0 each passed 95 tests and three
recovery reruns. On the 10K archive, Python, multiprocessing and Spark
3.5.10 passed all 22 cross-engine checks. The six warehouse and five
analytical result hashes also matched the saved pre-change Spark results.

## Lint and format Python

Run these commands from the repository root with Python 3.12. Ruff is a
development dependency. Running the Docker demo requires no host Python setup.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

On Linux or macOS, use `python3` to create the environment and run
`.venv/bin/python` and `.venv/bin/ruff` instead of the Windows executables.

The [Ruff configuration](ruff.toml) targets Python 3.12 and uses a 100-character
formatting width. Lint checks cover import order, unused names, undefined
names and common Python style errors. Both checks leave source files unchanged.
To apply safe fixes and format files, run the following and review the diff.

```powershell
.\.venv\Scripts\ruff.exe check --fix .
.\.venv\Scripts\ruff.exe format .
git diff
```

Rerun both checks after editing. On pushes and pull requests, the
[GitHub Actions workflow](.github/workflows/spark-demo.yml) installs the
[pinned Ruff version](requirements-dev.txt) and reports lint and formatting
separately. Both must pass before that workflow starts regression tests.

## Dependency and image security

**Release scope: source for local use with trusted synthetic data.**
The [2026-12-31 working-tree audit](docs/release-audit.md#source-review-on-2026-12-31)
found no credential leaks in the source snapshot or reachable Git history.
The default Trivy gate passed with zero new blockers and 203 existing
exceptions, including 18 critical package matches. The audit excludes
the optional Spark 4 build from the default gate. Verify the final commit
from a clean clone and rerun CI before publication.

Do not distribute prebuilt images or expose the demo as a shared service
without a separate review. Keep database credentials, Docker volumes,
raw scan artifacts and Spark event logs private. The license and notices
are included in both default application images.

The [critical vulnerability review](docs/critical-risk-review.md) covers
10 distinct CVEs across 18 image matches. The first priority is restricting
SQL access. PostgreSQL links an affected XML library even though the demo
does not process XML. Keep the database private, use trusted input and
event logs, and reassess before sharing the service or distributing images.
The review includes JVM observations from the fixture, 10K run and viewer,
plus upgrade criteria for each finding.

The independent [Trivy security gate](.github/workflows/security.yml) runs on
pushes, pull requests, manual dispatch and Mondays at 04:23 UTC. The weekly
run catches newly published advisories even when the code has not changed.
The job checks all four Python dependency files and the demo, tests and
PostgreSQL images. It needs no repository secrets.

| Finding | CI result |
|---|---|
| High or critical in Python pins or installed Python packages | Fail, even without a fix |
| Critical in other image packages | Fail unless the exact finding is in the baseline |
| High in other image packages with a published fix | Fail unless the exact finding is in the baseline |
| Other severities or high without a fix outside Python | Report for review |
| Scanner error, missing package inventory or skipped Python pin | Fail |

Run from the repository root with Python 3.12 and Docker Compose v2.

```sh
python -m unittest discover -s scripts -p test_security_scan.py
python scripts/security_scan.py
```

The [scanner](scripts/security_scan.py) refreshes the advisory databases,
pulls PostgreSQL and builds the two application images under the
`chesssecurity` project. It streams image archives to a digest-pinned Trivy
container with networking disabled during analysis. The first run needs
space for the vulnerability and Java databases. Use `--offline` only to
recheck already built images with cached data. Rebuild after edits.

Read `reports/security/summary.md` and the four JSON reports locally.
GitHub Actions displays the summary and retains the `trivy-reports`
artifact for 14 days. Counts represent distinct package and advisory matches
per target. The [upgrade report](docs/dependency-upgrade.md) counts distinct
advisory IDs, which can affect multiple packages.

The [image baseline](security/image-baseline.csv) records existing debt,
including critical findings. A pass means the thresholds were met. It does
not establish that the images are safe to deploy. Each exception matches
the image scope, component type, package, installed version, advisory,
severity and fix availability. Review blockers against the upstream advisory,
upgrade or remove affected packages and rescan. Remove resolved entries
listed in the summary. Document any new exception with its rationale,
owner and review date in the pull request. CI never rewrites the baseline.

To enforce the result before merging, make **Trivy security gate** a
required status check in the repository's branch rules after the first run.

## Run the tests

```sh
docker compose -f compose.demo.yaml run --build --rm tests
```

The suite exercises parsing, recovery after interruptions, corrections to
historical data and agreement between Python, multiprocessing and Spark.
The database tests create temporary databases in the demo PostgreSQL instance.

The [dependency upgrade](docs/dependency-upgrade.md) passed 80 Docker tests,
four host tests and 22 comparison checks on the seed-42 10K archive. The
final filesystem scans found zero Python package advisory IDs, down from 11.
Java and operating system findings remain open.

Run the [benchmark scheduler](benchmark.py) checks on the host with Python.
The unit tests need no dataset. Before the dry run, [generate the 10K
dataset](#generate-larger-datasets) with the default seed of 42. The dry run
reads its manifest and prints the planned commands without launching any jobs.

```sh
python -m unittest discover -s tests -p test_benchmark.py
python benchmark.py --games 10000 --seed 42 --trials 3 --dry-run
```

## Spark recovery and idempotency

Resume with the same engine, configuration and pipeline code. The
[workflow](src/chess_lakehouse/optimized/workflow.py) checks a source hash,
so even moving a shared helper can invalidate a retry. Start a fresh run
after upgrading the pipeline. Existing publications remain available.

The [recovery test](tests/test_v2_spark_recovery.py) first publishes a clean
month. It then kills a separate local PySpark driver process group with
`SIGKILL` after two recorded shards. The test retries the same run through
the [workflow API](src/chess_lakehouse/optimized/workflow.py) with
`resume=run_id`. Recovery is explicit. Starting the demo again creates a
new run.

**10K result.** The clean run, recovered run and fresh replay each produced
9,880 accepted games, 20 rejects and 100 duplicates from the seed-42 archive.
All six warehouse result sets and five analytical reports matched row for
row. Each injected failure left the last successful publication ID and
results for that month unchanged. After rollback, the retry reused all ten database
checkpoints with unchanged load timestamps and zero Spark startup time.

| Failure or retry | Observed behavior |
|---|---|
| Driver killed after the first batch | The ledger still said `running`. The next attempt reused the two verified shards. |
| Partial file in the next batch | Spark rebuilt the unrecorded batch from its source. An orphaned `_SUCCESS` alone cannot authorize reuse. |
| Missing `_SUCCESS` or truncated Parquet in a recorded batch | Resume rejected the checkpoint. The test restored known-good copies before continuing. |
| Output partition count changed from 2 to 4 | The configuration fingerprint check refused the retry. |
| Load interrupted after one committed shard | The next attempt preserved its checksum, row count and load timestamp. |
| Exception after publication SQL, before commit | PostgreSQL rolled back. The final retry reused all staged shards without starting another Spark session. |
| Completed run retried | Resume refused the immutable run ID. A fresh run produced the same logical results. |

The test uses a disposable database, temporary files and one database writer
to make the first load checkpoint deterministic. The driver kill is real.
The test creates the damaged files and injects the database exceptions.
For a damaged checkpoint, restore verified files or start a new run. Never
fabricate a success marker.

Run the five-game version with the normal suite, or exercise the same cases
on 10,000 generated games from PowerShell. No existing dataset is required.

```powershell
docker compose -p chess-recovery -f compose.demo.yaml run --build --rm -e CHESS_RECOVERY_10K=1 -e "PYTEST_ADDOPTS=-s -k test_v2_spark_recovery" tests
docker compose -p chess-recovery -f compose.demo.yaml --profile tests down
```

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

## Stop and resume

```sh
docker compose -f compose.demo.yaml down
```

Docker retains the database, credentials, reports and Parquet files in named
volumes. Run the demo again to restart it. To try a second empty warehouse
without disturbing your first one, add `-p chess-second` after `docker compose`
in every command for that session.

If startup stops before Spark runs, inspect the setup services with
`docker compose -f compose.demo.yaml logs init-volume postgres migrate`.
