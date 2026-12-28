#!/usr/bin/env python3
"""Sanitized alternating paired benchmark collector with CPU gate, JSONL resume, and thread audits.

Supports two schedules:
  - pool (default): 16c (n=6) and taskset -c 0-3 4c (n=4) on gateway_mesh (4a) and gateway_mesh_hol (4b)
    comparing pion, pion_aio (default 1+4 compute pool), pion_aio_insched/0 (PION_AIO_IN_SCHED=1),
    pion_aio_insched/262144, go, and (when built) beamc.
  - full9728: reproduces the earlier kv_cluster + 4a + 4b check_every sweep + forced-epoll matrix.
"""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import re
import resource
import subprocess
import sys
import tempfile
import time
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_one

DEFAULT_NO_URING = HERE / "no_uring"


def cpu_times() -> tuple[int, int]:
    # Linux accounts for guest time within user/nice; sum fields 1..8 once.
    with open("/proc/stat", "r", encoding="utf-8") as f:
        ticks = list(map(int, f.readline().split()[1:9]))
    return sum(ticks), ticks[3] + ticks[4]


def busy_pct(a: tuple[int, int], b: tuple[int, int]) -> float:
    dt = b[0] - a[0]
    if dt <= 0:
        return 0.0
    return 100.0 * (1.0 - (b[1] - a[1]) / dt)


def wait_cpu_gate(max_busy: float, gate_window: float, poll_sleep: float, max_wait: float):
    start = time.monotonic()
    deadline = start + max_wait
    while time.monotonic() < deadline:
        t0 = cpu_times()
        time.sleep(gate_window)
        t1 = cpu_times()
        b = busy_pct(t0, t1)
        if b < max_busy:
            return {
                "cpu_busy_pct": round(b, 4),
                "load1": round(os.getloadavg()[0], 4),
                "gate_seconds": round(time.monotonic() - start, 2),
                "gate_sample_s": gate_window,
            }, t1
        time.sleep(poll_sleep)
    return None, None


def read_child_audit(wrapper_pid: int, is_aio: bool) -> tuple[int, dict | None]:
    child, = Path(f"/proc/{wrapper_pid}/task/{wrapper_pid}/children").read_text().split()
    status_threads = None
    for line in Path(f"/proc/{child}/status").read_text().splitlines():
        if line.startswith("Threads:"):
            status_threads = int(line.split(":", 1)[1].strip())
            break
    task_threads = len(list(Path(f"/proc/{child}/task").iterdir()))
    if status_threads is None or status_threads != task_threads:
        raise RuntimeError(f"thread count mismatch for pid={child}: status={status_threads} task={task_threads}")
    if not is_aio:
        return status_threads, None
    rings = 0
    for fd in Path(f"/proc/{child}/fd").iterdir():
        try:
            rings += os.readlink(fd) == "anon_inode:[io_uring]"
        except FileNotFoundError:
            continue
    return status_threads, {"io_uring_fds": rings}


def spawn_variant_node(
    name: str,
    runtime: str,
    scenario: str,
    args: list[str],
    workers: int,
    log_dir: Path,
    *,
    cpuset: str | None = None,
    in_sched: bool = False,
    forced_epoll: bool = False,
    no_uring_bin: Path | None = None,
):
    cmd, env = run_one.node_cmd(runtime, scenario, args, workers)
    if runtime == "pion_aio":
        if in_sched:
            env["PION_AIO_IN_SCHED"] = "1"
        else:
            env.pop("PION_AIO_IN_SCHED", None)
    if forced_epoll:
        if no_uring_bin is None or not no_uring_bin.is_file():
            raise FileNotFoundError(f"no_uring wrapper not found: {no_uring_bin}")
        cmd = [str(no_uring_bin)] + cmd
    rss_file = log_dir / f"{name}.rss"
    wrap_cmd = [str(ROOT / "harness" / "rss_wrap"), str(rss_file)] + cmd
    if cpuset is not None:
        wrap_cmd = ["taskset", "-c", cpuset] + wrap_cmd
    err_f = open(log_dir / f"{name}.err", "wb")
    out_f = open(log_dir / f"{name}.out", "wb")
    p = subprocess.Popen(wrap_cmd, env=env, stdout=out_f, stderr=err_f)
    return (name, p, out_f, err_f, rss_file)


