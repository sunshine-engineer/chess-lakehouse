-- One row per play month across archives. Dates are required on published facts.
-- Use the immediately preceding calendar month. Missing or zero baselines give NULL growth.
WITH activity AS (
    SELECT DATE_TRUNC('month', date_key)::date AS play_month, COUNT(*) AS games
    FROM warehouse_spark.fact_game
    GROUP BY 1
)
SELECT a.play_month, a.games, p.games AS previous_games,
       a.games - p.games AS change_games,
       ROUND(100.0 * (a.games - p.games) / NULLIF(p.games, 0), 2) AS change_pct
FROM activity AS a
LEFT JOIN activity AS p ON p.play_month = a.play_month - INTERVAL '1 month'
ORDER BY a.play_month;
