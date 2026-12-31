# Troubleshooting the Docker demo

Run commands from the repository root. If you used a project override, add the same `-p NAME` after `docker compose` throughout. Each project has separate volumes. Keep the failed run ID and terminal output. A one-off container started with `--rm` disappears on exit.

## Check startup

```sh
docker compose -f compose.demo.yaml ps -a
docker compose -f compose.demo.yaml logs --tail 50 init-volume postgres migrate
```

The initializer and migration service should exit successfully. PostgreSQL should remain healthy. If a prerequisite failed, inspect its first error before retrying the [quick start](../README.md#run-the-demo). Avoid `down -v` during diagnosis because it removes named volumes.

## Find the latest Spark run

[Open psql](../README.md#explore-the-two-games) and run the following query.

```sql
SELECT r.run_id, r.source_month, r.status, r.heartbeat_at, r.error,
       (SELECT count(*) FROM control.run_shards s
        WHERE s.run_id = r.run_id) AS loaded_shards,
       EXISTS (SELECT 1 FROM control.month_publications p
               WHERE p.run_id = r.run_id) AS currently_published
FROM control.pipeline_runs r
WHERE r.engine = 'spark'
ORDER BY r.started_at DESC
LIMIT 5;
```

A completed run can show false after a newer publication replaces it. If the latest attempt failed, check the previous publication before assuming readers lost data.

| Symptom | Next action |
|---|---|
| No run row | Check initialization, migration and archive selection. For generated data, confirm the requested size, seed, month and manifest match the [generator output](../README.md#generate-larger-datasets). |
| Running with an old heartbeat | Check active containers and PostgreSQL locks. A killed driver can leave a running row. Confirm there is no live writer before recovery. |
| Reject ratio or duplicate conflict | Inspect the run error and original input against the [quality policy](../README.md#duplicate-and-data-quality-policy). A rolled-back publication leaves the previously published rejects for the same archive intact. |
| Resume refuses configuration or code | Restore the original environment and input or start a fresh run. The demo command creates a new ID. Explicit resume uses the [workflow API](../README.md#spark-recovery-and-idempotency). |
| Checkpoint checksum or marker failure | Restore verified files or start fresh. Creating a marker manually cannot validate Parquet contents. |
| Report file missing after commit | Check the database report below. Replaying solely to recreate a file would replace the publication. |
| No jobs visible | Check the [History Server](../README.md#inspect-completed-spark-jobs) project and event volume. A retry reusing all transformed shards can skip Spark entirely. |

```sql
SELECT p.source_month, p.run_id, p.accepted_games,
       r.report->>'rejected_games' AS rejected,
       r.report->>'duplicate_games' AS duplicates
FROM control.month_publications p
JOIN control.pipeline_runs r USING (run_id)
WHERE p.engine = 'spark'
ORDER BY p.source_month DESC;
```

For the five-record fixture expect two accepted, two rejected and one duplicate. See the [dictionary](data-dictionary.md) for the difference between a committed shard and a published month.
