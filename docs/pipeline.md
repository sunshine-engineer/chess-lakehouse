# Pipeline and warehouse design

[Project overview](../README.md) · Run commands from the repository root.

- [Repository layout](#repository-layout)
- [How a game reaches the warehouse](#how-a-game-reaches-the-warehouse)
- [Dimensional model](#dimensional-model)

## Repository layout

Start with [Compose](../compose.demo.yaml). The runner executes `python -m demo.run`
and imports the source tree directly through `PYTHONPATH`. The
[Dockerfile](../demo/Dockerfile) uses [build tools](../requirements-build.lock) to
install [runtime dependencies](../requirements.lock). Only the tests target adds
[pytest and its dependencies](../requirements-test.lock).

| Responsibility | Where to look |
| --- | --- |
| Dispatch the fixture or benchmark commands | [run.py](../demo/run.py) and [engines_cli.py](../demo/engines_cli.py) |
| Initialize volumes and select database credentials | [bootstrap.py](../demo/bootstrap.py) |
| Select a fixture or generated archive and configure the run | [datasets.py](../demo/datasets.py) and [pipeline.toml](../config/pipeline.toml) |
| Process games and publish to PostgreSQL | [optimized](../src/chess_lakehouse/optimized/) and [migrations](../src/chess_lakehouse/migrations/) |
| Check the published results | [validation.py](../demo/validation.py) and [check.sql](../demo/check.sql) |
| Query the warehouse | [SQL examples](../sql/analytics/) |

Python, multiprocessing and Spark share the PostgreSQL workflow. The
[SQLite pipeline](../src/chess_lakehouse/pipeline.py) and its schema remain in
the Docker `tests` target for regression coverage. The demo image includes
the small PGN fixture and leaves out the SQLite implementation and test modules.

## How a game reaches the warehouse

[Docker Compose](../compose.demo.yaml) runs `init-volume` to prepare storage and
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

**Why can a batch with two rejected games pass?** The [fixture configuration](../demo/datasets.py)
raises the reject limit to 50% so the five-game fixture exercises both
paths. The invalid rating and illegal move account for 2 of 5 records (40%).
The valid repeat counts separately under the [quality policy](reliability.md#duplicate-and-data-quality-policy).

**What survives a failure?** [Spark](../src/chess_lakehouse/optimized/engines.py)
writes Parquet to a persistent volume. The [loader](../src/chess_lakehouse/optimized/warehouse.py)
commits each staged shard and its checkpoint together. A failed publication
leaves the last successful snapshot for that source month intact. The
[workflow](../src/chess_lakehouse/optimized/workflow.py) writes the JSON file
after the database commit, so a report write failure cannot undo that commit.
See the [Spark recovery experiment](reliability.md#spark-recovery-and-idempotency) for
the failure cases and the checks applied before reuse.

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

See the [warehouse DDL](../src/chess_lakehouse/optimized/migrate.py) and
[run history schema](../src/chess_lakehouse/migrations/001_history.sql) for the
full definitions.
