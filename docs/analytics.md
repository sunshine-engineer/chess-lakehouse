# Generate games and validate the warehouse

[Project overview](../README.md) · Run commands from the repository root.

- [Generate larger datasets](#generate-larger-datasets)
- [Compare three engines on the same 10,000 games](#compare-three-engines-on-the-same-10000-games)
- [Explore two months with SQL](#explore-two-months-with-sql)

## Generate larger datasets

Use the optional [generator](../demo/generate.py) to create compressed input
for processing experiments. The default Spark demo still uses five records.
From PowerShell, run the following once per dataset size.

```powershell
docker compose -f compose.demo.yaml run --build --rm generate --games 10000
docker compose -f compose.demo.yaml run --rm generate --games 100000
docker compose -f compose.demo.yaml run --rm generate --games 1000000
```

Look in `data/synthetic/games-1000000-seed-42/` for the January 2025 archive,
`manifest.json` (expected counts and checksum) and `metrics.json` (generation
and verification time and peak process memory). Existing datasets are preserved.
Add `--output /output/repeat` to generate a second copy for comparison.
On Linux, make sure the bind mount `data/synthetic` is writable by UID 10001.

Use `--months 2025-01 2025-02` to split the total across months. Set
`--skew 0.4` to give player zero a 40% chance of playing White.
`--duplicates 100 --invalid 20 --missing 200` sets the default counts per
10,000 records, rounded down separately for each month. Missing ratings are
accepted as null. Invalid ratings are rejected.

The generator builds 512 legal move sequences by default and reuses them
across games. It checks every record's identity and replays each distinct
movetext once. Repetition affects compression, so use these archives for
controlled comparisons and real games for questions about player behavior.

## Compare three engines on the same 10,000 games

Generate the 10K dataset above once with seed 42. If the folder already
exists, reuse it. In PowerShell, check the expected counts before running a job.

```powershell
$dataset = Get-Content data/synthetic/games-10000-seed-42/manifest.json -Raw | ConvertFrom-Json
$dataset.archives
```

Use the same project name for every command below. The separate `chess10k`
project keeps the five-game Spark publication out of this comparison. All
three engines read the same local archive, mounted read-only at `/input`.

```powershell
docker compose -p chess10k -f compose.demo.yaml run --build --rm benchmark process --engine python --games 10000 --seed 42
docker compose -p chess10k -f compose.demo.yaml run --rm benchmark process --engine python_mp --games 10000 --seed 42
docker compose -p chess10k -f compose.demo.yaml run --rm benchmark process --engine spark --games 10000 --seed 42
docker compose -p chess10k -f compose.demo.yaml run --rm benchmark compare --games 10000 --seed 42
```

Wait for each job to print `Verified` before starting the next. The default
generator settings give **9,880 accepted + 20 rejected + 100 duplicates**.
The 200 games with missing ratings are included in the accepted count.

The CLI [checks the manifest, size and checksum](../demo/datasets.py) before
processing and [verifies the published run, row identities and counts](../demo/validation.py) afterward.
Omit `--engine` to use Spark. For multi-month data, pass the total dataset size
and add the same `--month YYYY-MM` to all four commands.

The [comparison](../src/chess_lakehouse/optimized/comparison.py) checks the entire
published history of each engine. It compares game facts by business keys,
active dimensions and rejects in both directions. If you replace a month with
another dataset, rerun all three engines against the desired archive.

Read the timing table as a first observation. Spark startup and shutdown are
included. Input generation and shared framing are excluded. Repeated compatible
runs in the same group contribute to the median. To save the latest reports
before another comparison, run these commands from the same directory.

```powershell
New-Item -ItemType Directory -Force reports | Out-Null
docker compose -p chess10k -f compose.demo.yaml run --rm --no-deps -T --entrypoint cat benchmark /reports/comparison-v2.md | Set-Content -Encoding utf8 reports/comparison-10k.md
docker compose -p chess10k -f compose.demo.yaml run --rm --no-deps -T --entrypoint cat benchmark /reports/comparison-v2.json | Set-Content -Encoding utf8 reports/comparison-10k.json
```

Use `docker compose -p chess10k -f compose.demo.yaml down` to stop the lab
while keeping its database and reports.

## Explore two months with SQL

Use the January 10K archive from [the generator](#generate-larger-datasets).
These PowerShell commands create a separate analytics warehouse so loading
February for Spark leaves the three-engine comparison unchanged.

```powershell
docker compose -p chessanalytics -f compose.demo.yaml run --build --rm benchmark process --engine spark --games 10000 --seed 42
docker compose -p chessanalytics -f compose.demo.yaml run --build --rm generate --games 10000 --seed 43 --months 2025-02 --duplicates 200 --invalid 50
docker compose -p chessanalytics -f compose.demo.yaml run --rm benchmark process --engine spark --games 10000 --seed 43 --month 2025-02
```

Generate February only once. The last command can be repeated to test a reload.
Run each statement from the repository root and stop on the first failure.

```powershell
function Invoke-ChessQuery([string]$File) {
    Get-Content -LiteralPath $File -Raw -ErrorAction Stop |
        docker compose -p chessanalytics -f compose.demo.yaml exec -T postgres psql -X -v ON_ERROR_STOP=1 -U chess_demo_admin -d chess_synthetic_demo
    if ($LASTEXITCODE -ne 0) { throw "Query failed in $File" }
}
Invoke-ChessQuery sql/analytics/05_data_quality.sql
Invoke-ChessQuery sql/analytics/01_opening_performance.sql
Invoke-ChessQuery sql/analytics/02_rating_advantage.sql
Invoke-ChessQuery sql/analytics/03_time_control.sql
Invoke-ChessQuery sql/analytics/04_monthly_trends.sql
```

### Check your answers

These are expected counts for the specified synthetic inputs. The first three
checks come from counting the January PGN records directly after removing
repeats and invalid ratings. Use the January rows of each report.

| Query | Check |
| --- | --- |
| [Opening performance](../sql/analytics/01_opening_performance.sql) | English Opening has 910 White wins, 702 Black wins and 846 draws. White wins 37.02% of 2,458 games. |
| [Rating advantage](../sql/analytics/02_rating_advantage.sql) | The 1–99 point gap has 1,163 games. Favorites earn 576.5 points, or 49.57%. Exclude 11 ties in rating and 200 missing ratings from scoring. |
| [Time controls](../sql/analytics/03_time_control.sql) | The 300+2 clock has 1,969 games averaging 22.67 moves. Only 1,935 have both ratings. |
| [Monthly activity](../sql/analytics/04_monthly_trends.sql) | Count by play date across archives. January has no prior month in this exercise. February has 130 fewer games, a 1.32% decrease. |
| [Data quality](../sql/analytics/05_data_quality.sql) | Each current publication must reconcile with its run report and warehouse rows. Missing ratings are part of the accepted count. |

| Source month | Input | Accepted | Rejected | Duplicates | Missing ratings |
| --- | ---: | ---: | ---: | ---: | ---: |
| January 2025 | 10,000 | 9,880 | 20 | 100 | 200 |
| February 2025 | 10,000 | 9,750 | 50 | 200 | 200 |

Both inputs contain 10,000 records. The higher fault rates explain the entire
drop in accepted games. In these generated files every play date falls in the
source month. The [five-game demo](demo.md) shows why that can differ in practice.
