# Chess Lakehouse publication checklist

**Stages 1–3 complete. Stage 4 local verification passed.
GitHub checks and publication are pending.** The original 18 task
IDs below map the engineering work to its evidence. Keep the release focused
on the [one-command synthetic demo](README.md#run-the-demo) with Spark 3.5.10.
Spark 4 remains an isolated experiment.

## Final stages

### Stage 1 — Validate the analytical reports (06)

- [x] All five [SQL reports](sql/analytics/) passed. All 32 result rows
  matched an independent replay of both PGN archives using python-chess.
  Both archive hashes and accepted counts matched `control.month_publications`.
  Reproduce with the [two-month lab](README.md#explore-two-months-with-sql).
  Reuse February if seed 43 already exists.

| Spark publication | Input | Accepted | Rejected | Duplicates | Missing ratings |
|---|---:|---:|---:|---:|---:|
| Jan 2025 · seed 42 · `spark_73b6acd1dbe54c6eb51a` | 10,000 | 9,880 | 20 | 100 | 200 |
| Feb 2025 · seed 43 · `spark_260babcbb77f4a3d82af` | 10,000 | 9,750 | 50 | 200 | 200 |

| Report and rows checked | January sample | February sample |
|---|---|---|
| [Opening performance](sql/analytics/01_opening_performance.sql) · 8 | English Opening, 910 White wins / 2,458 games (37.02%) | 878 / 2,400 (36.58%) |
| [Rating advantage](sql/analytics/02_rating_advantage.sql) · 10 | 1–99 gap, 576.5 points / 1,163 games (49.57%) | 573.5 / 1,149 (49.91%) |
| [Time controls](sql/analytics/03_time_control.sql) · 10 | 300+2, 1,969 games, 22.67 average moves, 1,935 rated | 1,936 games, 22.60 average moves, 1,889 rated |
| [Monthly trends](sql/analytics/04_monthly_trends.sql) · 2 | 9,880 games, no previous month | 9,750 games, down 130 (1.32%) |
| [Data quality](sql/analytics/05_data_quality.sql) · 2 | Reconciled, 1.00% duplicates, 0.20% rejects | Reconciled, 2.00% duplicates, 0.50% rejects |

Equal and missing ratings had null favorite scores. Missing ratings counted
toward accepted games. February had 100 more duplicates and 30 more invalid
ratings, explaining the entire decline in this synthetic dataset.

### Stage 2 — Publish comparable engine benchmarks (07, 08)

- [x] Completed all 18 [scheduled trials](benchmark.py) on the updated parser
  and SQL. Each engine ran three times per size on identical seed-42 input
  within each suite. Rotation, resource limits and runtime checks passed.
- [x] Both sizes passed 22/22 final warehouse and SQL comparisons.
  The isolated [mismatch test](tests/test_v2_postgres.py)
  `test_all_engines_semantically_equal_and_groups_do_not_mix` passed.
  It detected a one-move difference despite equal row counts.
- [x] Published [medians, ranges, controls and engine guidance](README.md#benchmark-findings).
  Sanitized [10K](experiments/engines/10k.json) and
  [100K](experiments/engines/100k.json) samples reproduced the original
  summaries. Multiprocessing led both sizes. The prior 1M study remains historical.

### Stage 3 — Audit the source release (16)

- [x] [Source audit](docs/release-audit.md#source-review-on-2026-12-31)
  reconciled the fixture, pins, image inventory and Maven metadata. Verified
  [LICENSE](LICENSE) and [notices](THIRD_PARTY_NOTICES.md) in both default
  application images. Keep binary redistribution and hosted use on hold.
- [x] [Trivy gate](README.md#dependency-and-image-security) passed with
  0 new blockers and 203 existing exceptions. Maintainer to review the
  [10 critical CVEs](docs/critical-risk-review.md) before publication and
  weekly from 2027-01-04. [Spark 4](experiments/spark4/risk-review.md) stays isolated.
- [x] Reviewed the 90-file working snapshot based on `c0cbb83` and its
  reachable history. Gitleaks reported zero candidate or history findings.
  Eight ignored-report matches traced to one public signing fingerprint.
- [x] Assembled the 90-file source candidate. All files matched the
  previous audit snapshot before the checklist, audit notes and demo CI
  checkout hardening. Reviewed the staged changes and checked whitespace.
  Gitleaks found no leaks in the committed source or history. The default
  Trivy gate passed with zero new blockers. No changes to the baseline.
  Resolve the reviewed commit from its unique commit message trailer with
  `git log -1 --format=%H --grep="^Release-Candidate: chess-source-01$"`.

### Stage 4 — Verify the candidate and publish (17, 02)

- [x] Verified `41432871600e5c02d79de3dd12ef01d45937f0e1` on 2026-12-31
  using `git clone --no-local . <new-directory>` with no `.env`. Windows
  host with PowerShell, Python 3.12.14, Docker 29.10.1 (Linux, 12 CPUs, 7.57 GiB),
  Compose 5.8.1. Used fresh volumes and separate projects for each workload
  via `docker compose -p <project> -f compose.demo.yaml`. Build caches were
  available and workloads overlapped. Timings measure verification only.
- [x] Ran `run --build --rm spark-demo` twice (253.7 s and 72.6 s including
  builds). Ran [README queries](README.md#explore-the-two-games) and
  [SQL checks](demo/check.sql) before and after `restart postgres` and
  `up -d --wait postgres`. Both runs completed with one duplicate each.
  One current publication retained two facts and two rejects. Only one
  published game was played in January.
- [x] `run --build --rm tests` passed all 95 tests in 216.52 s. Ruff 0.14.10
  passed `ruff check .` and `ruff format --check .` on 40 files.
  Host unittest discovery passed four benchmark and nine security tests.
- [x] Generated 10K games with seed 42 and ran `benchmark process` for
  `python`, `python_mp` and `spark`, then `benchmark compare` (322.5 s total).
  All engines agreed on 9,880 accepted, 20 rejected, 100 duplicates and all
  five analytical reports. The [scheduler dry run](README.md#run-the-tests)
  failed without the manifest and passed after generation. Clarified the
  prerequisite in the working README after cloning.
- [x] Repeated the [recovery tests](README.md#spark-recovery-and-idempotency)
  with `CHESS_RECOVERY_10K=1` and `PYTEST_ADDOPTS="-s -k test_v2_spark_recovery"`.
  All three passed in 225.23 s, including checkpoint validation, rollback,
  resume and replay. These are reruns of tests included in the 95 above.
- [x] Reviewed the README and checklist changes after verification. Only
  documentation changed. Identify this revision with
  `git log -1 --format=%H --grep="^Release-Candidate: chess-source-02$"`.
- Before publishing, verify that Gitleaks and the Trivy gate passed for
  the exact commit being pushed. Repeat both checks if the commit changes.
- [ ] Confirm the intended GitHub destination and owner approval before pushing.
  Verify demo and security CI on the candidate, inspect both Mermaid diagrams
  on GitHub and record links to the checks. Task 02 passed local rendering.
  Verify public visibility and the quick start after the approved release.

### Stage 5 — Rehearse the interview demo (18)

- [ ] Rehearse five minutes covering the analyst's question, architecture,
  a live query, an idempotent rerun and one measured trade-off. Demonstrate
  [failure recovery](README.md#spark-recovery-and-idempotency) separately.
- [ ] Prepare evidence-backed answers on Spark startup, shuffles, duplicates,
  historical corrections and scaling. Distinguish synthetic evidence from
  real-world claims. Record rehearsal time and any remaining issues.

## Completed engineering work

| Original tasks | Evidence |
|---|---|
| 01–03 · Product and diagrams | [Use case and fixture](README.md#explore-the-two-games), [architecture](README.md#how-a-game-reaches-the-warehouse) and [dimensional model](README.md#dimensional-model). Local diagrams checked against implementation and keys. GitHub rendering remains in Stage 4. |
| 04–05 · Inputs and execution | [Seeded generator](demo/generate.py) reproduced 10K, 100K and 1M checksums. The [shared CLI](demo/engines_cli.py) published equivalent results across three engines. |
| 06–08 · Analytics and measurement | Five reports validated in Stage 1. [Controlled 10K and 100K benchmarks](README.md#benchmark-findings) and the mismatch test passed in Stage 2. |
| 09–10 · Spark observability | [History Server](README.md#inspect-completed-spark-jobs), [24 partition trials](experiments/partitioning/trials.csv) on balanced and skewed inputs, and [97 tasks from the 1M run](experiments/partitioning/history-1m.csv). |
| 11–12 · Reliability and quality | [Recovery tests](tests/test_v2_spark_recovery.py) cover interrupted writes, loads and resume. [Quality rules](README.md#duplicate-and-data-quality-policy) cover conflicts, corrections, cross-month ownership and failed publication. |
| 13–15 · Maintainability | [Repository layout](README.md#repository-layout), [Ruff and demo CI](.github/workflows/spark-demo.yml), [architecture decisions](docs/architecture.md), [data dictionary](docs/data-dictionary.md) and [troubleshooting](docs/troubleshooting.md). |
| 16 · Release groundwork | GPL-3.0-or-later selected for original code. [Dependency upgrades](docs/dependency-upgrade.md), [critical risk review](docs/critical-risk-review.md), [Trivy automation](.github/workflows/security.yml) and [source audit](docs/release-audit.md) completed. |

### Additional verification and optimization

- The [isolated Spark 4 lab](experiments/spark4/README.md) compared 3.5.10
  and 4.3.0 at 10K and 1M. [50 blocked package matches](experiments/spark4/blocked.csv)
  mapped to 33 CVEs per candidate image.
- The [revised duplicate check](README.md#million-game-duplicate-validation)
  ran in 3.49 seconds during one 1M publication with nested loops enabled.
  All 11 reference results matched.
- [Parser trials](experiments/parser/trials.csv) reduced median time by
  16.1% on 10K games and 11.4% on 2,000 distinct mainlines. These are
  parser-only measurements.
- After the parser change, each Spark version passed 95 tests and three
  recovery reruns. The 13 host tests, Ruff, two fixture publications,
  22 cross-engine checks and 11 prior-result comparisons passed.
