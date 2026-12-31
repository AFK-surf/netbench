#!/usr/bin/env python3
"""
Unified multi-process distributed cluster runner for netbench.
Launches all nodes of a scenario for a given runtime (beam | beamc | go | pion | pion_aio | node | bun),
enforces strict CLI flags with canonical --regime normal|oversub4c,
waits deterministically for ready files, executes the neutral C load harness,
collects exact per-node kernel Peak RSS (os.wait4 ru_maxrss) + harness JSON +
verified cpuset / burner / binary SHA256 audit metadata,
and prints a single consolidated JSON record to stdout.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

VALID_SCENARIOS = ("kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh", "gateway_mesh_hol")
VALID_RUNTIMES = ("beam", "beamc", "go", "pion", "pion_aio", "node", "bun")
VALID_REGIMES = ("normal", "oversub4c")

OVERSUB_CLUSTER_CPUSET = "0-3"
OVERSUB_HARNESS_CPUSET = "4-7"
OVERSUB_BURNERS = 4

RAFT_STAT_RE = re.compile(
    r"^STATE (\d+) ([0-9a-f]{14}) f1=\[STATE (\d+) (\d+) ([0-9a-f]{14})\] f2=\[STATE (\d+) (\d+) ([0-9a-f]{14})\]$"
)


def validate_raft_stat(stat_line: str, expected_idx: int):
    m = RAFT_STAT_RE.fullmatch(str(stat_line).strip())
    if not m:
        raise ValueError(f"invalid Raft STAT format: {stat_line!r}")
    ci, sh, li1, ai1, sh1, li2, ai2, sh2 = (
        int(m.group(1)), m.group(2),
        int(m.group(3)), int(m.group(4)), m.group(5),
        int(m.group(6)), int(m.group(7)), m.group(8),
    )
    if (ci, li1, ai1, li2, ai2) != (expected_idx,) * 5:
        raise ValueError(f"Raft index mismatch (expected {expected_idx}): {stat_line!r}")
    if sh1 != sh or sh2 != sh:
        raise ValueError(f"Raft state_hash mismatch: {stat_line!r}")
    return (ci, sh), (li1, ai1, sh1), (li2, ai2, sh2)


def alloc_ports(n: int) -> list[int]:
    socks = []
    ports = []
    for _ in range(n):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        ports.append(s.getsockname()[1])
        socks.append(s)
    for s in socks:
        s.close()
    return ports


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_proc_cpuset(pid: int | str) -> str:
    try:
        with open(f"/proc/{pid}/status", "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("Cpus_allowed_list:"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown"


def wait_file(path: Path, timeout: float = 20.0, procs=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_size > 0:
            return
        if procs:
            for name, p in procs:
                if p.poll() is not None:
                    raise RuntimeError(f"node {name} exited prematurely with rc={p.returncode}")
        time.sleep(0.01)
    raise TimeoutError(f"timed out waiting for ready file {path}")


def impl_scenario_name(scenario: str) -> str:
    return "gateway_mesh" if scenario == "gateway_mesh_hol" else scenario


def sut_binary_path(runtime: str, scenario: str) -> Path:
    impl_sc = impl_scenario_name(scenario)
    if runtime in ("go", "pion", "pion_aio"):
        return ROOT / "impl" / runtime / "bin" / impl_sc
    elif runtime == "beamc":
        return ROOT / "impl" / "elixir" / "bin_aot" / impl_sc
    elif runtime == "beam":
        mod_map = {
            "kv_cluster": "Elixir.KvCluster.beam",
            "pubsub_mesh": "Elixir.PubsubMesh.beam",
            "raft_log": "Elixir.RaftLog.beam",
            "gateway_mesh": "Elixir.GatewayMesh.beam",
        }
        return ROOT / "impl" / "elixir" / "ebin" / mod_map[impl_sc]
    elif runtime == "node":
        return ROOT / "impl" / "node" / f"{impl_sc}.mjs"
    elif runtime == "bun":
        return ROOT / "impl" / "bun" / f"{impl_sc}.js"
    raise ValueError(f"unknown runtime: {runtime}")


def node_cmd(runtime: str, scenario: str, args: list[str], workers: int) -> tuple[list[str], dict]:
    env = os.environ.copy()
    impl_sc = impl_scenario_name(scenario)
    if runtime == "go":
        env["GOMAXPROCS"] = str(workers)
        bin_path = ROOT / "impl" / "go" / "bin" / impl_sc
        return [str(bin_path)] + args, env
    elif runtime in ("pion", "pion_aio"):
        return [str(sut_binary_path(runtime, scenario))] + args, env
    elif runtime == "beamc":
        env["BEAMRT_SCHEDULERS"] = str(workers)
        bin_path = ROOT / "impl" / "elixir" / "bin_aot" / impl_sc
        return [str(bin_path)] + args, env
    elif runtime == "node":
        node_bin = env.get("NODE_BIN", "node")
        script_path = ROOT / "impl" / "node" / f"{impl_sc}.mjs"
        return [node_bin, str(script_path)] + args, env
    elif runtime == "bun":
        bun_bin = env.get("BUN_BIN", "bun")
        script_path = ROOT / "impl" / "bun" / f"{impl_sc}.js"
        return [bun_bin, str(script_path)] + args, env
    elif runtime == "beam":
        mod_map = {
            "kv_cluster": "Elixir.KvCluster",
            "pubsub_mesh": "Elixir.PubsubMesh",
            "raft_log": "Elixir.RaftLog",
            "gateway_mesh": "Elixir.GatewayMesh",
        }
        mod = mod_map[impl_sc]
        ebin = str(ROOT / "impl" / "elixir" / "ebin")
        elixir_ebin = env.get("ELIXIR_EBIN", "/usr/lib/elixir/lib/elixir/ebin")
        erl = env.get("ERL_BIN", "erl")
        erl_args = ",".join('"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' for a in args)
        eval_str = f"'{mod}':main([{erl_args}]), init:stop()."
        cmd = [
            erl,
            "+S", f"{workers}:{workers}",
            "+P", "262144",
            "+Q", "65536",
            "-noshell",
            "-pa", ebin, elixir_ebin,
            "-eval", eval_str,
        ]
        return cmd, env
    else:
        raise ValueError(f"unknown runtime: {runtime}")


def spawn_node(
    name: str,
    runtime: str,
    scenario: str,
    args: list[str],
    workers: int,
    log_dir: Path,
    cpuset: str | None = None,
):
    cmd, env = node_cmd(runtime, scenario, args, workers)
    rss_file = log_dir / f"{name}.rss"
    wrap_cmd = [str(ROOT / "harness" / "rss_wrap"), str(rss_file)] + cmd
    if cpuset is not None:
        wrap_cmd = ["taskset", "-c", cpuset] + wrap_cmd
    err_f = open(log_dir / f"{name}.err", "wb")
    out_f = open(log_dir / f"{name}.out", "wb")
    p = subprocess.Popen(wrap_cmd, env=env, stdout=out_f, stderr=err_f)
    return (name, p, out_f, err_f, rss_file)


def wait_and_rss(nodes: list, timeout: float = 10.0) -> dict[str, int]:
    """Wait for each rss_wrap child and read exact unclamped kernel Peak RSS (KiB)."""
    rss_kb = {}
    deadline = time.monotonic() + timeout
    remaining = {p.pid: (name, p, out_f, err_f, rss_file) for (name, p, out_f, err_f, rss_file) in nodes}
    while remaining and time.monotonic() < deadline:
        done_pids = []
        for pid, (name, p, out_f, err_f, rss_file) in list(remaining.items()):
            if p.poll() is not None:
                out_f.close()
                err_f.close()
                try:
                    rss_kb[name] = int(rss_file.read_text().strip())
                except Exception:
                    rss_kb[name] = 0
                done_pids.append(pid)
        for pid in done_pids:
            remaining.pop(pid, None)
        if remaining:
            time.sleep(0.02)
    for pid, (name, p, out_f, err_f, rss_file) in remaining.items():
        try:
            p.terminate()
        except Exception:
            pass
    time.sleep(0.15)
    for pid, (name, p, out_f, err_f, rss_file) in remaining.items():
        try:
            p.wait(timeout=1.0)
        except Exception:
            p.kill()
            p.wait()
        out_f.close()
        err_f.close()
        try:
            rss_kb[name] = int(rss_file.read_text().strip())
        except Exception:
            rss_kb[name] = 0
    return rss_kb


def rel_or_abs(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(path.resolve())


_BAD_AIO_BACKENDS = ("epoll", "threads", "single")
_ROLE_SCENARIO = {
    "shard": "kv_cluster",
    "coord": "kv_cluster",
    "broker": "pubsub_mesh",
    "follower": "raft_log",
    "leader": "raft_log",
    "auth": "gateway_mesh",
    "backend": "gateway_mesh",
    "gateway": "gateway_mesh",
}


def _aio_banner_fields(line: str) -> dict[str, str] | None:
    if "\n" in line or "\r" in line:
        return None
    prefix, sep, reason = line.partition(" reason=")
    if sep != " reason=":
        return None
    if "=" in reason:
        return None
    if any(bad in reason.lower() for bad in _BAD_AIO_BACKENDS):
        return None
    fields: dict[str, str] = {}
    for tok in prefix.split():
        if "=" not in tok:
            return None
        k, v = tok.split("=", 1)
        if not k or not v or k == "reason" or k in fields:
            return None
        fields[k] = v
    return fields


def validate_aio_banner(
    name: str,
    line: str,
    workers: int,
    check_every: int = 0,
    scenario: str | None = None,
) -> bool:
    """Validate a pion_aio node stderr banner; return True iff valid.

    - Single line only, no duplicate keys, unique trailing ``reason=`` with no ``=`` inside,
      and strictly ``backend=fibers`` with no epoll/threads/single fallback.
    - Exact key set per mode, canonical role names (no digits in ``role=``), and strict
      ``scenario`` <-> role mapping when ``scenario`` is provided.
    - ``raft_log`` ``follower`` accepts ``cores=1`` (single-connection parity) or
      ``cores=<workers>`` (legacy baseline); ``leader`` accepts ``cores=min(workers, 3)`` or ``cores=<workers>`` (legacy baseline)
      (no ``lanes=``); ``broker`` requires ``cores=<workers> check_every=0``.
    - ``shard``/``coord``/``gateway``/``auth`` accept ``cores=<workers> check_every=0``
      (optionally with ``lanes=<workers>`` for ``share_port`` per-lane Fibers)
      and ``backend`` with either ``io_cores=1 compute_workers=<workers> check_every=0 mode=pool``
      (strictly requiring ``check_every == 0``) or legacy ``cores=<workers> check_every=<check_every>``.
    """
    if (
        not isinstance(name, str)
        or not isinstance(line, str)
        or not line.strip()
        or type(workers) is not int
        or workers < 1
        or type(check_every) is not int
        or check_every < 0
    ):
        return False
    if "\n" in line or "\r" in line:
        return False
    if any(bad in line.lower() for bad in _BAD_AIO_BACKENDS):
        return False
    fields = _aio_banner_fields(line)
    if not fields:
        return False
    role = fields.get("role", "")
    if role not in _ROLE_SCENARIO:
        return False
    if not re.fullmatch(rf"{re.escape(role)}\d*", name):
        return False
    if scenario is not None:
        if scenario not in VALID_SCENARIOS:
            return False
        if impl_scenario_name(scenario) != _ROLE_SCENARIO[role]:
            return False
    if fields.get("backend") != "fibers":
        return False

    fkeys = set(fields)
    if role == "backend":
        if "mode" in fields:
            return (
                fkeys == {"role", "backend", "io_cores", "compute_workers", "check_every", "mode"}
                and fields["mode"] == "pool"
                and check_every == 0
                and fields["io_cores"] == "1"
                and fields["compute_workers"] == str(workers)
                and fields["check_every"] == "0"
            )
        return (
            fkeys == {"role", "backend", "cores", "check_every"}
            and fields["cores"] == str(workers)
            and fields["check_every"] == str(check_every)
        )
    if role == "follower":
        return (
            fkeys == {"role", "backend", "cores", "check_every"}
            and fields["cores"] in ("1", str(workers))
            and fields["check_every"] == "0"
        )
    if role == "leader":
        return (
            fkeys == {"role", "backend", "cores", "check_every"}
            and fields["cores"] in (str(min(workers, 3)), str(workers))
            and fields["check_every"] == "0"
        )
    if role in ("auth", "gateway", "shard", "coord") and "lanes" in fields:
        return (
            fkeys == {"role", "backend", "cores", "lanes", "check_every"}
            and fields["cores"] == str(workers)
            and fields["lanes"] == str(workers)
            and fields["check_every"] == "0"
        )
    return (
        fkeys == {"role", "backend", "cores", "check_every"}
        and fields["cores"] == str(workers)
        and fields["check_every"] == "0"
    )


def aio_info(nodes, workers: int, check_every: int, scenario: str | None = None) -> dict:
    """Verify the running Linux nodes before the timed part."""
    info = {}
    for name, wrapper, _, err, _ in nodes:
        # rss_wrap has exactly one child, the process that owns the rings.
        pid = wrapper.pid
        child, = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        rings = 0
        for fd in Path(f"/proc/{child}/fd").iterdir():
            try:
                rings += os.readlink(fd) == "anon_inode:[io_uring]"
            except FileNotFoundError:
                continue  # A transient fd closed during enumeration.
        lines = Path(err.name).read_text(errors="replace").splitlines()
        if not lines:
            raise RuntimeError(f"{name}: missing aio stderr banner")
        line = lines[0]
        interval = check_every if name.startswith("backend") else 0
        if rings < 1 or not validate_aio_banner(name, line, workers, interval, scenario=scenario):
            raise RuntimeError(f"{name}: unexpected aio backend ({rings} rings, {line!r})")
        fields = _aio_banner_fields(line)
        if fields and "lanes" in fields and rings != int(fields["lanes"]):
            raise RuntimeError(f"{name}: expected {fields['lanes']} io_uring fds for lanes={fields['lanes']}, got {rings}")
        info[name] = {"io_info": line, "io_uring_fds": rings}
    return info


def run_scenario(scenario: str, runtime: str, workers: int = 4, quick: bool = False,
                 regime: str = "normal", aio_check_every: int = 0, audit_nodes: bool = False):
    if scenario not in VALID_SCENARIOS:
        raise ValueError(f"unknown scenario: {scenario!r} (valid: {', '.join(VALID_SCENARIOS)})")
    if runtime not in VALID_RUNTIMES:
        raise ValueError(f"unknown runtime: {runtime!r} (valid: {', '.join(VALID_RUNTIMES)})")
    if regime not in VALID_REGIMES:
        raise ValueError(f"unknown regime: {regime!r} (valid: {', '.join(VALID_REGIMES)})")
    if workers < 1:
        raise ValueError(f"workers must be >= 1, got {workers}")
    if aio_check_every < 0 or aio_check_every > 2**63 - 1:
        raise ValueError("--aio-check-every must be a nonnegative int64")
    if aio_check_every and (runtime != "pion_aio" or impl_scenario_name(scenario) != "gateway_mesh"):
        raise ValueError("--aio-check-every requires a pion_aio gateway scenario")

    sut_bin = sut_binary_path(runtime, scenario)
    if not sut_bin.is_file():
        raise FileNotFoundError(f"SUT binary not found: {sut_bin}")
    sut_sha = sha256_file(sut_bin)

    cluster_pin = OVERSUB_CLUSTER_CPUSET if regime == "oversub4c" else None
    harness_pin = OVERSUB_HARNESS_CPUSET if regime == "oversub4c" else None
    ready_timeout = 30.0 if regime == "oversub4c" else 20.0

    burners: list[subprocess.Popen] = []
    if regime == "oversub4c":
        if shutil.which("taskset") is None:
            raise RuntimeError("oversub4c requires `taskset` on PATH")
        burner_bin = ROOT / "harness" / "cpu_burner"
        if not burner_bin.is_file() or not os.access(burner_bin, os.X_OK):
            raise FileNotFoundError(f"cpu_burner executable missing: {burner_bin} (run `make -C harness all`)")

    try:
        if regime == "oversub4c":
            burner_bin = ROOT / "harness" / "cpu_burner"
            for _ in range(OVERSUB_BURNERS):
                burners.append(subprocess.Popen(
                    ["taskset", "-c", OVERSUB_CLUSTER_CPUSET, str(burner_bin)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ))
            time.sleep(0.25)
            for idx, b in enumerate(burners):
                if b.poll() is not None:
                    raise RuntimeError(f"cpu_burner[{idx}] exited prematurely with rc={b.returncode}")
                b_cpu = read_proc_cpuset(b.pid)
                if b_cpu != OVERSUB_CLUSTER_CPUSET:
                    raise RuntimeError(f"cpu_burner[{idx}] cpuset mismatch: expected {OVERSUB_CLUSTER_CPUSET}, got {b_cpu}")

        with tempfile.TemporaryDirectory(prefix=f"nb_{scenario}_{runtime}_") as td:
            tmp = Path(td)
            nodes = []
            t_boot0 = time.monotonic()
            observed_cluster_cpusets: set[str] = set()
            try:
                if scenario == "kv_cluster":
                    p_coord, p_s0, p_s1, p_s2 = alloc_ports(4)
                    for idx, sp in enumerate([p_s0, p_s1, p_s2]):
                        rf = tmp / f"shard{idx}.ready"
                        nodes.append(spawn_node(f"shard{idx}", runtime, scenario, ["shard", str(sp), str(workers), str(rf)], workers, tmp, cpuset=cluster_pin))
                    for idx in range(3):
                        wait_file(tmp / f"shard{idx}.ready", ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    crf = tmp / "coord.ready"
                    nodes.append(spawn_node("coord", runtime, scenario, ["coord", str(p_coord), str(workers), str(crf), str(p_s0), str(p_s1), str(p_s2)], workers, tmp, cpuset=cluster_pin))
                    wait_file(crf, ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    boot_ms = (time.monotonic() - t_boot0) * 1000.0
                    conns, reqs, warmup = (64, 10000, 1000) if quick else (256, 80000, 8000)
                    harness_bin = ROOT / "harness" / "bench_kv"
                    hcmd = [str(harness_bin), str(p_coord), str(conns), str(reqs), str(warmup), "4"]

                elif scenario == "pubsub_mesh":
                    c0, c1, c2, m0, m1, m2 = alloc_ports(6)
                    cports = [c0, c1, c2]
                    mports = [m0, m1, m2]
                    for idx in range(3):
                        rf = tmp / f"broker{idx}.ready"
                        peers = [mports[(idx + 1) % 3], mports[(idx + 2) % 3]]
                        nodes.append(spawn_node(
                            f"broker{idx}", runtime, scenario,
                            [str(idx), str(cports[idx]), str(mports[idx]), str(workers), str(rf), str(peers[0]), str(peers[1])],
                            workers, tmp, cpuset=cluster_pin,
                        ))
                    for idx in range(3):
                        wait_file(tmp / f"broker{idx}.ready", ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    boot_ms = (time.monotonic() - t_boot0) * 1000.0
                    subs_per, topics, pubs_per, msgs_per = (60, 10, 2, 200) if quick else (200, 20, 4, 1000)
                    harness_bin = ROOT / "harness" / "bench_pubsub"
                    hcmd = [str(harness_bin), str(c0), str(c1), str(c2), str(subs_per), str(topics), str(pubs_per), str(msgs_per)]

                elif scenario == "raft_log":
                    p_lead, p_f1, p_f2 = alloc_ports(3)
                    for idx, fp in enumerate([p_f1, p_f2]):
                        rf = tmp / f"follower{idx+1}.ready"
                        nodes.append(spawn_node(f"follower{idx+1}", runtime, scenario, ["follower", str(fp), str(workers), str(rf)], workers, tmp, cpuset=cluster_pin))
                    for idx in range(2):
                        wait_file(tmp / f"follower{idx+1}.ready", ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    lrf = tmp / "leader.ready"
                    nodes.append(spawn_node("leader", runtime, scenario, ["leader", str(p_lead), str(workers), str(lrf), str(p_f1), str(p_f2)], workers, tmp, cpuset=cluster_pin))
                    wait_file(lrf, ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    boot_ms = (time.monotonic() - t_boot0) * 1000.0
                    conns, ops, warmup = (32, 6000, 1000) if quick else (64, 50000, 5000)
                    harness_bin = ROOT / "harness" / "bench_raft"
                    hcmd = [str(harness_bin), str(p_lead), str(conns), str(ops), str(warmup), "4"]

                elif scenario in ("gateway_mesh", "gateway_mesh_hol"):
                    p_gw, p_auth, p_b0, p_b1 = alloc_ports(4)
                    arf = tmp / "auth.ready"
                    b0rf = tmp / "b0.ready"
                    b1rf = tmp / "b1.ready"
                    b_extra = [str(aio_check_every)] if runtime == "pion_aio" else []
                    nodes.append(spawn_node("auth", runtime, scenario, ["auth", str(p_auth), str(workers), str(arf)], workers, tmp, cpuset=cluster_pin))
                    nodes.append(spawn_node("backend0", runtime, scenario, ["backend", str(p_b0), str(workers), str(b0rf)] + b_extra, workers, tmp, cpuset=cluster_pin))
                    nodes.append(spawn_node("backend1", runtime, scenario, ["backend", str(p_b1), str(workers), str(b1rf)] + b_extra, workers, tmp, cpuset=cluster_pin))
                    for rf in [arf, b0rf, b1rf]:
                        wait_file(rf, ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    grf = tmp / "gw.ready"
                    nodes.append(spawn_node("gateway", runtime, scenario, ["gateway", str(p_gw), str(workers), str(grf), str(p_auth), str(p_b0), str(p_b1)], workers, tmp, cpuset=cluster_pin))
                    wait_file(grf, ready_timeout, [(n, p) for n, p, _, _, _ in nodes])
                    boot_ms = (time.monotonic() - t_boot0) * 1000.0
                    if scenario == "gateway_mesh_hol":
                        conns, reqs, warmup, hpct, hiters = (32, 1500, 300, 5, 2000000) if quick else (128, 6000, 500, 5, 2000000)
                    else:
                        conns, reqs, warmup, hpct, hiters = (32, 3000, 500, 5, 200000) if quick else (128, 30000, 2000, 5, 200000)
                    harness_bin = ROOT / "harness" / "bench_gateway"
                    hcmd = [str(harness_bin), str(p_gw), str(conns), str(reqs), str(warmup), str(hpct), str(hiters), "4"]
                else:
                    raise ValueError(f"unknown scenario: {scenario}")

                for _, p, _, _, _ in nodes:
                    cs = read_proc_cpuset(p.pid)
                    if cs != "unknown":
                        observed_cluster_cpusets.add(cs)
                if regime == "oversub4c" and observed_cluster_cpusets != {OVERSUB_CLUSTER_CPUSET}:
                    raise RuntimeError(
                        f"cluster cpuset verification failed: expected {{{OVERSUB_CLUSTER_CPUSET}}}, got {observed_cluster_cpusets}"
                    )

                if runtime == "pion_aio":
                    backend_info = aio_info(nodes, workers, aio_check_every, scenario=scenario)

                if not harness_bin.is_file():
                    raise FileNotFoundError(f"harness binary not found: {harness_bin}")
                harness_sha = sha256_file(harness_bin)

                exec_hcmd = (["taskset", "-c", harness_pin] + hcmd) if harness_pin is not None else hcmd
                hres = subprocess.run(exec_hcmd, capture_output=True, text=True, timeout=180)

                burners_alive = sum(1 for b in burners if b.poll() is None)
                if audit_nodes:
                    # Only the wrappers (which wait4 their nodes) are reaped
                    # here. The harness has exited and burners are still live.
                    import resource
                    before = resource.getrusage(resource.RUSAGE_CHILDREN)
                rss_kb = wait_and_rss(nodes, timeout=8.0)
                if audit_nodes:
                    after = resource.getrusage(resource.RUSAGE_CHILDREN)

                if regime == "oversub4c" and burners_alive != OVERSUB_BURNERS:
                    raise RuntimeError(
                        f"oversub4c burner verification failed: expected {OVERSUB_BURNERS} alive, got {burners_alive}"
                    )

                if hres.returncode != 0:
                    errs = {}
                    for name, _, _, _, _ in nodes:
                        ep = tmp / f"{name}.err"
                        if ep.exists():
                            txt = ep.read_text(errors="replace").strip()
                            if txt:
                                errs[name] = txt[:500]
                    sys.stderr.write(f"HARNESS FAIL ({scenario}/{runtime}/{regime}): rc={hres.returncode}\nstdout={hres.stdout}\nstderr={hres.stderr}\nnode_errs={errs}\n")
                    sys.exit(1)

                data = json.loads(hres.stdout.strip().splitlines()[-1])
                data["scenario"] = scenario
                data["runtime"] = runtime
                data["regime"] = regime
                data["workers_per_node"] = workers
                data["cluster_cpuset"] = ",".join(sorted(observed_cluster_cpusets)) if observed_cluster_cpusets else read_proc_cpuset("self")
                data["harness_cpuset"] = harness_pin if harness_pin is not None else read_proc_cpuset("self")
                data["burners_alive"] = burners_alive
                data["sut_binary_path"] = rel_or_abs(sut_bin)
                data["sut_binary_sha256"] = sut_sha
                data["harness_binary_path"] = rel_or_abs(harness_bin)
                data["harness_binary_sha256"] = harness_sha
                data["errors"] = int(data.get("errors", 0))
                data["cluster_boot_ms"] = round(boot_ms, 1)
                data["node_rss_kb"] = rss_kb
                data["total_rss_kb"] = sum(rss_kb.values())
                data["total_rss_mb"] = round(sum(rss_kb.values()) / 1024.0, 2)
                if audit_nodes or runtime == "pion_aio":
                    for name, p, *_ in nodes:
                        if p.returncode != 0 or rss_kb[name] <= 0:
                            raise RuntimeError(f"{name} exited with rc={p.returncode}, RSS={rss_kb[name]}")
                if audit_nodes:
                    data["node_exit"] = {name: p.returncode for name, p, *_ in nodes}
                    data["cluster_usage"] = {
                        field: getattr(after, field) - getattr(before, field)
                        for field in ("ru_utime", "ru_stime", "ru_nvcsw", "ru_nivcsw")
                    }
                if scenario == "raft_log" and data["errors"] == 0:
                    expected_idx = (1000 + 6000) if quick else (5000 + 50000)
                    validate_raft_stat(data.get("stat", ""), expected_idx)
                if runtime == "pion_aio":
                    data["aio_check_every"] = aio_check_every
                    data["aio_nodes"] = backend_info
                print(json.dumps(data))
            except Exception as e:
                # Let rss_wrap forward SIGTERM and reap its child on startup failure.
                wait_and_rss(nodes, timeout=0)
                for name, *_ in nodes:
                    ep = tmp / f"{name}.err"
                    if ep.exists():
                        txt = ep.read_text(errors="replace").strip()
                        if txt:
                            sys.stderr.write(f"[{name}.err] {txt[:800]}\n")
                sys.stderr.write(f"ERROR ({scenario}/{runtime}/{regime}): {e}\n")
                sys.exit(1)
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


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="run_one.py",
        description="Run one netbench distributed cluster scenario under a verified regime.",
    )
    parser.add_argument("scenario", choices=VALID_SCENARIOS, help="Benchmark scenario")
    # Keep the original SCENARIO RUNTIME [WORKERS] syntax, including the
    # optional positional worker count when --runtime is used instead.
    if not any(arg == "--runtime" or arg.startswith("--runtime=") for arg in argv):
        parser.add_argument("runtime", choices=VALID_RUNTIMES, help="Runtime implementation")
    parser.add_argument("--runtime", choices=VALID_RUNTIMES, help="Alternative to positional runtime")
    parser.add_argument("--aio-check-every", type=int, default=0,
                        help="pion_aio gateway backend iterations between io.check() calls (default: off)")
    parser.add_argument("--audit-nodes", action="store_true",
                        help="Require clean node exits and record cluster CPU and context switches")
    parser.add_argument("workers", nargs="?", type=int, default=4, help="Workers/schedulers per node (default: 4)")
    parser.add_argument("--quick", action="store_true", help="Run reduced request/message smoke workload")
    parser.add_argument(
        "--regime",
        choices=VALID_REGIMES,
        default="normal",
        help="Execution regime: normal (unpinned) or oversub4c (cluster+4 burners on cores 0-3, harness on cores 4-7)",
    )
    ns = parser.parse_intermixed_args(argv)
    if ns.workers < 1:
        parser.error(f"workers must be >= 1, got {ns.workers}")
    return ns


if __name__ == "__main__":
    ns = parse_args(sys.argv[1:])
    try:
        run_scenario(ns.scenario, ns.runtime, ns.workers, ns.quick, ns.regime,
                     ns.aio_check_every, ns.audit_nodes)
    except ValueError as error:
        sys.exit(str(error))
