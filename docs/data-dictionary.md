# Chess warehouse data dictionary

[Open psql](../README.md#explore-the-two-games) · [Dimensional diagram](../README.md#dimensional-model) · [Architecture](architecture.md)

Use one schema per analysis. `warehouse_python`, `warehouse_python_mp` and `warehouse_spark` are parallel implementations of the [same model](../src/chess_lakehouse/optimized/migrate.py). Combining their rows can triple-count games. Types below use PostgreSQL names. **?** marks nullable fields. Timestamps use `timestamptz`.

## fact_game

One accepted game per engine across published history. The primary key is (`source_month`, `game_id`). The table is range-partitioned by source month. The separate `game_identity` table enforces ownership across partitions.

| Column | Type | Meaning |
|---|---|---|
| `source_month` | date | First day of the archive month. Use for reloads and reconciliation. |
| `game_id` | text | Identifier extracted from the PGN Site header. |
| `date_key` | date | Play date from UTCDate, falling back to Date when absent. Joins dim_date. |
| `white_player_sk`, `black_player_sk` | bigint | Separate joins to dim_player for the two colors. |
| `opening_sk` | bigint | Joins dim_opening. |
| `time_control_sk` | bigint | Joins dim_time_control. |
| `white_title_as_played`, `black_title_as_played` | text? | Title reported for this game. Use for historical analysis. |
| `white_rating`, `black_rating` | integer? | PGN ratings, 0–4000 inclusive. Missing ratings stay null. |
| `average_rating` | double precision? | Mean of both ratings. Requires both. |
| `rating_difference` | integer? | White minus Black. Positive means White was rated higher. Requires both. |
| `white_rating_band`, `black_rating_band` | text? | Independent 200-point intervals, e.g. 1600–1799 stored as `1600-1799`. |
| `result` | text | White win `1-0`, Black win `0-1` or draw `1/2-1/2`. |
| `winner_color` | text | `white`, `black` or `draw`. |
| `ply_count`, `move_count` | integer | Mainline half-moves and half-moves divided by two rounded up. |
| `termination` | text? | Reported ending condition. |
| `speed` | text | Derived time-control class, defined below. |
| `source_record_number` | bigint | One-based position in the source archive before filtering. |
| `run_id` | text | Publishing run in control.pipeline_runs. |
| `ingested_at` | timestamptz | Fact insertion timestamp. Changes on replay. |

### Example reporting check

```sql
SELECT source_month, count(*) AS published,
       count(*) FILTER (WHERE date_trunc('month', date_key)::date = source_month)
           AS played_in_archive_month,
       count(average_rating) AS games_with_both_ratings
FROM warehouse_spark.fact_game
WHERE source_month = DATE '2013-01-01'
GROUP BY source_month;
```

The fixture returns 2 published, 1 played in January and 1 with both ratings. These last two counts refer to different games. For total January activity, filter `date_key` across all available archives.

## Dimensions

Each row describes one date, player identity, opening or time control. Each first column below is a primary key. Generated bigint keys are local to the warehouse.

| Table | Column | Type | Meaning |
|---|---|---|---|
| dim_date | `date_key` | date | Calendar day of play. |
| dim_date | `year`, `month`, `quarter`, `weekday` | smallint | Calendar year, month 1–12, quarter 1–4, Monday 0 through Sunday 6. |
| dim_player | `player_sk` | bigint | Player surrogate key. |
| dim_player | `player_hash` | bytea | Unique 32-byte SHA-256 of the case-folded name. A predictable name can still be matched. |
| dim_player | `is_unknown` | boolean | Shared missing-player identity. Exclude it when counting distinct known players. |
| dim_player | `latest_title` | text? | Title on the latest observation, possibly missing. Always null for the unknown player. |
| dim_player | `last_observed_date` | date? | Most recent surviving game date. Can become null after a correction. |
| dim_opening | `opening_sk` | bigint | Opening surrogate key. |
| dim_opening | `opening_hash` | bytea | Unique 32-byte SHA-256 of ECO and the full opening label separated by a vertical bar. |
| dim_opening | `eco`, `family`, `variation` | text? | Opening code and label split at the first colon followed by a space. |
| dim_time_control | `time_control_sk` | bigint | Time-control surrogate key. |
| dim_time_control | `control_code` | text | Unique control such as `300+2` or `unknown`. |
| dim_time_control | `initial_seconds`, `increment_seconds` | bigint? | Starting seconds per player and seconds added per move. |
| dim_time_control | `speed` | text | Estimate from initial seconds plus 40 increments. |

[Speed rules](../src/chess_lakehouse/optimized/records.py) use duration in seconds. Below 30 is ultrabullet, 30–179 bullet, 180–479 blitz, 480–1499 rapid and 1500 or more classical. Missing controls yield `unknown`. Actual elapsed game time is unavailable.

## Identity and rejects

| Table | Column | Type | Meaning |
|---|---|---|---|
| game_identity | `game_id` | text | Primary key, one owner per game within the engine. |
| game_identity | `source_month` | date | Archive month that owns the ID. Facts reference the pair. |
| rejected_game | `source_month` | date | Archive month, part of the primary key. |
| rejected_game | `record_number` | bigint | Source position, completes the primary key. |
| rejected_game | `game_id` | text? | ID when recoverable. |
| rejected_game | `reason` | text | Parse or validation failure. Duplicates are counted separately. |
| rejected_game | `run_id` | text | Publishing run in control.pipeline_runs. |
| rejected_game | `ingested_at` | timestamptz | Reject insertion time. |

## Control schema

[Ledger definitions](../src/chess_lakehouse/migrations/001_history.sql) · [Publication logic](../src/chess_lakehouse/optimized/warehouse.py)

| Table and grain | Columns and types | Interpretation |
|---|---|---|
| schema_migrations, one per applied version | `version` integer PK, `checksum` text, `applied_at` timestamptz | Migration number, content fingerprint and application time. |
| pipeline_runs, one per run | `run_id` text PK, `engine` text, `source_month` date, `source_sha256` text, `benchmark_group` text | Execution identity, archive and comparison group. A resume keeps the same ID. |
| pipeline_runs | `config_hash`, `code_hash`, `image_id` text, `settings`, `runtime` jsonb | Configuration and code fingerprints, image identifier and execution snapshots. |
| pipeline_runs | `status` text, `started_at`, `heartbeat_at` timestamptz, `finished_at` timestamptz?, `error` text?, `report` jsonb? | `running`, `failed`, `complete` or `abandoned`. A stale heartbeat alone cannot prove failure. |
| run_shards, one committed load per run and shard | `run_id` text + `shard_id` integer PK, `checksum` text, `row_count` bigint, `loaded_at` timestamptz | File-list fingerprint, staged record count and load time. A receipt does not imply publication. |
| month_publications, one current pointer per engine and archive | `engine` text + `source_month` date PK, `run_id`, `source_sha256` text, `accepted_games` bigint, `published_at` timestamptz | Current committed run, archive digest, accepted count and publication time. |

Use `month_publications` for current totals. Summing completed runs counts replays repeatedly. The run report reconciles `input_games = accepted_games + rejected_games + duplicate_games`. Duplicates combine within-month repeats and cross-month collisions. See [quality rules](../README.md#duplicate-and-data-quality-policy).

## Intermediate records and views

- Framed Parquet contains `record_number` and `pgn`. Transformed Parquet and `staging.<run_id>` share the [typed observation fields](../src/chess_lakehouse/optimized/records.py). Each record carries either parsed values or a rejection reason. The mainline hash helps detect conflicting duplicates. Successful publication drops the staging table.
- `semantic_fact` replaces surrogate IDs with hex player and opening hashes and the time-control code. It omits run ID and ingestion timestamp for cross-engine comparison.
- [Compatibility views](../src/chess_lakehouse/migrations/002_compatibility.sql) such as `spark_current.fact_game` expose published history with legacy keys, a derived play month and a text archive month. Use the physical fact for run lineage.
