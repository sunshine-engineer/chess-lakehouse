# Spark 4.3.0 migration lab

Use PowerShell from the repository root, Python 3.12 and Docker Compose
with [`!override` support](https://docs.docker.com/reference/compose-file/merge/).
The [overlay](../../compose.spark4.yaml) selects a separate [lock](requirements.lock).
Only PySpark changes. Both runners used Python 3.12.16, Py4J 0.10.9.9,
OpenJDK 17.0.21.1 and the same PostgreSQL 16.16 image.
See the [Spark release notes](https://spark.apache.org/releases/spark-release-4-3-0.html).

## Try the candidate

Use a new project name for each version. Reusing a project shares database,
loader credentials, event logs and checkpoints across runs.

```powershell
$lab = @('-p','chess4trial','-f','compose.demo.yaml','-f','compose.spark4.yaml')
docker compose @lab run --build --rm spark-demo
docker compose @lab run --rm spark-demo
Get-Content demo/check.sql | docker compose @lab exec -T postgres psql -X -v ON_ERROR_STOP=1 -U chess_demo_admin -d chess_synthetic_demo
docker compose @lab up --build -d history
```

Visit <http://127.0.0.1:18084>. The default viewer remains on 18080.
The smoke test confirmed migrations 1 and 2, two completed publications,
two accepted games, two rejects and one duplicate per run. The viewer API
listed both Spark 4.3.0 applications.

## Run regression checks

```powershell
foreach ($major in 3,4) {
    $dc = @('-p',"chesscheck${major}x",'-f','compose.demo.yaml')
    if ($major -eq 4) { $dc += @('-f','compose.spark4.yaml') }
    docker compose @dc run --build --rm tests
    if ($LASTEXITCODE) { throw "Spark $major regression failed" }
    docker compose @dc run --rm -e CHESS_RECOVERY_10K=1 -e "PYTEST_ADDOPTS=-k test_v2_spark_recovery" tests
    if ($LASTEXITCODE) { throw "Spark $major recovery failed" }
    docker compose @dc --profile tests down
}
docker compose @lab --profile history down
```

The second invocation selects three existing tests. The end-to-end recovery
case uses the 10K archive and exercises interruption, resume and publication.
Test suite durations include concurrent activity and are unsuitable for timing comparisons.

## Compare vulnerabilities

See the [runtime risk review](risk-review.md) and [50 blocked matches](blocked.csv)
for the affected features, package versions and remediation priorities.

Run the [normal security workflow](../../docs/development.md#dependency-and-image-security)
once to populate both Trivy databases. Then run `python -m experiments.spark4.scan`
without another cache refresh. The script builds dedicated `chesslab3x` and
`chesslab4x` images and writes four JSON reports and a findings CSV under
`reports/spark-scans-*/`. It reports policy differences without failing on
blocked matches. CI continues to enforce the default build.

Trivy 0.69.3 used the same offline cache (vulnerability DB updated
2026-12-30 07:18 UTC) for each root filesystem. The benchmark service uses
the demo target. Runtime and test findings matched within each version.
Counts below are unique advisory IDs per ecosystem per image.

| Inventory | 3.5.10 | 4.3.0 |
|---|---:|---:|
| JVM critical / high / medium / low | 5 / 61 / 63 / 8 | 2 / 33 / 44 / 1 |
| JVM total | 137 | 80 |
| Debian total (critical) | 302 (3) | 302 (3) |
| Installed Python advisories | 0 | 0 |
| Top-level PySpark JAR files | 252 | 279 |
| Runtime image size, decimal GB | 1.47 | 1.77 |

The [JVM inventory](jvm.csv) shows 71 IDs dropping out and 14 appearing.
The critical Avro, ZooKeeper and legacy Jackson matches dropped out.
Netty handler 4.2.13.Final (CVE-2026-75595) and Derby 10.16.1.1
(CVE-2022-46337) still matched. Package metadata alone cannot establish
reachability. Recheck bundled and shaded versions before accepting risk.

Applying the [existing evaluator](../../scripts/security_scan.py) produced
zero blocked keys on 3.5.10 and 50 per 4.3.0 image across 33 advisory IDs.
The baseline includes exact package versions, so previously seen IDs can
block a different build. Keep the baseline intact. Prioritize the two critical
matches, then review the remaining blocked versions against upstream fixes.
Repeat the full image and pin workflow before promotion. This differential
scan excludes the unchanged PostgreSQL image and separate requirements scan.

## Reproduce the 10K comparison

Generate the archive once if absent. Finish other jobs before measuring.

```powershell
docker compose -f compose.demo.yaml run --build --rm generate --games 10000
python -m experiments.spark4.compare
```

The [driver](compare.py) uses fresh Compose projects and read-only input.
It prepares January 2025 seed 42 once per version, runs both Python engines
as references and starts each Spark trial in a new container. Both runners
use two CPUs, 3 GiB, local[2] and the same pipeline settings. Trial zero
warms caches. Measured rounds start with Spark 3, 4, 4 and 3 respectively.
Each trial checks 22 comparisons against the Python engines and hashes
six warehouse result sets and five SQL reports across versions outside
the timer. The driver stops the stacks and retains volumes. Local results
appear in `reports/chesspair*/`. Only compare complete ten-row runs.

### Measured results

The [recorded trials](trials.csv) share one archive checksum and one
combined result digest. Each version passed 80 standard tests and all three
recovery reruns. Medians exclude trial zero.

| Metric | 3.5.10 | 4.3.0 |
|---|---:|---:|
| Processing range, seconds | 21.66–22.48 | 24.60–25.75 |
| Processing median, seconds | 22.06 | 25.14 |
| Compose process command, seconds | 24.11 | 27.05 |
| Spark startup, seconds | 2.59 | 5.39 |
| Transform excluding startup, seconds | 18.20 | 18.83 |
| Load / publish, seconds | 0.22 / 0.89 | 0.24 / 0.90 |
| Runner CPU seconds | 39.66 | 44.68 |
| Runner peak MiB | 783 | 868 |

Startup increased by 2.80 seconds against a 3.08-second processing gap.
Phase medians are independent. The CSV's parse time already includes startup
and transformation. Wall time includes Compose overhead and validation.
The CSV measures runner resources separately from PostgreSQL. These short
local jobs cannot predict sustained throughput on a warm cluster.

## Startup at scale

This historical follow-up used the same January seed and resource caps at both sizes.
The commands below preserve the earlier planner workaround. For new runs
omit `--avoid-nested-loops` on both commands and use the
[updated duplicate check](../../docs/reliability.md#million-game-duplicate-validation).
Generate any missing datasets using the [generator](../../docs/analytics.md#generate-larger-datasets).
Run sequentially from the repository root.

```powershell
python -m experiments.spark4.compare --games 1000000 --spark-only --avoid-nested-loops
python -m experiments.spark4.compare --games 10000 --spark-only --avoid-nested-loops
```

| Median of four measured runs | 10K · 3.5.10 | 10K · 4.3.0 | 1M · 3.5.10 | 1M · 4.3.0 |
|---|---:|---:|---:|---:|
| Processing seconds | 81.52 | 94.95 | 1,160.84 | 1,207.00 |
| Spark session startup seconds | 10.13 | 19.07 | 5.00 | 10.89 |
| Startup share | 12.32% | 20.07% | 0.46% | 0.85% |
| Transform excluding startup, seconds | 66.31 | 70.27 | 922.03 | 1,020.60 |
| Load seconds | 0.95 | 1.02 | 23.72 | 25.49 |
| Publish seconds | 4.28 | 4.32 | 195.03 | 150.66 |
| Runner peak MiB | 688 | 792 | 1,232 | 1,547 |

The [10K](scale-10k.csv) and [1M](scale-1m.csv) records include excluded
warm-ups. Compute startup share per run before taking the median.
Processing includes publication and excludes Docker launch and post-run
checks. Spark-only mode skips the Python baselines. Each run validated
the manifest and matched the same six warehouse and five analytical
digests within its size. The driver streams sorted JSON rows from PostgreSQL
to bound client memory. Digest encoding differs from the original 10K study.

**Database control.** The first 1M warm-up stalled for over 17 minutes in
the duplicate conflict check and was cancelled before publication. A separate
plan check reproduced a nested loop scanning the accepted table. Discouraging
nested loops produced a 5.2-second hash join. Both sizes used
`PGOPTIONS=-c enable_nestloop=off` for benchmark process and verification
sessions. This affects other joins too. A subsequent 1M verification with
Spark 3.5.10 used the default planner. The paired timings above predate that fix.

**Interpretation.** Spark 3 finished first in three of four 1M pairs.
Spark 4 ranged from 1,054 to 1,596 seconds and Spark 3 from 962 to 1,477.
Preparation and runs of an earlier 10K comparison overlapped the final
1M publication. The table uses a fresh sequential 10K rerun. Excluding the
last 1M pair gives startup shares of 0.36% and 0.87% respectively for Spark
3 and 4. Host speed varied substantially between suites, including versus
the original 10K study. The evidence supports a smaller startup fraction.
It cannot isolate a version speed advantage or establish that more data
makes initialization faster.