def make_plan(suite: str, rounds_16c: int, rounds_4c: int, include_beamc: bool) -> list[dict]:
    items: list[dict] = []
    if suite == "pool":
        v16 = [
            ("pion", "pion", 0, False, False),
            ("pion_aio", "pion_aio", 0, False, False),
            ("pion_aio_insched/0", "pion_aio", 0, True, False),
            ("pion_aio_insched/262144", "pion_aio", 262144, True, False),
            ("go", "go", 0, False, False),
        ]
        if include_beamc:
            v16.append(("beamc", "beamc", 0, False, False))
        for r in range(1, rounds_16c + 1):
            for sc in ("gateway_mesh", "gateway_mesh_hol"):
                off = (r - 1) % len(v16)
                for variant, runtime, ce, in_sched, epoll in v16[off:] + v16[:off]:
                    items.append(dict(topo="16c", round=r, scenario=sc, runtime=runtime,
                                      variant=variant, check_every=ce, in_sched=in_sched,
                                      forced_epoll=epoll))
        v4 = [
            ("pion", "pion", 0, False, False),
            ("pion_aio", "pion_aio", 0, False, False),
            ("pion_aio_insched/262144", "pion_aio", 262144, True, False),
        ]
        for r in range(1, rounds_4c + 1):
            for sc in ("gateway_mesh", "gateway_mesh_hol"):
                off = (r - 1) % len(v4)
                for variant, runtime, ce, in_sched, epoll in v4[off:] + v4[:off]:
                    items.append(dict(topo="4c", round=r, scenario=sc, runtime=runtime,
                                      variant=variant, check_every=ce, in_sched=in_sched,
                                      forced_epoll=epoll))
    elif suite == "full9728":
        base = [("pion", "pion", 0, True, False), ("pion_aio", "pion_aio", 0, True, False),
                ("go", "go", 0, False, False)]
        if include_beamc:
            base.append(("beamc", "beamc", 0, False, False))
        hol_16 = [
            ("pion", "pion", 0, True, False),
            ("pion_aio/0", "pion_aio", 0, True, False),
            ("pion_aio/65536", "pion_aio", 65536, True, False),
            ("pion_aio/262144", "pion_aio", 262144, True, False),
            ("pion_aio/524288", "pion_aio", 524288, True, False),
            ("pion_aio_epoll/262144", "pion_aio", 262144, True, True),
            ("go", "go", 0, False, False),
        ]
        if include_beamc:
            hol_16.append(("beamc", "beamc", 0, False, False))
        sc16 = (("kv_cluster", base), ("gateway_mesh", base), ("gateway_mesh_hol", hol_16))
        for r in range(1, rounds_16c + 1):
            soff = (r - 1) % len(sc16)
            for sc, vs in sc16[soff:] + sc16[:soff]:
                off = (r - 1) % len(vs)
                for variant, runtime, ce, in_sched, epoll in vs[off:] + vs[:off]:
                    items.append(dict(topo="16c", round=r, scenario=sc, runtime=runtime,
                                      variant=variant, check_every=ce, in_sched=in_sched,
                                      forced_epoll=epoll))
        v4_kv = [("pion", "pion", 0, True, False), ("pion_aio", "pion_aio", 0, True, False)]
        v4_hol = [
            ("pion", "pion", 0, True, False),
            ("pion_aio/65536", "pion_aio", 65536, True, False),
            ("pion_aio/262144", "pion_aio", 262144, True, False),
        ]
        sc4 = (("kv_cluster", v4_kv), ("gateway_mesh", v4_kv), ("gateway_mesh_hol", v4_hol))
        for r in range(1, rounds_4c + 1):
            soff = (r - 1) % len(sc4)
            for sc, vs in sc4[soff:] + sc4[:soff]:
                off = (r - 1) % len(vs)
                for variant, runtime, ce, in_sched, epoll in vs[off:] + vs[:off]:
                    items.append(dict(topo="4c", round=r, scenario=sc, runtime=runtime,
                                      variant=variant, check_every=ce, in_sched=in_sched,
                                      forced_epoll=epoll))
    else:
        raise ValueError(f"unknown suite: {suite}")
    for item in items:
        item["suite"] = suite
    return items


def check_aio_banner(name: str, line: str, rings: int, workers: int, check_every: int,
                     *, in_sched: bool, forced_epoll: bool) -> None:
    if forced_epoll:
        if rings != 0 or "reason=epoll" not in line:
            raise RuntimeError(f"{name}: expected forced epoll (rings=0), got {rings} rings: {line}")
    elif rings <= 0:
        raise RuntimeError(f"{name}: expected io_uring rings >= 1, got {rings}: {line}")
    role = name.rstrip("012")
    if role == "backend" and check_every == 0 and not in_sched:
        expect = f"role=backend backend=fibers io_cores=1 compute_workers={workers} check_every=0 mode=pool "
    else:
        every = check_every if role == "backend" else 0
        expect = f"role={role} backend=fibers cores={workers} check_every={every} "
    if not line.startswith(expect):
        raise RuntimeError(f"{name}: unexpected aio banner {line!r} (expected prefix {expect!r})")


