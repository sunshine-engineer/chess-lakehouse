# Data quality and recovery

[Project overview](../README.md) · Run commands from the repository root.

- [Duplicate and data quality policy](#duplicate-and-data-quality-policy)
- [Spark recovery and idempotency](#spark-recovery-and-idempotency)

## Duplicate and data quality policy

Python, multiprocessing and Spark share the [parser](../src/chess_lakehouse/optimized/records.py)
and [PostgreSQL publication rules](../src/chess_lakehouse/optimized/warehouse.py).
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

The [shared publisher](../src/chess_lakehouse/optimized/warehouse.py) keeps the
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
| Warehouse / analytical digests matching the [prior run](../experiments/spark4/scale-1m.csv) | 6/6 and 5/5 |

PostgreSQL's `auto_explain` recorded a hash join with zero conflicts and
one scan of the accepted rows. The loader reported `enable_nestloop = on`.
This was a single verification run with other tests running during part of
processing. Timings depend on cache state, statistics and host load.

To repeat with the default planner, [generate the archive](analytics.md#generate-larger-datasets)
if absent, then run these commands in PowerShell.

```powershell
$dc = @('-p','chess-duplicate-check','-f','compose.demo.yaml')
docker compose @dc run --build --rm benchmark prepare --games 1000000
docker compose @dc run --rm benchmark process --engine spark --games 1000000
docker compose @dc exec -T postgres psql -U chess_demo_admin -d chess_synthetic_demo -c "SHOW enable_nestloop"
docker compose @dc --profile tools down
```

The CLI reports the full publication phase. Individual statement timing
requires PostgreSQL instrumentation. The [regression tests](../tests/test_v2_postgres.py)
cover equivalent nulls, late differences, multiple conflicting IDs and rollback.

### Quality gates and reporting

The default reject and unknown-player limits are **1% each**. Each uses all
input records as the denominator and fails only above the limit. The
unknown-player gate counts valid observations with either player missing
before deduplication. The default policy maps missing players to a shared
unknown identity. Setting `missing_player_policy="reject"` rejects them instead.
Missing ratings stay null. Numeric ratings outside 0–4000 are rejected.

The [quality query](../sql/analytics/05_data_quality.sql) counts missing ratings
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

The [policy tests](../tests/test_v2_postgres.py) compare the actual facts, ID
ownership, rejects and publication metadata before and after failed updates.
They verified that conflicts, excess rejects, excess unknowns and replacements
with no accepted games left all four unchanged. A corrected archive replaced
the prior rating of 1,600 with 1,700 and kept one fact from three valid copies.
Run them in a disposable database with the command below.

```powershell
docker compose -p chess-quality -f compose.demo.yaml run --build --rm -e "PYTEST_ADDOPTS=-k quality_policy" tests
docker compose -p chess-quality -f compose.demo.yaml --profile tests down
```

## Spark recovery and idempotency

Resume with the same engine, configuration and pipeline code. The
[workflow](../src/chess_lakehouse/optimized/workflow.py) checks a source hash,
so even moving a shared helper can invalidate a retry. Start a fresh run
after upgrading the pipeline. Existing publications remain available.

The [recovery test](../tests/test_v2_spark_recovery.py) first publishes a clean
month. It then kills a separate local PySpark driver process group with
`SIGKILL` after two recorded shards. The test retries the same run through
the [workflow API](../src/chess_lakehouse/optimized/workflow.py) with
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
