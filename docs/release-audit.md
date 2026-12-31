# Public release audit

## Source review on 2026-12-31

**Hold publication until the candidate passes Stage 4.** The initial
review covered the local working tree based on `c0cbb83`. That original
commit alone lacks required modules. No remote was configured and the
staging area was empty during that review. See the [candidate checkpoint](../TODO.md#stage-3--audit-the-source-release-16)
for the subsequent review. The intended deliverable is source for a trusted local
demo. Keep shared deployment and binary redistribution on hold.

### File and credential review

- `git ls-files --cached --others --exclude-standard` identified 90 files,
  including 34 tracked (27 modified) and 56 untracked. Required untracked
  files include the license, notices, security workflow and baseline, bootstrap
  and checksum modules, dependency locks, analytics, tests and benchmark evidence.
  Review the final staged list and diff before committing. Both author and
  committer addresses on the existing commit used a noreply address.
- Gitleaks 8.24.3 scanned all reachable Git history and a separate copy of
  the 90 source candidates with redaction enabled. Neither scan reported
  a leak. A broader directory scan flagged eight matches, all copies of the
  Python base image's public `GPG_KEY` fingerprint in four ignored Trivy
  JSON reports. Verified against the pinned base image. No suppression added.
  Scanners cannot prove absence of secrets. Named volumes and compressed
  payload contents are outside the source scan.
- Keep [generated data, local reports and caches](../.gitignore) excluded.
  Local reports include one-off Python, YAML and SQL helpers. Keep the
  reviewed experiment summaries and synthetic fixture. No vendored image,
  JAR, wheel, raw game archive, database dump, local user path or private
  key was identified in the candidate. No local artifacts were deleted.
- [Bootstrap](../demo/bootstrap.py) generates random passwords in named
  volumes with mode 0600. Keep Docker access and those volumes private.
  The root initialization service prepares volumes. Both application images
  default to UID 10001. PostgreSQL has no published host port. History Server
  reads event logs from a read-only mount and publishes on loopback.
  Anyone with local access to the viewer may see job metadata.

### Default security gate

The [scanner](../scripts/security_scan.py) ran in its normal update mode
with a separate local report directory. Trivy 0.69.3 used the vulnerability
DB dated 2026-12-30 07:18 UTC and Java DB dated 2026-12-30 01:03 UTC.
The run passed with all 203 baseline entries present. The baseline was
unchanged. Counts are package matches per scope, including repeated CVEs.

| Scope | Matches | Existing exceptions | Critical matches | New blockers |
|---|---:|---:|---:|---:|
| 18 unique default Python pins | 0 | 0 | 0 | 0 |
| Demo | 712 | 86 | 8 | 0 |
| Tests | 712 | 86 | 8 | 0 |
| PostgreSQL | 531 | 31 | 2 | 0 |

**Risk owner and next review.** The repository maintainer should review
the [10 distinct critical CVEs](critical-risk-review.md) before publication,
at the next scheduled scan on 2027-01-04 UTC and weekly thereafter. Recheck
immediately on image, dependency or exposure changes. Restrict SQL access,
use trusted synthetic files and event logs, and remove baseline rows when
verified fixes land. No new exceptions were approved. The [Spark 4
assessment](../experiments/spark4/risk-review.md) is separate from this gate.

Both workflows request read-only repository contents, pin external
actions by commit and disable checkout credential persistence in every
job. Avoid sensitive build inputs because the
security workflow uploads image reports for 14 days. Verify both workflows
on GitHub. Review [GitHub Actions security guidance](https://docs.github.com/en/actions/reference/security/secure-use)
before adding write permissions or secrets. Python pins lack artifact hashes
and APT packages can change across rebuilds. Scan the actual candidate again.

### Licensing and inventory

The [source grant](../README.md#license-and-data-provenance) and
[GPL text](../LICENSE) cover the original code. Both application images
contained byte-identical project license and [third-party notices](../THIRD_PARTY_NOTICES.md)
files. Installed Python package versions matched the pins. The [image
inventory](image-inventory.csv) matched 130 Debian packages in each runner,
145 in PostgreSQL, 252 Spark JARs, 18 Arrow library names and 14 Psycopg
native library names. All 346 [embedded Maven records](maven-inventory.csv)
matched the demo JAR metadata. The source fixture digest below was rechecked.

These inventories establish component presence. They do not establish
permission to redistribute every binary. Before shipping images, reconcile
all bundled license and NOTICE files, corresponding source and applicable
replacement or relinking obligations. See [GPLv3 sections 4–6](https://spdx.org/licenses/GPL-3.0-or-later.html)
and [LGPLv3 section 4](https://spdx.org/licenses/LGPL-3.0-only.html).
The compatibility package `python-chess` appears redundant alongside the
direct `chess` pin. Evaluate removal in a separately tested dependency change.

## Historical audit before dependency upgrades

This is the historical baseline. See the [upgrade and rescan report](dependency-upgrade.md)
for the current versions, image inventories, validation and unresolved issues.
Links to repository files open their current versions.

**Hold the release candidate.** The owner selected [GPL-3.0-or-later](../README.md#license-and-data-provenance) for original code. The working tree contains required modules missing from commit `c0cbb83`. Review dependency updates and verify the final candidate from a fresh clone before publishing. Review image redistribution separately.

## Scope and identity

Local snapshot, 2026-12-30, Linux amd64. The [Dockerfile](../demo/Dockerfile) pins the Python base by digest. [Compose](../compose.demo.yaml) builds the runner for initialization, migration, generation, the demo, benchmarking and history. Tests use the derived tests target. No public application image is required.

| Component | Observed build or image ID prefix | Reproducibility gap |
|---|---|---|
| Python 3.12 slim Bookworm | Base digest `e697c8189730`, CPython 3.12.16 | Apt resolves Java and system packages at build time. |
| Runner | `5b83c39160d2`, OpenJDK 17.0.21.1, Spark 3.5.7 | 16 pins without wheel hashes. The base supplies pip. |
| Tests | `ba49434937fe` | Same installed Python and Debian package versions as runner. |
| PostgreSQL | `postgres:16`, local digest `e17e86066e5e`, server 16.15 | Mutable tag. Record and test an updated digest before pinning it. |
| CI | SHA-pinned checkout and Ruff 0.14.10 | Hosted Ubuntu image, Python and Docker versions may change. |

[Python package licenses](../THIRD_PARTY_NOTICES.md) and [component inventory](image-inventory.csv) cover 130 Debian packages shared by runner and tests, 142 in PostgreSQL, 252 runner Spark JARs, and 32 shared-library filenames from Arrow and Psycopg wheels. Filenames can include aliases. Only 123 JARs had a license, copying or notice path directly under the checked META-INF prefixes. Inspect the Spark distribution and upstream artifacts for the rest. A missing path does not establish a missing license.

## Known advisories and action

Checked PyPI version-specific metadata for the 16 locked packages, inherited pip and development Ruff. Four packages returned advisories. Counts below collapse aliases. Installed package compatibility passed `pip check`. That check does not assess vulnerabilities.

| Priority | Finding | Action before release |
|---|---|---|
| Viewer | [CVE-2026-32773](https://github.com/advisories/GHSA-9437-39hj-3c93) affects PySpark 3.5.7. Untrusted application names can trigger stored cross-site scripting in History Server. | Keep the optional viewer off for untrusted logs. Test a supported patched release with this fix, introduced on the 3.5 line in 3.5.8. Loopback binding limits remote access but cannot sanitize event logs. |
| Database | The inspected 16.15 image predates [security fixes in 16.16](https://www.postgresql.org/support/security/16/). | Refresh to a supported patched 16.x image, verify the actual version, migrate and repeat the publication checks. PostgreSQL has no host port in this configuration. |
| Build | [pip 25.0.1](https://pypi.org/pypi/pip/25.0.1/json) has six distinct advisories. [setuptools 80.9.0](https://pypi.org/pypi/setuptools/80.9.0/json) has two and [wheel 0.45.1](https://github.com/advisories/GHSA-8rrh-rw8j-w5fx) has one. | Test patched build tooling before processing external packages. PyPI lists fixes through pip 26.2, setuptools 84.1.0 and wheel 0.46.2 for this set. Verify compatibility and rescan the resulting image. |

A package match does not prove a vulnerable operation runs in this demo. For example, the wheel finding concerns unpacking an archive. The demo processes PGN. Keep build tooling and pytest out of the final runtime where practical. Rebuild, rerun regression and recovery tests, then repeat benchmark measurements if the runtime changes.

### Image scan evidence

Trivy 0.69.3 with its 2026-12-30 vulnerability database scanned installed Debian packages in isolated containers. Docker Scout also identified the PostgreSQL image's gosu helper (1.19.0), Go standard library (1.24.6), moby/sys/user (0.1.0) and x/sys (0.1.0). The Java metadata pass used a CycloneDX inventory built from [embedded Maven descriptors](maven-inventory.csv), including nested dependencies.

| Scan scope | Distinct advisory IDs | Critical | High | Critical or high IDs with a listed fix |
|---|---:|---:|---:|---:|
| Debian 12.15 in runner and tests, same results in each | 318 | 3 | 47 | 7 |
| Debian 13.6 in PostgreSQL | 325 | 4 | 63 | 40 |
| Go binary in PostgreSQL (gosu) | 67 | 1 | 29 | 30 |
| Runner and tests, installed Python packages including vendored copies | 11 | 0 | 2 | 2 |
| Runner and tests, installed Java components using Trivy's Java index | 139 | 5 | 62 | 63 |
| Cross-check only, 312 unique Maven coordinates from 206 of 252 JARs | 116 | 3 | 48 | 51 |

The installed-file scan found [CVE-2026-23949](https://nvd.nist.gov/vuln/detail/CVE-2026-23949) in `jaraco.context` 5.3.0 bundled inside setuptools. Updating a separate top-level package may leave this copy intact. Verify the vendored copy after rebuilding. Critical Java matches involved Netty, Avro, Derby, ZooKeeper and Jackson. The Java index scan and descriptor pass overlap.

Docker Scout produced a PostgreSQL inventory but its Java index download failed for the other images. The separate Trivy scans completed with the Java index for both runner and tests. Per-component license verification remains incomplete for bundled Java and native artifacts. The inventory lists embedded notice paths where identified.

Counts deduplicate advisory IDs within each row. Do not add rows across shared components. Version matching can overstate reachability, especially for embedded metadata. For example, the Hadoop client JAR lists Avro 1.7.7 while the standalone Avro JAR is 1.11.4. Inspect the actual classes and supported Spark updates before changing individual JARs. A missing listed fix can also reflect distro policy. Prioritize refreshed upstream images, then compare remaining findings against vendor status and actual usage.

## Dataset lineage

| Artifact | Origin and boundary |
|---|---|
| [Fixture](../tests/fixtures/games.pgn) | Five records marked synthetic in the initial commit, including a repeated ID, invalid rating and illegal move. The Lichess-style Site fields exercise parser syntax. No external game attribution is implied. LF file SHA-256 is `4a4c244cbfaca1f2018620d46ed228bf2d885dfde53bad6be170dd99aeb51fe1`. |
| [Generator](../demo/generate.py) | Four opening prefixes, seeded legal move selection, generated game IDs and numbered player labels. The manifest stores settings and archive checksums. Generated files under `data/` stay local. |
| [Trial CSV](../experiments/partitioning/trials.csv) | 24 local synthetic partition trials. Contains performance metrics and local application and run IDs. No player records. |
| Optional external archive | [Configuration](../config/pipeline.toml) references January 2013, an expected 121,332 input records and SHA-256. [Settings](../src/chess_lakehouse/optimized/settings.py) constructs a Lichess download URL. No real archive is bundled. [Lichess publishes database exports under CC0](https://database.lichess.org/). Recheck terms, record download date and verify the digest before external use. |

The source-code license grant does not assign new rights to third-party data. Avoid publishing raw PGNs from real players, reports containing local paths, or database dumps. Predictable player names can be matched to deterministic hashes. Review privacy separately even for CC0 data.

## Git and release checks

- Reviewed the single reachable commit and nonignored candidate files. Gitleaks 8.24.3 found no leaks in the two source snapshots. This does not cover ignored files, local volumes or future commits. Review commit author details before pushing.
- [Bootstrap](../demo/bootstrap.py) creates random passwords in named volumes. The [Git exclusions](../.gitignore) cover environment files, datasets and reports. The [Docker allowlist](../.dockerignore) includes the small fixture. Review any new files matching the allowed patterns.
- The current index omits required files including `demo/bootstrap.py`, `src/chess_lakehouse/checksums.py`, `requirements-dev.txt`, SQL queries, tests and these documents. Review `git status --short --untracked-files=all` and the staged diff. Verify the license and notices are included.
- Before tagging, build from a fresh clone with empty volumes. Run [quality checks](development.md#lint-and-format-python), [regressions](development.md#run-the-tests), [recovery](reliability.md#spark-recovery-and-idempotency) and two fixture publications. Regenerate the inventory after changing images.
- The original build omitted the project license and notices. The current
  [Docker allowlist](../.dockerignore) and [Dockerfile](../demo/Dockerfile)
  include both files. Binary redistribution still requires separate review.
