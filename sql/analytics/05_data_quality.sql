-- One row per current Spark publication. Compare actual rows with the run report.
-- Aggregate facts and rejects separately to avoid multiplying their counts.
WITH facts AS (
    SELECT f.source_month, f.run_id, COUNT(*) AS accepted,
           COUNT(*) FILTER (WHERE white_rating IS NULL OR black_rating IS NULL) AS missing_ratings,
           COUNT(*) FILTER (WHERE w.is_unknown OR b.is_unknown) AS unknown_player_games
    FROM warehouse_spark.fact_game f
    JOIN warehouse_spark.dim_player w ON w.player_sk = f.white_player_sk
    JOIN warehouse_spark.dim_player b ON b.player_sk = f.black_player_sk
    GROUP BY f.source_month, f.run_id
), reasons AS (
    SELECT source_month, run_id, reason, COUNT(*) AS occurrences
    FROM warehouse_spark.rejected_game
    GROUP BY source_month, run_id, reason
), rejects AS (
    SELECT source_month, run_id, SUM(occurrences)::bigint AS rejected,
           jsonb_object_agg(reason, occurrences) AS rejects_by_reason
    FROM reasons
    GROUP BY source_month, run_id
), totals AS (
    SELECT p.source_month, p.accepted_games AS published,
           COALESCE(f.accepted, 0) AS accepted,
           COALESCE(f.missing_ratings, 0) AS missing_ratings,
           COALESCE(f.unknown_player_games, 0) AS unknown_player_games,
           COALESCE(r.rejects_by_reason, jsonb_build_object()) AS rejects_by_reason,
           COALESCE(r.rejected, 0) AS rejected,
           (h.report->>'input_games')::bigint AS input_games,
           (h.report->>'duplicate_games')::bigint AS duplicates,
           (h.report->>'within_month_duplicates')::bigint AS within_month_duplicates,
           (h.report->>'cross_month_collisions')::bigint AS cross_month_collisions,
           (h.report->>'accepted_games')::bigint AS reported_accepted,
           (h.report->>'rejected_games')::bigint AS reported_rejected
    FROM control.month_publications AS p
    JOIN control.pipeline_runs AS h ON h.run_id = p.run_id
    LEFT JOIN facts AS f ON (f.source_month, f.run_id) = (p.source_month, p.run_id)
    LEFT JOIN rejects AS r ON (r.source_month, r.run_id) = (p.source_month, p.run_id)
    WHERE p.engine = 'spark'
)
SELECT source_month, input_games, accepted, rejected, duplicates, missing_ratings,
       ROUND(100.0 * duplicates / NULLIF(input_games, 0), 2) AS duplicate_pct,
       within_month_duplicates, cross_month_collisions, unknown_player_games, rejects_by_reason,
       ROUND(100.0 * rejected / NULLIF(input_games, 0), 2) AS reject_pct,
       COALESCE(accepted = published AND accepted = reported_accepted
                AND rejected = reported_rejected
                AND input_games = accepted + rejected + duplicates, FALSE) AS reconciled
FROM totals
ORDER BY source_month;
