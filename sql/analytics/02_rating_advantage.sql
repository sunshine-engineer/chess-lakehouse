-- One row per archive month and absolute rating gap.
-- Only unequal, known ratings have a favorite. Draws earn half a point.
WITH games AS (
    SELECT source_month,
           CASE WHEN rating_difference IS NULL THEN 'Missing rating'
                WHEN rating_difference = 0 THEN 'Equal'
                WHEN ABS(rating_difference) < 100 THEN '001-099'
                WHEN ABS(rating_difference) < 300 THEN '100-299'
                ELSE '300+' END AS gap,
           CASE WHEN rating_difference IS NULL OR rating_difference = 0 THEN NULL
                WHEN result = '1/2-1/2' THEN 0.5
                WHEN rating_difference > 0 AND result = '1-0' THEN 1
                WHEN rating_difference < 0 AND result = '0-1' THEN 1
                ELSE 0 END AS favorite_points
    FROM warehouse_spark.fact_game
)
SELECT source_month, gap, COUNT(*) AS games,
       COUNT(favorite_points) AS scored_games,
       ROUND(100 * AVG(favorite_points), 2) AS favorite_score_pct
FROM games
GROUP BY source_month, gap
ORDER BY source_month, gap;
