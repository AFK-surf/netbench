#!/usr/bin/env python3
"""Recompute the comparison and paired CSV from the checked-in Linux runs."""
import argparse
import csv
import json
from pathlib import Path
import re
from statistics import median

import bench
import send_control

NAMES = {"kv_cluster": "KV", "gateway_mesh": "4a", "gateway_mesh_hol": "4b"}
METRICS = ["req_s", "p99_ms", "p999_ms", "rss_mib", "user_s", "sys_s", "vol", "invol"]
HEAVY = ["heavy_p50_ms", "heavy_p99_ms"]


def binary_hashes(builds):
    return {path: sha for sha, path in re.findall(r"^([0-9a-f]{64})  (\S+)$", builds, re.M)}


def load(path, builds, diagnostic=False, *, normal_only=False):
    """Validate the complete rotated schedule and binary identities without rebuilding."""
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rounds = max(r["round"] for r in rows)
    groups = {}
    version = bench.version()
    hashes = binary_hashes(builds)
    for row, key in zip(rows, bench.plan(rounds, normal_only=normal_only), strict=True):
        _, regime, scenario, runtime, every = key
        expected = bench.expected_for(key, version, cpus=rows[0]["cluster_cpuset"], hashes=hashes)
        bench.validate(row, expected)
        bench.check_usage(row, diagnostic)
        name = runtime + (f"/{every}" if every else "")
        groups.setdefault((regime, NAMES[scenario], name), []).append(row)
    return groups, rounds


def metrics(r):
    prefix = "" if r["scenario"] == "kv_cluster" else "fast_"
    return (r["qps"], r[prefix + "p99_us"] / 1000, r[prefix + "p999_us"] / 1000,
            r["total_rss_kb"] / 1024, *(r["cluster_usage"][k] for k in bench.USAGE))


def latency_ms(value):
    # An even number of integer-microsecond samples can give a half-microsecond median.
    return f"{value:.4f}".removesuffix("0")


def change(a, b):
    return 100 * (a / b - 1)


def verdict(delta, idx):
    gain = delta if idx == 0 else -delta
    return "W" if gain > 3 + 1e-9 else "L" if gain < -3 - 1e-9 else "T"


def table(title, labels):
    print(f"\n## {title}\n")
    print("| " + " | ".join(labels) + " |")
    print("|---" + "|---:" * (len(labels) - 1) + "|")


def line(*cells):
    print("| " + " | ".join(map(str, cells)) + " |")


def controls(folder, builds, rounds, cpus, *, normal_only=False):
    """Check identities for the three builds before comparing the send paths."""
    hashes = {"current": binary_hashes(builds)}
    blocks = (folder / "control-build.log").read_text().split("control ")[1:]
    for name, block in zip(("old", "locked"), blocks, strict=True):
        label, log = block.split("\n", 1)
        if name != label:
            raise ValueError(f"expected build {name}, got {label}")
        hashes[name] = binary_hashes(log)
        for driver in ("harness/bench_kv", "harness/bench_gateway"):
            hashes[name][driver] = hashes["current"][driver]
    rows = (folder / "control.jsonl").read_text().splitlines()
    order = send_control.plan(rounds, normal_only=normal_only)
    metadata = send_control.metadata()
    groups = {}
    for raw, (key, variant) in zip(rows, order, strict=True):
        row = json.loads(raw)
        expected = bench.expected_for(key, dict(variant=variant, **metadata), cpus=cpus, hashes=hashes[variant])
        bench.validate(row, expected)
        bench.check_usage(row, False)
        groups.setdefault((key[1], NAMES[key[2]]), {}).setdefault(variant, []).append(row)
    table("Send controls", ["Regime", "Case", "Build", "req/s", "P99 ms", "Heavy P99 ms", "RSS MiB"])
    for case, versions in groups.items():
        for name, data in versions.items():
            qps, p99, _, rss, *_ = [median(col) for col in zip(*map(metrics, data))]
            heavy = latency_ms(median(r["heavy_p99_us"] for r in data) / 1000) if case[1] != "KV" else "—"
            line(*case, name, f"{qps:,.1f}", latency_ms(p99), heavy, f"{rss:.3f}")
    table("Send changes by paired round", ["Regime", "Case", "From", "To", "req/s", "P99", "Heavy P99", "RSS"])
    for case, versions in groups.items():
        fields = ("qps", "p99_us" if case[1] == "KV" else "fast_p99_us", "heavy_p99_us", "total_rss_kb")
        for a, b in (("old", "locked"), ("locked", "current"), ("old", "current")):
            cells = []
            for i, field in enumerate(fields):
                if field not in versions[a][0]:
                    cells.append("—")
                    continue
                ds = [change(y[field], x[field]) for x, y in zip(versions[a], versions[b], strict=True)]
                votes = [verdict(d, i) for d in ds]
                counts = "/".join(str(votes.count(k)) for k in "WTL")
                cells.append(f"{median(ds):+.1f}% ({counts})")
            line(*case, a, b, *cells)
    print("\nEach percentage is the median of the paired changes, with W/T/L for the second build.")


