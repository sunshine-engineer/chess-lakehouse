# Critical vulnerability review

**Decision for the local demo:** continue using trusted synthetic inputs and private Compose volumes. Keep the database private and History Server on loopback. Hold shared deployment and binary distribution pending reassessment. No change to the [security gate](development.md#dependency-and-image-security) or [baseline](../security/image-baseline.csv) is proposed here.

The 2026-12-30 scan has **18 critical package matches across 10 CVEs**. Eight appear in both the demo and test images. Two affect the PostgreSQL image. The categories below prioritize remediation for this application. They do not change Trivy severity or certify an image as safe.

## What was verified

- Matched each critical row against the three Trivy image reports and checked the [installed files](image-inventory.csv) and [embedded Maven metadata](maven-inventory.csv). The [upgrade report](dependency-upgrade.md) identifies the image versions.
- Ran the five-record fixture and seed-42 10K archive in a separate Compose project on Spark 3.5.10, Java 17 and PostgreSQL 16.16. The fixture published two games. The larger run accepted 9,880, rejected 20 and counted 100 duplicates.
- Recorded JVM class loads with `JAVA_TOOL_OPTIONS=-Xlog:class+load=info:file=/tmp/trace-%p.log` on the two Spark runs and the optional viewer. Queried the viewer's application and job APIs for the fixture. It returned one application and eight jobs. The class counts below are distinct names per trace.
- Checked the server's build flags, linked libraries, warehouse column types and entrypoint. Checked SQLite and MiniZip availability in the runner images. These were normal operations with synthetic data. No exploit testing was performed.

| JVM class prefix | Fixture | 10K | Viewer |
|---|---:|---:|---:|
| `io.netty.` | 365 | 367 | 0 |
| `io.netty.handler.ssl.` | 0 | 0 | 0 |
| `org.apache.avro.` | 2 | 2 | 0 |
| `com.fasterxml.jackson.` | 879 | 879 | 907 |
| Hadoop-relocated Avro, original and relocated Codehaus Jackson, Derby and ZooKeeper | 0 each | 0 each | 0 each |

A loaded class does not establish execution of an affected method. An absent class is evidence only for the observed workloads. The traces do not cover arbitrary SQL sessions, other JVMs, new data sources, untrusted logs, cluster mode or every test path.

## Priority 1 — constrain database access now

**[CVE-2026-6653](https://security-tracker.debian.org/tracker/CVE-2026-6653) · libxml2 · PostgreSQL.** Debian identifies the installed Trixie package `2.12.7+dfsg+really2.9.14-2.1+deb13u3` as vulnerable to a denial of service during XML parsing. The apparent 2.12.7 prefix is misleading. PostgreSQL was built with `--with-libxml` and links `libxml2.so.2`. The [loader](../src/chess_lakehouse/optimized/warehouse.py) copies typed rows, the warehouse has zero XML columns and the supplied analytics do not parse XML. An interactive SQL user can still invoke XML functionality without an XML column. The [Compose file](../compose.demo.yaml) publishes no database port. This limits exposure but does not protect against untrusted SQL clients on the internal network.

**Action:** keep access restricted to trusted operators. Do not offer arbitrary SQL access or XML ingestion. Check the Debian tracker on each image refresh. Adopt a supported PostgreSQL 16 image containing a verified package fix, check the actual linked version, then rerun the existing-volume upgrade and publication tests. Require a separate access review before allowing other users to submit SQL.

## Priority 2 — evaluate a supported Spark distribution

The following five findings are present in both application images. Evaluate them together in an isolated upgrade. Avoid overriding individual JARs in the current Spark classpath.

| Finding and installed component | Evidence and relevance | Remediation and reassessment trigger |
|---|---|---|
| [CVE-2024-47561](https://github.com/advisories/GHSA-r7pg-v2c8-mfg3) · Avro 1.7.7 in Hadoop client runtime 3.3.4 | Untrusted schema parsing can execute code. The Hadoop JAR contains relocated Avro parser classes as well as old metadata. Both Spark runs loaded `org.apache.avro.Schema` from standalone **1.11.5**, above the 1.11.4 fix. No relocated Avro loads appeared. The [engine](../src/chess_lakehouse/optimized/engines.py) reads internally framed Parquet. | Review the Hadoop bundle first. Verify the relocated implementation is patched or absent in the candidate. Reassess before accepting external schemas, arbitrary Parquet or Avro input. Updating only standalone Avro leaves the embedded copy unresolved. |
| [CVE-2026-75595](https://github.com/advisories/GHSA-c4c3-7fpv-j4q5) · Netty handler 4.1.96.Final | Affects TLS hostname-based routing. Netty was active during Spark processing, but no Netty SSL handler loaded. The default master is `local[2]` and the viewer binds to loopback. No SNI routing is configured. | Require a supported bundle addressing the [follow-up advisory](https://github.com/netty/netty/security/advisories/GHSA-jp47-57pp-4qpp) too. Its fix levels are 4.1.139.Final and 4.2.19.Final. Recheck before remote Spark or TLS routing. |
| [CVE-2019-10202](https://access.redhat.com/security/cve/cve-2019-10202) · Codehaus Jackson 1.9.13 | The upstream report concerns unsafe deserialization in an EAP context. Both standalone and Hadoop-relocated Codehaus classes exist. Only the distinct FasterXML family appeared in the traces. Applicability to this Spark bundle remains unconfirmed. | Prefer a bundle without legacy Jackson 1.x. Check both copies and the consumer configuration before adding third-party JSON connectors or untrusted event logs. Trivy lists no fixed version for this coordinate. |
| [CVE-2022-46337](https://db.apache.org/derby/releases/release-10_17_1_0.cgi) · Derby 10.14.2.0 | Requires LDAP-authenticated Derby. No Derby classes loaded. The application uses PostgreSQL and does not enable a Hive metastore or Derby LDAP. | Keep Derby LDAP disabled. Verify an upstream-fixed, Java-compatible Derby or its absence before enabling metastore or LDAP features. |
| [CVE-2023-44981](https://zookeeper.apache.org/security/) · ZooKeeper 3.6.3 | Concerns SASL quorum peer authorization. There is no ZooKeeper ensemble in Compose and no ZooKeeper class loaded. A bundled client JAR alone does not establish a running quorum. | Before cluster or high-availability use, verify actual peer versions and configuration. Apache lists fixes in 3.7.2, 3.8.3 and 3.9.1. Select a maintained patched release. |

## Priority 3 — track base-image fixes and package scope

| Finding | Local assessment | Action |
|---|---|---|
| [CVE-2025-7458](https://security-tracker.debian.org/tracker/CVE-2025-7458) · SQLite 3.40.1-2+deb12u2 | Debian marks Bookworm affected. The [SQLite pipeline](../src/chess_lakehouse/pipeline.py) runs in tests with repository SQL and bound game values. Its module is absent from the demo, although Python can import SQLite. No user SQL endpoint exists for SQLite. | Keep tests on trusted source and SQL. Validate a fixed base or a supported Trixie candidate with the SQLite regressions. Do not expose arbitrary SQLite queries. |
| [CVE-2026-58016](https://security-tracker.debian.org/tracker/CVE-2026-58016) · GLib 2.74.6-2+deb12u9 | Debian marks Bookworm affected. The relevant input is D-Bus introspection XML. No such input or service appears in the Compose workflow. Ordinary PGN parsing does not provide that input. | Monitor Bookworm updates or test a base with a fixed GLib. Recheck if adding desktop integration, D-Bus or native XML consumers. |
| [CVE-2025-68121](https://pkg.go.dev/vuln/GO-2026-4337) · Go 1.24.6 in gosu 1.20 | The Go issue involves TLS session resumption and changed trust roots. The database entrypoint uses [gosu](https://github.com/tianon/gosu/blob/1.20/main.go) to change user and execute PostgreSQL. No TLS client or server role for this helper was identified. This match does not establish a PostgreSQL TLS defect. | Track an official database image with a helper built using a patched Go toolchain. The advisory lists 1.24.13 and 1.25.7 as fixed in those lines. Verify the embedded Go version after pulling. |
| [CVE-2023-45853](https://security-tracker.debian.org/tracker/CVE-2023-45853) · zlib1g 1:1.2.13.dfsg-1+deb12u1 | **Not applicable to this Debian binary on current evidence.** Debian explains that the affected MiniZip code was not built from this Bookworm source. The package file list contained no MiniZip files and library lookup found no system MiniZip in either runner. This conclusion does not cover separately bundled copies. | Retain the scanner record and recheck the package contents on base changes. No forced zlib replacement or global ignore rule. |

## Release checkpoints

1. **Repository maintainer, each weekly scan:** review all ten IDs and newly available fixes against the vendor links. Keep the existing thresholds. Remove resolved baseline rows after verifying the image change.
2. **Before sharing a service:** resolve or explicitly document residual risk and access controls for the intended users, data sources, SQL permissions and event logs. Reassess any changed execution mode. Record the reviewer and next review date for exceptions.
3. **For each upgrade candidate:** run [Trivy and policy tests](development.md#dependency-and-image-security), compare installed and embedded versions, repeat both Spark traces and the viewer check, then run the [regression suite](development.md#run-the-tests), [10K recovery](reliability.md#spark-recovery-and-idempotency) and [cross-engine comparisons](analytics.md#compare-three-engines-on-the-same-10000-games). Preserve the previous image digests and a database backup for rollback. Require no new blocking findings, agreement on published data and a documented disposition for remaining critical matches.
