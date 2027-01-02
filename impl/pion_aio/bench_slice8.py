#!/usr/bin/env python3
"""Balanced Williams-design benchmark runner & validator for pion_aio Slice 8.

Supports:
  - run-ablation: 16-run alternating AB/BA/AB/BA pubsub_mesh comparison at identical aio rev
                  (dual-channel vs single-channel Channel(4096)) across normal and oversub4c.
  - run-balanced: 320-run 2-cycle Williams 8-round design across all 10 (scenario, regime) cells
                  (A=pion_aio_base, B=pion_aio_new, C=pion, D=go).
  - --summarize:  strictly validates JSONL completeness, balance, compiler & binary SHA-256
                  consistency, quiet gate, io_uring/xor/raft invariants, and prints full tables
                  (ratio of medians, median of paired same-round ratios, same-round wins W/N).
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_one

SCENARIOS = ("kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh", "gateway_mesh_hol")
REGIMES = ("normal", "oversub4c")
BALANCED_VARIANTS = ("pion_aio_base", "pion_aio_new", "pion", "go")
ABLATION_VARIANTS = ("pubsub_dual", "pubsub_single")
WILLIAMS_CYCLE = (
    ("pion_aio_base", "pion_aio_new", "go", "pion"),       # A B D C
    ("pion_aio_new", "pion", "pion_aio_base", "go"),       # B C A D
    ("pion", "go", "pion_aio_new", "pion_aio_base"),       # C D B A
    ("go", "pion_aio_base", "pion", "pion_aio_new"),       # D A C B
)
VARIANT_RUNTIME = {
    "pion_aio_base": "pion_aio",
    "pion_aio_new": "pion_aio",
    "pubsub_dual": "pion_aio",
    "pubsub_single": "pion_aio",
    "pion": "pion",
    "go": "go",
}
EXPECTED_NODE_COUNTS = {
    "kv_cluster": 4,        # coord, shard0, shard1, shard2
    "pubsub_mesh": 3,       # broker0, broker1, broker2
    "raft_log": 3,          # leader, follower1, follower2
    "gateway_mesh": 4,      # gateway, auth, backend0, backend1
    "gateway_mesh_hol": 4,  # gateway, auth, backend0, backend1
}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
AIO_REV_9728 = "9728de52fd70d43db4e7bd1c1f24643a792bcb82"
AIO_REV_5299 = "5299ae3233c00f5b2b4256cbf2cbf22cdb0e6c24"
AIO_REV_2C44 = "2c446ac5fa198d68ade2ddc1208d700e8de49dc1"
AIO_REV_B344 = "b344d3751f278a3714c8cdda4a95ba3de398b272"
AIO_REV_C9DE = "c9de300387720a6e0b1141eb1e194ee1b63b5830"
AIO_REV_F267 = "f267459a8c0614c51eed29349f9b62ad76a40afb"
AIO_REV_01513 = "fce74238c6a11f7411d8f7fd74f05c9728837711"
KNOWN_AIO_REV_PAIRS = frozenset({
    (AIO_REV_9728, AIO_REV_5299),
    (AIO_REV_5299, AIO_REV_2C44),
    (AIO_REV_2C44, AIO_REV_B344),
    (AIO_REV_B344, AIO_REV_C9DE),
    (AIO_REV_C9DE, AIO_REV_F267),
    (AIO_REV_F267, AIO_REV_01513),
})
EXPECTED_RAFT_FULL_IDX = 55000
EXPECTED_PUBSUB_FULL_DELIVERED = 360000


def _validate_pct_bound(raw: object, name: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{name} must be a finite float in (0, 100], got {raw!r}")
    val = float(raw)
    if not math.isfinite(val) or not (0.0 < val <= 100.0):
        raise ValueError(f"{name} must be a finite float in (0, 100], got {raw!r}")
    return val


def _parse_pct_arg(raw: str) -> float:
    try:
        val = float(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid percentage {raw!r}") from exc
    if not math.isfinite(val) or not (0.0 < val <= 100.0):
        raise argparse.ArgumentTypeError(f"percentage must be finite and in (0, 100], got {raw!r}")
    return val


def _parse_pos_float(raw: str) -> float:
    try:
        val = float(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid positive float {raw!r}") from exc
    if not math.isfinite(val) or val <= 0.0:
        raise argparse.ArgumentTypeError(f"value must be finite and > 0, got {raw!r}")
    return val


def _parse_sha1_arg(raw: str) -> str:
    if not SHA1_RE.fullmatch(raw):
        raise argparse.ArgumentTypeError(f"aio-rev must be a 40-char lowercase hex SHA, got {raw!r}")
    return raw


def _validate_aio_rev_pair(base_rev: object, new_rev: object, ctx: str) -> None:
    if not isinstance(base_rev, str) or not SHA1_RE.fullmatch(base_rev):
        raise ValueError(f"{ctx}: invalid/non-40-hex base aio_rev={base_rev!r}")
    if not isinstance(new_rev, str) or not SHA1_RE.fullmatch(new_rev):
        raise ValueError(f"{ctx}: invalid/non-40-hex new aio_rev={new_rev!r}")
    if (base_rev, new_rev) not in KNOWN_AIO_REV_PAIRS:
        raise ValueError(f"{ctx}: unsupported aio_rev pair ({base_rev} -> {new_rev})")


def parse_started_utc(raw: object, ctx: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{ctx}: missing or non-string started_utc={raw!r}")
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError as exc:
        raise ValueError(f"{ctx}: invalid started_utc={raw!r}: {exc}") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{ctx}: naive started_utc={raw!r} (timezone offset required)")
    return dt.astimezone(timezone.utc)


def cpu_times() -> tuple[int, int]:
    with open("/proc/stat", "r", encoding="utf-8") as f:
        ticks = list(map(int, f.readline().split()[1:9]))
    return sum(ticks), ticks[3] + ticks[4]


def busy_pct(a: tuple[int, int], b: tuple[int, int]) -> float | None:
    dt = b[0] - a[0]
    di = b[1] - a[1]
    if dt <= 0 or di < 0 or di > dt:
        return None
    return 100.0 * (1.0 - di / dt)


def wait_cpu_gate(max_busy: float, gate_window: float, poll_sleep: float, max_wait: float):
    max_busy = _validate_pct_bound(max_busy, "max_busy")
    start = time.monotonic()
    deadline = start + max_wait
    while time.monotonic() < deadline:
        t0 = cpu_times()
        time.sleep(gate_window)
        t1 = cpu_times()
        b = busy_pct(t0, t1)
        if b is None:
            continue
        b_round = round(b, 4)
        if b_round < max_busy:
            return {
                "cpu_before_pct": b_round,
                "load1": round(os.getloadavg()[0], 4),
                "gate_seconds": round(time.monotonic() - start, 2),
                "gate_sample_s": gate_window,
            }, t1
        time.sleep(poll_sleep)
    raise TimeoutError(f"CPU gate timed out after {max_wait}s waiting for < {max_busy}%")


def expected_roles(scenario: str) -> set[str]:
    if scenario == "kv_cluster":
        return {"coord", "shard0", "shard1", "shard2"}
    if scenario == "pubsub_mesh":
        return {"broker0", "broker1", "broker2"}
    if scenario == "raft_log":
        return {"leader", "follower1", "follower2"}
    return {"gateway", "auth", "backend0", "backend1"}


def metric_key(scenario: str) -> str:
    if scenario == "pubsub_mesh":
        return "deliveries_per_s"
    if scenario == "raft_log":
        return "ops_per_s"
    return "qps"


def read_aio_audit(nodes, workers: int, scenario: str | None = None) -> tuple[dict, int]:
    info = run_one.aio_info(nodes, workers, 0, scenario=scenario)
    min_rings = min((d["io_uring_fds"] for d in info.values()), default=0)
    return info, min_rings


def spawn_binary(name: str, runtime: str, binary: Path, args: list[str], workers: int,
                 log_dir: Path, cpuset: str | None):
    env = os.environ.copy()
    if runtime == "go":
        env["GOMAXPROCS"] = str(workers)
    rss_file = log_dir / f"{name}.rss"
    wrap_cmd = [str(ROOT / "harness" / "rss_wrap"), str(rss_file), str(binary)] + args
    if cpuset is not None:
        wrap_cmd = ["taskset", "-c", cpuset] + wrap_cmd
    out_f = open(log_dir / f"{name}.out", "wb")
    err_f = open(log_dir / f"{name}.err", "wb")
    p = subprocess.Popen(wrap_cmd, env=env, stdout=out_f, stderr=err_f)
    return (name, p, out_f, err_f, rss_file)


def run_single(spec: dict, workers: int) -> dict:
    scenario = spec["scenario"]
    regime = spec["regime"]
    runtime = spec["runtime"]
    variant = spec["variant"]
    binary = Path(spec["binary"])
    if not binary.is_file():
        raise FileNotFoundError(f"SUT binary not found: {binary}")
    stripped_arg = spec.get("stripped")
    if not stripped_arg:
        raise FileNotFoundError(f"stripped binary path not provided for {variant}/{scenario}")
    stripped = Path(stripped_arg)
    if not stripped.is_file():
        raise FileNotFoundError(f"stripped binary not found (refusing to use unstripped size): {stripped}")
    sut_sha = run_one.sha256_file(binary)
    sut_stripped_bytes = stripped.stat().st_size
    sut_built_bytes = binary.stat().st_size

    cluster_pin = run_one.OVERSUB_CLUSTER_CPUSET if regime == "oversub4c" else None
    harness_pin = run_one.OVERSUB_HARNESS_CPUSET if regime == "oversub4c" else None
    ready_timeout = 30.0 if regime == "oversub4c" else 20.0
    burners: list[subprocess.Popen] = []

    try:
        if regime == "oversub4c":
            burner_bin = ROOT / "harness" / "cpu_burner"
            if not burner_bin.is_file() or not os.access(burner_bin, os.X_OK):
                raise FileNotFoundError(f"cpu_burner missing: {burner_bin}")
            for _ in range(run_one.OVERSUB_BURNERS):
                burners.append(subprocess.Popen(
                    ["taskset", "-c", cluster_pin, str(burner_bin)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ))
            time.sleep(0.25)
            for idx, b in enumerate(burners):
                if b.poll() is not None:
                    raise RuntimeError(f"cpu_burner[{idx}] exited early rc={b.returncode}")
                if run_one.read_proc_cpuset(b.pid) != cluster_pin:
                    raise RuntimeError(f"cpu_burner[{idx}] cpuset mismatch")

        with tempfile.TemporaryDirectory(prefix=f"nb_s8_{scenario}_{variant}_") as td:
            tmp = Path(td)
            nodes = []
            t0 = time.monotonic()
            observed_cpusets: set[str] = set()
            try:
                if scenario == "kv_cluster":
                    p_coord, p_s0, p_s1, p_s2 = run_one.alloc_ports(4)
                    for idx, sp in enumerate((p_s0, p_s1, p_s2)):
                        rf = tmp / f"shard{idx}.ready"
                        nodes.append(spawn_binary(f"shard{idx}", runtime, binary,
                                                  ["shard", str(sp), str(workers), str(rf)],
                                                  workers, tmp, cluster_pin))
                    for idx in range(3):
                        run_one.wait_file(tmp / f"shard{idx}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                    crf = tmp / "coord.ready"
                    nodes.append(spawn_binary("coord", runtime, binary,
                                              ["coord", str(p_coord), str(workers), str(crf),
                                               str(p_s0), str(p_s1), str(p_s2)],
                                              workers, tmp, cluster_pin))
                    run_one.wait_file(crf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = ROOT / "harness" / "bench_kv"
                    hcmd = [str(harness_bin), str(p_coord), "256", "80000", "8000", "4"]
                elif scenario == "pubsub_mesh":
                    c0, c1, c2, m0, m1, m2 = run_one.alloc_ports(6)
                    cports = [c0, c1, c2]
                    mports = [m0, m1, m2]
                    for idx in range(3):
                        rf = tmp / f"broker{idx}.ready"
                        peers = [mports[(idx + 1) % 3], mports[(idx + 2) % 3]]
                        nodes.append(spawn_binary(f"broker{idx}", runtime, binary,
                                                  [str(idx), str(cports[idx]), str(mports[idx]),
                                                   str(workers), str(rf), str(peers[0]), str(peers[1])],
                                                  workers, tmp, cluster_pin))
                    for idx in range(3):
                        run_one.wait_file(tmp / f"broker{idx}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = ROOT / "harness" / "bench_pubsub"
                    hcmd = [str(harness_bin), str(c0), str(c1), str(c2), "200", "20", "4", "1000"]
                elif scenario == "raft_log":
                    p_lead, p_f1, p_f2 = run_one.alloc_ports(3)
                    for idx, fp in enumerate((p_f1, p_f2)):
                        rf = tmp / f"follower{idx+1}.ready"
                        nodes.append(spawn_binary(f"follower{idx+1}", runtime, binary,
                                                  ["follower", str(fp), str(workers), str(rf)],
                                                  workers, tmp, cluster_pin))
                    for idx in range(2):
                        run_one.wait_file(tmp / f"follower{idx+1}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                    lrf = tmp / "leader.ready"
                    nodes.append(spawn_binary("leader", runtime, binary,
                                              ["leader", str(p_lead), str(workers), str(lrf),
                                               str(p_f1), str(p_f2)],
                                              workers, tmp, cluster_pin))
                    run_one.wait_file(lrf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = ROOT / "harness" / "bench_raft"
                    hcmd = [str(harness_bin), str(p_lead), "64", "50000", "5000", "4"]
                else:
                    p_gw, p_auth, p_b0, p_b1 = run_one.alloc_ports(4)
                    arf, b0rf, b1rf, grf = tmp / "auth.ready", tmp / "b0.ready", tmp / "b1.ready", tmp / "gw.ready"
                    b_extra = ["0"] if runtime == "pion_aio" else []
                    nodes.append(spawn_binary("auth", runtime, binary,
                                              ["auth", str(p_auth), str(workers), str(arf)],
                                              workers, tmp, cluster_pin))
                    nodes.append(spawn_binary("backend0", runtime, binary,
                                              ["backend", str(p_b0), str(workers), str(b0rf)] + b_extra,
                                              workers, tmp, cluster_pin))
                    nodes.append(spawn_binary("backend1", runtime, binary,
                                              ["backend", str(p_b1), str(workers), str(b1rf)] + b_extra,
                                              workers, tmp, cluster_pin))
                    for rf in (arf, b0rf, b1rf):
                        run_one.wait_file(rf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    nodes.append(spawn_binary("gateway", runtime, binary,
                                              ["gateway", str(p_gw), str(workers), str(grf),
                                               str(p_auth), str(p_b0), str(p_b1)],
                                              workers, tmp, cluster_pin))
                    run_one.wait_file(grf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                    harness_bin = ROOT / "harness" / "bench_gateway"
                    if scenario == "gateway_mesh_hol":
                        hcmd = [str(harness_bin), str(p_gw), "128", "6000", "500", "5", "2000000", "4"]
                    else:
                        hcmd = [str(harness_bin), str(p_gw), "128", "30000", "2000", "5", "200000", "4"]

                boot_ms = (time.monotonic() - t0) * 1000.0
                for _, p, *_ in nodes:
                    cs = run_one.read_proc_cpuset(p.pid)
                    if cs != "unknown":
                        observed_cpusets.add(cs)
                if regime == "oversub4c" and observed_cpusets != {cluster_pin}:
                    raise RuntimeError(f"cpuset mismatch: expected {{{cluster_pin}}}, got {observed_cpusets}")

                aio_nodes = None
                min_rings = None
                if runtime == "pion_aio":
                    aio_nodes, min_rings = read_aio_audit(nodes, workers, scenario=scenario)

                harness_sha = run_one.sha256_file(harness_bin)
                exec_hcmd = (["taskset", "-c", harness_pin] + hcmd) if harness_pin is not None else hcmd
                hres = subprocess.run(exec_hcmd, capture_output=True, text=True, timeout=180)
                burners_alive = sum(1 for b in burners if b.poll() is None)
                before = resource.getrusage(resource.RUSAGE_CHILDREN)
                rss_kb = run_one.wait_and_rss(nodes, timeout=10.0)
                after = resource.getrusage(resource.RUSAGE_CHILDREN)

                if regime == "oversub4c" and burners_alive != run_one.OVERSUB_BURNERS:
                    raise RuntimeError(f"burners alive mismatch: {burners_alive}")
                if hres.returncode != 0:
                    raise RuntimeError(f"harness rc={hres.returncode}: {hres.stderr[:500]}")
                for name, p, *_ in nodes:
                    if p.returncode != 0 or rss_kb[name] <= 0:
                        raise RuntimeError(f"{name}: exit rc={p.returncode}, rss_kb={rss_kb[name]}")

                data = json.loads(hres.stdout.strip().splitlines()[-1])
                errors = int(data.get("errors", -1))
                if errors != 0:
                    raise RuntimeError(f"{scenario}/{regime}/{variant} errors={errors}")
                if scenario == "pubsub_mesh":
                    delivered = data.get("delivered")
                    expected = data.get("expected")
                    if (
                        data.get("xor_ok") is not True
                        or type(delivered) is not int
                        or type(expected) is not int
                        or delivered <= 0
                        or expected <= 0
                        or delivered != expected
                        or delivered != EXPECTED_PUBSUB_FULL_DELIVERED
                    ):
                        raise RuntimeError(f"pubsub integrity fail: {data}")
                raft_ok = None
                if scenario == "raft_log":
                    run_one.validate_raft_stat(data.get("stat", ""), EXPECTED_RAFT_FULL_IDX)
                    if data.get("idx_contiguous") is not True:
                        raise RuntimeError(f"raft idx_contiguous fail: {data}")
                    raft_ok = True

                data.update({
                    "experiment": spec["experiment"],
                    "scenario": scenario,
                    "regime": regime,
                    "round": spec["round"],
                    "pos": spec["pos"],
                    "runtime": runtime,
                    "variant": variant,
                    "aio_rev": spec.get("aio_rev", ""),
                    "pionc_version": spec.get("pionc_version", ""),
                    "go_version": spec.get("go_version", ""),
                    "workers_per_node": workers,
                    "cluster_cpuset": ",".join(sorted(observed_cpusets)) if observed_cpusets else run_one.read_proc_cpuset("self"),
                    "harness_cpuset": harness_pin if harness_pin is not None else run_one.read_proc_cpuset("self"),
                    "burners_alive": burners_alive,
                    "sut_binary_sha256": sut_sha,
                    "sut_built_bytes": sut_built_bytes,
                    "sut_stripped_bytes": sut_stripped_bytes,
                    "harness_binary_sha256": harness_sha,
                    "errors": errors,
                    "cluster_boot_ms": round(boot_ms, 1),
                    "node_rss_kb": rss_kb,
                    "total_rss_kb": sum(rss_kb.values()),
                    "total_rss_mb": round(sum(rss_kb.values()) / 1024.0, 2),
                    "node_exit": {name: p.returncode for name, p, *_ in nodes},
                    "cluster_usage": {
                        k: getattr(after, k) - getattr(before, k)
                        for k in ("ru_utime", "ru_stime", "ru_nvcsw", "ru_nivcsw")
                    },
                })
                if runtime == "pion_aio":
                    data["aio_nodes"] = aio_nodes
                    data["io_uring_fds"] = min_rings
                if raft_ok is not None:
                    data["raft_ok"] = raft_ok
                return data
            except Exception:
                run_one.wait_and_rss(nodes, timeout=0)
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


def make_ablation_plan(dual_bin: str, dual_stripped: str, single_bin: str, single_stripped: str,
                       aio_rev: str, pionc_version: str) -> list[dict]:
    plan = []
    info = {
        "pubsub_dual": (dual_bin, dual_stripped),
        "pubsub_single": (single_bin, single_stripped),
    }
    for reg in REGIMES:
        for rd in range(1, 5):
            order = ABLATION_VARIANTS if (rd % 2 == 1) else tuple(reversed(ABLATION_VARIANTS))
            for pos, var in enumerate(order):
                b, sb = info[var]
                plan.append({
                    "experiment": "pubsub_ablation",
                    "scenario": "pubsub_mesh",
                    "regime": reg,
                    "round": rd,
                    "pos": pos,
                    "runtime": "pion_aio",
                    "variant": var,
                    "binary": b,
                    "stripped": sb,
                    "aio_rev": aio_rev,
                    "pionc_version": pionc_version,
                    "go_version": "",
                })
    return plan


def make_balanced_plan(manifest: dict) -> list[dict]:
    base_entry = manifest["variants"]["pion_aio_base"]
    new_entry = manifest["variants"]["pion_aio_new"]
    _validate_aio_rev_pair(base_entry.get("aio_rev"), new_entry.get("aio_rev"), "manifest")
    plan = []
    for sc in SCENARIOS:
        bin_app = run_one.impl_scenario_name(sc)
        for reg in REGIMES:
            for cyc in range(2):
                for ci, order in enumerate(WILLIAMS_CYCLE):
                    rd = cyc * 4 + ci + 1
                    for pos, var in enumerate(order):
                        entry = manifest["variants"][var]
                        be = entry["binaries"][bin_app]
                        plan.append({
                            "experiment": "ab_8r_balanced",
                            "scenario": sc,
                            "regime": reg,
                            "round": rd,
                            "pos": pos,
                            "runtime": entry["runtime"],
                            "variant": var,
                            "binary": be["bin"],
                            "stripped": be.get("stripped", ""),
                            "aio_rev": entry.get("aio_rev", ""),
                            "pionc_version": entry.get("pionc_version", ""),
                            "go_version": entry.get("go_version", ""),
                        })
    return plan


def execute_plan(plan: list[dict], out_path: Path, workers: int, max_busy: float,
                 gate_window: float, after_window: float, poll_sleep: float, max_wait: float,
                 overwrite: bool = False) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite and out_path.exists():
        out_path.unlink()
    existing = []
    if out_path.exists():
        try:
            existing = [json.loads(l) for l in out_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"existing output {out_path} contains invalid JSON ({exc}); "
                "use a different --out path or pass --overwrite to replace it"
            ) from exc
    hint = "Use a different --out path or pass --overwrite to replace it."
    if len(existing) > len(plan):
        raise ValueError(f"existing rows ({len(existing)}) exceed plan length ({len(plan)}). {hint}")
    if existing:
        expected_sha_by_bin: dict[str, str] = {}
        for s in plan:
            bpath = s["binary"]
            if bpath not in expected_sha_by_bin:
                bp = Path(bpath)
                if not bp.is_file():
                    raise FileNotFoundError(
                        f"cannot verify existing output {out_path}: SUT binary not found: {bp}. {hint}"
                    )
                expected_sha_by_bin[bpath] = run_one.sha256_file(bp)
        for idx, row in enumerate(existing):
            s = plan[idx]
            for k in ("experiment", "scenario", "regime", "round", "pos", "runtime", "variant"):
                if row.get(k) != s[k]:
                    raise ValueError(
                        f"resume mismatch at row {idx} field {k}: {row.get(k)!r} != {s[k]!r}. {hint}"
                    )
            if row.get("workers_per_node") != workers:
                raise ValueError(
                    f"resume mismatch at row {idx} field workers_per_node: "
                    f"{row.get('workers_per_node')!r} != {workers!r}. {hint}"
                )
            got_gs = row.get("gate_sample_s")
            if (
                not isinstance(got_gs, (int, float))
                or isinstance(got_gs, bool)
                or float(got_gs) != float(gate_window)
            ):
                raise ValueError(
                    f"resume mismatch at row {idx} field gate_sample_s: "
                    f"{got_gs!r} != {gate_window!r}. {hint}"
                )
            exp_sha = expected_sha_by_bin[s["binary"]]
            if row.get("sut_binary_sha256") != exp_sha:
                raise ValueError(
                    f"resume mismatch at row {idx} field sut_binary_sha256: "
                    f"{row.get('sut_binary_sha256')!r} != {exp_sha!r}. {hint}"
                )
            for k in ("pionc_version", "go_version", "aio_rev"):
                exp_v = s.get(k, "")
                got_v = row.get(k, "")
                if got_v != exp_v:
                    raise ValueError(
                        f"resume mismatch at row {idx} field {k}: {got_v!r} != {exp_v!r}. {hint}"
                    )
            if type(row.get("errors")) is not int or row.get("errors") != 0 or not (0.0 <= float(row.get("cpu_before_pct", 999.0)) < max_busy):
                raise ValueError(f"resume row {idx} failed gate/error check. {hint}")

    total = len(plan)
    if existing:
        if len(existing) == total:
            print(f"Verified existing complete output {total}/{total} rows in {out_path}", flush=True)
            return
        print(f"Resuming from {len(existing)}/{total} verified rows in {out_path}", flush=True)
    for idx in range(len(existing), total):
        s = plan[idx]
        gate, t_before = wait_cpu_gate(max_busy, gate_window, poll_sleep, max_wait)
        started = datetime.now(timezone.utc).isoformat()
        row = run_single(s, workers)
        t_after = cpu_times()
        time.sleep(after_window)
        t_after2 = cpu_times()
        row.update(gate)
        row["started_utc"] = started
        during = busy_pct(t_before, t_after)
        after_b = busy_pct(t_after, t_after2)
        retries = 0
        while after_b is None:
            if retries >= 20:
                raise RuntimeError("cpu_after_pct sampling failed: invalid /proc/stat delta after 20 retries")
            retries += 1
            time.sleep(0.05)
            t_after2 = cpu_times()
            after_b = busy_pct(t_after, t_after2)
        if during is not None:
            row["cpu_during_pct"] = round(during, 4)
        row["cpu_after_pct"] = round(after_b, 4)
        row["load1_after"] = round(os.getloadavg()[0], 4)
        with out_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
        mk = metric_key(s["scenario"])
        print(
            f"[{idx + 1}/{total}] {s['scenario']} {s['regime']} r{s['round']} p{s['pos']} "
            f"{s['variant']} {mk}={row[mk]:.1f} rss={row['total_rss_mb']:.2f}MiB "
            f"cpu={gate['cpu_before_pct']:.1f}%->{row['cpu_after_pct']:.1f}% "
            f"wait={gate['gate_seconds']:.1f}s",
            flush=True,
        )
    print(f"DONE {total}/{total} rows -> {out_path}", flush=True)


def _lat_us(row: dict, sc: str) -> tuple[float, float, float | None]:
    if sc == "pubsub_mesh":
        return row["p50_us"], row["remote_p99_us"], None
    if sc in ("gateway_mesh", "gateway_mesh_hol"):
        return row["fast_p50_us"], row["fast_p99_us"], row["heavy_p99_us"]
    return row["p50_us"], row["p99_us"], None


def _paired_stats(rows_a: list[dict], rows_b: list[dict], mk: str) -> tuple[float, float, int, int]:
    am = {r["round"]: r[mk] for r in rows_a}
    bm = {r["round"]: r[mk] for r in rows_b}
    rounds = sorted(set(am) & set(bm))
    med_ratio = (median(am[r] for r in rounds) / median(bm[r] for r in rounds) - 1.0) * 100.0
    paired = [(am[r] / bm[r] - 1.0) * 100.0 for r in rounds]
    wins = sum(1 for r in rounds if am[r] > bm[r])
    return med_ratio, median(paired), wins, len(rounds)


def _is_valid_cpulist(s: object) -> bool:
    if not isinstance(s, str) or not re.fullmatch(r"\d+(-\d+)?(,\d+(-\d+)?)*", s):
        return False
    for part in s.split(","):
        if "-" in part:
            lo, hi = part.split("-", 1)
            if int(lo) > int(hi):
                return False
    return True


def _check_decimal_rate(count: int, elapsed_s: float | int, rate: float | int) -> bool:
    t_d = Decimal(str(elapsed_s))
    v_d = Decimal(str(rate))
    lo_t = max(Decimal("0"), t_d - Decimal("0.00005"))
    lo_v = max(Decimal("0"), v_d - Decimal("0.05"))
    hi_t = t_d + Decimal("0.00005")
    hi_v = v_d + Decimal("0.05")
    return lo_t * lo_v <= Decimal(count) <= hi_t * hi_v


def summarize_and_validate(jsonl_path: Path, max_cpu_before: float = 15.0) -> None:
    max_cpu_before = _validate_pct_bound(max_cpu_before, "max_cpu_before")
    rows = [json.loads(l) for l in jsonl_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not rows:
        raise ValueError(f"{jsonl_path}: empty JSONL")
    exps = {r.get("experiment") for r in rows}
    if len(exps) != 1:
        raise ValueError(f"{jsonl_path}: expected single experiment, got {sorted(map(str, exps))}")
    exp = next(iter(exps))
    if exp not in ("ab_8r_balanced", "pubsub_ablation"):
        raise ValueError(f"{jsonl_path}: unknown experiment {exp!r}")

    # Common row-level invariants.
    allowed_variants = set(ABLATION_VARIANTS if exp == "pubsub_ablation" else BALANCED_VARIANTS)
    seen_keys = set()
    started_ts = {}
    pionc_versions = set()
    go_versions = set()
    workers_set = set()
    gate_sample_set = set()
    aio_revs_by_var = defaultdict(set)
    hist_backend_modes = defaultdict(set)
    sut_shas = defaultdict(set)
    harness_shas = defaultdict(set)
    built_bytes = defaultdict(set)
    stripped_bytes = defaultdict(set)
    normal_cpusets = set()
    total_aio_nodes = 0
    for i, r in enumerate(rows):
        sc, reg, rd, var, rt = r["scenario"], r["regime"], r["round"], r["variant"], r["runtime"]
        key = (sc, reg, rd, var)
        if key in seen_keys:
            raise ValueError(f"row {i}: duplicate key {key}")
        seen_keys.add(key)
        if var not in allowed_variants:
            raise ValueError(f"row {i} ({key}): unexpected variant {var!r} for {exp}")
        exp_rt = VARIANT_RUNTIME.get(var)
        if exp_rt is None or rt != exp_rt:
            raise ValueError(f"row {i} ({key}): variant/runtime mismatch ({var!r} requires {exp_rt!r}, got {rt!r})")
        started_ts[key] = parse_started_utc(r.get("started_utc"), f"row {i} ({key})")
        wpn = r.get("workers_per_node")
        if type(wpn) is not int or wpn <= 0:
            raise ValueError(f"row {i} ({key}): invalid workers_per_node={wpn!r}")
        workers_set.add(wpn)
        gss = r.get("gate_sample_s")
        if not isinstance(gss, (int, float)) or isinstance(gss, bool) or not math.isfinite(gss) or gss <= 0:
            raise ValueError(f"row {i} ({key}): invalid gate_sample_s={gss!r}")
        gate_sample_set.add(float(gss))
        if type(r.get("errors")) is not int or r.get("errors") != 0:
            raise ValueError(f"row {i} ({key}): errors={r.get('errors')!r}")
        cb = r.get("cpu_before_pct")
        ca = r.get("cpu_after_pct")
        if not isinstance(cb, (int, float)) or isinstance(cb, bool) or not math.isfinite(cb) or not (0.0 <= float(cb) < max_cpu_before):
            raise ValueError(f"row {i} ({key}): cpu_before_pct={cb!r} out of [0, {max_cpu_before})")
        if not isinstance(ca, (int, float)) or isinstance(ca, bool) or not math.isfinite(ca) or not (0.0 <= float(ca) <= 100.0):
            raise ValueError(f"row {i} ({key}): cpu_after_pct={ca!r} out of [0, 100]")
        if "cpu_during_pct" in r:
            cd = r.get("cpu_during_pct")
            if not isinstance(cd, (int, float)) or isinstance(cd, bool) or not math.isfinite(cd) or not (0.0 <= float(cd) <= 100.0):
                raise ValueError(f"row {i} ({key}): cpu_during_pct={cd!r} out of [0, 100]")
        cu_obj = r.get("cluster_usage")
        if not isinstance(cu_obj, dict):
            raise ValueError(f"row {i} ({key}): missing cluster_usage")
        for uf in ("ru_utime", "ru_stime"):
            uv = cu_obj.get(uf)
            if not isinstance(uv, (int, float)) or isinstance(uv, bool) or not math.isfinite(uv) or uv < 0.0:
                raise ValueError(f"row {i} ({key}): invalid cluster_usage.{uf}={uv!r}")
        for cf in ("ru_nvcsw", "ru_nivcsw"):
            cv = cu_obj.get(cf)
            if type(cv) is not int or cv < 0:
                raise ValueError(f"row {i} ({key}): invalid cluster_usage.{cf}={cv!r}")
        roles = expected_roles(sc)
        exp_count = EXPECTED_NODE_COUNTS[sc]
        if len(roles) != exp_count:
            raise ValueError(f"row {i} ({key}): internal role count mismatch {len(roles)} != {exp_count}")
        ne = r.get("node_exit")
        if (
            not isinstance(ne, dict)
            or set(ne) != roles
            or any(type(v) is not int or v != 0 for v in ne.values())
        ):
            raise ValueError(f"row {i} ({key}): bad node_exit={ne!r}")
        rss = r.get("node_rss_kb", {})
        tot_rss_kb = r.get("total_rss_kb")
        tot_rss_mb = r.get("total_rss_mb")
        if (
            not isinstance(rss, dict)
            or set(rss) != roles
            or any(type(v) is not int or v <= 0 for v in rss.values())
            or type(tot_rss_kb) is not int
            or sum(rss.values()) != tot_rss_kb
            or not isinstance(tot_rss_mb, (int, float))
            or isinstance(tot_rss_mb, bool)
            or not math.isfinite(tot_rss_mb)
            or abs(float(tot_rss_mb) - round(tot_rss_kb / 1024.0, 2)) > 0.01
        ):
            raise ValueError(f"row {i} ({key}): bad RSS fields")
        mk = metric_key(sc)
        mv = r.get(mk)
        elapsed_s = r.get("elapsed_s")
        if (
            not isinstance(mv, (int, float))
            or isinstance(mv, bool)
            or not math.isfinite(mv)
            or mv <= 0
            or not isinstance(elapsed_s, (int, float))
            or isinstance(elapsed_s, bool)
            or not math.isfinite(elapsed_s)
            or elapsed_s <= 0
        ):
            raise ValueError(f"row {i} ({key}): bad {mk}={mv!r} / elapsed_s={elapsed_s!r}")
        if sc == "kv_cluster":
            cnt = r.get("reqs")
            gets = r.get("gets")
            puts = r.get("puts")
            if (
                type(r.get("conns")) is not int
                or r.get("conns") != 256
                or type(cnt) is not int
                or cnt != 80000
                or type(gets) is not int
                or gets <= 0
                or type(puts) is not int
                or puts <= 0
                or gets + puts != cnt
                or not _check_decimal_rate(cnt, elapsed_s, mv)
            ):
                raise ValueError(f"row {i} ({key}): kv workload/throughput mismatch")
            lat_fields = ("p50_us", "p99_us")
        elif sc in ("gateway_mesh", "gateway_mesh_hol"):
            cnt = r.get("reqs")
            exp_reqs = 30000 if sc == "gateway_mesh" else 6000
            fast_r = r.get("fast_reqs")
            heavy_r = r.get("heavy_reqs")
            if (
                type(r.get("conns")) is not int
                or r.get("conns") != 128
                or type(cnt) is not int
                or cnt != exp_reqs
                or type(fast_r) is not int
                or fast_r <= 0
                or type(heavy_r) is not int
                or heavy_r <= 0
                or fast_r + heavy_r != cnt
                or not _check_decimal_rate(cnt, elapsed_s, mv)
            ):
                raise ValueError(f"row {i} ({key}): gateway workload/throughput mismatch")
            lat_fields = ("fast_p50_us", "fast_p99_us", "heavy_p99_us")
        elif sc == "raft_log":
            cnt = r.get("ops")
            if (
                type(r.get("conns")) is not int
                or r.get("conns") != 64
                or type(cnt) is not int
                or cnt != 50000
                or type(r.get("min_idx")) is not int
                or r.get("min_idx") != 5001
                or type(r.get("max_idx")) is not int
                or r.get("max_idx") != EXPECTED_RAFT_FULL_IDX
                or not _check_decimal_rate(cnt, elapsed_s, mv)
            ):
                raise ValueError(f"row {i} ({key}): raft ops/idx/throughput mismatch")
            lat_fields = ("p50_us", "p99_us")
        elif sc == "pubsub_mesh":
            cnt = r.get("delivered")
            local_c = r.get("local")
            remote_c = r.get("remote")
            if (
                type(r.get("subs")) is not int
                or r.get("subs") != 600
                or type(r.get("published")) is not int
                or r.get("published") != 12000
                or type(local_c) is not int
                or local_c != 120000
                or type(remote_c) is not int
                or remote_c != 240000
                or type(cnt) is not int
                or local_c + remote_c != cnt
                or not _check_decimal_rate(cnt, elapsed_s, mv)
            ):
                raise ValueError(f"row {i} ({key}): pubsub published/subs/local/remote/throughput mismatch")
            lat_fields = ("p50_us", "remote_p50_us", "remote_p99_us")
        for lf in lat_fields:
            lv = r.get(lf)
            if not isinstance(lv, (int, float)) or isinstance(lv, bool) or not math.isfinite(lv) or lv < 0:
                raise ValueError(f"row {i} ({key}): invalid latency {lf}={lv!r}")
        bin_app = run_one.impl_scenario_name(sc)
        sha = r.get("sut_binary_sha256", "")
        if not SHA256_RE.fullmatch(sha):
            raise ValueError(f"row {i} ({key}): invalid sut_binary_sha256={sha!r}")
        sut_shas[(var, bin_app)].add(sha)
        sbb = r.get("sut_built_bytes")
        if type(sbb) is not int or sbb <= 0:
            raise ValueError(f"row {i} ({key}): invalid sut_built_bytes={sbb!r}")
        built_bytes[(var, bin_app)].add(sbb)
        ssb = r.get("sut_stripped_bytes")
        if type(ssb) is not int or ssb <= 0:
            raise ValueError(f"row {i} ({key}): invalid sut_stripped_bytes={ssb!r}")
        stripped_bytes[(var, bin_app)].add(ssb)
        hsha = r.get("harness_binary_sha256", "")
        if not SHA256_RE.fullmatch(hsha):
            raise ValueError(f"row {i} ({key}): invalid harness_binary_sha256={hsha!r}")
        harness_shas[bin_app if sc != "gateway_mesh_hol" else "gateway_mesh"].add(hsha)
        if reg == "oversub4c":
            if r.get("cluster_cpuset") != "0-3" or r.get("harness_cpuset") != "4-7" or type(r.get("burners_alive")) is not int or r.get("burners_alive") != 4:
                raise ValueError(f"row {i} ({key}): oversub4c audit mismatch")
        else:
            cc = r.get("cluster_cpuset")
            hc = r.get("harness_cpuset")
            if type(r.get("burners_alive")) is not int or r.get("burners_alive") != 0 or not _is_valid_cpulist(cc) or not _is_valid_cpulist(hc) or cc != hc:
                raise ValueError(f"row {i} ({key}): normal regime audit mismatch")
            normal_cpusets.add(cc)
        if rt in ("pion", "pion_aio"):
            pv = r.get("pionc_version", "")
            if not pv:
                raise ValueError(f"row {i} ({key}): missing pionc_version")
            pionc_versions.add(pv)
        if rt == "go":
            gv = r.get("go_version", "")
            if not gv:
                raise ValueError(f"row {i} ({key}): missing go_version")
            go_versions.add(gv)
        if rt == "pion_aio":
            aio_rev = r.get("aio_rev", "")
            if not isinstance(aio_rev, str) or not aio_rev:
                raise ValueError(f"row {i} ({key}): missing aio_rev")
            aio_revs_by_var[var].add(aio_rev)
            an = r.get("aio_nodes")
            if not isinstance(an, dict) or not an or len(an) != exp_count or set(an) != roles:
                raise ValueError(
                    f"row {i} ({key}): aio_nodes mismatch (expected {exp_count} roles {sorted(roles)}, got {an!r})"
                )
            node_min_rings = None
            row_backend_modes = set()
            for nname, nd in an.items():
                if (
                    not isinstance(nd, dict)
                    or type(nd.get("io_uring_fds")) is not int
                    or nd.get("io_uring_fds", 0) < 1
                    or not run_one.validate_aio_banner(nname, nd.get("io_info", ""), wpn, 0, scenario=sc)
                ):
                    raise ValueError(f"row {i} ({key}): bad aio node {nname}: {nd}")
                fds = nd["io_uring_fds"]
                node_min_rings = fds if node_min_rings is None else min(node_min_rings, fds)
                flds = run_one._aio_banner_fields(nd["io_info"])
                if "lanes" in flds and fds != int(flds["lanes"]):
                    raise ValueError(
                        f"row {i} ({key}): {nname} declared lanes={flds['lanes']} but io_uring_fds={fds}"
                    )
                if aio_rev in (AIO_REV_9728, AIO_REV_5299):
                    if "lanes" in flds:
                        raise ValueError(f"row {i} ({key}): historical aio {aio_rev[:8]} {nname} must not declare lanes=")
                    if sc == "raft_log" and nname in ("leader", "follower1", "follower2") and flds.get("cores") != str(wpn):
                        raise ValueError(f"row {i} ({key}): historical aio {aio_rev[:8]} {nname} must run cores={wpn}")
                    if sc in ("gateway_mesh", "gateway_mesh_hol") and nname.startswith("backend"):
                        if flds.get("mode") == "pool":
                            if flds.get("io_cores") != "1" or flds.get("compute_workers") != str(wpn) or fds != 1:
                                raise ValueError(f"row {i} ({key}): historical aio {aio_rev[:8]} {nname} pool mismatch")
                            bmode = "pool"
                        elif flds.get("cores") == str(wpn):
                            bmode = "cores"
                        else:
                            raise ValueError(f"row {i} ({key}): historical aio {aio_rev[:8]} {nname} must run cores={wpn} or mode=pool")
                        row_backend_modes.add(bmode)
                        hist_backend_modes[(var, bin_app)].add(bmode)
                elif aio_rev == AIO_REV_2C44:
                    if sc == "kv_cluster" and "lanes" in flds:
                        raise ValueError(f"row {i} ({key}): aio 2c446ac5 kv_cluster {nname} must not declare lanes=")
                    if sc == "raft_log":
                        if nname.startswith("follower") and (flds.get("cores") != "1" or fds != 1):
                            raise ValueError(f"row {i} ({key}): aio 2c446ac5 follower {nname} must run cores=1 with 1 io_uring fd")
                        if nname == "leader" and ("lanes" in flds or flds.get("cores") != str(wpn)):
                            raise ValueError(f"row {i} ({key}): aio 2c446ac5 leader must run cores={wpn} without lanes=")
                    if sc in ("gateway_mesh", "gateway_mesh_hol"):
                        if nname in ("auth", "gateway"):
                            if flds.get("lanes") != str(wpn) or flds.get("cores") != str(wpn) or fds != wpn:
                                raise ValueError(f"row {i} ({key}): aio 2c446ac5 {nname} must run lanes={wpn} with {wpn} io_uring fds")
                        elif nname.startswith("backend"):
                            if flds.get("mode") != "pool" or flds.get("io_cores") != "1" or flds.get("compute_workers") != str(wpn) or fds != 1:
                                raise ValueError(f"row {i} ({key}): aio 2c446ac5 {nname} must run mode=pool with 1 io_uring fd")
                elif aio_rev in (AIO_REV_B344, AIO_REV_C9DE, AIO_REV_F267, AIO_REV_01513):
                    if sc == "kv_cluster":
                        if flds.get("lanes") != str(wpn) or flds.get("cores") != str(wpn) or fds != wpn:
                            raise ValueError(f"row {i} ({key}): aio {aio_rev[:8]} kv_cluster {nname} must run lanes={wpn} cores={wpn} with {wpn} io_uring fds")
                    if sc == "raft_log":
                        if nname.startswith("follower") and (flds.get("cores") != "1" or fds != 1):
                            raise ValueError(f"row {i} ({key}): aio {aio_rev[:8]} follower {nname} must run cores=1 with 1 io_uring fd")
                        if nname == "leader" and ("lanes" in flds or flds.get("cores") != str(min(wpn, 3))):
                            raise ValueError(f"row {i} ({key}): aio {aio_rev[:8]} raft_log leader must run cores={min(wpn, 3)} without lanes=")
                    if sc in ("gateway_mesh", "gateway_mesh_hol"):
                        if nname in ("auth", "gateway"):
                            if flds.get("lanes") != str(wpn) or flds.get("cores") != str(wpn) or fds != wpn:
                                raise ValueError(f"row {i} ({key}): aio {aio_rev[:8]} {nname} must run lanes={wpn} with {wpn} io_uring fds")
                        elif nname.startswith("backend"):
                            if flds.get("mode") != "pool" or flds.get("io_cores") != "1" or flds.get("compute_workers") != str(wpn) or fds != 1:
                                raise ValueError(f"row {i} ({key}): aio {aio_rev[:8]} {nname} must run mode=pool with 1 io_uring fd")
                total_aio_nodes += 1
            if type(r.get("io_uring_fds")) is not int or r.get("io_uring_fds") != node_min_rings:
                raise ValueError(f"row {i} ({key}): row io_uring_fds={r.get('io_uring_fds')!r} != node min {node_min_rings}")
            if len(row_backend_modes) > 1:
                raise ValueError(f"row {i} ({key}): mixed backend modes within same row: {sorted(row_backend_modes)}")
        elif r.get("aio_nodes") is not None:
            raise ValueError(f"row {i} ({key}): unexpected aio_nodes for runtime={rt!r}")
        if sc == "pubsub_mesh":
            delivered = r.get("delivered")
            expected = r.get("expected")
            if (
                r.get("xor_ok") is not True
                or type(delivered) is not int
                or type(expected) is not int
                or delivered <= 0
                or expected <= 0
                or delivered != expected
                or delivered != EXPECTED_PUBSUB_FULL_DELIVERED
            ):
                raise ValueError(
                    f"row {i} ({key}): pubsub xor_ok/delivered fail "
                    f"(xor_ok={r.get('xor_ok')!r}, delivered={delivered!r}, expected={expected!r})"
                )
        if sc == "raft_log":
            if r.get("idx_contiguous") is not True or r.get("raft_ok") is not True:
                raise ValueError(f"row {i} ({key}): raft_ok/idx_contiguous fail")
            run_one.validate_raft_stat(r.get("stat", ""), EXPECTED_RAFT_FULL_IDX)

    if len(workers_set) != 1:
        raise ValueError(f"inconsistent workers_per_node across rows: {sorted(workers_set)}")
    if len(gate_sample_set) != 1:
        raise ValueError(f"inconsistent gate_sample_s across rows: {sorted(gate_sample_set)}")
    if len(normal_cpusets) > 1:
        raise ValueError(f"inconsistent normal cpuset across rows: {sorted(normal_cpusets)}")
    if len(pionc_versions) != 1:
        raise ValueError(f"inconsistent pionc_version across Pion variants: {sorted(pionc_versions)}")
    for k, shas in sut_shas.items():
        if len(shas) != 1:
            raise ValueError(f"inconsistent sut_binary_sha256 for {k}: {sorted(shas)}")
    for k, shas in harness_shas.items():
        if len(shas) != 1:
            raise ValueError(f"inconsistent harness_binary_sha256 for {k}: {sorted(shas)}")
    for k, revs in aio_revs_by_var.items():
        if len(revs) != 1 or not next(iter(revs)):
            raise ValueError(f"inconsistent aio_rev for {k}: {sorted(revs)}")
    for k, modes in hist_backend_modes.items():
        if len(modes) != 1:
            raise ValueError(f"inconsistent historical backend modes for {k}: {sorted(modes)}")
    for k, vals in built_bytes.items():
        if len(vals) != 1:
            raise ValueError(f"inconsistent sut_built_bytes for {k}: {sorted(vals)}")
    for k, vals in stripped_bytes.items():
        if len(vals) != 1:
            raise ValueError(f"inconsistent sut_stripped_bytes for {k}: {sorted(vals)}")

    by_cell = defaultdict(list)
    by_cell_var = defaultdict(list)
    for r in rows:
        by_cell[(r["scenario"], r["regime"])].append(r)
        by_cell_var[(r["scenario"], r["regime"], r["variant"])].append(r)

    def _validate_cell_sequence(
        sc: str, reg: str, expected_plan: list[tuple[int, int, str]]
    ) -> list[dict]:
        grp = by_cell[(sc, reg)]
        if len(grp) != len(expected_plan):
            raise ValueError(f"{sc} {reg}: expected {len(expected_plan)} rows, got {len(grp)}")
        seq = sorted(grp, key=lambda x: started_ts[(sc, reg, x["round"], x["variant"])])
        ts_list = [started_ts[(sc, reg, x["round"], x["variant"])] for x in seq]
        for idx in range(len(ts_list) - 1):
            if not (ts_list[idx] < ts_list[idx + 1]):
                raise ValueError(
                    f"non-increasing started_utc at {sc} {reg} step {idx}: "
                    f"{ts_list[idx].isoformat()} >= {ts_list[idx + 1].isoformat()}"
                )
        actual_plan = [(x.get("round"), x.get("pos"), x.get("variant")) for x in seq]
        if actual_plan != expected_plan:
            for idx, (got, exp_item) in enumerate(zip(actual_plan, expected_plan)):
                if got != exp_item:
                    raise ValueError(
                        f"schedule/started_utc mismatch at {sc} {reg} step {idx}: "
                        f"got (round,pos,variant)={got!r}, expected {exp_item!r}"
                    )
        return seq

    if exp == "pubsub_ablation":
        if len(rows) != 16:
            raise ValueError(f"pubsub_ablation requires 16 rows, got {len(rows)}")
        expected_ablation_plan = [
            (rd, pos, var)
            for rd in range(1, 5)
            for pos, var in enumerate(ABLATION_VARIANTS if rd % 2 == 1 else tuple(reversed(ABLATION_VARIANTS)))
        ]
        for reg in REGIMES:
            pos_counts = {v: Counter() for v in ABLATION_VARIANTS}
            pair_wins = Counter()
            seq = _validate_cell_sequence("pubsub_mesh", reg, expected_ablation_plan)
            for i in range(0, len(seq), 2):
                pair = [seq[i]["variant"], seq[i + 1]["variant"]]
                for pos, v in enumerate(pair):
                    pos_counts[v][pos] += 1
                pair_wins[(pair[0], pair[1])] += 1
            for v in ABLATION_VARIANTS:
                if [pos_counts[v][p] for p in range(2)] != [2, 2]:
                    raise ValueError(f"ablation position imbalance at {reg} {v}: {dict(pos_counts[v])}")
            va, vb = ABLATION_VARIANTS
            if pair_wins[(va, vb)] != 2 or pair_wins[(vb, va)] != 2:
                raise ValueError(f"ablation pairwise imbalance at {reg}: {pair_wins[(va, vb)]}:{pair_wins[(vb, va)]}")
        if len(aio_revs_by_var["pubsub_dual"]) != 1 or aio_revs_by_var["pubsub_dual"] != aio_revs_by_var["pubsub_single"]:
            raise ValueError(f"ablation aio_rev mismatch: {dict(aio_revs_by_var)}")
        ab_rev = next(iter(aio_revs_by_var["pubsub_single"]))
        if not SHA1_RE.fullmatch(ab_rev):
            raise ValueError(f"ablation aio_rev must be 40-hex SHA, got {ab_rev!r}")
        print(f"VALIDATION PASS: pubsub_ablation rows=16 order=AB/BA/AB/BA (full-cell started_utc verified, pos=2/2, pair=2:2) aio_rev={next(iter(aio_revs_by_var['pubsub_single']))}")
        print(f"PIONC={next(iter(pionc_versions))}")
        print(f"AIO_NODES_VERIFIED={total_aio_nodes} (all io_uring_fds >= 1)")
        cb = [r["cpu_before_pct"] for r in rows]
        ca = [r["cpu_after_pct"] for r in rows]
        print(f"CPU_BEFORE={min(cb):.2f}%..{max(cb):.2f}% (med {median(cb):.2f}%) | CPU_AFTER={min(ca):.2f}%..{max(ca):.2f}% (med {median(ca):.2f}%)")
        print("\n| Regime | Variant | Throughput med `[min..max]` | `single` vs `dual` med-ratio / paired-med (`W/4`) | P50 / rem P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw | Stripped KB |")
        print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for reg in REGIMES:
            dual_rs = by_cell_var[("pubsub_mesh", reg, "pubsub_dual")]
            sing_rs = by_cell_var[("pubsub_mesh", reg, "pubsub_single")]
            mr, pm, w, n = _paired_stats(sing_rs, dual_rs, "deliveries_per_s")
            for var, rs in (("pubsub_dual", dual_rs), ("pubsub_single", sing_rs)):
                vals = [r["deliveries_per_s"] for r in rs]
                p50 = median(_lat_us(r, "pubsub_mesh")[0] for r in rs) / 1000.0
                p99 = median(_lat_us(r, "pubsub_mesh")[1] for r in rs) / 1000.0
                cu = median(r["cluster_usage"]["ru_utime"] for r in rs)
                cs = median(r["cluster_usage"]["ru_stime"] for r in rs)
                ct = median(r["cluster_usage"]["ru_utime"] + r["cluster_usage"]["ru_stime"] for r in rs)
                rss = median(r["total_rss_kb"] for r in rs) / 1024.0
                vcsw = int(round(median(r["cluster_usage"]["ru_nvcsw"] for r in rs)))
                ivcsw = int(round(median(r["cluster_usage"]["ru_nivcsw"] for r in rs)))
                skb = next(iter(stripped_bytes[(var, "pubsub_mesh")])) / 1000.0
                cmp_col = "—" if var == "pubsub_dual" else f"{mr:+.1f}% / {pm:+.1f}% (`{w}/{n}`)"
                print(f"| `{reg}` | `{var}` | {median(vals):,.1f} `[{min(vals)/1e6:.2f}M..{max(vals)/1e6:.2f}M]` | {cmp_col} | {p50:.2f} / {p99:.2f} | {ct:.3f} (`{cu:.3f}/{cs:.3f}`) | {rss:.2f} | {vcsw:,} / {ivcsw:,} | {skb:.2f} |")
        return

    # ab_8r_balanced validation
    if len(rows) != 320:
        raise ValueError(f"ab_8r_balanced requires 320 rows, got {len(rows)}")
    if len(go_versions) != 1:
        raise ValueError(f"inconsistent go_version: {sorted(go_versions)}")
    _validate_aio_rev_pair(
        next(iter(aio_revs_by_var["pion_aio_base"])),
        next(iter(aio_revs_by_var["pion_aio_new"])),
        "ab_8r_balanced",
    )
    expected_balanced_plan = [
        (cyc * 4 + ci + 1, pos, var)
        for cyc in range(2)
        for ci, order in enumerate(WILLIAMS_CYCLE)
        for pos, var in enumerate(order)
    ]
    for sc in SCENARIOS:
        for reg in REGIMES:
            pos_counts = {v: Counter() for v in BALANCED_VARIANTS}
            pair_wins = Counter()
            cell_seq = _validate_cell_sequence(sc, reg, expected_balanced_plan)
            for base_idx in range(0, len(cell_seq), 4):
                names = [r["variant"] for r in cell_seq[base_idx:base_idx + 4]]
                for pos, v in enumerate(names):
                    pos_counts[v][pos] += 1
                for i in range(4):
                    for j in range(i + 1, 4):
                        pair_wins[(names[i], names[j])] += 1
            for v in BALANCED_VARIANTS:
                if [pos_counts[v][p] for p in range(4)] != [2, 2, 2, 2]:
                    raise ValueError(f"Williams position imbalance at {sc} {reg} {v}: {dict(pos_counts[v])}")
            for i in range(4):
                for j in range(i + 1, 4):
                    va, vb = BALANCED_VARIANTS[i], BALANCED_VARIANTS[j]
                    if pair_wins[(va, vb)] != 4 or pair_wins[(vb, va)] != 4:
                        raise ValueError(f"Williams precedence imbalance at {sc} {reg} ({va},{vb}): {pair_wins[(va, vb)]}:{pair_wins[(vb, va)]}")

    cb = [r["cpu_before_pct"] for r in rows]
    ca = [r["cpu_after_pct"] for r in rows]
    print(f"VALIDATION PASS: ab_8r_balanced rows=320 cells=10/10 Williams(full-cell started_utc verified, pos=2/2/2/2, pair=4:4)")
    print(f"PIONC={next(iter(pionc_versions))}")
    print(f"GO={next(iter(go_versions))}")
    print(f"AIO_REVS={{base={sorted(aio_revs_by_var['pion_aio_base'])}, new={sorted(aio_revs_by_var['pion_aio_new'])}}}")
    print(f"AIO_NODES_VERIFIED={total_aio_nodes} (all io_uring_fds >= 1) | errors=0 | cpu_before_max={max(cb):.2f}% (<{max_cpu_before:.1f}%)")
    print(f"CPU_BEFORE={min(cb):.2f}%..{max(cb):.2f}% (med {median(cb):.2f}%) | CPU_AFTER={min(ca):.2f}%..{max(ca):.2f}% (med {median(ca):.2f}%)")
    print("\n=== FULL 10/10 BALANCED 8-ROUND TABLE (ratio-of-medians / paired-ratio-median / W/8) ===")
    print("| Scenario / regime | Variant | Throughput med `[min..max]` | `new` vs ref med-ratio / paired-med (`W/8`) | P50 / P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw | Stripped KB |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for sc in SCENARIOS:
        mk = metric_key(sc)
        bin_app = run_one.impl_scenario_name(sc)
        for reg in REGIMES:
            new_rs = by_cell_var[(sc, reg, "pion_aio_new")]
            for var in BALANCED_VARIANTS:
                rs = by_cell_var[(sc, reg, var)]
                vals = [r[mk] for r in rs]
                lo_s = f"{min(vals)/1e6:.2f}M" if min(vals) >= 1e6 else f"{min(vals)/1e3:.1f}k"
                hi_s = f"{max(vals)/1e6:.2f}M" if max(vals) >= 1e6 else f"{max(vals)/1e3:.1f}k"
                p50 = median(_lat_us(r, sc)[0] for r in rs) / 1000.0
                p99 = median(_lat_us(r, sc)[1] for r in rs) / 1000.0
                hp99_vals = [_lat_us(r, sc)[2] for r in rs]
                if sc == "pubsub_mesh":
                    lat_s = f"{p50:.2f} / {p99:.2f} (`rem`)"
                elif hp99_vals[0] is not None:
                    lat_s = f"{p50:.2f} / {p99:.2f} (`H:{median(hp99_vals)/1000.0:.2f}`)"
                else:
                    lat_s = f"{p50:.2f} / {p99:.2f}"
                cu = median(r["cluster_usage"]["ru_utime"] for r in rs)
                cs = median(r["cluster_usage"]["ru_stime"] for r in rs)
                ct = median(r["cluster_usage"]["ru_utime"] + r["cluster_usage"]["ru_stime"] for r in rs)
                rss = median(r["total_rss_kb"] for r in rs) / 1024.0
                vcsw = int(round(median(r["cluster_usage"]["ru_nvcsw"] for r in rs)))
                ivcsw = int(round(median(r["cluster_usage"]["ru_nivcsw"] for r in rs)))
                skb = next(iter(stripped_bytes[(var, bin_app)])) / 1000.0
                if var == "pion_aio_new":
                    cmp_s = "—"
                else:
                    mr, pm, w, n = _paired_stats(new_rs, rs, mk)
                    cmp_s = f"{mr:+.1f}% / {pm:+.1f}% (`{w}/{n}`)"
                print(f"| `{sc}` `{reg}` | `{var}` | {median(vals):,.1f} `[{lo_s}..{hi_s}]` | {cmp_s} | {lat_s} | {ct:.3f} (`{cu:.3f}/{cs:.3f}`) | {rss:.2f} | {vcsw:,} / {ivcsw:,} | {skb:.2f} |")

    print("\n=== STRIPPED BINARY SHA-256 & SIZE SUMMARY ===")
    for (var, app), shas in sorted(sut_shas.items()):
        skb = next(iter(stripped_bytes[(var, app)])) / 1000.0
        print(f"  {var:14s} {app:14s} stripped={skb:8.2f} KB  unstripped_sha256={next(iter(shas))}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    mx = ap.add_mutually_exclusive_group()
    mx.add_argument("--summarize", type=Path, help="Validate and summarize a JSONL artifact")
    mx.add_argument("--validate", type=Path, help="Alias for --summarize")
    ap.add_argument("--max-cpu-before", type=_parse_pct_arg, default=None, help="Strict upper bound for cpu_before_pct during validation (default: 15.0, in (0, 100])")
    sub = ap.add_subparsers(dest="cmd")

    pa = sub.add_parser("run-ablation", help="Run 16-run pubsub_mesh dual vs single ablation")
    pa.add_argument("--out", type=Path, required=True)
    pa.add_argument("--dual-bin", required=True)
    pa.add_argument("--dual-stripped", default="")
    pa.add_argument("--single-bin", required=True)
    pa.add_argument("--single-stripped", default="")
    pa.add_argument("--aio-rev", type=_parse_sha1_arg, required=True)
    pa.add_argument("--pionc-version", required=True)
    pa.add_argument("--workers", type=int, default=4)
    pa.add_argument("--max-busy", type=_parse_pct_arg, default=10.0)
    pa.add_argument("--gate-window", type=_parse_pos_float, default=1.0)
    pa.add_argument("--after-window", type=_parse_pos_float, default=0.2)
    pa.add_argument("--poll-sleep", type=_parse_pos_float, default=1.0)
    pa.add_argument("--max-wait", type=_parse_pos_float, default=600.0)
    pa.add_argument("--overwrite", action="store_true", help="Replace existing --out file instead of validating/resuming")

    pb = sub.add_parser("run-balanced", help="Run 320-run 2-cycle Williams 8-round A/B benchmark")
    pb.add_argument("--out", type=Path, required=True)
    pb.add_argument("--manifest", type=Path, required=True)
    pb.add_argument("--workers", type=int, default=4)
    pb.add_argument("--max-busy", type=_parse_pct_arg, default=10.0)
    pb.add_argument("--gate-window", type=_parse_pos_float, default=1.0)
    pb.add_argument("--after-window", type=_parse_pos_float, default=0.2)
    pb.add_argument("--poll-sleep", type=_parse_pos_float, default=1.0)
    pb.add_argument("--max-wait", type=_parse_pos_float, default=600.0)
    pb.add_argument("--overwrite", action="store_true", help="Replace existing --out file instead of validating/resuming")

    args = ap.parse_args()
    target_sum = args.summarize if args.summarize is not None else args.validate
    if target_sum is not None and args.cmd is not None:
        ap.error("--summarize/--validate cannot be combined with a subcommand")
    if args.cmd is not None and args.max_cpu_before is not None:
        ap.error("--max-cpu-before is only valid with --summarize/--validate (use --max-busy for subcommands)")
    if target_sum is not None:
        max_cb = 15.0 if args.max_cpu_before is None else args.max_cpu_before
        summarize_and_validate(target_sum, max_cpu_before=max_cb)
        return
    if args.cmd == "run-ablation":
        plan = make_ablation_plan(
            args.dual_bin, args.dual_stripped,
            args.single_bin, args.single_stripped,
            args.aio_rev, args.pionc_version,
        )
        execute_plan(plan, args.out, args.workers, args.max_busy,
                     args.gate_window, args.after_window, args.poll_sleep, args.max_wait,
                     overwrite=args.overwrite)
        summarize_and_validate(args.out, max_cpu_before=args.max_busy)
        return
    if args.cmd == "run-balanced":
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        plan = make_balanced_plan(manifest)
        execute_plan(plan, args.out, args.workers, args.max_busy,
                     args.gate_window, args.after_window, args.poll_sleep, args.max_wait,
                     overwrite=args.overwrite)
        summarize_and_validate(args.out, max_cpu_before=args.max_busy)
        return
    ap.error("provide --summarize <jsonl> or a subcommand (run-ablation | run-balanced)")


if __name__ == "__main__":
    main()
