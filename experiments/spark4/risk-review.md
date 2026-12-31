# Spark 4.3.0 blocked dependency review

**Decision — keep the candidate isolated.** The [register](blocked.csv) maps
every blocked key to its package, version, reported JAR, advisory, affected
feature, scanner fix list and source. Both images have the same 50 keys
after removing image scope. They represent 33 CVEs, two critical and 31 high.
Jackson accounts for 24 matches across eight CVEs and Guava for two matches
on one CVE. The remainder occur once each. A changed package version can
trigger the gate for an existing CVE.

This review uses the [paired scan](README.md#compare-vulnerabilities)
with the 2026-12-30 Trivy database. It covers blocked keys only.
Priorities below order remediation for the local demo. They grant no
exceptions and do not change upstream severity.

## What actually ran

I traced a fresh Spark 4.3.0 [10K process](../../demo/engines_cli.py)
and History Server with
`JAVA_TOOL_OPTIONS=-Xlog:class+load=info:file=/tmp/trace-%p.log`.
Run `spark_fd45c8a214094b44b57b` published 9,880 games with 20 rejects
and 100 duplicates. The viewer's applications and jobs endpoints returned
the application and 20 jobs. The table uses class names and source JARs.
Class loading cannot prove that a vulnerable method ran. Unobserved paths
may still be available in tests, other configurations or future workloads.

| Priority and matches | Observed exposure and conditions | Action |
|---|---|---|
| P1 · Snappy (3) | Parquet's Snappy compressor and Xerial native classes loaded during processing. ByteBuffer compression is relevant to review. The two decompression issues require affected readers. [Input frames](../../src/chess_lakehouse/optimized/storage.py) use Zstandard. | Keep Parquet internal. Verify the compressor overload and destination sizing. Seek a bundle with [1.1.10.9 or later](https://github.com/xerial/snappy-java/releases) and retest read/write compatibility. |
| P1 · LZ4 (1) | Native loader and JNI classes loaded. [Native library replacement](https://github.com/advisories/GHSA-mcr4-qmvw-px4g) requires another writer in the temporary directory. Compose gives each container its own temporary filesystem. | Keep temporary storage private, run as UID 10001 and prohibit shared writable temp mounts. Target 1.11.4 or later. |
| P1 · Jackson (16) | Core and databind 2.21.2 loaded in both JVM workloads. Parquet's relocated 2.19.2 loaded in processing. Six CVEs concern parser or binding resource use. Two require specific polymorphic type policies. No application-defined polymorphic JSON input was identified. | Restrict event-log writers and metadata sources. Verify mapper settings before accepting external logs. Upgrade Spark and Parquet together. Check each embedded copy against all eight advisories. |
| P2 · Jackson (8) | Trivy found 2.18.6 inside Hadoop client runtime 3.5.0. The traces showed no Jackson classes sourced from that JAR. | Check the replacement Hadoop bundle, including relocated classes. A standalone Jackson update misses this copy. |
| P2 · Guava (2) | Hadoop-relocated classes loaded in both runs. The other match is in Spark network common. The issue requires deserialization of affected Java collections. The demo accepts PGN and internally generated frames. | Restrict object streams and job submission. Verify both copies against the [Guava advisory](https://github.com/advisories/GHSA-xxph-c9ww-hj94). Trivy lists an Android fix for JRE matches. Validate the JRE release separately. |
| P2 · Netty (11) | Transport classes loaded in processing. No Netty SSL, HTTP/2, SPDY, Bzip2 or DNS resolver classes observed. No IPv6 subnet authorization configured. The critical [SNI issue](https://github.com/netty/netty/security/advisories/GHSA-c4c3-7fpv-j4q5) needs TLS context selection. The viewer uses Jetty. | Keep local execution and internal networking. Upgrade Netty modules together. The scan lists 4.2.17.Final for SNI, but a [follow-up advisory](https://github.com/netty/netty/security/advisories/GHSA-jp47-57pp-4qpp) requires at least 4.2.19.Final on this branch. Recheck before remote or TLS deployment. |
| P2 · Jetty (1) | Spark's relocated security classes loaded. DigestAuthenticator was absent. The optional viewer publishes HTTP on loopback without Digest authentication. | Keep the viewer local, restrict log access and seek a Spark bundle containing Jetty 12.1.10 or later on that line. |
| P3 · Derby (1) | No Derby classes observed. [CVE-2022-46337](https://nvd.nist.gov/vuln/detail/CVE-2022-46337) requires Derby LDAP authentication. The demo uses PostgreSQL with Psycopg. | Keep Derby LDAP disabled. Verify an upstream fixed build or removal before promotion. Reassess before enabling a Hive metastore. |
| P3 · Thrift (3) | Parquet's shaded Thrift classes loaded from parquet-format-structures. The flagged standalone libthrift 0.16.0 did not appear. No Thrift service is configured. | Verify the shaded dependency independently. Check for 0.24.0 or later in the standalone bundle before enabling Thrift clients or servers. |
| P3 · JLine (4) | No JLine classes observed. Neither interactive grep/less nor a Telnet server is part of the batch entry point. | Keep interactive services disabled. Seek 3.30.15 or later on the 3.x line for both sets of fixes. |

## Promotion checklist

1. **Now — maintainers.** Keep the [Compose overlay](../../compose.spark4.yaml)
   opt-in. Use trusted synthetic archives and project-private volumes. The
   viewer mounts logs read-only, but still parses what the runner writes.
   Reassess before sharing volumes, accepting external files or exposing services.
2. **Next build — dependency owner.** Evaluate a supported Spark distribution
   with coordinated fixes for P1, then P2 and P3. Track both critical CVEs
   during each review. Compare actual embedded JARs with the register.
   Avoid individual classpath overrides. Scanner versions are leads, not a
   compatibility guarantee.
3. **Before merging — release reviewer.** Repeat the paired scans, inspect
   new IDs and require zero unexplained blockers. Run the full pin and image
   gate with candidate pins and images in the proposed upgrade branch.
   Require a passing gate, the full standard suite, three recovery reruns, all
   publication comparisons, viewer replay and a larger benchmark. Preserve
   the default lock and separate data volumes for rollback. Any proposed
   exception needs evidence, an owner, expiry and a retest trigger.
