# Third-party notices and dependency inventory

The owner selected **GPL-3.0-or-later** for the original project code. See the [grant](README.md#license-and-data-provenance) and [GNU GPL text](LICENSE). Dependencies retain their own copyrights and licenses. This source checkout references upstream distributions and contains no vendored wheels, Spark JARs or Docker images.

## Python packages

Docker uses separate [runtime](requirements.lock), [build](requirements-build.lock) and [test](requirements-test.lock) pins. [Ruff](requirements-dev.txt) runs on the host and in CI. The tests target adds pytest to the runtime. Setuptools and wheel stay in the builder.

| Distribution | Version | License | Use or parent |
|---|---|---|---|
| [chess](https://pypi.org/project/chess/1.11.2/) | 1.11.2 | GPL-3.0-or-later | Niklas Fiekas and contributors. Imported for PGN parsing, move validation and generation. |
| [python-chess](https://pypi.org/project/python-chess/1.999/) | 1.999 | GPL-3.0-or-later | Compatibility package requiring chess. Review whether this extra pin is needed. |
| [zstandard](https://pypi.org/project/zstandard/0.25.0/) | 0.25.0 | BSD-3-Clause | Archive compression and streaming |
| [pyarrow](https://pypi.org/project/pyarrow/26.0.1/) | 26.0.1 | Apache-2.0 | Apache Arrow and Parquet |
| [pyspark](https://pypi.org/project/pyspark/3.5.10/) | 3.5.10 | Apache-2.0 | Apache Spark execution and History Server |
| [pyspark](https://pypi.org/project/pyspark/4.3.0/) | 4.3.0 | Apache-2.0 | Optional [migration lab](experiments/spark4/README.md). Review its bundled JAR licenses separately before redistribution. |
| [py4j](https://pypi.org/project/py4j/0.10.9.9/) | 0.10.9.9 | BSD-3-Clause | Spark JVM bridge. Copyright 2009â€“2022 Barthelemy Dagenais and individual contributors. |
| [psycopg](https://pypi.org/project/psycopg/3.2.13/) | 3.2.13 | LGPL-3.0-only | SQL, COPY and transaction API |
| [psycopg-binary](https://pypi.org/project/psycopg-binary/3.2.13/) | 3.2.13 | LGPL-3.0-only | Binary backend with bundled native libraries |
| [typing_extensions](https://pypi.org/project/typing-extensions/4.16.0/) | 4.16.0 | PSF-2.0 | Psycopg on Python 3.12 |
| [pytest](https://pypi.org/project/pytest/9.2.0/) | 9.2.0 | MIT | Test runner |
| [iniconfig](https://pypi.org/project/iniconfig/2.3.1/) | 2.3.1 | MIT | pytest configuration |
| [packaging](https://pypi.org/project/packaging/26.3/) | 26.3 | Apache-2.0 OR BSD-2-Clause | Build and pytest version handling |
| [pluggy](https://pypi.org/project/pluggy/1.7.0/) | 1.7.0 | MIT | pytest plugins |
| [Pygments](https://pypi.org/project/Pygments/2.21.0/) | 2.21.0 | BSD-2-Clause | pytest highlighting |
| [setuptools](https://pypi.org/project/setuptools/84.2.1/) | 84.2.1 | MIT | Build only |
| [wheel](https://pypi.org/project/wheel/0.48.0/) | 0.48.0 | MIT | Build only |
| [pip](https://pypi.org/project/pip/26.3.1/) | 26.3.1 | MIT | Installer pinned before the build |
| [Ruff](https://pypi.org/project/ruff/0.14.10/) | 0.14.10 | MIT | Host and CI linting only |

The [CI workflow](.github/workflows/spark-demo.yml) references [actions/checkout](https://github.com/actions/checkout/blob/3d3c42e5aac5ba805825da76410c181273ba90b1/LICENSE) at a commit SHA. MIT, copyright 2018 GitHub, Inc. and contributors. The hosted Ubuntu runner and its preinstalled tools can change.

The [security workflow](.github/workflows/security.yml) runs
[Trivy 0.69.3](https://github.com/aquasecurity/trivy/blob/main/LICENSE)
(Apache-2.0, pinned container digest) and
[actions/upload-artifact 7.0.2](https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/LICENSE)
(MIT, copyright 2018 GitHub, Inc. and contributors). These tools run outside
the application images.

## Containers and redistribution

The [image inventory](docs/image-inventory.csv) identifies Debian packages, Spark JAR filenames and Arrow and Psycopg native library filenames for the [audited images](docs/release-audit.md). A lookup path is a starting point. Check symlinks, upstream archives and package-level notices where embedded notices are absent.

- The [Python image](https://hub.docker.com/_/python) includes CPython under the [PSF terms](https://docs.python.org/3/license.html) and separately licensed Debian packages. OpenJDK 17 includes GPLv2 with the Classpath exception where designated, plus third-party works. Inspect the installed copyright files.
- The [PostgreSQL image](https://hub.docker.com/_/postgres) includes PostgreSQL under the [PostgreSQL License](https://www.postgresql.org/about/licence/), with credits to the PostgreSQL Global Development Group and the Regents of the University of California. Preserve the applicable release's copyright, permission and disclaimer text.
- PostgreSQL's [gosu 1.20](https://github.com/tianon/gosu/blob/1.20/LICENSE) helper and [moby/sys/user 0.4.1](https://pkg.go.dev/github.com/moby/sys/user@v0.4.1) use Apache-2.0. Its [Go standard library](https://go.dev/LICENSE) and [x/sys 0.1.0](https://github.com/golang/sys/blob/v0.1.0/LICENSE) carry BSD-style terms from the Go Authors.
- Spark bundles third-party components under multiple licenses. Inspect the wheel's `pyspark/licenses/`, distribution notices and JARs alongside [Maven coordinates](docs/maven-inventory.csv). Transitive metadata may refer to shaded or historical components. Verify the shipped bytes before assigning terms.
- For copies of MIT, BSD and PSF components, preserve the applicable license, attribution and disclaimer text. For [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) components include the license, retain relevant notices, carry forward applicable NOTICE material and identify modifications.
- For distribution of covered binaries, review [GPLv3 sections 4â€“6](LICENSE) for license, modification notices and corresponding source requirements. For [LGPLv3](https://spdx.org/licenses/LGPL-3.0-only.html) libraries also review section 4, including applicable notices, license copies and the ability to replace or relink the library. Bundled libraries can have separate obligations.

This inventory accompanies a source release. Before shipping an image, assemble the actual notices and corresponding source for that build and check each bundled component. No image redistribution clearance is asserted.
