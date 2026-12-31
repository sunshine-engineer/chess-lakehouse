# Spark partitioning and performance

[Project overview](../README.md) · Run commands from the repository root.

- [Configure Spark partitioning](#configure-spark-partitioning)
- [Inspect completed Spark jobs](#inspect-completed-spark-jobs)
- [Spark 4 migration experiment](#spark-4-migration-experiment)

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

[Reproduce the experiment](../experiments/partitioning/README.md) or inspect
[the trial timings, task durations and file sizes](../experiments/partitioning/trials.csv).
Revisit the default if batch width, key distribution or available cores change.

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
   The [Spark transformation](../src/chess_lakehouse/optimized/engines.py)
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

**Profile Python PGN parsing first.** The [million-game verification](reliability.md#million-game-duplicate-validation)
spent 1,275.27 of 1,382.24 processing seconds in transformation (92.3%).
Spark History Server replayed application `local-1798675164251` for run
`spark_3bef60acc2cd4beb8f10`. Spark 3.5.10 ran locally with two CPUs,
3 GiB, 27 input shards, two shards per batch and two input and output
partitions. All 56 jobs succeeded. The [97 task records](../experiments/partitioning/history-1m.csv)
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
   [Python partition iterator](../src/chess_lakehouse/optimized/engines.py).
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
timing. Of 7.44 s, [PGN reading](../src/chess_lakehouse/optimized/records.py)
took 6.69 s cumulatively, including 3.42 s parsing chess moves in standard
algebraic notation. These nested timings exclude Spark transport. The
sample supports a parser bottleneck but cannot assign all 1,215 s to Python.

**Next experiment.** Repeat the same archive on an idle host, changing
only `--input-partitions 2` to `--input-partitions keep` to measure the
first exchange and any lost parallelism. The profile above predates the
parser change below.

### PGN parser microbenchmark

Python, multiprocessing and Spark use the same [observation parser](../src/chess_lakehouse/optimized/records.py).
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
are synthetic. The [driver](../experiments/parser/bench.py) times single-process
`parse_base` on preloaded frames, excludes one warm-up per visitor, reverses
the order in the middle two pairs and clears the syntax cache before
every pass. [Raw trials](../experiments/parser/trials.csv) include wall and CPU
seconds. All observation fields matched the original visitor, including
20 and 3 rejections respectively. One archive pair regressed. These timings
exclude Spark, decompression and PostgreSQL and do not predict a 1M speedup.

Run from PowerShell after [generating the 10K archive](analytics.md#generate-larger-datasets).
Use an idle host and build separately to keep build output out of the CSV.

```powershell
docker compose -p chesspgn -f compose.demo.yaml build benchmark
docker compose -p chesspgn -f compose.demo.yaml run --rm --no-deps -T -v "./experiments/parser:/bench:ro" --entrypoint python benchmark /bench/bench.py
```

The [differential tests](../tests/test_pgn_parser.py) cover changing board
positions, ambiguity, special moves, invalid inputs and both missing-player
policies. Rerun them when upgrading `chess` because the filter depends on
the library's SAN regex groups and visitor hook.

After the change, Spark 3.5.10 and 4.3.0 each passed 95 tests and three
recovery reruns. On the 10K archive, Python, multiprocessing and Spark
3.5.10 passed all 22 cross-engine checks. The six warehouse and five
analytical result hashes also matched the saved pre-change Spark results.

## Spark 4 migration experiment

**Keep Spark 3.5.10 as the default.** Spark 4.3.0 produced identical
warehouse and analytical results, with fewer JVM advisories. It took
14% longer on this local 10K workload and would fail the current security
gate. The [isolated lab](../experiments/spark4/README.md) includes commands
to reproduce the tests, scans and [paired trials](../experiments/spark4/trials.csv).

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

The [candidate findings](../experiments/spark4/jvm.csv) include 14 JVM advisory
IDs absent from the default scan. The [50 blocked matches](../experiments/spark4/blocked.csv)
per image represent 33 CVEs. The 10K job loaded Snappy, LZ4 and two Jackson
versions. Review those 20 matches first. Neither the job nor the History
Server trace showed the TLS routing or Derby LDAP paths behind the two
critical findings. Both remain blocked.

Follow the [risk review and promotion checklist](../experiments/spark4/risk-review.md)
before changing the default. Keep event logs and temporary storage private,
evaluate an upstream Spark bundle with coordinated fixes, and repeat the
security gate, regression checks and larger benchmark. The default security
baseline remains unchanged.

### How startup changes at one million games

In a [separate scale comparison](../experiments/spark4/README.md#startup-at-scale),
Spark 4.3.0 startup fell from **20.07% of processing at 10K to 0.85% at 1M**.
Spark 3.5.10 fell from 12.32% to 0.46%. At 1M, median processing took
20m 07s on Spark 4 and 19m 21s on Spark 3. Both published 988,000 games,
rejected 2,000 and counted 10,000 duplicates. Transformation dominated.
Timing varied across four pairs, so the 4% median gap is descriptive.
This historical comparison used a session-only PostgreSQL planner adjustment.
The [revised duplicate check](reliability.md#million-game-duplicate-validation) has since
passed at 1M with default planner settings.