def compare(groups, csv_path, rev):
    table("aio versus each reference", ["Regime", "Case", "Variant", "Reference",
                                       "req/s ↑", "P99 ↓", "P99.9 ↓", "RSS ↓"])
    costs = []
    with csv_path.open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["pion_native_sha", "round", "regime", "case", "variant", "reference",
                         "started_utc", "ref_started_utc",
                         "start_busy_pct", "ref_start_busy_pct", "after_busy_pct", "ref_after_busy_pct",
                         *(k + suffix for k in METRICS + HEAVY for suffix in ("", "_ref", "_delta_pct"))])
        for (regime, case, name), tests in groups.items():
            if not name.startswith("pion_aio"):
                continue
            for ref in bench.REFERENCES + (["pion_aio"] if "/" in name else []):
                bases = groups[regime, case, ref]
                deltas = []
                for a, b in zip(tests, bases, strict=True):
                    pairs = list(zip(metrics(a), metrics(b)))
                    if case != "KV":
                        pairs.extend((a[k] / 1000, b[k] / 1000) for k in ("heavy_p50_us", "heavy_p99_us"))
                    deltas.append([change(x, y) for x, y in pairs])
                    writer.writerow([rev, a["round"], regime, case, name, ref,
                                     a["started_utc"], b["started_utc"],
                                     a["cpu_busy_pct"], b["cpu_busy_pct"], a["cpu_after_pct"], b["cpu_after_pct"],
                                     *(v for x, y in pairs for v in (round(x, 6), round(y, 6), round(change(x, y), 4))),
                                     *([""] * (3 * len(HEAVY)) if case == "KV" else [])])
                cells = []
                for i in range(len(METRICS)):
                    delta = change(median(metrics(r)[i] for r in tests), median(metrics(r)[i] for r in bases))
                    if i >= 4:
                        cells.append(f"{delta:+.1f}%")
                        continue
                    votes = [verdict(ds[i], i) for ds in deltas]
                    counts = "/".join(str(votes.count(k)) for k in "WTL")
                    cells.append(f"{delta:+.1f}% {verdict(delta, i)} ({counts})")
                line(regime, case, name, ref, *cells[:4])
                costs.append((regime, case, name, ref, *cells[4:]))
    table("Cluster CPU and switch changes", ["Regime", "Case", "Variant", "Reference",
                                             "User s", "Sys s", "Voluntary", "Involuntary"])
    for cost in costs:
        line(*cost)


def check_effect(groups):
    table("Gateway heavy request medians", ["Regime", "Case", "Variant", "P50 ms", "P99 ms"])
    for key, rows in groups.items():
        if key[1] != "KV":
            line(*key, *(latency_ms(median(r[k] for r in rows) / 1000) for k in ("heavy_p50_us", "heavy_p99_us")))
    table("4b checks paired with checks off", ["Regime", "Interval", "req/s", "Fast P99",
                                              "Fast P99.9", "Heavy P50", "Heavy P99"])
    for (regime, case, variant), tests in groups.items():
        if "/" not in variant:
            continue
        bases = groups[regime, case, "pion_aio"]
        cells = []
        for key in ("qps", "fast_p99_us", "fast_p999_us", "heavy_p50_us", "heavy_p99_us"):
            delta = [change(a[key], b[key]) for a, b in zip(tests, bases, strict=True)]
            cells.append(f"{median(delta):+.1f}% [{min(delta):+.1f}, {max(delta):+.1f}]")
        line(regime, variant.split("/")[1], *cells)
    print("\nEach cell is the median of same-round percentage changes [minimum, maximum]. "
          "The range spans all rounds. The comparison with each reference divides separate medians, "
          "so its percentages can differ and even change sign.")
    print("\nThe next table lists each triple in the order checks off / 32768 / 65536.")
    table("4b by round",
          ["Regime", "Round", "req/s", "Fast P99 ms", "Fast P99.9 ms", "Heavy P50 ms",
           "Heavy P99 ms", "Host busy before %", "After %"])
    for regime in dict.fromkeys(key[0] for key in groups):
        variants = [groups[regime, "4b", name] for name in ("pion_aio", "pion_aio/32768", "pion_aio/65536")]
        for trio in zip(*variants, strict=True):
            cells = []
            for field in ("qps", "fast_p99_us", "fast_p999_us", "heavy_p50_us", "heavy_p99_us",
                          "cpu_busy_pct", "cpu_after_pct"):
                if field.endswith("_us"):
                    cells.append(" / ".join(f"{r[field] / 1000:.3f}" for r in trio))
                else:
                    cells.append(" / ".join(str(r[field]) for r in trio))
            line(regime, trio[0]["round"], *cells)


