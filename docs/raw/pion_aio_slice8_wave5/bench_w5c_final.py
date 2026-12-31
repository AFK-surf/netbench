#!/usr/bin/env python3
"""Wave 5 Stage C-3: unified 920-run (460-pair) AB/BA runner reusing bench_slice8.run_single."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


PLAN_COUNTS = [
    ("kv_cluster", "normal", 30),
    ("kv_cluster", "oversub4c", 30),
    ("pubsub_mesh", "normal", 40),
    ("pubsub_mesh", "oversub4c", 50),
    ("raft_log", "normal", 90),
    ("raft_log", "oversub4c", 40),
    ("gateway_mesh", "normal", 60),
    ("gateway_mesh", "oversub4c", 40),
    ("gateway_mesh_hol", "normal", 40),
    ("gateway_mesh_hol", "oversub4c", 40),
]


def load_bs8(repo_root: Path):
    scripts_dir = str(repo_root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("bench_slice8", repo_root / "impl/pion_aio/bench_slice8.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_plan(repo_root: Path, aio_rev: str, pionc_version: str) -> list[dict]:
    plan = []
    for sc, reg, rounds in PLAN_COUNTS:
        app = "gateway_mesh" if sc == "gateway_mesh_hol" else sc
        for rd in range(1, rounds + 1):
            order = ("pion", "pion_aio") if rd % 2 == 1 else ("pion_aio", "pion")
            for pos, var in enumerate(order):
                bdir = repo_root / "impl" / var / "bin"
                bpath = bdir / app
                spath = bdir / f"{app}.stripped"
                plan.append({
                    "experiment": "w5c_final_920",
                    "scenario": sc,
                    "regime": reg,
                    "round": rd,
                    "pos": pos,
                    "runtime": var,
                    "variant": var,
                    "binary": str(bpath),
                    "stripped": str(spath),
                    "aio_rev": aio_rev if var == "pion_aio" else "",
                    "pionc_version": pionc_version,
                    "go_version": "",
                })
    return plan


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--aio-rev", required=True)
    ap.add_argument("--pionc-version", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-busy", type=float, default=10.0)
    ap.add_argument("--gate-window", type=float, default=1.0)
    ap.add_argument("--after-window", type=float, default=0.2)
    ap.add_argument("--poll-sleep", type=float, default=1.0)
    ap.add_argument("--max-wait", type=float, default=600.0)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    bs8 = load_bs8(args.repo.resolve())
    plan = make_plan(args.repo.resolve(), args.aio_rev, args.pionc_version)
    args.out.parent.mkdir(parents=True, exist_ok=True)

    existing = []
    if args.resume and args.out.exists():
        existing = [json.loads(ln) for ln in args.out.read_text(encoding="utf-8").splitlines() if ln.strip()]
        print(f"Resuming from {len(existing)}/{len(plan)}", flush=True)
    elif args.out.exists():
        args.out.unlink()

    total = len(plan)
    for idx in range(len(existing), total):
        s = plan[idx]
        gate, t_before = bs8.wait_cpu_gate(args.max_busy, args.gate_window, args.poll_sleep, args.max_wait)
        started = datetime.now(timezone.utc).isoformat()
        row = bs8.run_single(s, args.workers)
        t_after = bs8.cpu_times()
        time.sleep(args.after_window)
        t_after2 = bs8.cpu_times()
        row.update(gate)
        row["started_utc"] = started
        during = bs8.busy_pct(t_before, t_after)
        after_b = bs8.busy_pct(t_after, t_after2)
        retries = 0
        while after_b is None:
            if retries >= 20:
                raise RuntimeError("cpu_after_pct sampling failed")
            retries += 1
            time.sleep(0.05)
            t_after2 = bs8.cpu_times()
            after_b = bs8.busy_pct(t_after, t_after2)
        if during is not None:
            row["cpu_during_pct"] = round(during, 4)
        row["cpu_after_pct"] = round(after_b, 4)
        row["load1_after"] = round(os.getloadavg()[0], 4)
        with args.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
            f.flush()
            os.fsync(f.fileno())
        if (idx + 1) % 10 == 0 or idx < 6 or idx == total - 1:
            mk = bs8.metric_key(s["scenario"])
            print(
                f"[{idx + 1:3d}/{total}] {s['scenario']:16s} {s['regime']:9s} r{s['round']:02d} p{s['pos']} "
                f"{s['variant']:8s} {mk}={row[mk]:10.1f} rss={row['total_rss_mb']:5.2f}MiB "
                f"cpu={gate['cpu_before_pct']:.1f}%->{row['cpu_after_pct']:.1f}% wait={gate['gate_seconds']:.1f}s",
                flush=True,
            )
    print(f"DONE {total}/{total} rows -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
