#!/usr/bin/env python3
"""Opt-in Linux comparison. Append one gated, validated run at a time."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_one

REFERENCES = ["go", "pion", "beamc"]
BASE = [(runtime, 0) for runtime in REFERENCES + ["pion_aio"]]
SCENARIOS = ["kv_cluster", "gateway_mesh", "gateway_mesh_hol"]
REGIMES = ["normal", "oversub4c"]
USAGE = ("ru_utime", "ru_stime", "ru_nvcsw", "ru_nivcsw")


def plan(rounds, *, normal_only=False):
    """Rotate the first implementation, scenario, and pinning regime across rounds."""
    regimes = ["normal"] if normal_only else REGIMES
    for r in range(rounds):
        for regime in regimes[::1 if r % 2 == 0 else -1]:
            for i in range(len(SCENARIOS)):
                scenario = SCENARIOS[(r + i) % len(SCENARIOS)]
                variants = BASE
                if scenario == "gateway_mesh_hol":
                    variants = BASE + [("pion_aio", 32768), ("pion_aio", 65536)]
                offset = r % len(variants)
                for runtime, interval in variants[offset:] + variants[:offset]:
                    yield (r + 1, regime, scenario, runtime, interval)


def cpu_times():
    # Linux accounts for guest time within user/nice. Count it just once.
    with open("/proc/stat") as f:
        ticks = list(map(int, f.readline().split()[1:9]))
    return sum(ticks), ticks[3] + ticks[4]


def busy(a, b):
    return 100 * (1 - (b[1] - a[1]) / (b[0] - a[0]))


def gate(deadline):
    start = time.monotonic()
    while time.monotonic() < deadline:
        a = cpu_times()
        time.sleep(2)
        b = cpu_times()
        if busy(a, b) < 30 and not Path("/tmp/beamc-bench.lock").exists():
            return dict(cpu_busy_pct=round(busy(a, b), 4), load1=os.getloadavg()[0],
                        gate_seconds=round(time.monotonic() - start, 2)), b
    return None, None


def sources(runtime, app):
    if runtime == "beamc":
        return [ROOT / "impl/elixir/lib" / f"{app}.ex"]
    if runtime == "go":
        return [ROOT / "impl/go/cmd" / app / "main.go"]
    paths = [ROOT / "impl" / runtime / app / "src/main.pion"]
    if runtime == "pion_aio":
        paths += sorted((HERE / "wire/src").glob("*.pion"))
    return paths


def version():
    revisions = set()
    for name in ["kv_cluster", "gateway_mesh", "wire"]:
        pkg = HERE / name
        lock = tomllib.loads((pkg / "pion.lock").read_text())
        rev, = [p["rev"] for p in lock["package"] if p["name"] == "aio"]
        revisions.add(rev)
        revisions.add(tomllib.loads((pkg / "pion.toml").read_text())["dependencies"]["aio"]["rev"])
    sha, = revisions
    files = {path for runtime, _ in BASE for app in SCENARIOS[:2] for path in sources(runtime, app)}
    files.add(ROOT / "scripts/run_one.py")
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(files))).hexdigest()
    return dict(pion_native_sha=sha, source_sha256=digest)


def validate(row, expected):
    for key, value in expected.items():
        if row[key] != value:
            raise ValueError(f"{key}: got {row[key]}, expected {value}")
    if not 0 <= row["cpu_busy_pct"] < 30 or not row["gate_seconds"] >= 2:
        raise ValueError("CPU gate failed")
    if not all(0 <= row[k] <= 100 for k in ("cpu_during_pct", "cpu_after_pct")):
        raise ValueError("invalid CPU reading")
    # The driver prints elapsed seconds to four places and req/s to one.
    rate, elapsed = row["qps"], row["elapsed_s"]
    rounding = 0.05 * elapsed + 0.00005 * rate + 0.0000025
    if not (math.isfinite(rate) and math.isfinite(elapsed) and rate > 0 and elapsed > 0
            and abs(rate * elapsed - row["reqs"]) <= rounding):
        raise ValueError("request count, throughput and elapsed time disagree")
    prefix = "" if row["scenario"] == "kv_cluster" else "fast_"
    times = [row[prefix + k + "_us"] for k in ("p50", "p95", "p99", "p999", "max")]
    if times != sorted(times) or times[0] <= 0 or not all(map(math.isfinite, times)):
        raise ValueError("invalid latency distribution")
    rss = row["node_rss_kb"]
    roles = ({"coord", "shard0", "shard1", "shard2"} if row["scenario"] == "kv_cluster"
             else {"gateway", "auth", "backend0", "backend1"})
    if set(rss) != roles or min(rss.values()) <= 0 or sum(rss.values()) != row["total_rss_kb"]:
        raise ValueError(f"invalid Peak RSS readings: {rss}")
    if row["node_exit"] != dict.fromkeys(rss, 0) or row["cluster_usage"]["ru_utime"] <= 0:
        raise ValueError("incomplete node audit")
    if row["runtime"] == "pion_aio":
        if row["aio_check_every"] != row["interval"] or set(row["aio_nodes"]) != set(rss):
            raise ValueError("aio configuration mismatch")
        workers = row["workers_per_node"]
        for name, node in row["aio_nodes"].items():
            every = row["interval"] if name.startswith("backend") else 0
            role = name.rstrip("012")
            legacy = f"role={role} backend=fibers cores={workers} check_every={every} "
            pool = (f"role=backend backend=fibers io_cores=1 compute_workers={workers} "
                    f"check_every=0 mode=pool ")
            valid_info = node["io_info"].startswith(legacy) or (
                role == "backend" and every == 0 and node["io_info"].startswith(pool)
            )
            if node["io_uring_fds"] <= 0 or not valid_info:
                raise ValueError(f"invalid backend: {name} {node}")
    if row["scenario"] == "kv_cluster":
        if not re.fullmatch(r"661:[0-9a-f]{14},668:[0-9a-f]{14},671:[0-9a-f]{14}", row["digest"]):
            raise ValueError(f"invalid shard counts or digest: {row['digest']}")
        if not re.fullmatch(r"[0-9a-f]{16}", row["resp_hash"]) or row["gets"] + row["puts"] != 80000:
            raise ValueError("KV response XOR or request count invalid")
    else:
        target = (28518, 1482) if row["scenario"] == "gateway_mesh" else (5683, 317)
        if (row["fast_reqs"], row["heavy_reqs"]) != target:
            raise ValueError("gateway plan changed")
        heavy = [row["heavy_" + k + "_us"] for k in ("p50", "p99", "max")]
        if heavy != sorted(heavy) or heavy[0] <= 0 or not all(map(math.isfinite, heavy)):
            raise ValueError("invalid heavy latency distribution")


def expected_for(key, metadata, *, cpus=None, hashes=None, root=ROOT):
    r, regime, scenario, runtime, interval = key
    pinned = regime == "oversub4c"
    harness = "bench_kv" if scenario == "kv_cluster" else "bench_gateway"
    cpus = cpus or run_one.read_proc_cpuset("self")
    sut = str(run_one.sut_binary_path(runtime, scenario).relative_to(ROOT))
    driver = f"harness/{harness}"

    def sha(path):
        return hashes[path] if hashes is not None else run_one.sha256_file(root / path)

    return dict(**metadata, round=r, regime=regime, scenario=scenario, runtime=runtime,
                interval=interval, errors=0, workers_per_node=4, burners_alive=4 if pinned else 0,
                cluster_cpuset="0-3" if pinned else cpus, harness_cpuset="4-7" if pinned else cpus,
                conns=256 if scenario == "kv_cluster" else 128,
                reqs=dict(kv_cluster=80000, gateway_mesh=30000, gateway_mesh_hol=6000)[scenario],
                sut_binary_path=sut, sut_binary_sha256=sha(sut),
                harness_binary_path=driver, harness_binary_sha256=sha(driver))


def per_node_run(argv):
    """Diagnostic only. Reap one wrapper at a time after the harness exits."""
    from contextlib import redirect_stdout
    from io import StringIO
    import resource
    from unittest.mock import patch

    usage = {}
    wait_and_rss = run_one.wait_and_rss

    def wait_each(nodes, timeout):
        deadline = time.monotonic() + timeout
        for name, proc, *_ in nodes:
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            try:
                proc.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                break  # the normal cleanup path will report the failed node
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            usage[name] = {k: getattr(after, k) - getattr(before, k) for k in USAGE}
        return wait_and_rss(nodes, timeout=max(0.01, deadline - time.monotonic()))

    ns = run_one.parse_args(argv)
    output = StringIO()
    with patch.object(run_one, "wait_and_rss", wait_each), redirect_stdout(output):
        run_one.run_scenario(ns.scenario, ns.runtime, ns.workers, ns.quick, ns.regime,
                             ns.aio_check_every, ns.audit_nodes)
    return dict(json.loads(output.getvalue()), node_usage=usage)


def check_usage(row, per_node):
    if ("node_usage" in row) != per_node:
        raise ValueError("keep diagnostic runs in a separate file")
    for usage in [row["cluster_usage"], *row.get("node_usage", {}).values()]:
        if set(usage) != set(USAGE) or not all(math.isfinite(n) and n >= 0 for n in usage.values()):
            raise ValueError("invalid resource usage")
    if per_node:
        usage = row["node_usage"]
        if set(usage) != set(row["node_exit"]):
            raise ValueError("missing node usage")
        for key, total in row["cluster_usage"].items():
            if abs(sum(node[key] for node in usage.values()) - total) > 1e-5:
                raise ValueError(f"node {key} does not add up to cluster usage")


def collect(out, rounds, seconds, per_node=False, max_wait=None, *, normal_only=False):
    metadata = version()
    order = [(key, ROOT, metadata) for key in plan(rounds, normal_only=normal_only)]
    collect_runs(out, order, seconds, per_node=per_node, max_wait=max_wait)


def collect_runs(out, order, seconds, *, per_node=False, max_wait=None):
    """Apply the same gate, runner and audit to each scheduled binary tree."""
    deadline = time.monotonic() + seconds
    existing = out.read_text().splitlines() if out.exists() else []
    if len(existing) > len(order):
        raise ValueError("more results than planned")
    for i, (key, root, metadata) in enumerate(order):
        r, regime, scenario, runtime, interval = key
        expected = expected_for(key, metadata, root=root)
        if i < len(existing):
            row = json.loads(existing[i])
            validate(row, expected)
            check_usage(row, per_node)
            continue
        host, before = gate(min(deadline, time.monotonic() + max_wait) if max_wait else deadline)
        if host is None:
            print(f"Stopped at {i}/{len(order)} before starting the next run. Resume with the same path.")
            return
        argv = [scenario, "--runtime", runtime, "4", "--regime", regime,
                "--aio-check-every", str(interval), "--audit-nodes"]
        started = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        print(f"Starting {i+1}/{len(order)} {key} at {started}", flush=True)
        if per_node:
            row = per_node_run(argv)
        else:
            cmd = [sys.executable, root / "scripts/run_one.py", *argv]
            result = subprocess.check_output(cmd, text=True)
        after = cpu_times()
        time.sleep(0.5)
        if not per_node:
            row = json.loads(result)
        row.update(**metadata, **host, round=r, interval=interval, started_utc=started,
                   cpu_during_pct=round(busy(before, after), 4),
                   cpu_after_pct=round(busy(after, cpu_times()), 4))
        validate(row, expected)
        check_usage(row, per_node)
        with out.open("a") as f:
            print(json.dumps(row, separators=(",", ":")), file=f)
        print(f"{i+1}/{len(order)} {key} busy={host['cpu_busy_pct']:.4f}% QPS={row['qps']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="JSONL path, resumes a verified prefix")
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--normal-only", action="store_true",
                        help="run only the unpinned schedule on hosts without CPUs 0-7")
    parser.add_argument("--per-node", action="store_true",
                        help="separate diagnostic file with user/system CPU and switches for each node")
    parser.add_argument("--seconds", type=int, default=360, help="time budget for starting new runs")
    parser.add_argument("--max-wait", type=int, help="stop cleanly after waiting this many seconds for one slot")
    args = parser.parse_args()
    if args.rounds < 1 or args.seconds <= 0 or (args.max_wait is not None and args.max_wait <= 0):
        parser.error("rounds and time budgets must be positive")
    collect(args.out, args.rounds, args.seconds, args.per_node, args.max_wait, normal_only=args.normal_only)
