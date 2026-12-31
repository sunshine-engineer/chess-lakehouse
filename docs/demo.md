# Run and query the chess demo

[Project overview](../README.md) · Run commands from the repository root.

- [Run the demo](#run-the-demo)
- [Explore the two games](#explore-the-two-games)
- [What happens on a rerun?](#what-happens-on-a-rerun)
- [Stop and resume](#stop-and-resume)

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

## Explore the two games

January’s archive includes a game played on December 31. Use the play date for monthly activity and the archive month for tracking imports. See the [data dictionary](data-dictionary.md) for field definitions.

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

Repeat the [demo command](#run-the-demo). You should see a new run ID, two games and one
current January publication. Spark reads the saved input shards. PostgreSQL
replaces the month in one transaction, so a second run keeps the totals stable.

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
