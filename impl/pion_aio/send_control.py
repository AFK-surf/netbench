#!/usr/bin/env python3
"""Isolate the aio upgrade and removal of send locks. See docs/PION_AIO.md."""
import argparse
from itertools import permutations
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory

import bench
import run_one

ORDERS = list(permutations(("old", "locked", "current")))


def plan(rounds, *, normal_only=False):
    """Use the main workload rotation. Each send order occurs once per six rounds."""
    for key in bench.plan(rounds, normal_only=normal_only):
        if key[3:] == ("pion_aio", 0):
            for variant in ORDERS[(key[0] - 1) % len(ORDERS)]:
                yield key, variant


def prepare(root, binaries):
    # run_one resolves executables relative to itself. Keep the tested tree intact.
    for path in ("scripts/run_one.py", "harness/bench_kv", "harness/bench_gateway",
                 "harness/cpu_burner", "harness/rss_wrap"):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        copy2(bench.ROOT / path, root / path)
    dest = root / "impl/pion_aio/bin"
    dest.mkdir(parents=True)
    for app in ("kv_cluster", "gateway_mesh"):
        copy2(binaries / app, dest / app)


def metadata():
    return dict(runner_sha256=run_one.sha256_file(bench.ROOT / "scripts/run_one.py"),
                plan_sha256=run_one.sha256_file(Path(__file__)))


def collect(args, tmp):
    for name, path in (("old", args.old), ("locked", args.locked), ("current", bench.HERE / "bin")):
        prepare(tmp / name, path)
    hashes = metadata()
    order = [(key, tmp / variant, dict(variant=variant, **hashes))
             for key, variant in plan(args.rounds, normal_only=args.normal_only)]
    bench.collect_runs(args.out, order, args.seconds, max_wait=args.max_wait)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="JSONL file, separate from the main schedule")
    parser.add_argument("--old", type=Path, required=True, help="directory of old binaries")
    parser.add_argument("--locked", type=Path, required=True, help="new aio with original send locks")
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--seconds", type=int, default=360)
    parser.add_argument("--max-wait", type=int)
    parser.add_argument("--normal-only", action="store_true")
    options = parser.parse_args()
    if options.rounds < 1 or options.seconds <= 0 or (options.max_wait is not None and options.max_wait <= 0):
        parser.error("rounds and time budgets must be positive")
    with TemporaryDirectory(dir=options.out.parent) as folder:
        collect(options, Path(folder).resolve())
