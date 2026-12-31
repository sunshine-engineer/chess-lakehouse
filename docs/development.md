# Development and security checks

[Project overview](../README.md) · Run commands from the repository root.

- [Run the tests](#run-the-tests)
- [Lint and format Python](#lint-and-format-python)
- [Dependency and image security](#dependency-and-image-security)

## Run the tests

```sh
docker compose -f compose.demo.yaml run --build --rm tests
```

The suite exercises parsing, recovery after interruptions, corrections to
historical data and agreement between Python, multiprocessing and Spark.
The database tests create temporary databases in the demo PostgreSQL instance.

The [dependency upgrade](dependency-upgrade.md) passed 80 Docker tests,
four host tests and 22 comparison checks on the seed-42 10K archive. The
final filesystem scans found zero Python package advisory IDs, down from 11.
Java and operating system findings remain open.

Run the [benchmark scheduler](../benchmark.py) checks on the host with Python.
The unit tests need no dataset. Before the dry run, [generate the 10K
dataset](analytics.md#generate-larger-datasets) with the default seed of 42. The dry run
reads its manifest and prints the planned commands without launching any jobs.

```sh
python -m unittest discover -s tests -p test_benchmark.py
python benchmark.py --games 10000 --seed 42 --trials 3 --dry-run
```

## Lint and format Python

Run these commands from the repository root with Python 3.12. Ruff is a
development dependency. Running the Docker demo requires no host Python setup.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

On Linux or macOS, use `python3` to create the environment and run
`.venv/bin/python` and `.venv/bin/ruff` instead of the Windows executables.

The [Ruff configuration](../ruff.toml) targets Python 3.12 and uses a 100-character
formatting width. Lint checks cover import order, unused names, undefined
names and common Python style errors. Both checks leave source files unchanged.
To apply safe fixes and format files, run the following and review the diff.

```powershell
.\.venv\Scripts\ruff.exe check --fix .
.\.venv\Scripts\ruff.exe format .
git diff
```

Rerun both checks after editing. On pushes and pull requests, the
[GitHub Actions workflow](../.github/workflows/spark-demo.yml) installs the
[pinned Ruff version](../requirements-dev.txt) and reports lint and formatting
separately. Both must pass before that workflow starts regression tests.

## Dependency and image security

**Release scope: source for local use with trusted synthetic data.**
The [2026-12-31 working-tree audit](release-audit.md#source-review-on-2026-12-31)
found no credential leaks in the source snapshot or reachable Git history.
The default Trivy gate passed with zero new blockers and 203 existing
exceptions, including 18 critical package matches. The audit excludes
the optional Spark 4 build from the default gate. Verify the final commit
from a clean clone and rerun CI before publication.

Do not distribute prebuilt images or expose the demo as a shared service
without a separate review. Keep database credentials, Docker volumes,
raw scan artifacts and Spark event logs private. The license and notices
are included in both default application images.

The [critical vulnerability review](critical-risk-review.md) covers
10 distinct CVEs across 18 image matches. The first priority is restricting
SQL access. PostgreSQL links an affected XML library even though the demo
does not process XML. Keep the database private, use trusted input and
event logs, and reassess before sharing the service or distributing images.
The review includes JVM observations from the fixture, 10K run and viewer,
plus upgrade criteria for each finding.

The independent [Trivy security gate](../.github/workflows/security.yml) runs on
pushes, pull requests, manual dispatch and Mondays at 04:23 UTC. The weekly
run catches newly published advisories even when the code has not changed.
The job checks all four Python dependency files and the demo, tests and
PostgreSQL images. It needs no repository secrets.

| Finding | CI result |
|---|---|
| High or critical in Python pins or installed Python packages | Fail, even without a fix |
| Critical in other image packages | Fail unless the exact finding is in the baseline |
| High in other image packages with a published fix | Fail unless the exact finding is in the baseline |
| Other severities or high without a fix outside Python | Report for review |
| Scanner error, missing package inventory or skipped Python pin | Fail |

Run from the repository root with Python 3.12 and Docker Compose v2.

```sh
python -m unittest discover -s scripts -p test_security_scan.py
python scripts/security_scan.py
```

The [scanner](../scripts/security_scan.py) refreshes the advisory databases,
pulls PostgreSQL and builds the two application images under the
`chesssecurity` project. It streams image archives to a digest-pinned Trivy
container with networking disabled during analysis. The first run needs
space for the vulnerability and Java databases. Use `--offline` only to
recheck already built images with cached data. Rebuild after edits.

Read `reports/security/summary.md` and the four JSON reports locally.
GitHub Actions displays the summary and retains the `trivy-reports`
artifact for 14 days. Counts represent distinct package and advisory matches
per target. The [upgrade report](dependency-upgrade.md) counts distinct
advisory IDs, which can affect multiple packages.

The [image baseline](../security/image-baseline.csv) records existing debt,
including critical findings. A pass means the thresholds were met. It does
not establish that the images are safe to deploy. Each exception matches
the image scope, component type, package, installed version, advisory,
severity and fix availability. Review blockers against the upstream advisory,
upgrade or remove affected packages and rescan. Remove resolved entries
listed in the summary. Document any new exception with its rationale,
owner and review date in the pull request. CI never rewrites the baseline.

To enforce the result before merging, make **Trivy security gate** a
required status check in the repository's branch rules after the first run.
