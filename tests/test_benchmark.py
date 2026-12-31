"""Host-side scheduling tests using simulated Compose output only."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import benchmark as bench


class BenchmarkTests(unittest.TestCase):
    def test_rotation(self):
        with self.assertRaises(ValueError):
            list(bench.schedule(2))
        for column in zip(*bench.schedule(3)):
            self.assertEqual(set(column), set(bench.ENGINES))

    def simulate(self, changes=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "samples.json"
        calls = []

        def fake_docker(*args):
            if args[0] == "image":
                return "image1"
            if "prepare" in args:
                return json.dumps(dict(event="frames_ready", rows=5))
            if "compare" in args:
                return json.dumps(
                    dict(
                        event="comparison_complete",
                        equality={str(k): True for k in range(22)},
                        summary={engine: {"samples": 3} for engine in bench.ENGINES},
                    )
                )
            engine = args[-1]
            calls.append(engine)
            sample = dict(
                event="run_complete",
                engine=engine,
                resumed=False,
                run_id=str(len(calls)),
                input_games_per_second=2.5,
                input_games=5,
                image_id="image1",
                source_sha256="input",
                runtime={},
                config_hash="config",
                code_hash="code",
                benchmark_group="lab",
                elapsed_seconds=2,
                cpu_limit=2,
                memory_limit_mib=3072,
                container_cpu_seconds=1,
                container_peak_memory_mib=64,
                phases={
                    name + "_seconds": 0.1
                    for name in ("startup", "preparation", "transform", "load", "publish")
                },
            )
            if changes and len(calls) == 2:
                sample.update(changes)
            return json.dumps(sample)

        plan = dict(
            project="fake",
            games=5,
            seed=42,
            month="2025-01",
            order=list(bench.schedule(3)),
            archive=dict(input=5, sha256="input"),
        )
        with patch.object(bench, "docker", fake_docker), patch("builtins.print"):
            if changes:
                with self.assertRaises(ValueError):
                    bench.execute(plan, path)
            else:
                bench.execute(plan, path)
        return json.loads(path.read_text())

    def test_complete(self):
        data = self.simulate()
        self.assertEqual(data["status"], "complete")
        self.assertEqual(len(data["samples"]), 9)
        self.assertTrue(all(s["end_to_end_seconds"] > 0 for s in data["samples"]))

    def test_summary_uses_raw_times_and_rejects_duplicate_runs(self):
        data = self.simulate()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "samples.json"
            durations = iter((8, 3, 4))
            for row in data["samples"]:
                if row["engine"] == "spark":
                    row["elapsed_seconds"] = next(durations)
            bench.save(path, data)
            markdown = bench.describe(path)
            self.assertIn("spark | 4.00 [3.00, 8.00]", markdown)
            self.assertIn("0.50x", markdown)
            data["samples"][1]["run_id"] = data["samples"][0]["run_id"]
            bench.save(path, data)
            with self.assertRaisesRegex(ValueError, "repeated"):
                bench.describe(path)

    def test_failures_preserve_completed_trials(self):
        for changes in (
            {"source_sha256": "different"},
            {"cpu_limit": 1},
            {"container_cpu_seconds": None},
            {"runtime": {"python": "changed"}},
            {"phases": {}},
            {"resumed": True},
        ):
            with self.subTest(changes=changes):
                data = self.simulate(changes)
                self.assertEqual(data["status"], "failed")
                self.assertEqual(len(data["samples"]), 1)