def footprint(builds):
    table("Sizes and application source", ["Binary", "Implementation", "Built KB", "Stripped KB",
                                           "Physical LOC", "Effective LOC"])
    for app in ("kv_cluster", "gateway_mesh"):
        data = {}
        for runtime, _ in bench.BASE:
            pattern = rf"{runtime}_build_{app}_ms=\d+ size=(\d+) stripped=(\d+)"
            size, stripped = map(int, re.search(pattern, builds).groups())
            paths = bench.sources(runtime, app)
            lines = [s.strip() for p in paths for s in p.read_text().splitlines()]
            comment = "#" if runtime == "beamc" else "//"
            loc = sum(1 for s in lines if s and not s.startswith(comment))
            data[runtime] = (size / 1000, stripped / 1000, len(lines), loc)
            line(app, runtime, f"{size / 1000:.2f}", f"{stripped / 1000:.2f}", len(lines), loc)
        for ref in bench.REFERENCES:
            line(app, f"aio vs {ref}", *(f"{change(x, y):+.1f}%" for x, y in zip(data["pion_aio"], data[ref])))


def main(folder, pairs, *, normal_only=False):
    builds = (folder / "build.log").read_text()
    groups, rounds = load(folder / "formal.jsonl", builds, normal_only=normal_only)
    nodes, extra = load(folder / "nodes.jsonl", builds, True, normal_only=normal_only)
    rev = bench.version()["pion_native_sha"]
    print(f"# Linux results · pion-native `{rev}`\n")
    print(f"{rounds} rotated rounds. The absolute results table shows medians of per-run values. "
          "Gateway percentiles there cover fast requests. RSS sums individual process peaks. "
          "CPU and OS switch counts include startup, warm-up and shutdown. "
          "The last column counts launches with post-run host CPU busy ≥30%. All are retained.\n")
    print("Deltas use 100 × (variant median / reference median − 1). "
          "W/T/L means better / within ±3% / worse in the indicated direction. "
          "Parentheses give the W/T/L counts across matched rounds. "
          "This descriptive band is independent of statistical significance. "
          "Bare `pion_aio` means checks off. The suffix is iterations per check.\n")
    print("See [methods and interpretation](../../PION_AIO.md) and [paired values](pairs.csv).")
    table("Absolute results", ["Regime", "Case", "Variant", "req/s", "P99 ms", "P99.9 ms", "RSS MiB",
                               "User s", "Sys s", "Voluntary", "Involuntary", "Busy after"])
    for key, rows in groups.items():
        m = [median(col) for col in zip(*map(metrics, rows))]
        line(*key, f"{m[0]:,.1f}", latency_ms(m[1]), latency_ms(m[2]),
             *(f"{v:.3f}" for v in m[3:6]), *m[6:],
             sum(r["cpu_after_pct"] >= 30 for r in rows))
    compare(groups, pairs, rev)
    check_effect(groups)
    if (folder / "control.jsonl").exists():
        cpus = next(iter(groups.values()))[0]["cluster_cpuset"]
        controls(folder, builds, rounds, cpus, normal_only=normal_only)
    footprint(builds)
    print(f"\n## Per-node diagnostics\n\nThe following tables use only [nodes.jsonl](nodes.jsonl) "
          f"({extra} separate run{'s' if extra != 1 else ''} per configuration). "
          "Each role shows user s / system s / voluntary / involuntary switches, including its RSS wrapper. "
          "Multiple observations of the same role are summarized by the median.")
    for app, roles in (("KV", ["coord", "shard0", "shard1", "shard2"]),
                       ("Gateway", ["gateway", "auth", "backend0", "backend1"])):
        table(f"{app} by node", ["Regime", "Case", "Variant", *roles])
        for key, rows in nodes.items():
            if (key[1] == "KV") != (app == "KV"):
                continue
            cells = []
            for role in roles:
                u, s, v, i = (median(row["node_usage"][role][k] for row in rows) for k in bench.USAGE)
                cells.append(f"{u:.3f} / {s:.3f} / {v} / {i}")
            line(*key, *cells)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--normal-only", action="store_true",
                        help="validate the unpinned schedule used by bench.py --normal-only")
    args = parser.parse_args()
    main(args.folder, args.pairs, normal_only=args.normal_only)
