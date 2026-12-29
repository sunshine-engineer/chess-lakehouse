# Chess Lakehouse | A Spark pipeline you can query

Which chess games should count in a monthly report? Run five games through
PySpark, then open PostgreSQL to see which two made it into the warehouse.
One game has an impossible rating, one repeats an earlier game and one has
an illegal move.

## Run the demo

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

```sh
docker compose -f compose.demo.yaml exec postgres psql -U chess_demo_admin -d chess_synthetic_demo
```

Paste these queries into the PostgreSQL prompt.

```sql
SELECT game_id, date_key, source_month, result, average_rating, speed
FROM warehouse_spark.fact_game ORDER BY game_id;

SELECT record_number, reason
FROM warehouse_spark.rejected_game ORDER BY record_number;

SELECT run_id, status, report->>'duplicate_games' AS duplicates
FROM control.pipeline_runs ORDER BY started_at;
```

The first game was played on December 31 but arrived in the January archive.
The warehouse keeps both dates so you can group games by play date and still
replace a single source month. The second game has no white rating. Its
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

## Follow the code

1. **Start the warehouse.** `compose.demo.yaml` initializes the volumes and
   generates credentials once. PostgreSQL creates the database. The migration
   service sets up the tables and grants the loader its permissions.
2. **Read the games.** `demo/run.py` compresses `tests/fixtures/games.pgn`
   and checks the destination. Under `src/chess_lakehouse/optimized/`,
   `storage.py` writes shards of complete PGN records to Parquet.
3. **Validate and enrich.** `engines.py` uses Spark in local mode with two
   task threads. Python workers parse moves. Spark SQL derives ratings,
   game speed and the winning color in `records.py`.
4. **Publish and check.** `warehouse.py` loads staging tables and publishes
   facts, dimensions and rejects. The demo reads the saved JSON report and
   checks the game IDs, results and publication against PostgreSQL.

## Run the tests

```sh
docker compose -f compose.demo.yaml run --build --rm tests
```

The suite exercises parsing, recovery after interruptions, corrections to
historical data and agreement between Python, multiprocessing and Spark.
The database tests create temporary databases in the demo PostgreSQL instance.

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
