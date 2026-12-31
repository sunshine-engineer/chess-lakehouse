"""Container imports and bootstrap boundaries."""

import subprocess
import sys

import pytest

from demo import bootstrap, datasets, run


def test_demo_imports_do_not_load_sqlite_pipeline():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
import demo.run, demo.engines_cli, demo.generate
from chess_lakehouse.optimized import engines, workflow, migrate, maintenance
assert 'chess_lakehouse.pipeline' not in sys.modules
""",
        ],
        check=True,
    )


def test_fixture_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    archive, settings = datasets.prepare_fixture(tmp_path)
    assert archive.is_file() and settings.data_root == tmp_path
    assert settings.source.expected_games == 5
    assert settings.max_reject_ratio == 0.5


@pytest.mark.parametrize("action", ["migrate", "tests", "run", "process"])
def test_wrong_database_rejected_before_reading_secrets(action, monkeypatch):
    monkeypatch.setenv("PGDATABASE", "unrelated")
    monkeypatch.setenv("PGHOST", "postgres")
    with pytest.raises(RuntimeError, match="dedicated"):
        run.main([action])


def test_help_needs_no_credentials(monkeypatch, capsys):
    monkeypatch.setenv("PGHOST", "postgres")
    monkeypatch.setenv("PGDATABASE", bootstrap.DATABASE)
    monkeypatch.setattr(bootstrap, "LOADER", None)
    with pytest.raises(SystemExit) as error:
        run.main(["--help"])
    assert error.value.code == 0
    assert "--input-partitions" in capsys.readouterr().out
