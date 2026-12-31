"""Scan pinned Python requirements and Compose images with the same Trivy database."""

import argparse
import csv
import json
import os
import re
import subprocess
from pathlib import Path

TRIVY = "aquasec/trivy@sha256:bcc376de8d77cfe086a917230e818dc9f8528e3c852f7b1aff648949b6258d1c"
CACHE = os.environ.get("CHESS_TRIVY_CACHE", "chess-trivy-cache")
COMPOSE = ["docker", "compose", "-p", "chesssecurity", "-f", "compose.demo.yaml"]
REPORTS = Path("reports/security")
BASELINE = Path("security/image-baseline.csv")
FIELDS = ("scope", "type", "package", "version", "advisory", "severity", "fix")
EXPECTED = {
    "pins": {"pip"},
    "demo": {"debian", "jar", "python-pkg"},
    "tests": {"debian", "jar", "python-pkg"},
    "postgres": {"debian", "gobinary"},
}


def pins():
    packages = set()
    for name in (
        "requirements.lock",
        "requirements-build.lock",
        "requirements-test.lock",
        "requirements-dev.txt",
    ):
        lines = [x.split("#")[0].strip() for x in Path(name).read_text().splitlines()]
        if not any(lines):
            raise ValueError(f"Empty lock: {name}")
        for line in filter(None, lines):
            if not re.fullmatch(r"[\w.-]+==[\w.+-]+", line):
                raise ValueError(f"Expected an exact version in {name}: {line}")
            packages.add(line.lower().replace("_", "-"))
    return packages


def evaluate(scope, report, baseline, expected_pins=None):
    results = report["Results"]
    covered = {r["Type"] for r in results if r.get("Packages")}
    if missing := EXPECTED[scope] - covered:
        raise ValueError(f"{scope}: missing package inventories {missing}")
    if scope == "pins":
        scanned = {f"{p['Name']}=={p['Version']}" for r in results for p in r["Packages"]}
        if scanned != expected_pins:
            raise ValueError(f"Trivy pin mismatch: {scanned ^ expected_pins}")
    findings, blocked, known = set(), set(), set()
    for result in results:
        kind = result["Type"]
        for v in result.get("Vulnerabilities", []):
            severity = v["Severity"]
            fix = "available" if v.get("FixedVersion") else "none"
            key = (
                scope,
                kind,
                v["PkgName"],
                v["InstalledVersion"],
                v["VulnerabilityID"],
                severity,
                fix,
            )
            findings.add(key)
            if severity not in ("CRITICAL", "HIGH"):
                continue
            if kind in ("pip", "python-pkg"):
                blocked.add(key)
            elif severity == "CRITICAL" or fix == "available":
                if key in baseline:
                    known.add(key)
                else:
                    blocked.add(key)
    return findings, blocked, known


def scan(scope, *, data=None, stream=None):
    # Pass data on stdin. The scanner gets neither the Docker socket nor checkout credentials.
    if scope == "pins":
        command = "mkdir /pins; cat >/pins/requirements.txt; exec trivy fs /pins"
    else:
        command = "cat >/tmp/image.tar; exec trivy image --input /tmp/image.tar"
    command += (
        " --scanners vuln --format json --list-all-pkgs --quiet --ignorefile /dev/null"
        " --timeout 12m --offline-scan --skip-db-update --skip-java-db-update"
    )
    args = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "-i",
        "--network",
        "none",
        "-v",
        f"{CACHE}:/root/.cache",
        "--entrypoint",
        "sh",
        TRIVY,
        "-ec",
        command,
    ]
    raw = subprocess.run(args, input=data, stdin=stream, stdout=subprocess.PIPE, check=True).stdout
    report = json.loads(raw)
    (REPORTS / f"{scope}.json").write_bytes(raw)
    return report


def image_report(scope, image):
    with subprocess.Popen(["docker", "image", "save", image], stdout=subprocess.PIPE) as export:
        try:
            report = scan(scope, stream=export.stdout)
        finally:
            export.stdout.close()
        if export.wait():
            raise RuntimeError(f"Failed to export {image}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline", action="store_true", help="Reuse local images and preloaded databases"
    )
    args = parser.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    # A failed refresh must not leave an earlier passing result in the output.
    for name in ["summary.md", *(f"{scope}.json" for scope in EXPECTED)]:
        (REPORTS / name).unlink(missing_ok=True)
    with BASELINE.open(newline="") as f:
        rows = csv.reader(f)
        if tuple(next(rows)) != FIELDS:
            raise ValueError("Unexpected image baseline header")
        baseline = set(map(tuple, rows))
    if not args.offline:
        for db in ("--download-db-only", "--download-java-db-only"):
            subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-v",
                    f"{CACHE}:/root/.cache",
                    TRIVY,
                    "image",
                    "--timeout",
                    "20m",
                    "--no-progress",
                    db,
                ],
                check=True,
            )
    required = pins()
    reports = {"pins": scan("pins", data=("\n".join(sorted(required)) + "\n").encode())}
    if not args.offline:
        subprocess.run([*COMPOSE, "pull", "postgres"], check=True)
        subprocess.run([*COMPOSE, "build", "spark-demo", "tests"], check=True)
    postgres = json.loads(subprocess.check_output([*COMPOSE, "config", "--format", "json"]))[
        "services"
    ]["postgres"]["image"]
    for scope, image in (
        ("demo", "chesssecurity-spark-demo"),
        ("tests", "chesssecurity-tests"),
        ("postgres", postgres),
    ):
        reports[scope] = image_report(scope, image)

    lines = [
        "## Trivy vulnerability checks",
        "",
        "| Scope | Matches | Baseline | Blocking |",
        "|---|---:|---:|---:|",
    ]
    failures, seen = set(), set()
    for scope in EXPECTED:
        findings, blocked, known = evaluate(scope, reports[scope], baseline, required)
        failures.update(blocked)
        seen.update(known)
        lines.append(f"| {scope} | {len(findings)} | {len(known)} | {len(blocked)} |")
    lines.extend(["", f"Baseline entries absent from this scan: {len(baseline - seen)}"])
    if baseline - seen:
        lines.extend(["", "### Review for removal", ""])
        lines.extend(f"- {', '.join(key)}" for key in sorted(baseline - seen))
    if failures:
        lines.extend(["", "### Blocking findings", ""])
    lines.extend(f"- {', '.join(key)}" for key in sorted(failures))
    summary = "\n".join(lines) + "\n"
    print(summary)
    (REPORTS / "summary.md").write_text(summary, encoding="utf8")
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf8") as out:
            out.write(summary)
    raise SystemExit(int(bool(failures)))


if __name__ == "__main__":
    main()
