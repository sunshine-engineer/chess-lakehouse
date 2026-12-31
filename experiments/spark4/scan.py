"""Compare offline Trivy rootfs inventories against the unchanged release gate."""

import csv
import json
import subprocess
from pathlib import Path
from uuid import uuid4

from scripts.security_scan import BASELINE, CACHE, FIELDS, TRIVY, evaluate


def run():
    out = Path("reports") / ("spark-scans-" + uuid4().hex[:8])
    out.mkdir(parents=True)
    print(out, flush=True)
    with BASELINE.open(newline="") as f:
        baseline = set(map(tuple, list(csv.reader(f))[1:]))
    tools = out.name + "-tools"
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "cp",
            "-v",
            f"{tools}:/tools",
            TRIVY,
            "/usr/local/bin/trivy",
            "/tools/trivy",
        ],
        check=True,
    )
    try:
        for major in (3, 4):
            project = f"chesslab{major}x"
            dc = ["docker", "compose", "-p", project, "-f", "compose.demo.yaml"]
            if major == 4:
                dc.extend(["-f", "compose.spark4.yaml"])
            subprocess.run([*dc, "build", "benchmark", "tests"], check=True)
            for scope, service in (("demo", "benchmark"), ("tests", "tests")):
                dest = out / f"{major}x{scope}.json"
                with dest.open("wb") as f:
                    subprocess.run(
                        [
                            "docker",
                            "run",
                            "--rm",
                            "--network",
                            "none",
                            "-u",
                            "0",
                            "-v",
                            f"{tools}:/tools:ro",
                            "-v",
                            f"{CACHE}:/root/.cache",
                            "--entrypoint",
                            "/tools/trivy",
                            f"{project}-{service}",
                            "rootfs",
                            "--timeout",
                            "12m",
                            "--scanners",
                            "vuln",
                            "--skip-db-update",
                            "--skip-java-db-update",
                            "--offline-scan",
                            "--skip-dirs",
                            "/root/.cache",
                            "--skip-dirs",
                            "/tools",
                            "--skip-dirs",
                            "/proc",
                            "--skip-dirs",
                            "/sys",
                            "--skip-dirs",
                            "/dev",
                            "--format",
                            "json",
                            "/",
                        ],
                        stdout=f,
                        check=True,
                    )
        summarize(out, baseline)
    finally:
        subprocess.run(["docker", "volume", "rm", tools], check=True)


def summarize(out, baseline):
    with (out / "findings.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("major", *FIELDS, "blocked"))
        for scope in ("demo", "tests"):
            previous = set()
            for major in (3, 4):
                report = json.loads((out / f"{major}x{scope}.json").read_text(encoding="utf-8-sig"))
                findings, blocked, _ = evaluate(scope, report, baseline)
                jars = {row[4] for row in findings if row[1] == "jar"}
                print(scope, major, len(jars), "JVM advisories,", len(blocked), "blocked keys")
                if major == 4:
                    print(len(previous - jars), "departed,", len(jars - previous), "added")
                previous = jars
                for row in sorted(findings):
                    writer.writerow((major, *row, row in blocked))


if __name__ == "__main__":
    run()
