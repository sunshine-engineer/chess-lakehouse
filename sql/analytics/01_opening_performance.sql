-- One row per archive month and opening family. Draws count in the denominator.
-- Keep games with missing opening metadata in an explicit group.
SELECT f.source_month, COALESCE(o.family, 'Unknown') AS opening,
       COUNT(*) AS games,
       COUNT(*) FILTER (WHERE f.result = '1-0') AS white_wins,
       COUNT(*) FILTER (WHERE f.result = '0-1') AS black_wins,
       COUNT(*) FILTER (WHERE f.result = '1/2-1/2') AS draws,
       ROUND(100.0 * COUNT(*) FILTER (WHERE f.result = '1-0') / COUNT(*), 2) AS white_win_pct
FROM warehouse_spark.fact_game AS f
JOIN warehouse_spark.dim_opening AS o USING (opening_sk)
GROUP BY f.source_month, COALESCE(o.family, 'Unknown')
ORDER BY f.source_month, games DESC, opening;
