# Architecture and engineering trade-offs

[Run the demo](demo.md#run-the-demo) · [Pipeline diagram](pipeline.md#how-a-game-reaches-the-warehouse) · [Data dictionary](data-dictionary.md)

The unit of publication is one engine and one source month. The unit of recovery is smaller, a shard of numbered PGN records. This lets a failed load reuse work while readers keep querying the previous publication.

## Where computation runs

1. The [storage layer](../src/chess_lakehouse/optimized/storage.py) streams the archive into Parquet frames. Each game gets a one-based record number before parallel processing. That preserves source order for duplicate resolution even when tasks finish out of order. Framing remains a serial step.
2. The [engines](../src/chess_lakehouse/optimized/engines.py) share [parsing rules](../src/chess_lakehouse/optimized/records.py). Serial Python reads Arrow batches. Multiprocessing assigns whole shards to a process pool. Workers read and write files locally and return metadata, avoiding transfer of every game through the parent. Process startup and a slow final shard can outweigh the savings.
3. Spark reads Parquet and sends partition iterators through `rdd.mapPartitions`. Python workers use the chess parser for legal moves, headers and hashes. The JVM cannot optimize inside this Python code, and crossing the boundary costs serialization time. A typed DataFrame returns rating bands, winner, move count and speed calculations to Spark SQL. The driver tracks files without collecting all game rows.
4. A bounded thread pool in the [loader](../src/chess_lakehouse/optimized/warehouse.py) reads transformed files and uses PostgreSQL `COPY`. Spark workers never need database connections. Loader throughput can limit the full pipeline even when parsing scales.

## Why keep both Parquet and PostgreSQL?

| Storage | What it provides | Cost |
|---|---|---|
| Parquet on Docker volumes | Replayable frames and transformed shards with manifest checksums | Extra disk and I/O. Workers need access to the same paths. |
| PostgreSQL | Enforced keys, SQL joins, duplicate ownership and atomic monthly replacement | A second copy, index maintenance and a database write bottleneck. |

Use PostgreSQL for activity totals. A transformed file can still contain rejects, duplicates or rows from a run that never published. The demo runs Spark locally and relies on shared filesystem semantics. Moving to object storage would require revisiting locks and checkpoint publication.

## Partition choices and evidence

The [defaults](../src/chess_lakehouse/optimized/settings.py) are **2 input partitions, 2 output partitions and 2 shards per batch**. These controls affect different operations.

- Input repartitioning shuffles rows before parsing. `keep` avoids that shuffle but can preserve uneven read splits. Compare task durations before paying to redistribute rows. Equal row counts can still hide differences in game length.
- Batch width limits the shards in one Spark action. Wider batches expose more keys to writers but increase work to rebuild an unfinished batch.
- Output repartitioning hashes by shard ID. With two keys at most two writers receive data, and both keys can land together. More writers cannot split one hot key. PostgreSQL separately partitions facts by archive month for replacement.

**Measured.** The [24 recorded trials](../experiments/partitioning/trials.csv) held input at `keep` and width at two on `local[2]`. Two output partitions gave the lowest median writer time on balanced and skewed 10K data (2.39 s and 2.18 s). Sixteen left 71 of 80 writer tasks empty per run. Four had the lowest balanced end-to-end median, but its range overlapped two. Keep two writers for this setup. These trials do not establish the best input setting.

**Engine choice.** In [18 controlled runs](benchmarks.md#current-three-engine-comparison), multiprocessing finished first at 10K and 100K games. Serial Python used the least CPU and memory and won the earlier [2,000-game pilot](benchmarks.md#pilot-with-2000-games). These local trials cannot predict a cluster crossover point. [Repeat the benchmark](benchmarks.md#repeat-a-benchmark) at the target size with identical inputs and validate the results before comparing speed.

## What commits together?

The [workflow](../src/chess_lakehouse/optimized/workflow.py) takes a run file lock and a PostgreSQL advisory lock per engine. This serializes even different months within an engine, protecting shared player history and game ownership at the cost of concurrency.

| Boundary | Durable result if the next step fails |
|---|---|
| Register a new run | The ledger entry and run-specific staging table exist together. |
| Load each shard | Staged rows, the shard receipt and heartbeat commit together. A retry checks the receipt against the checkpoint. |
| Publish a month | Quality checks, identity changes, facts, rejects, dimension updates, publication pointer, compatibility views, staging removal and completed run report share one transaction. A rollback preserves the previous publication and committed staging rows. |
| Write JSON reports | This occurs after commit. If export fails, read the database report before considering another run. |

A correction can release an ID owned by that month. A previously skipped collision in another archive needs a replay to become eligible. The system does not automatically backfill it.

See the [failure experiments](reliability.md#spark-recovery-and-idempotency) and [troubleshooting steps](troubleshooting.md). A future deployment could benchmark shared storage and concurrent loading. Neither cluster scaling nor automatic failover has been demonstrated here.
