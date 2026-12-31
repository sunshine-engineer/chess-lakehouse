"""Dispatch the existing Docker Compose actions."""

import json
import os
import sys

from demo import bootstrap


def run_fixture():
    from chess_lakehouse.optimized.workflow import run
    from demo.datasets import prepare_fixture
    from demo.validation import validate_fixture

    bootstrap.configure_loader()
    archive, settings = prepare_fixture(bootstrap.DATA)
    report = run("spark", settings, bootstrap.REPORTS, group="synthetic-demo", archive=archive)
    saved = bootstrap.REPORTS / f"{report['run_id']}.json"
    validate_fixture(json.loads(saved.read_text()))


def main(argv):
    if not argv or (argv[0] in ("init", "tests", "migrate", "run") and len(argv) != 1):
        raise SystemExit("For generated archives use benchmark process --games N [--engine ENGINE]")
    action = argv[0]
    if action == "init":
        bootstrap.initialize()
        return
    bootstrap.require_demo_database()
    if action in ("migrate", "tests"):
        bootstrap.configure_admin()
        if action == "tests":
            os.execv(
                sys.executable,
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "-ra",
                    "-o",
                    "cache_dir=/tmp/pytest",
                ],
            )
        from chess_lakehouse.optimized.migrate import migrate

        migrate()
    elif action == "run":
        run_fixture()
    else:
        from demo.engines_cli import execute

        execute(argv)


if __name__ == "__main__":
    main(sys.argv[1:])
