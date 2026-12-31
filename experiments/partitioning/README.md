# Reproduce the 10K output experiment

Start in the repository root with Docker Compose, PowerShell and the
[seed-42 archive](../../docs/analytics.md#generate-larger-datasets). Use fresh project
names. The two projects need separate volumes because the framing cache key
does not distinguish the experimental layout from the normal one.

```powershell
$lab = "layout-" + [guid]::NewGuid().ToString("N").Substring(0,8)
$compose = "compose.demo.yaml"
foreach ($layout in "balanced","skewed") {
    docker compose -p "$lab-$layout" -f $compose run --build --rm benchmark prepare --games 10000 --seed 42
    if ($LASTEXITCODE) { throw "Preparation failed" }
}
Get-Content -Raw experiments/partitioning/skew.py |
    docker compose -p "$lab-skewed" -f $compose run --rm --no-deps -T --entrypoint python benchmark -
if ($LASTEXITCODE) { throw "Reshaping failed" }
```

The balanced project uses the default byte-sized shards. The skewed project
keeps each pair's records in order and moves the split point to 90%. Expect
1,825 and 203 records in the first pair. The generator's player skew setting
does not control these splits.

Use the same runner image in both projects. Run the two warm-ups first,
then follow the sequence in [trials.csv](trials.csv). Keep the History Server
off until all timed jobs finish.

```powershell
$override = "reports/$lab.yaml"
New-Item -ItemType Directory -Force reports | Out-Null
"services:`n  benchmark:`n    image: $lab-balanced-benchmark" | Set-Content -Encoding ascii $override
$image = docker image inspect --format '{{.Id}}' "$lab-balanced-benchmark"
if ($LASTEXITCODE) { throw "Runner image unavailable" }
function Invoke-LayoutTrial($layout, $partitions) {
    docker compose -p "$lab-$layout" -f $compose -f $override run --rm --no-deps -T `
        -e "CHESS_IMAGE_ID=$image" benchmark process --engine spark --games 10000 --seed 42 `
        --input-partitions keep --batch-width 2 --output-partitions $partitions
    if ($LASTEXITCODE) { throw "Trial failed" }
}
Invoke-LayoutTrial balanced 2
Invoke-LayoutTrial skewed 2
Import-Csv experiments/partitioning/trials.csv | ForEach-Object {
    Invoke-LayoutTrial $_.layout $_.partitions
}
```

## Reading the evidence

The CLI checks counts and published record identities. For this experiment,
after every publication we also compared counts and SHA-256 digests of sorted
JSON rows for the [six warehouse queries](../../src/chess_lakehouse/optimized/comparison.py)
and [five analytical queries](../../sql/analytics/) with the earlier 10K
reference. These checks run outside the processing timer.

Use the [History Server](../../docs/spark.md#inspect-completed-spark-jobs) for
one project at a time. Match new runs by the pipeline ID in each application
name. The IDs in the CSV belong to the original measurements.

- Processing includes startup through publication SQL. Wall time also includes
  Docker launch, verification and removal. CPU and peak memory describe the client.
- A writer stage has at least one task with output records. Count **all**
  tasks in that stage, including those writing zero rows. Writer time sums
  submission-to-completion durations across five sequential write stages.
- Task median and maximum include empty writer tasks. A low median can mean
  most tasks did no writing. Shuffle and spill columns are bytes across all
  stages. File sizes count only the final Parquet files in the run's silver directory.

Stop both projects after inspection. Named volumes persist.

```powershell
foreach ($layout in "balanced","skewed") {
    docker compose -p "$lab-$layout" -f $compose --profile history down
}
```
