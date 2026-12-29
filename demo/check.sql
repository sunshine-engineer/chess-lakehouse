\set ON_ERROR_STOP on
SELECT f.game_id, f.date_key, f.result, f.speed, f.move_count, f.average_rating
FROM warehouse_spark.fact_game f
ORDER BY f.game_id;

SELECT record_number, reason
FROM warehouse_spark.rejected_game
ORDER BY record_number;

SELECT p.engine, p.source_month, p.accepted_games, count(f.game_id) AS published
FROM control.month_publications p
LEFT JOIN warehouse_spark.fact_game f USING (source_month, run_id)
WHERE p.engine = 'spark'
GROUP BY p.engine, p.source_month, p.accepted_games;

SELECT run_id, status, report->>'duplicate_games' AS duplicates
FROM control.pipeline_runs
ORDER BY started_at;

DO $$
BEGIN
    IF (SELECT count(*) FROM warehouse_spark.fact_game) <> 2
       OR (SELECT count(*) FROM warehouse_spark.rejected_game) <> 2
       OR (SELECT count(*) FROM control.month_publications) <> 1
       OR (SELECT count(*) FROM control.schema_migrations) <> 2
       OR NOT EXISTS (
           SELECT 1 FROM control.month_publications p
           JOIN control.pipeline_runs r USING (run_id)
           WHERE r.status = 'complete' AND p.accepted_games = 2
             AND (SELECT count(*) FROM warehouse_spark.fact_game f
                  WHERE f.run_id = p.run_id) = 2
       )
    THEN
        RAISE EXCEPTION 'Check the publication and migration counts';
    END IF;
END $$;
