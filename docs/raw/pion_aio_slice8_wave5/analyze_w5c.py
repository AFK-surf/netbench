#!/usr/bin/env python3
"""Analyze Wave 5 Stage C results (C-1 pubsub_peer_try check & C-3 920-run AB/BA)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median


EXPECTED_C3 = {
    ("kv_cluster", "normal"): 30,
    ("kv_cluster", "oversub4c"): 30,
    ("pubsub_mesh", "normal"): 40,
    ("pubsub_mesh", "oversub4c"): 50,
    ("raft_log", "normal"): 90,
    ("raft_log", "oversub4c"): 40,
    ("gateway_mesh", "normal"): 60,
    ("gateway_mesh", "oversub4c"): 40,
    ("gateway_mesh_hol", "normal"): 40,
    ("gateway_mesh_hol", "oversub4c"): 40,
}


def metric_key(sc: str) -> str:
    if sc == "kv_cluster":
        return "qps"
    if sc == "pubsub_mesh":
        return "deliveries_per_s"
    if sc == "raft_log":
        return "ops_per_s"
    return "qps"


def boot_paired_ci(ratios: list[float], iters: int = 20000, seed: int = 20261231) -> tuple[float, float, float]:
    n = len(ratios)
    obs = median(ratios)
    rng = random.Random(seed)
    meds = []
    for _ in range(iters):
        sample = [ratios[rng.randrange(n)] for _ in range(n)]
        meds.append(median(sample))
    meds.sort()
    lo = meds[int(0.025 * iters)]
    hi = meds[int(0.975 * iters)]
    return obs, lo, hi


def pct_delta_stats(rows_a: list[dict], rows_b: list[dict], key_fn, iters: int = 20000):
    by_r_a = {r.get("round", r.get("pair_id")): r for r in rows_a}
    by_r_b = {r.get("round", r.get("pair_id")): r for r in rows_b}
    rounds = sorted(set(by_r_a) & set(by_r_b))
    va = [key_fn(by_r_a[rd]) for rd in rounds]
    vb = [key_fn(by_r_b[rd]) for rd in rounds]
    med_a = median(va)
    med_b = median(vb)
    med_ratio = (med_a / med_b - 1.0) * 100.0
    paired = [(a / b - 1.0) * 100.0 for a, b in zip(va, vb)]
    pm, lo, hi = boot_paired_ci(paired, iters=iters)
    wins = sum(1 for a, b in zip(va, vb) if a > b)
    return {
        "n": len(rounds),
        "med_a": med_a,
        "med_b": med_b,
        "med_ratio_pct": med_ratio,
        "paired_med_pct": pm,
        "ci_lo": lo,
        "ci_hi": hi,
        "wins": wins,
    }


def cpu_s(r: dict) -> float:
    u = r["cluster_usage"]
    if "cpu_s" in u:
        return float(u["cpu_s"])
    return float(u["ru_utime"]) + float(u["ru_stime"])


def rss_mb(r: dict) -> float:
    if "total_rss_mb" in r:
        return float(r["total_rss_mb"])
    return float(r["total_rss_kb"]) / 1024.0


def analyze_c1(path: Path) -> None:
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"C-1 rows: {len(rows)}")
    errs = sum(1 for r in rows if r.get("errors", -1) != 0)
    xor_bad = sum(1 for r in rows if r.get("xor_ok") is not True or r.get("delivered") != r.get("expected"))
    shas = defaultdict(set)
    for r in rows:
        shas[r["variant"]].add(r.get("sut_binary_sha256", ""))
    cbs = [float(r.get("cpu_before", r.get("cpu_before_pct", -1))) for r in rows]
    print(f"errors={errs} xor_bad={xor_bad} cpu_before={min(cbs):.2f}%..{max(cbs):.2f}% (med {median(cbs):.2f}%)")
    for v, ss in sorted(shas.items()):
        print(f"  sha {v}: {len(ss)} unique -> {sorted(ss)}")

    by_v = defaultdict(list)
    for r in rows:
        by_v[r["variant"]].append(r)

    mk = "deliveries_per_s"
    for ref in ("pion", "pubsub_base"):
        n_pair = len({r.get("round", r.get("pair_id")) for r in by_v["pubsub_peer_try"]} & {r.get("round", r.get("pair_id")) for r in by_v[ref]})
        print(f"\n=== pubsub_peer_try vs {ref} (n={n_pair}, 20k bootstrap) ===")
        for label, fn in (
            ("throughput (msg/s)", lambda r: float(r[mk])),
            ("p50_us", lambda r: float(r["p50_us"])),
            ("p99_us", lambda r: float(r["p99_us"])),
            ("remote_p50_us", lambda r: float(r["remote_p50_us"])),
            ("remote_p99_us", lambda r: float(r["remote_p99_us"])),
            ("cpu_s", cpu_s),
            ("rss_mb", rss_mb),
        ):
            s = pct_delta_stats(by_v["pubsub_peer_try"], by_v[ref], fn)
            print(
                f"  {label:20s}: try={s['med_a']:10.2f} ref={s['med_b']:10.2f} | "
                f"med_ratio={s['med_ratio_pct']:+6.2f}% paired={s['paired_med_pct']:+6.2f}% "
                f"95%CI=[{s['ci_lo']:+6.2f}%, {s['ci_hi']:+6.2f}%] W={s['wins']}/{s['n']}"
            )

    vs_pion = pct_delta_stats(by_v["pubsub_peer_try"], by_v["pion"], lambda r: float(r[mk]))
    vs_base = pct_delta_stats(by_v["pubsub_peer_try"], by_v["pubsub_base"], lambda r: float(r[mk]))
    p99_vs_base = pct_delta_stats(by_v["pubsub_peer_try"], by_v["pubsub_base"], lambda r: float(r["p99_us"]))
    rp99_vs_base = pct_delta_stats(by_v["pubsub_peer_try"], by_v["pubsub_base"], lambda r: float(r["remote_p99_us"]))

    ok_pion = vs_pion["paired_med_pct"] >= -3.0
    ok_base = vs_base["paired_med_pct"] >= -5.0
    ok_p99 = p99_vs_base["paired_med_pct"] <= 10.0 and rp99_vs_base["paired_med_pct"] <= 10.0
    keep = ok_pion and ok_base and ok_p99
    print("\n=== AUTO-SELECT GATE ===")
    print(f"  vs pion paired >= -3.0%       : {vs_pion['paired_med_pct']:+.2f}% -> {'PASS' if ok_pion else 'FAIL'}")
    print(f"  vs pubsub_base paired >= -5.0%: {vs_base['paired_med_pct']:+.2f}% -> {'PASS' if ok_base else 'FAIL'}")
    print(f"  p99 vs base <= +10.0%         : {p99_vs_base['paired_med_pct']:+.2f}% -> {'PASS' if p99_vs_base['paired_med_pct'] <= 10.0 else 'FAIL'}")
    print(f"  remote_p99 vs base <= +10.0%  : {rp99_vs_base['paired_med_pct']:+.2f}% -> {'PASS' if rp99_vs_base['paired_med_pct'] <= 10.0 else 'FAIL'}")
    print(f"DECISION: {'KEEP pubsub_peer_try' if keep else 'DROP pubsub_peer_try'}")


def analyze_c3(path: Path) -> None:
    rows = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    print(f"C-3 rows: {len(rows)} (expected {sum(EXPECTED_C3.values()) * 2})")
    errs = sum(1 for r in rows if r.get("errors", -1) != 0)
    bad_exit = sum(1 for r in rows if any(rc != 0 for rc in r.get("node_exit", {}).values()))
    xor_bad = sum(
        1 for r in rows if r["scenario"] == "pubsub_mesh" and (r.get("xor_ok") is not True or r.get("delivered") != r.get("expected"))
    )
    raft_bad = sum(
        1 for r in rows if r["scenario"] == "raft_log" and (r.get("raft_ok") is not True or r.get("idx_contiguous") is not True)
    )
    cbs = [float(r["cpu_before_pct"]) for r in rows]
    cas = [float(r["cpu_after_pct"]) for r in rows]
    aio_nodes = sum(len(r["aio_nodes"]) for r in rows if r["runtime"] == "pion_aio")
    bad_fds = sum(
        1 for r in rows if r["runtime"] == "pion_aio"
        for nd in r["aio_nodes"].values() if int(nd.get("io_uring_fds", 0)) < 1
    )
    print(f"errors={errs} bad_exit={bad_exit} xor_bad={xor_bad} raft_bad={raft_bad} aio_nodes={aio_nodes} bad_fds={bad_fds}")
    print(f"cpu_before={min(cbs):.2f}%..{max(cbs):.2f}% (med {median(cbs):.2f}%) | cpu_after={min(cas):.2f}%..{max(cas):.2f}% (med {median(cas):.2f}%)")

    by_cell_var = defaultdict(list)
    shas = defaultdict(set)
    for r in rows:
        by_cell_var[(r["scenario"], r["regime"], r["variant"])].append(r)
        bin_app = "gateway_mesh" if r["scenario"] == "gateway_mesh_hol" else r["scenario"]
        shas[(r["variant"], bin_app)].add(r["sut_binary_sha256"])

    manifest_path = path.parent / "build_manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for (var, app), ss in sorted(shas.items()):
            assert len(ss) == 1, f"multiple SHAs for {(var, app)}: {sorted(ss)}"
            got = next(iter(ss))
            exp = manifest["binaries"][var][app]["sha256"]
            assert got == exp, f"SHA mismatch for {(var, app)}: got {got} != manifest {exp}"
        print(f"build_manifest SHA check OK: {len(shas)}/8 (variant, app) pairs match")

    print("\n| Scenario / regime | n | `pion_aio` med `[min..max]` | `pion` med `[min..max]` | med-ratio | paired-med `[95% CI]` | Wins | P50 / P99 (`aio` vs `pion`, ms) | CPU s (`aio` vs `pion`) | RSS MiB (`aio` vs `pion`) | Gate (-5%) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for (sc, reg), n_exp in EXPECTED_C3.items():
        ra = by_cell_var[(sc, reg, "pion_aio")]
        rp = by_cell_var[(sc, reg, "pion")]
        mk = metric_key(sc)
        st = pct_delta_stats(ra, rp, lambda r, m=mk: float(r[m]))
        va = [float(r[mk]) for r in ra]
        vp = [float(r[mk]) for r in rp]
        if sc == "pubsub_mesh":
            p50_a, p99_a = median(r["remote_p50_us"] for r in ra) / 1e3, median(r["remote_p99_us"] for r in ra) / 1e3
            p50_p, p99_p = median(r["remote_p50_us"] for r in rp) / 1e3, median(r["remote_p99_us"] for r in rp) / 1e3
            lat = f"{p50_a:.2f}/{p99_a:.2f} vs {p50_p:.2f}/{p99_p:.2f} (`rem`)"
        elif sc.startswith("gateway_mesh"):
            p50_a, p99_a = median(r["fast_p50_us"] for r in ra) / 1e3, median(r["fast_p99_us"] for r in ra) / 1e3
            hp99_a = median(r["heavy_p99_us"] for r in ra) / 1e3
            p50_p, p99_p = median(r["fast_p50_us"] for r in rp) / 1e3, median(r["fast_p99_us"] for r in rp) / 1e3
            hp99_p = median(r["heavy_p99_us"] for r in rp) / 1e3
            lat = f"{p50_a:.2f}/{p99_a:.2f} (`H:{hp99_a:.2f}`) vs {p50_p:.2f}/{p99_p:.2f} (`H:{hp99_p:.2f}`)"
        else:
            p50_a, p99_a = median(r["p50_us"] for r in ra) / 1e3, median(r["p99_us"] for r in ra) / 1e3
            p50_p, p99_p = median(r["p50_us"] for r in rp) / 1e3, median(r["p99_us"] for r in rp) / 1e3
            lat = f"{p50_a:.2f}/{p99_a:.2f} vs {p50_p:.2f}/{p99_p:.2f}"
        ca = median(cpu_s(r) for r in ra)
        cp = median(cpu_s(r) for r in rp)
        mra = median(rss_mb(r) for r in ra)
        mrp = median(rss_mb(r) for r in rp)
        if st["ci_lo"] >= -5.0:
            gate = "达标"
        elif st["paired_med_pct"] >= -5.0:
            gate = "未定"
        else:
            gate = "未达标"
        def fmt(v):
            return f"{v/1e6:.2f}M" if v >= 1e6 else f"{v/1e3:.1f}k"
        print(
            f"| `{sc}` `{reg}` | {st['n']}/{n_exp} | {st['med_a']:,.1f} `[{fmt(min(va))}..{fmt(max(va))}]` | "
            f"{st['med_b']:,.1f} `[{fmt(min(vp))}..{fmt(max(vp))}]` | {st['med_ratio_pct']:+.2f}% | "
            f"{st['paired_med_pct']:+.2f}% `[{st['ci_lo']:+.2f}%, {st['ci_hi']:+.2f}%]` | `{st['wins']}/{st['n']}` | "
            f"{lat} | {ca:.3f} vs {cp:.3f} | {mra:.2f} vs {mrp:.2f} | {gate} |"
        )

    total_lat = 0
    slower_lat = []
    faster_lat = 0
    for (sc, reg) in EXPECTED_C3:
        ra = by_cell_var[(sc, reg, "pion_aio")]
        rp = by_cell_var[(sc, reg, "pion")]
        for k in sorted(k for k in ra[0] if k.endswith("_us") and isinstance(ra[0][k], (int, float))):
            total_lat += 1
            st_l = pct_delta_stats(ra, rp, lambda r, lk=k: float(r[lk]))
            if st_l["ci_lo"] > 0:
                slower_lat.append((sc, reg, k, st_l))
            elif st_l["ci_hi"] < 0:
                faster_lat += 1
    print(f"\nLatency metrics (*_us): {len(slower_lat)}/{total_lat} statistically slower (ci_lo > 0), {faster_lat}/{total_lat} faster (ci_hi < 0)")
    for sc, reg, k, st_l in slower_lat:
        print(
            f"  slower: {sc} {reg} {k}: {st_l['paired_med_pct']:+.2f}% "
            f"[{st_l['ci_lo']:+.2f}%, {st_l['ci_hi']:+.2f}%] "
            f"({st_l['med_a'] / 1e3:.2f} vs {st_l['med_b'] / 1e3:.2f} ms)"
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("c1", "c3"))
    ap.add_argument("jsonl", type=Path)
    args = ap.parse_args()
    if args.mode == "c1":
        analyze_c1(args.jsonl)
    else:
        analyze_c3(args.jsonl)


if __name__ == "__main__":
    main()
