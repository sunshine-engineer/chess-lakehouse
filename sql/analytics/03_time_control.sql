-- One row per month and clock. Keep 'unknown' as its own clock.
-- Every game contributes moves. Only games with both ratings contribute a rating.
SELECT f.source_month, t.speed, t.control_code, COUNT(*) AS games,
       ROUND(AVG(f.move_count), 2) AS avg_moves,
       COUNT(f.average_rating) AS rated_games,
       ROUND(AVG(f.average_rating::numeric), 2) AS avg_rating
FROM warehouse_spark.fact_game AS f
JOIN warehouse_spark.dim_time_control AS t USING (time_control_sk)
GROUP BY f.source_month, t.speed, t.control_code
ORDER BY f.source_month, t.speed, t.control_code;
