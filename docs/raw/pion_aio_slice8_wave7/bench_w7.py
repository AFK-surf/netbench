#!/usr/bin/env python3
"""Wave 7 preset closure matrix runner on single Linux host (all 5 scenarios x normal|oversub4c)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

WORK = Path(os.getcwd())
BASE_ROOT = WORK / "netbench_w6"
BIN_ROOT = WORK / "w7_bins"
RUSAGE_WRAP = WORK / "rusage_wrap"

sys.path.insert(0, str(BASE_ROOT / "scripts"))
import run_one


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def cpu_times() -> tuple[int, int]:
    with open("/proc/stat", "r", encoding="utf-8") as f:
        parts = [int(x) for x in f.readline().split()[1:]]
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    return sum(parts), idle


def busy_pct(a: tuple[int, int], b: tuple[int, int]) -> float:
    dt = b[0] - a[0]
    di = b[1] - a[1]
    if dt <= 0:
        return 100.0
    return max(0.0, min(100.0, 100.0 * (dt - di) / dt))


def wait_cpu_gate(max_busy: float = 10.0, gate_window: float = 1.2, poll_sleep: float = 2.0, max_wait: float = 600.0) -> float:
    deadline = time.monotonic() + max_wait
    last = None
    while True:
        a = cpu_times()
        time.sleep(gate_window)
        b = cpu_times()
        pct = busy_pct(a, b)
        last = pct
        if pct < max_busy:
            return pct
        if time.monotonic() >= deadline:
            raise RuntimeError(f"CPU gate timed out after {max_wait:.0f}s (last busy={last:.2f}%, limit={max_busy:.2f}%)")
        time.sleep(poll_sleep)


def spawn_rusage_node(name: str, binary: Path, args: list[str], tmp: Path, cpuset: str | None = None):
    rss_file = tmp / f"{name}.rss"
    usage_file = tmp / f"{name}.usage"
    cmd = [str(RUSAGE_WRAP), str(rss_file), str(usage_file), str(binary)] + args
    if cpuset is not None:
        cmd = ["taskset", "-c", cpuset] + cmd
    out_f = open(tmp / f"{name}.out", "wb")
    err_f = open(tmp / f"{name}.err", "wb")
    p = subprocess.Popen(cmd, stdout=out_f, stderr=err_f)
    return (name, p, out_f, err_f, rss_file, usage_file)


def wait_and_usage(nodes, timeout: float = 12.0) -> tuple[dict[str, dict], dict[str, int]]:
    deadline = time.monotonic() + timeout
    remaining = {p.pid: tup for tup in nodes for p in [tup[1]]}
    while remaining and time.monotonic() < deadline:
        done = [pid for pid, tup in remaining.items() if tup[1].poll() is not None]
        for pid in done:
            remaining.pop(pid)
        if remaining:
            time.sleep(0.02)
    for tup in remaining.values():
        try:
            tup[1].terminate()
        except Exception:
            pass
    if remaining:
        time.sleep(0.2)
    for tup in remaining.values():
        if tup[1].poll() is None:
            try:
                tup[1].kill()
                tup[1].wait(timeout=2.0)
            except Exception:
                pass
    node_usage = {}
    node_exit = {}
    for name, p, out_f, err_f, rss_file, usage_file in nodes:
        out_f.close()
        err_f.close()
        node_exit[name] = p.returncode
        try:
            u = json.loads(usage_file.read_text().strip())
        except Exception:
            u = {"rss_kb": 0, "utime": 0.0, "stime": 0.0, "vcsw": 0, "ivcsw": 0}
        u["cpu_s"] = round(u["utime"] + u["stime"], 6)
        u["exit"] = p.returncode
        node_usage[name] = u
    return node_usage, node_exit


def read_aio_info(nodes, scenario: str, variant: str, workers: int = 4) -> dict:
    info = {}
    allow_auth_nolanes = variant in ("gw_auth_c4", "gw_auth_c4_v0158")
    for name, wrapper, _, err_f, _, _ in nodes:
        pid = wrapper.pid
        child, = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        rings = 0
        for fd in Path(f"/proc/{child}/fd").iterdir():
            try:
                rings += os.readlink(fd) == "anon_inode:[io_uring]"
            except FileNotFoundError:
                pass
        threads = len(list(Path(f"/proc/{child}/task").iterdir()))
        lines = Path(err_f.name).read_text(errors="replace").splitlines()
        if not lines:
            raise RuntimeError(f"{name}: missing aio stderr banner")
        banner = lines[0]
        valid = run_one.validate_aio_banner(name, banner, workers, 0, scenario=scenario)
        fields = run_one._aio_banner_fields(banner) or {}
        if not valid and allow_auth_nolanes and name == "auth":
            valid = (
                fields.get("role") == "auth"
                and fields.get("backend") == "fibers"
                and fields.get("cores") == str(workers)
                and "lanes" not in fields
                and fields.get("check_every") == "0"
            )
        if not valid or rings < 1:
            raise RuntimeError(f"{name}: unexpected aio backend rings={rings} banner={banner!r}")
        if "lanes" in fields and rings != int(fields["lanes"]):
            raise RuntimeError(f"{name}: expected {fields['lanes']} io_uring fds, got {rings}")
        info[name] = {"io_info": banner, "io_uring_fds": rings, "os_threads": threads}
    return info


def run_one_w7(scenario: str, variant: str, binary: Path, regime: str, pair_id: int, slot: int,
               max_busy: float = 10.0, max_wait: float = 600.0) -> dict:
    workers = 4
    cpu_before = wait_cpu_gate(max_busy=max_busy, gate_window=1.2, poll_sleep=2.0, max_wait=max_wait)
    started_utc = datetime.now(timezone.utc).isoformat()
    cluster_pin = run_one.OVERSUB_CLUSTER_CPUSET if regime == "oversub4c" else None
    harness_pin = run_one.OVERSUB_HARNESS_CPUSET if regime == "oversub4c" else None
    ready_timeout = 30.0 if regime == "oversub4c" else 20.0
    is_aio = variant != "pion"

    burners = []
    try:
        if regime == "oversub4c":
            burner_bin = BASE_ROOT / "harness/cpu_burner"
            for _ in range(run_one.OVERSUB_BURNERS):
                burners.append(subprocess.Popen(
                    ["taskset", "-c", cluster_pin, str(burner_bin)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ))
            time.sleep(0.25)
            for idx, b in enumerate(burners):
                if b.poll() is not None:
                    raise RuntimeError(f"burner[{idx}] died rc={b.returncode}")
                b_cpu = run_one.read_proc_cpuset(b.pid)
                if b_cpu != cluster_pin:
                    raise RuntimeError(f"burner[{idx}] cpuset mismatch: {b_cpu}")

        with tempfile.TemporaryDirectory(prefix=f"nb_w7_{scenario}_{variant}_") as td:
            tmp = Path(td)
            nodes = []
            t_boot0 = time.monotonic()
            cpusets = set()
            try:
                expected_idx = None
                if scenario == "kv_cluster":
                    p_coord, p_s0, p_s1, p_s2 = run_one.alloc_ports(4)
                    for idx, sp in enumerate((p_s0, p_s1, p_s2)):
                        rf = tmp / f"shard{idx}.ready"
                        nodes.append(spawn_rusage_node(f"shard{idx}", binary, ["shard", str(sp), str(workers), str(rf)], tmp, cluster_pin))
                    for idx in range(3):
                        run_one.wait_file(tmp / f"shard{idx}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                    crf = tmp / "coord.ready"
                    nodes.append(spawn_rusage_node("coord", binary, ["coord", str(p_coord), str(workers), str(crf), str(p_s0), str(p_s1), str(p_s2)], tmp, cluster_pin))
                    run_one.wait_file(crf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = BASE_ROOT / "harness/bench_kv"
                    hcmd = [str(harness_bin), str(p_coord), "256", "80000", "8000", "4"]
                elif scenario == "pubsub_mesh":
                    c0, c1, c2, m0, m1, m2 = run_one.alloc_ports(6)
                    cports = [c0, c1, c2]
                    mports = [m0, m1, m2]
                    for idx in range(3):
                        rf = tmp / f"broker{idx}.ready"
                        peers = [mports[(idx + 1) % 3], mports[(idx + 2) % 3]]
                        nodes.append(spawn_rusage_node(
                            f"broker{idx}", binary,
                            [str(idx), str(cports[idx]), str(mports[idx]), str(workers), str(rf), str(peers[0]), str(peers[1])],
                            tmp, cluster_pin,
                        ))
                    for idx in range(3):
                        run_one.wait_file(tmp / f"broker{idx}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = BASE_ROOT / "harness/bench_pubsub"
                    hcmd = [str(harness_bin), str(c0), str(c1), str(c2), "200", "20", "4", "1000"]
                elif scenario == "raft_log":
                    p_lead, p_f1, p_f2 = run_one.alloc_ports(3)
                    for idx, fp in enumerate((p_f1, p_f2), 1):
                        rf = tmp / f"follower{idx}.ready"
                        nodes.append(spawn_rusage_node(f"follower{idx}", binary, ["follower", str(fp), str(workers), str(rf)], tmp, cluster_pin))
                    for idx in (1, 2):
                        run_one.wait_file(tmp / f"follower{idx}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                    lrf = tmp / "leader.ready"
                    nodes.append(spawn_rusage_node("leader", binary, ["leader", str(p_lead), str(workers), str(lrf), str(p_f1), str(p_f2)], tmp, cluster_pin))
                    run_one.wait_file(lrf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = BASE_ROOT / "harness/bench_raft"
                    hcmd = [str(harness_bin), str(p_lead), "64", "50000", "5000", "4"]
                    expected_idx = 55000
                elif scenario in ("gateway_mesh", "gateway_mesh_hol"):
                    p_gw, p_auth, p_b0, p_b1 = run_one.alloc_ports(4)
                    arf, b0rf, b1rf = tmp / "auth.ready", tmp / "b0.ready", tmp / "b1.ready"
                    b_extra = ["0"] if is_aio else []
                    nodes.append(spawn_rusage_node("auth", binary, ["auth", str(p_auth), str(workers), str(arf)], tmp, cluster_pin))
                    nodes.append(spawn_rusage_node("backend0", binary, ["backend", str(p_b0), str(workers), str(b0rf)] + b_extra, tmp, cluster_pin))
                    nodes.append(spawn_rusage_node("backend1", binary, ["backend", str(p_b1), str(workers), str(b1rf)] + b_extra, tmp, cluster_pin))
                    for rf in (arf, b0rf, b1rf):
                        run_one.wait_file(rf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    grf = tmp / "gw.ready"
                    nodes.append(spawn_rusage_node("gateway", binary, ["gateway", str(p_gw), str(workers), str(grf), str(p_auth), str(p_b0), str(p_b1)], tmp, cluster_pin))
                    run_one.wait_file(grf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = BASE_ROOT / "harness/bench_gateway"
                    if scenario == "gateway_mesh_hol":
                        hcmd = [str(harness_bin), str(p_gw), "128", "6000", "500", "5", "2000000", "4"]
                    else:
                        hcmd = [str(harness_bin), str(p_gw), "128", "30000", "2000", "5", "200000", "4"]
                else:
                    raise ValueError(scenario)

                boot_ms = (time.monotonic() - t_boot0) * 1000.0
                for _, p, *_ in nodes:
                    cs = run_one.read_proc_cpuset(p.pid)
                    if cs != "unknown":
                        cpusets.add(cs)
                if regime == "oversub4c" and cpusets != {cluster_pin}:
                    raise RuntimeError(f"cpuset mismatch: {cpusets}")

                aio_nodes = read_aio_info(nodes, scenario, variant, workers) if is_aio else None

                exec_hcmd = (["taskset", "-c", harness_pin] + hcmd) if harness_pin else hcmd
                t_h0 = time.monotonic()
                hres = subprocess.run(exec_hcmd, capture_output=True, text=True, timeout=180)
                harness_wall_s = time.monotonic() - t_h0
                burners_alive = sum(1 for b in burners if b.poll() is None)
                node_usage, node_exit = wait_and_usage(nodes, timeout=10.0)
                ended_utc = datetime.now(timezone.utc).isoformat()
                a_after = cpu_times()
                time.sleep(0.2)
                b_after = cpu_times()
                cpu_after = busy_pct(a_after, b_after)

                if regime == "oversub4c" and burners_alive != run_one.OVERSUB_BURNERS:
                    raise RuntimeError(f"burners_alive={burners_alive}")
                if hres.returncode != 0:
                    errs = {n: (tmp / f"{n}.err").read_text(errors="replace")[:400] for n, *_ in nodes}
                    raise RuntimeError(f"harness rc={hres.returncode}: {hres.stderr[:400]} errs={errs}")

                data = json.loads(hres.stdout.strip().splitlines()[-1])
                if int(data.get("errors", 0)) != 0:
                    raise RuntimeError(f"errors={data.get('errors')} for {scenario}/{regime}/{variant}")
                if scenario == "raft_log":
                    run_one.validate_raft_stat(data.get("stat", ""), expected_idx)
                for n, rc in node_exit.items():
                    if rc != 0 or node_usage[n]["rss_kb"] <= 0:
                        raise RuntimeError(f"node {n} rc={rc} rss={node_usage[n]['rss_kb']}")

                total_ut = sum(u["utime"] for u in node_usage.values())
                total_st = sum(u["stime"] for u in node_usage.values())
                total_vcsw = sum(u["vcsw"] for u in node_usage.values())
                total_ivcsw = sum(u["ivcsw"] for u in node_usage.values())
                total_rss_kb = sum(u["rss_kb"] for u in node_usage.values())

                data.update({
                    "pair_id": pair_id,
                    "slot": slot,
                    "scenario": scenario,
                    "runtime": "pion" if variant == "pion" else "pion_aio",
                    "variant": variant,
                    "regime": regime,
                    "workers_per_node": workers,
                    "started_utc": started_utc,
                    "ended_utc": ended_utc,
                    "cpu_before": round(cpu_before, 2),
                    "cpu_after": round(cpu_after, 2),
                    "harness_wall_s": round(harness_wall_s, 6),
                    "cluster_boot_ms": round(boot_ms, 1),
                    "cluster_cpuset": ",".join(sorted(cpusets)) if cpusets else "unknown",
                    "harness_cpuset": harness_pin or run_one.read_proc_cpuset("self"),
                    "burners_alive": burners_alive,
                    "sut_binary_path": str(binary),
                    "sut_binary_sha256": sha256_file(binary),
                    "harness_binary_sha256": sha256_file(harness_bin),
                    "node_usage": node_usage,
                    "node_exit": node_exit,
                    "node_rss_kb": {n: u["rss_kb"] for n, u in node_usage.items()},
                    "total_rss_kb": total_rss_kb,
                    "total_rss_mb": round(total_rss_kb / 1024.0, 2),
                    "cluster_usage": {
                        "ru_utime": round(total_ut, 6),
                        "ru_stime": round(total_st, 6),
                        "cpu_s": round(total_ut + total_st, 6),
                        "ru_nvcsw": total_vcsw,
                        "ru_nivcsw": total_ivcsw,
                    },
                })
                if aio_nodes is not None:
                    data["aio_nodes"] = aio_nodes
                return data
            except Exception:
                wait_and_usage(nodes, timeout=0.5)
                raise
    finally:
        for b in burners:
            try:
                b.terminate()
            except Exception:
                pass
        for b in burners:
            try:
                b.wait(timeout=2.0)
            except Exception:
                try:
                    b.kill()
                    b.wait(timeout=2.0)
                except Exception:
                    pass


def balanced_order(variants: list[str], pair_id: int) -> list[str]:
    k = len(variants)
    shift = pair_id % k
    seq = variants[shift:] + variants[:shift]
    if (pair_id // k) % 2 == 1:
        seq = list(reversed(seq))
    return seq


def resolve_bin(app: str, var: str) -> Path:
    if var == "pion":
        return BIN_ROOT / "pion" / app
    if var in ("base", "gw_base"):
        return BIN_ROOT / "base" / app
    if var in ("v0158", "gw_v0158"):
        return BIN_ROOT / "v0158" / app
    if var == "gw_auth_c4":
        return BIN_ROOT / "gw_auth_c4" / app
    if var == "gw_auth_c4_v0158":
        return BIN_ROOT / "gw_auth_c4_v0158" / app
    if var == "pubsub_both_try":
        return BIN_ROOT / "pubsub_both_try" / app
    if var == "pubsub_both_try_v0158":
        return BIN_ROOT / "pubsub_both_try_v0158" / app
    raise ValueError(f"unknown variant: {var}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True, choices=["kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh", "gateway_mesh_hol"])
    ap.add_argument("--regime", required=True, choices=["normal", "oversub4c"])
    ap.add_argument("--variants", required=True, help="comma-separated variant names")
    ap.add_argument("--rounds", type=int, required=True)
    ap.add_argument("--start-pair", type=int, default=0)
    ap.add_argument("--max-busy", type=float, default=10.0)
    ap.add_argument("--max-wait", type=float, default=600.0)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    app = "gateway_mesh" if args.scenario == "gateway_mesh_hol" else args.scenario
    bins = {v: resolve_bin(app, v) for v in variants}
    for v, p in bins.items():
        if not p.exists():
            raise FileNotFoundError(f"missing binary for {v}: {p}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    done_keys = set()
    if args.resume and args.out.exists():
        for ln in args.out.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                done_keys.add((r["pair_id"], r["variant"]))
        print(f"Resuming {args.out}: {len(done_keys)} rows already present", flush=True)
        mode = "a"
    else:
        mode = "w"

    with open(args.out, mode, encoding="utf-8") as f:
        for pid in range(args.start_pair, args.start_pair + args.rounds):
            order = balanced_order(variants, pid)
            for slot, var in enumerate(order):
                if (pid, var) in done_keys:
                    continue
                row = run_one_w7(args.scenario, var, bins[var], args.regime, pid, slot,
                                 max_busy=args.max_busy, max_wait=args.max_wait)
                f.write(json.dumps(row) + "\n")
                f.flush()
                os.fsync(f.fileno())
                if args.scenario == "raft_log":
                    print(f"[{args.scenario} {args.regime} r={pid:02d} s={slot}] {var:10s} ops={row['ops_per_s']:10.1f} p50={row['p50_us']:7.1f} p99={row['p99_us']:7.1f} cpu={row['cluster_usage']['cpu_s']:.3f}s wall={row['elapsed_s']:.3f}s rss={row['total_rss_mb']:.2f}MB cb={row['cpu_before']:.1f}%", flush=True)
                elif args.scenario == "kv_cluster":
                    print(f"[{args.scenario} {args.regime} r={pid:02d} s={slot}] {var:10s} qps={row['qps']:10.1f} p50={row['p50_us']:7.1f} p99={row['p99_us']:7.1f} cpu={row['cluster_usage']['cpu_s']:.3f}s wall={row['elapsed_s']:.3f}s rss={row['total_rss_mb']:.2f}MB cb={row['cpu_before']:.1f}%", flush=True)
                elif args.scenario == "pubsub_mesh":
                    rp99 = row.get("remote_p99_us", 0.0)
                    print(f"[{args.scenario} {args.regime} r={pid:02d} s={slot}] {var:10s} del={row['deliveries_per_s']:10.1f} p50={row['p50_us']:7.1f} p99={row['p99_us']:7.1f} rp99={rp99:7.1f} cpu={row['cluster_usage']['cpu_s']:.3f}s wall={row['elapsed_s']:.3f}s rss={row['total_rss_mb']:.2f}MB cb={row['cpu_before']:.1f}%", flush=True)
                else:
                    print(f"[{args.scenario} {args.regime} r={pid:02d} s={slot}] {var:16s} qps={row['qps']:9.1f} fp50={row['fast_p50_us']:6.1f} fp95={row.get('fast_p95_us',0):6.1f} fp99={row['fast_p99_us']:7.1f} hp99={row['heavy_p99_us']:7.1f} cpu={row['cluster_usage']['cpu_s']:.3f}s wall={row['elapsed_s']:.3f}s rss={row['total_rss_mb']:.2f}MB cb={row['cpu_before']:.1f}%", flush=True)


if __name__ == "__main__":
    main()