def run_one_entry(spec: dict, workers: int, no_uring_bin: Path | None) -> dict:
    scenario = spec["scenario"]
    runtime = spec["runtime"]
    topo = spec["topo"]
    check_every = spec["check_every"]
    in_sched = spec["in_sched"]
    forced_epoll = spec["forced_epoll"]
    pin = "0-3" if topo == "4c" else None
    ready_timeout = 30.0 if pin else 20.0

    sut_bin = run_one.sut_binary_path(runtime, scenario)
    if not sut_bin.is_file():
        raise FileNotFoundError(f"SUT binary not found: {sut_bin}")
    sut_sha = run_one.sha256_file(sut_bin)

    with tempfile.TemporaryDirectory(prefix=f"nb_fin_{scenario}_{runtime}_") as td:
        tmp = Path(td)
        nodes = []
        t0 = time.monotonic()
        try:
            if scenario == "kv_cluster":
                p_coord, p_s0, p_s1, p_s2 = run_one.alloc_ports(4)
                for idx, sp in enumerate((p_s0, p_s1, p_s2)):
                    rf = tmp / f"shard{idx}.ready"
                    nodes.append(spawn_variant_node(f"shard{idx}", runtime, scenario,
                                                    ["shard", str(sp), str(workers), str(rf)],
                                                    workers, tmp, cpuset=pin, in_sched=in_sched,
                                                    forced_epoll=forced_epoll, no_uring_bin=no_uring_bin))
                for idx in range(3):
                    run_one.wait_file(tmp / f"shard{idx}.ready", ready_timeout, [(n, p) for n, p, *_ in nodes])
                crf = tmp / "coord.ready"
                nodes.append(spawn_variant_node("coord", runtime, scenario,
                                                ["coord", str(p_coord), str(workers), str(crf),
                                                 str(p_s0), str(p_s1), str(p_s2)],
                                                workers, tmp, cpuset=pin, in_sched=in_sched,
                                                forced_epoll=forced_epoll, no_uring_bin=no_uring_bin))
                run_one.wait_file(crf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                harness_bin = ROOT / "harness" / "bench_kv"
                hcmd = [str(harness_bin), str(p_coord), "256", "80000", "8000", "4"]
            else:
                p_gw, p_auth, p_b0, p_b1 = run_one.alloc_ports(4)
                arf, b0rf, b1rf, grf = tmp / "auth.ready", tmp / "b0.ready", tmp / "b1.ready", tmp / "gw.ready"
                b_extra = [str(check_every)] if runtime == "pion_aio" else []
                nodes.append(spawn_variant_node("auth", runtime, scenario,
                                                ["auth", str(p_auth), str(workers), str(arf)],
                                                workers, tmp, cpuset=pin, in_sched=in_sched,
                                                forced_epoll=forced_epoll, no_uring_bin=no_uring_bin))
                nodes.append(spawn_variant_node("backend0", runtime, scenario,
                                                ["backend", str(p_b0), str(workers), str(b0rf)] + b_extra,
                                                workers, tmp, cpuset=pin, in_sched=in_sched,
                                                forced_epoll=forced_epoll, no_uring_bin=no_uring_bin))
                nodes.append(spawn_variant_node("backend1", runtime, scenario,
                                                ["backend", str(p_b1), str(workers), str(b1rf)] + b_extra,
                                                workers, tmp, cpuset=pin, in_sched=in_sched,
                                                forced_epoll=forced_epoll, no_uring_bin=no_uring_bin))
                for rf in (arf, b0rf, b1rf):
                    run_one.wait_file(rf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                nodes.append(spawn_variant_node("gateway", runtime, scenario,
                                                ["gateway", str(p_gw), str(workers), str(grf),
                                                 str(p_auth), str(p_b0), str(p_b1)],
                                                workers, tmp, cpuset=pin, in_sched=in_sched,
                                                forced_epoll=forced_epoll, no_uring_bin=no_uring_bin))
                run_one.wait_file(grf, ready_timeout, [(n, p) for n, p, *_ in nodes])
                harness_bin = ROOT / "harness" / "bench_gateway"
                if scenario == "gateway_mesh_hol":
                    hcmd = [str(harness_bin), str(p_gw), "128", "6000", "500", "5", "2000000", "4"]
                else:
                    hcmd = [str(harness_bin), str(p_gw), "128", "30000", "2000", "5", "200000", "4"]

            boot_ms = (time.monotonic() - t0) * 1000.0
            cpusets = {run_one.read_proc_cpuset(p.pid) for _, p, *_ in nodes}
            if pin is not None and cpusets != {pin}:
                raise RuntimeError(f"cpuset mismatch: expected {{{pin}}}, got {cpusets}")

            node_threads: dict[str, int] = {}
            aio_nodes: dict[str, dict] = {}
            for name, p, _, err, _ in nodes:
                nthreads, ainfo = read_child_audit(p.pid, runtime == "pion_aio")
                node_threads[name] = nthreads
                if runtime == "pion_aio":
                    lines = Path(err.name).read_text(errors="replace").splitlines()
                    if not lines:
                        raise RuntimeError(f"{name}: missing aio stderr banner")
                    line = lines[0]
                    check_aio_banner(name, line, ainfo["io_uring_fds"], workers, check_every,
                                     in_sched=in_sched, forced_epoll=forced_epoll)
                    aio_nodes[name] = {
                        "io_info": line,
                        "io_uring_fds": ainfo["io_uring_fds"],
                        "threads": nthreads,
                    }

            if scenario != "kv_cluster":
                b_threads = node_threads.get("backend0")
                if runtime == "pion" and b_threads != 1 + workers:
                    raise RuntimeError(f"pion backend0 expected {1 + workers} threads, got {b_threads}")
                if runtime == "pion_aio" and not in_sched and check_every == 0:
                    # Active business threads: 1 aio::Fibers I/O thread + workers OS compute threads
                    # (equal to hand-written pion). Total OS threads in startup snapshot is 1+workers+1
                    # due to aio's process-level detached stall_watch thread (pion-native 9728de52:
                    # pion_aio_fiber.h:2486-2493,1712-1727, pion_aio.c:1841-1849).
                    if b_threads != 1 + workers + 1:
                        raise RuntimeError(f"pool backend0 expected {1 + workers + 1} threads, got {b_threads}")

            harness_sha = run_one.sha256_file(harness_bin)
            exec_hcmd = (["taskset", "-c", pin] + hcmd) if pin is not None else hcmd
            hres = subprocess.run(exec_hcmd, capture_output=True, text=True, timeout=180)
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            rss_kb = run_one.wait_and_rss(nodes, timeout=10.0)
            after = resource.getrusage(resource.RUSAGE_CHILDREN)

            if hres.returncode != 0:
                raise RuntimeError(f"harness rc={hres.returncode}: {hres.stderr[:500]}")
            for name, p, *_ in nodes:
                if p.returncode != 0 or rss_kb[name] <= 0:
                    raise RuntimeError(f"{name}: exit rc={p.returncode}, rss_kb={rss_kb[name]}")

            data = json.loads(hres.stdout.strip().splitlines()[-1])
            data.update({
                "suite": spec["suite"],
                "topo": topo,
                "round": spec["round"],
                "scenario": scenario,
                "runtime": runtime,
                "variant": spec["variant"],
                "check_every": check_every,
                "in_sched": in_sched,
                "forced_epoll": forced_epoll,
                "workers_per_node": workers,
                "cluster_cpuset": ",".join(sorted(cpusets)),
                "harness_cpuset": pin if pin is not None else run_one.read_proc_cpuset("self"),
                "sut_binary_sha256": sut_sha,
                "harness_binary_sha256": harness_sha,
                "errors": int(data.get("errors", 0)),
                "cluster_boot_ms": round(boot_ms, 1),
                "node_rss_kb": rss_kb,
                "total_rss_kb": sum(rss_kb.values()),
                "total_rss_mb": round(sum(rss_kb.values()) / 1024.0, 2),
                "node_exit": {name: p.returncode for name, p, *_ in nodes},
                "node_threads": node_threads,
                "cluster_usage": {
                    k: getattr(after, k) - getattr(before, k)
                    for k in ("ru_utime", "ru_stime", "ru_nvcsw", "ru_nivcsw")
                },
            })
            if runtime == "pion_aio":
                data["aio_nodes"] = aio_nodes
                first_role = "coord" if scenario == "kv_cluster" else "backend0"
                data["aio_b0"] = aio_nodes[first_role]["io_info"]
                data["rings"] = aio_nodes[first_role]["io_uring_fds"]
            return data
        except Exception:
            run_one.wait_and_rss(nodes, timeout=0)
            raise


def expected_resume_fields(spec: dict, workers: int) -> dict:
    scenario = spec["scenario"]
    runtime = spec["runtime"]
    pin = "0-3" if spec["topo"] == "4c" else None
    sut_bin = run_one.sut_binary_path(runtime, scenario)
    if not sut_bin.is_file():
        raise FileNotFoundError(f"SUT binary not found for resume validation: {sut_bin}")
    hname = "bench_kv" if scenario == "kv_cluster" else "bench_gateway"
    harness_bin = ROOT / "harness" / hname
    if not harness_bin.is_file():
        raise FileNotFoundError(f"harness binary not found for resume validation: {harness_bin}")
    cpuset = pin if pin is not None else run_one.read_proc_cpuset("self")
    return {
        "sut_binary_sha256": run_one.sha256_file(sut_bin),
        "harness_binary_sha256": run_one.sha256_file(harness_bin),
        "workers_per_node": workers,
        "cluster_cpuset": cpuset,
        "harness_cpuset": cpuset,
    }


def validate_row(row: dict, spec: dict, max_busy: float, workers: int,
                 expected: dict | None = None) -> None:
    if "suite" in row and row["suite"] != spec["suite"]:
        raise ValueError(f"suite: got {row['suite']!r}, expected {spec['suite']!r}")
    for k in ("topo", "round", "scenario", "runtime", "variant", "check_every", "forced_epoll"):
        if row[k] != spec[k]:
            raise ValueError(f"{k}: got {row[k]!r}, expected {spec[k]!r}")
    if "in_sched" not in row:
        raise ValueError("missing required field: in_sched")
    if row["in_sched"] != spec["in_sched"]:
        raise ValueError(f"in_sched: got {row['in_sched']!r}, expected {spec['in_sched']!r}")
    if expected is not None:
        for k in ("sut_binary_sha256", "harness_binary_sha256", "workers_per_node",
                  "cluster_cpuset", "harness_cpuset"):
            if k not in row or row[k] != expected[k]:
                raise ValueError(f"resume mismatch on {k}: got {row.get(k)!r}, expected {expected[k]!r}")
    elif row.get("workers_per_node") != workers:
        raise ValueError(f"workers_per_node: got {row.get('workers_per_node')!r}, expected {workers!r}")
    if row["errors"] != 0:
        raise ValueError(f"errors={row['errors']}")
    if not (0.0 <= row["cpu_busy_pct"] < max_busy):
        raise ValueError(f"cpu_busy_pct={row['cpu_busy_pct']} >= {max_busy}")
    rate, elapsed = row["qps"], row["elapsed_s"]
    rounding = 0.05 * elapsed + 0.00005 * rate + 0.0000025
    if not (math.isfinite(rate) and math.isfinite(elapsed) and rate > 0 and elapsed > 0
            and abs(rate * elapsed - row["reqs"]) <= rounding):
        raise ValueError("qps/elapsed_s/reqs disagree")
    rss = row["node_rss_kb"]
    roles = ({"coord", "shard0", "shard1", "shard2"} if row["scenario"] == "kv_cluster"
             else {"gateway", "auth", "backend0", "backend1"})
    if set(rss) != roles or min(rss.values()) <= 0 or sum(rss.values()) != row["total_rss_kb"]:
        raise ValueError(f"invalid RSS readings: {rss}")
    if row["node_exit"] != dict.fromkeys(roles, 0):
        raise ValueError(f"nonzero node exit: {row['node_exit']}")
    if "node_threads" in row:
        if set(row["node_threads"]) != roles or min(row["node_threads"].values()) <= 0:
            raise ValueError(f"invalid node_threads: {row['node_threads']}")
    if row["runtime"] == "pion_aio":
        if set(row["aio_nodes"]) != roles:
            raise ValueError("aio_nodes role mismatch")
        for name, node in row["aio_nodes"].items():
            check_aio_banner(name, node["io_info"], node["io_uring_fds"], workers, row["check_every"],
                             in_sched=spec["in_sched"], forced_epoll=row["forced_epoll"])


def cmd_out(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT).strip()
    except Exception as exc:
        return f"unavailable ({exc})"


def write_metadata(path: Path, args: argparse.Namespace) -> None:
    cpu_model = "unknown"
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            cpu_model = line.split(":", 1)[1].strip()
            break
    lock = tomllib.loads((HERE / "gateway_mesh" / "pion.lock").read_text())
    aio_sha, = [p["rev"] for p in lock["package"] if p["name"] == "aio"]
    pionc = os.environ.get("PIONC", "pionc")
    bins = [
        ("pion", "kv_cluster"), ("pion", "gateway_mesh"),
        ("pion_aio", "kv_cluster"), ("pion_aio", "gateway_mesh"),
        ("go", "kv_cluster"), ("go", "gateway_mesh"),
        ("beamc", "kv_cluster"), ("beamc", "gateway_mesh"),
    ]
    sizes, shas, sshas = {}, {}, {}
    for rt, sc in bins:
        p = run_one.sut_binary_path(rt, sc)
        if not p.is_file():
            continue
        sp = p.with_name(p.name + ".stripped")
        if not sp.is_file():
            sp = p
        sizes[f"{rt}/{sc}"] = {"built_bytes": p.stat().st_size, "stripped_bytes": sp.stat().st_size}
        shas[f"{rt}/{sc}"] = run_one.sha256_file(p)
        sshas[f"{rt}/{sc}"] = run_one.sha256_file(sp)
    for h in ("bench_kv", "bench_gateway", "rss_wrap"):
        hp = ROOT / "harness" / h
        if hp.is_file():
            shas[f"harness/{h}"] = run_one.sha256_file(hp)
    gw_bin = run_one.sut_binary_path("pion_aio", "gateway_mesh")
    meta = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "kernel": platform.platform(),
        "cpu_model": cpu_model,
        "logical_cpus": os.cpu_count(),
        "pionc_version": cmd_out([pionc, "--version"]),
        "go_version": cmd_out(["go", "version"]),
        "gcc_version": cmd_out(["gcc", "--version"]).splitlines()[0],
        "ld_version": cmd_out(["ld", "--version"]).splitlines()[0],
        "meminfo_head": Path("/proc/meminfo").read_text().splitlines()[:3],
        "pion_native_sha": aio_sha,
        "netbench_head_sha": cmd_out(["git", "-C", str(ROOT), "rev-parse", "HEAD"]),
        "binary_sizes": sizes,
        "binary_sha256": shas,
        "stripped_sha256": sshas,
        "pion_aio_elf_comment": cmd_out(["readelf", "-p", ".comment", str(gw_bin)]),
        "pool_thread_audit_note": (
            "pion_aio pool backend runs 1 aio::Fibers I/O scheduler thread (cores=1) + workers OS compute "
            "threads for business work (equal to hand-written pion). Startup snapshot reports 6 vs 5 total "
            "OS threads because aio spawns one process-level detached stall_watch monitor/reaper thread "
            "(pion-native 9728de52: pion_aio_fiber.h:2486-2493,1653,1693,1712-1727, pion_aio.c:1841-1849; "
            "exits when g_watched, g_stacks.n, and rings_left() are all zero). 127.0.0.1 uses "
            "AI_NUMERICHOST | AI_NUMERICSERV and does not enter fiber_lookup."
        ),
        "bench_command": (
            f"python3 impl/pion_aio/bench_final.py {args.out} "
            f"--suite {args.suite} --rounds-16c {args.rounds_16c} --rounds-4c {args.rounds_4c} "
            f"--max-wait-run {args.max_wait_run} --max-busy {args.max_busy} "
            f"--gate-window {args.gate_window} --after-window {args.after_window} --poll-sleep {args.poll_sleep}"
        ),
    }
    path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def selftest() -> None:
    import copy
    sys.path.insert(0, str(HERE))
    import bench

    def must_fail(fn, exc_types, label: str) -> None:
        try:
            fn()
        except exc_types:
            return
        raise AssertionError(f"expected failure for {label}")

    # 1. Legacy bench.validate regression tests for pool + legacy banners.
    base_exp = {
        "round": 1, "regime": "normal", "scenario": "gateway_mesh",
        "runtime": "pion_aio", "interval": 0, "errors": 0, "workers_per_node": 4,
    }
    good_pool = {
        **base_exp,
        "cpu_busy_pct": 10.0, "gate_seconds": 2.0, "cpu_during_pct": 20.0, "cpu_after_pct": 10.0,
        "qps": 100000.0, "elapsed_s": 0.3, "reqs": 30000, "fast_reqs": 28518, "heavy_reqs": 1482,
        "fast_p50_us": 100.0, "fast_p95_us": 200.0, "fast_p99_us": 300.0, "fast_p999_us": 400.0, "fast_max_us": 500.0,
        "heavy_p50_us": 200.0, "heavy_p99_us": 500.0, "heavy_max_us": 800.0,
        "node_rss_kb": {"gateway": 4000, "auth": 2000, "backend0": 2000, "backend1": 2000},
        "total_rss_kb": 10000,
        "node_exit": {"gateway": 0, "auth": 0, "backend0": 0, "backend1": 0},
        "cluster_usage": {"ru_utime": 1.0, "ru_stime": 0.2, "ru_nvcsw": 10, "ru_nivcsw": 1},
        "aio_check_every": 0,
        "aio_nodes": {
            "gateway": {"io_info": "role=gateway backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4},
            "auth": {"io_info": "role=auth backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 3},
            "backend0": {"io_info": "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=", "io_uring_fds": 1},
            "backend1": {"io_info": "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=", "io_uring_fds": 1},
        },
    }
    bench.validate(good_pool, base_exp)
    good_legacy = copy.deepcopy(good_pool)
    good_legacy["aio_nodes"]["backend0"]["io_info"] = "role=backend backend=fibers cores=4 check_every=0 reason="
    good_legacy["aio_nodes"]["backend1"]["io_info"] = "role=backend backend=fibers cores=4 check_every=0 reason="
    bench.validate(good_legacy, base_exp)

    bad_role = copy.deepcopy(good_pool)
    bad_role["aio_nodes"]["auth"]["io_info"] = "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason="
    must_fail(lambda: bench.validate(bad_role, base_exp), ValueError, "bad role with pool banner")
    bad_workers = copy.deepcopy(good_pool)
    bad_workers["aio_nodes"]["backend0"]["io_info"] = "role=backend backend=fibers io_cores=1 compute_workers=8 check_every=0 mode=pool reason="
    must_fail(lambda: bench.validate(bad_workers, base_exp), ValueError, "wrong compute_workers")
    bad_ce_exp = {**base_exp, "interval": 65536}
    bad_ce = copy.deepcopy(good_pool)
    bad_ce["interval"] = 65536
    bad_ce["aio_check_every"] = 65536
    must_fail(lambda: bench.validate(bad_ce, bad_ce_exp), ValueError, "nonzero check_every with pool banner")
    bad_ring = copy.deepcopy(good_pool)
    bad_ring["aio_nodes"]["backend0"]["io_uring_fds"] = 0
    must_fail(lambda: bench.validate(bad_ring, base_exp), ValueError, "zero io_uring_fds")

    # 2. full9728 rotation matches checked-in 124-row dataset when present.
    p_no_b = make_plan("full9728", 6, 4, False)
    p_with_b = make_plan("full9728", 6, 4, True)
    assert len(p_no_b) == 106, f"expected 106 default full9728 runs, got {len(p_no_b)}"
    assert len(p_with_b) == 124, f"expected 124 full9728 runs with beamc, got {len(p_with_b)}"
    ref9728 = ROOT / "docs" / "raw" / "pion_aio_9728de5" / "final_bench.jsonl"
    if ref9728.is_file():
        ref_rows = [json.loads(l) for l in ref9728.read_text(encoding="utf-8").splitlines() if l.strip()]
        keys_fn = lambda d: (d["topo"], d["round"], d["scenario"], d["variant"], d["check_every"], d["forced_epoll"])
        assert [keys_fn(x) for x in p_with_b] == [keys_fn(x) for x in ref_rows], "full9728 schedule mismatch vs 9728de5"

    # 3. validate_row resume checks reject cross-version / cross-cpuset / cross-suite / cross-aio-config rows.
    spec = dict(suite="pool", topo="16c", round=1, scenario="gateway_mesh", runtime="pion_aio",
                variant="pion_aio", check_every=0, in_sched=False, forced_epoll=False)
    exp = {
        "sut_binary_sha256": "a" * 64, "harness_binary_sha256": "b" * 64,
        "workers_per_node": 4, "cluster_cpuset": "0-15", "harness_cpuset": "0-15",
    }
    row = {**good_pool, **spec, **exp, "node_threads": {"gateway": 5, "auth": 4, "backend0": 6, "backend1": 6}}
    validate_row(row, spec, 20.0, 4, exp)
    for field, bad_val in (
        ("suite", "full9728"),
        ("sut_binary_sha256", "c" * 64),
        ("harness_binary_sha256", "d" * 64),
        ("workers_per_node", 2),
        ("cluster_cpuset", "0-3"),
        ("harness_cpuset", "0-3"),
        ("in_sched", True),
    ):
        tampered = copy.deepcopy(row)
        tampered[field] = bad_val
        must_fail(lambda t=tampered: validate_row(t, spec, 20.0, 4, exp), (ValueError, RuntimeError), f"resume {field}")
    no_insched = copy.deepcopy(row)
    del no_insched["in_sched"]
    must_fail(lambda: validate_row(no_insched, spec, 20.0, 4, exp), ValueError, "resume missing in_sched")
    bad_banner = copy.deepcopy(row)
    bad_banner["aio_nodes"]["backend0"]["io_info"] = "role=backend backend=fibers cores=4 check_every=0 reason="
    must_fail(lambda: validate_row(bad_banner, spec, 20.0, 4, exp), (ValueError, RuntimeError), "resume bad aio banner")

    # 4. End-to-end replay: make_plan -> validate_row -> summarize_final.validate_rows on real JSONL rows.
    import summarize_final

    def replay_suite(suite: str, include_beamc: bool, src_jsonl: Path, src_meta: Path, expected_n: int) -> list[dict]:
        raw_rows = [json.loads(l) for l in src_jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]
        by_key = {(r["topo"], r["round"], r["scenario"], r["variant"]): r for r in raw_rows}
        meta = json.loads(src_meta.read_text(encoding="utf-8"))
        plan = make_plan(suite, 6, 4, include_beamc)
        assert len(plan) == expected_n, f"{suite} beamc={include_beamc}: got {len(plan)}, expected {expected_n}"
        out_rows = []
        for s in plan:
            base = copy.deepcopy(by_key[(s["topo"], s["round"], s["scenario"], s["variant"])])
            for k in ("suite", "in_sched", "check_every", "forced_epoll"):
                base[k] = s[k]
            row_exp = {
                "sut_binary_sha256": base["sut_binary_sha256"],
                "harness_binary_sha256": base["harness_binary_sha256"],
                "workers_per_node": base["workers_per_node"],
                "cluster_cpuset": base["cluster_cpuset"],
                "harness_cpuset": base["harness_cpuset"],
            }
            validate_row(base, s, 30.0, base["workers_per_node"], row_exp)
            out_rows.append(base)
        st = summarize_final.validate_rows(out_rows, meta, label=f"replay-{suite}-{int(include_beamc)}")
        assert st["meta_sha_checked"] is True, f"expected meta_sha_checked=True for {suite}"
        return out_rows

    pool_jsonl = ROOT / "docs" / "raw" / "pion_aio_pool" / "final_bench.jsonl"
    pool_meta_p = ROOT / "docs" / "raw" / "pion_aio_pool" / "metadata.json"
    ref_meta_p = ROOT / "docs" / "raw" / "pion_aio_9728de5" / "metadata.json"
    if pool_jsonl.is_file() and pool_meta_p.is_file() and ref9728.is_file() and ref_meta_p.is_file():
        replayed_pool = replay_suite("pool", False, pool_jsonl, pool_meta_p, 84)
        pool_meta = json.loads(pool_meta_p.read_text(encoding="utf-8"))
        ref_meta = json.loads(ref_meta_p.read_text(encoding="utf-8"))
        replayed_full_106 = replay_suite("full9728", False, ref9728, ref_meta_p, 106)
        replayed_full_124 = replay_suite("full9728", True, ref9728, ref_meta_p, 124)
        n_4a_insched = sum(
            1 for r in replayed_full_106
            if r["scenario"] == "gateway_mesh" and r["variant"] == "pion_aio" and r["in_sched"] is True
        )
        assert n_4a_insched == 10, f"expected 10 full9728 4a in_sched pion_aio rows, got {n_4a_insched}"
        assert len(replayed_full_124) == 124

        # Negative replay checks: pool variant swap (with and without 'suite').
        for strip_suite in (False, True):
            sw = copy.deepcopy(replayed_pool)
            if strip_suite:
                for r in sw:
                    r.pop("suite", None)
            i_pool = next(i for i, r in enumerate(sw) if r["topo"] == "16c" and r["round"] == 1 and r["scenario"] == "gateway_mesh" and r["variant"] == "pion_aio")
            i_in = next(i for i, r in enumerate(sw) if r["topo"] == "16c" and r["round"] == 1 and r["scenario"] == "gateway_mesh" and r["variant"] == "pion_aio_insched/0")
            sw[i_pool]["variant"], sw[i_in]["variant"] = sw[i_in]["variant"], sw[i_pool]["variant"]
            must_fail(lambda d=sw: summarize_final.validate_rows(d, pool_meta), ValueError, f"replay pool swap strip_suite={strip_suite}")

        # Negative replay checks: full9728 mixed with mode=pool, in_sched=False, or mixed suite.
        bad_f_pool = copy.deepcopy(replayed_full_106)
        idx_4a = next(i for i, r in enumerate(bad_f_pool) if r["scenario"] == "gateway_mesh" and r["variant"] == "pion_aio")
        pool_4a_src = next(r for r in replayed_pool if r["topo"] == bad_f_pool[idx_4a]["topo"] and r["round"] == bad_f_pool[idx_4a]["round"] and r["scenario"] == "gateway_mesh" and r["variant"] == "pion_aio")
        bad_f_pool[idx_4a]["in_sched"] = False
        bad_f_pool[idx_4a]["aio_nodes"] = copy.deepcopy(pool_4a_src["aio_nodes"])
        bad_f_pool[idx_4a]["aio_b0"] = pool_4a_src["aio_b0"]
        bad_f_pool[idx_4a]["rings"] = pool_4a_src["rings"]
        must_fail(lambda: summarize_final.validate_rows(bad_f_pool, ref_meta), ValueError, "full9728 with mode=pool")

        bad_f_false = copy.deepcopy(replayed_full_106)
        bad_f_false[idx_4a]["in_sched"] = False
        must_fail(lambda: summarize_final.validate_rows(bad_f_false, ref_meta), ValueError, "full9728 with in_sched=False")

        bad_mix_suite = copy.deepcopy(replayed_full_106)
        bad_mix_suite[0]["suite"] = "pool"
        must_fail(lambda: summarize_final.validate_rows(bad_mix_suite, ref_meta), ValueError, "mixed suite values")

        bad_mix_pres = copy.deepcopy(replayed_full_106)
        bad_mix_pres[0].pop("suite", None)
        must_fail(lambda: summarize_final.validate_rows(bad_mix_pres, ref_meta), ValueError, "mixed suite presence")
    print("bench_final selftest OK (bench.validate + full9728 schedule 106/124 + resume + replay checks)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path, nargs="?", help="Output JSONL path (resumes verified prefix)")
    ap.add_argument("--metadata", type=Path, help="Optional metadata.json output path")
    ap.add_argument("--suite", choices=("pool", "full9728"), default="pool")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--rounds-16c", type=int, default=6)
    ap.add_argument("--rounds-4c", type=int, default=4)
    ap.add_argument("--max-busy", type=float, default=30.0)
    ap.add_argument("--gate-window", type=float, default=0.5)
    ap.add_argument("--after-window", type=float, default=0.2)
    ap.add_argument("--poll-sleep", type=float, default=1.0)
    ap.add_argument("--max-wait-run", type=float, default=600.0)
    ap.add_argument("--no-uring", type=Path, default=DEFAULT_NO_URING)
    ap.add_argument("--include-beamc", action="store_true",
                    help="Include beamc if impl/elixir/bin_aot/gateway_mesh is present")
    ap.add_argument("--selftest", action="store_true",
                    help="Run offline regression tests for bench.validate, full9728 schedule, and resume validation")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return
    if args.out is None:
        ap.error("out is required unless --selftest is given")

    has_beamc = args.include_beamc and run_one.sut_binary_path("beamc", "gateway_mesh").is_file()
    if args.include_beamc and not has_beamc:
        print("NOTE: beamc binary missing; skipping live beamc runs", flush=True)

    schedule = make_plan(args.suite, args.rounds_16c, args.rounds_4c, has_beamc)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    existing = args.out.read_text(encoding="utf-8").splitlines() if args.out.exists() else []
    if len(existing) > len(schedule):
        raise ValueError(f"existing rows ({len(existing)}) exceed planned schedule ({len(schedule)})")
    resume_exp_cache: dict[tuple[str, str, str], dict] = {}
    for idx, line in enumerate(existing):
        spec = schedule[idx]
        ckey = (spec["topo"], spec["runtime"], spec["scenario"])
        if ckey not in resume_exp_cache:
            resume_exp_cache[ckey] = expected_resume_fields(spec, args.workers)
        validate_row(json.loads(line), spec, args.max_busy, args.workers, resume_exp_cache[ckey])
    if args.metadata and not args.metadata.exists():
        write_metadata(args.metadata, args)

    for idx in range(len(existing), len(schedule)):
        spec = schedule[idx]
        gate, before = wait_cpu_gate(args.max_busy, args.gate_window, args.poll_sleep, args.max_wait_run)
        if gate is None:
            raise TimeoutError(f"CPU gate timed out after {args.max_wait_run}s at slot {idx + 1}/{len(schedule)}")
        started = datetime.now(timezone.utc).isoformat()
        row = run_one_entry(spec, args.workers, args.no_uring if spec["forced_epoll"] else None)
        after = cpu_times()
        time.sleep(args.after_window)
        after2 = cpu_times()
        row.update(gate)
        row["started_utc"] = started
        row["cpu_during_pct"] = round(busy_pct(before, after), 4)
        row["cpu_after_pct"] = round(busy_pct(after, after2), 4)
        row["load1_after"] = round(os.getloadavg()[0], 4)
        exp = {
            "sut_binary_sha256": row["sut_binary_sha256"],
            "harness_binary_sha256": row["harness_binary_sha256"],
            "workers_per_node": args.workers,
            "cluster_cpuset": row["cluster_cpuset"],
            "harness_cpuset": row["harness_cpuset"],
        }
        validate_row(row, spec, args.max_busy, args.workers, exp)
        with args.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
        th = ",".join(f"{k}={v}" for k, v in sorted(row["node_threads"].items()))
        print(f"[{idx + 1}/{len(schedule)}] {spec['topo']} r{spec['round']} {spec['scenario']} "
              f"{spec['variant']} qps={row['qps']:.1f} busy={gate['cpu_busy_pct']:.2f}%->{row['cpu_after_pct']:.2f}% "
              f"threads=({th})", flush=True)
    print(f"DONE {len(schedule)}/{len(schedule)} rows -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
