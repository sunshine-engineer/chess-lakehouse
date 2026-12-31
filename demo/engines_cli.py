"""Run a generated monthly archive through one engine or compare all three."""

import argparse

from chess_lakehouse.optimized.comparison import compare
from chess_lakehouse.optimized.settings import ENGINES, validate_spark_layout
from chess_lakehouse.optimized.workflow import prepare_source, run
from demo.bootstrap import DATA, REPORTS, configure_loader
from demo.datasets import select_archive
from demo.validation import validate_publication


def input_partitions(value):
    if value.lower() == "keep":
        return None
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected 'keep' or an integer") from None


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("operation", choices=("prepare", "process", "compare"))
    parser.add_argument(
        "--games", type=int, required=True, help="Total records in the generated dataset"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--month", help="YYYY-MM, required for a multi-month dataset")
    parser.add_argument("--engine", choices=ENGINES, help="Processing engine (default: spark)")
    parser.add_argument(
        "--input-partitions",
        type=input_partitions,
        default=argparse.SUPPRESS,
        help="Partitions before parsing, or keep for native input splits (default 2)",
    )
    parser.add_argument(
        "--output-partitions",
        type=int,
        default=argparse.SUPPRESS,
        help="Hash partitions before writing by shard ID (default 2)",
    )
    parser.add_argument(
        "--batch-width",
        type=int,
        default=argparse.SUPPRESS,
        help="Shards processed together, 1 to 16 (default 2)",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.games <= 1_000_000:
        parser.error("--games must be between 1 and 1000000")
    if args.operation != "process" and args.engine:
        parser.error("--engine only applies to process")
    args.engine = args.engine or "spark"
    args.layout = {
        f"spark_{key}": getattr(args, key)
        for key in ("input_partitions", "output_partitions", "batch_width")
        if hasattr(args, key)
    }
    if args.layout and (args.operation != "process" or args.engine != "spark"):
        parser.error("Partition options require Spark processing")
    try:
        validate_spark_layout(**args.layout)
    except ValueError as error:
        parser.error(str(error))
    return args


def execute(argv):
    args = arguments(argv)
    try:
        archive, settings, item, group = select_archive(args, DATA)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Cannot use dataset: {error}. Check the generator options.") from error
    configure_loader()
    print(f"Dataset: {group}")
    if args.operation == "prepare":
        prepare_source(settings, archive)
        return
    if args.operation == "compare":
        try:
            compare(group, REPORTS)
        except ValueError as error:
            raise SystemExit(f"Cannot compare: {error}") from error
        print((REPORTS / "comparison-v2.md").read_text())
        return
    if args.engine == "spark":
        print(
            f"Spark configuration | input_partitions={settings.spark_input_partitions or 'keep'} | "
            f"output_partitions={settings.spark_output_partitions} | batch_width={settings.spark_batch_width}"
        )
    report = run(args.engine, settings, REPORTS, group=group, archive=archive)
    validate_publication(report, item)
    print(f"Verified {args.engine} | {report['run_id']} | {report['elapsed_seconds']:.2f}s")
    print(
        f"{item['input']} input = {item['accepted']} accepted + "
        f"{item['rejected']} rejected + {item['duplicates']} duplicates"
    )
