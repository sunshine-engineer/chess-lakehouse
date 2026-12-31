# Task 16 dependency upgrade

[Original audit](release-audit.md) · [Notices](../THIRD_PARTY_NOTICES.md) · [Current image inventory](image-inventory.csv) · [Maven metadata](maven-inventory.csv)

## Upgrade stages

1. **Build tools.** Pin pip 26.3.1, setuptools 84.2.1 and wheel 0.48.0 in [the build lock](../requirements-build.lock). The previous versions were 25.0.1, 80.9.0 and 0.45.1. Build the PySpark wheel with the pinned build environment. Check dependencies with `pip check` before removing installers.
2. **Spark.** Move from 3.5.7 to [3.5.10](https://spark.apache.org/releases/spark-release-3-5-10.html) and Py4J from 0.10.9.7 to 0.10.9.9. Retain Python 3.12 and Java 17. The [History Server advisory](https://github.com/advisories/GHSA-9437-39hj-3c93) no longer appears in either the Python or Java results.
3. **Images.** Refresh the [Python Bookworm base](../demo/Dockerfile) and pin [PostgreSQL 16.16 on Trixie](../compose.demo.yaml) by digest. The old database image resolved to 16.15. Keep the same database major and Debian family. The [PostgreSQL advisory register](https://www.postgresql.org/support/security/16/) lists the patch-level fixes.
4. **Final image contents.** The first build still reported three Python matches against setuptools 70.3.0 in pip's vendor manifest. Remove pip and its bootstrap copy from the final filesystems. Keep pytest and its dependencies in the test target only. Both targets run as UID 10001 and include the project license and third-party notices. Change locks and rebuild to add packages.

## Before and after

Scanned both sets of local Linux amd64 images with Trivy 0.69.3 and the same offline vulnerability and Java indexes. The vulnerability database was dated 2026-12-30. Each cell counts distinct advisory IDs in that component class. Results for the runner and tests were identical. Do not add rows because IDs can overlap.

| Installed component | All before → after | Critical before → after | High before → after |
|---|---:|---:|---:|
| Runner or tests, Python | 11 → 0 | 0 → 0 | 2 → 0 |
| Runner or tests, Java | 139 → 137 | 5 → 5 | 62 → 61 |
| Runner or tests, Debian | 318 → 302 | 3 → 3 | 47 → 40 |
| PostgreSQL, Debian | 325 → 206 | 4 → 1 | 63 → 26 |
| PostgreSQL, Go helper | 67 → 66 | 1 → 1 | 29 → 29 |

No new IDs appeared in any row in the final comparison. The scans inspected the installed filesystems. They exclude builder stages, deleted files in lower image layers, mounted data, CI hosts and proof of runtime reachability. A scan of a later rebuild can differ because APT repositories, Python artifacts and advisory feeds change.

| Image | Baseline ID prefix | Candidate ID prefix |
|---|---|---|
| Demo | `5b83c39160d2` | `f70d38f954fd` |
| Tests | `ba49434937fe` | `c355b6b243e3` |
| PostgreSQL | `e17e86066e5e` | `8c56a5f8982c` |

The Py4J Python package is 0.10.9.9, within PySpark's supported range.
Spark's upstream Java distribution still bundles `py4j-0.10.9.7.jar`.
Both versions are recorded separately in the package and image inventories.

## Upgrade validation

- A disposable PostgreSQL 16.15 volume retained both games and their original run ID when opened by 16.16. Reprocessing with Spark 3.5.10 preserved one active publication. History Server listed completed jobs from both Spark versions.
- The final runner exposed exactly the nine runtime packages. The test image added the five test packages. Both matched the lock files. The runner used UID 10001 and had no importable pip, ensurepip, setuptools, wheel or pytest.
- All 80 Docker tests, four host scheduler tests and both Ruff checks passed. The 10K seed-42 comparison passed all 22 checks across Python, multiprocessing and Spark. Each engine reported 9,880 accepted games, 20 rejects and 100 duplicates.
- Three recovery tests passed again with the larger 10K input. On fresh volumes, two demo runs left one active publication with two games. History Server listed both completed Spark 3.5.10 jobs.

## Remaining review

- The Java matches include Netty, Avro, Derby, ZooKeeper and Jackson. Review actual loaded components, including shaded dependencies, before deciding on a larger Spark migration. The upgrade keeps the upstream Spark distribution intact.
- The runner retains critical Debian matches for GLib, SQLite and zlib. PostgreSQL retains libxml2 and a Go standard library match in gosu. Check upstream package status and refreshed images before redistribution. A severity label alone does not establish that a demo operation is exploitable.
- Keep the viewer on localhost and restrict event logs to trusted inputs. Recheck component licenses for binary distribution. Verify a fresh clone before tagging. The project is still intended for local synthetic data.

## Repeat the checks

Run from the repository root with Docker Compose and Trivy installed. Capture the original image IDs before rebuilding. Use the same scanner and database snapshot for both sides of a comparison. The following commands use a new project name so existing volumes stay separate.

```sh
docker compose -p chess-audit -f compose.demo.yaml build spark-demo tests
docker compose -p chess-audit -f compose.demo.yaml run --rm spark-demo
docker compose -p chess-audit -f compose.demo.yaml run --rm tests
docker compose -p chess-audit -f compose.demo.yaml images
trivy image --scanners vuln chess-audit-spark-demo
trivy image --scanners vuln chess-audit-tests
docker compose -p chess-audit -f compose.demo.yaml down
```

Scan the PostgreSQL image shown by Compose as well. Use the [10K recovery procedure](reliability.md#spark-recovery-and-idempotency) and [engine comparison](analytics.md#compare-three-engines-on-the-same-10000-games) for broader validation. Back up valuable databases before upgrading. The volume test here used disposable synthetic data.
