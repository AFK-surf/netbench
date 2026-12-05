#!/usr/bin/env python3
"""
Unified multi-process distributed cluster runner for netbench.
Launches all nodes of a scenario for a given runtime (beam | beamc | go | pion),
waits deterministically for ready files, executes the neutral C load harness,
collects exact per-node kernel Peak RSS (os.wait4 ru_maxrss) + harness JSON,
and prints a single consolidated JSON record to stdout.
"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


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


def node_cmd(runtime: str, scenario: str, args: list[str], workers: int) -> tuple[list[str], dict]:
    env = os.environ.copy()
    if runtime == "go":
        env["GOMAXPROCS"] = str(workers)
        bin_path = ROOT / "impl" / "go" / "bin" / scenario
        return [str(bin_path)] + args, env
    elif runtime == "pion":
        bin_path = ROOT / "impl" / "pion" / "bin" / scenario
        return [str(bin_path)] + args, env
    elif runtime == "beamc":
        env["BEAMRT_SCHEDULERS"] = str(workers)
        bin_path = ROOT / "impl" / "elixir" / "bin_aot" / scenario
        return [str(bin_path)] + args, env
    elif runtime == "beam":
        mod_map = {
            "kv_cluster": "Elixir.KvCluster",
            "pubsub_mesh": "Elixir.PubsubMesh",
            "raft_log": "Elixir.RaftLog",
            "gateway_mesh": "Elixir.GatewayMesh",
        }
        mod = mod_map[scenario]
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


def spawn_node(name: str, runtime: str, scenario: str, args: list[str], workers: int, log_dir: Path):
    cmd, env = node_cmd(runtime, scenario, args, workers)
    rss_file = log_dir / f"{name}.rss"
    wrap_cmd = [str(ROOT / "harness" / "rss_wrap"), str(rss_file)] + cmd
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


def run_scenario(scenario: str, runtime: str, workers: int, quick: bool):
    with tempfile.TemporaryDirectory(prefix=f"nb_{scenario}_{runtime}_") as td:
        tmp = Path(td)
        nodes = []
        t_boot0 = time.monotonic()
        try:
            if scenario == "kv_cluster":
                p_coord, p_s0, p_s1, p_s2 = alloc_ports(4)
                for idx, sp in enumerate([p_s0, p_s1, p_s2]):
                    rf = tmp / f"shard{idx}.ready"
                    nodes.append(spawn_node(f"shard{idx}", runtime, scenario, ["shard", str(sp), str(workers), str(rf)], workers, tmp))
                for idx in range(3):
                    wait_file(tmp / f"shard{idx}.ready", 20.0, [(n, p) for n, p, _, _, _ in nodes])
                crf = tmp / "coord.ready"
                nodes.append(spawn_node("coord", runtime, scenario, ["coord", str(p_coord), str(workers), str(crf), str(p_s0), str(p_s1), str(p_s2)], workers, tmp))
                wait_file(crf, 20.0, [(n, p) for n, p, _, _, _ in nodes])
                boot_ms = (time.monotonic() - t_boot0) * 1000.0
                conns, reqs, warmup = (64, 10000, 1000) if quick else (256, 80000, 8000)
                hcmd = [str(ROOT / "harness" / "bench_kv"), str(p_coord), str(conns), str(reqs), str(warmup), "4"]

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
                        workers, tmp
                    ))
                for idx in range(3):
                    wait_file(tmp / f"broker{idx}.ready", 20.0, [(n, p) for n, p, _, _, _ in nodes])
                boot_ms = (time.monotonic() - t_boot0) * 1000.0
                subs_per, topics, pubs_per, msgs_per = (60, 10, 2, 200) if quick else (200, 20, 4, 1000)
                hcmd = [str(ROOT / "harness" / "bench_pubsub"), str(c0), str(c1), str(c2), str(subs_per), str(topics), str(pubs_per), str(msgs_per)]

            elif scenario == "raft_log":
                p_lead, p_f1, p_f2 = alloc_ports(3)
                for idx, fp in enumerate([p_f1, p_f2]):
                    rf = tmp / f"follower{idx+1}.ready"
                    nodes.append(spawn_node(f"follower{idx+1}", runtime, scenario, ["follower", str(fp), str(workers), str(rf)], workers, tmp))
                for idx in range(2):
                    wait_file(tmp / f"follower{idx+1}.ready", 20.0, [(n, p) for n, p, _, _, _ in nodes])
                lrf = tmp / "leader.ready"
                nodes.append(spawn_node("leader", runtime, scenario, ["leader", str(p_lead), str(workers), str(lrf), str(p_f1), str(p_f2)], workers, tmp))
                wait_file(lrf, 20.0, [(n, p) for n, p, _, _, _ in nodes])
                boot_ms = (time.monotonic() - t_boot0) * 1000.0
                conns, ops, warmup = (32, 6000, 1000) if quick else (64, 50000, 5000)
                hcmd = [str(ROOT / "harness" / "bench_raft"), str(p_lead), str(conns), str(ops), str(warmup), "4"]

            elif scenario == "gateway_mesh":
                p_gw, p_auth, p_b0, p_b1 = alloc_ports(4)
                arf = tmp / "auth.ready"
                b0rf = tmp / "b0.ready"
                b1rf = tmp / "b1.ready"
                nodes.append(spawn_node("auth", runtime, scenario, ["auth", str(p_auth), str(workers), str(arf)], workers, tmp))
                nodes.append(spawn_node("backend0", runtime, scenario, ["backend", str(p_b0), str(workers), str(b0rf)], workers, tmp))
                nodes.append(spawn_node("backend1", runtime, scenario, ["backend", str(p_b1), str(workers), str(b1rf)], workers, tmp))
                for rf in [arf, b0rf, b1rf]:
                    wait_file(rf, 20.0, [(n, p) for n, p, _, _, _ in nodes])
                grf = tmp / "gw.ready"
                nodes.append(spawn_node("gateway", runtime, scenario, ["gateway", str(p_gw), str(workers), str(grf), str(p_auth), str(p_b0), str(p_b1)], workers, tmp))
                wait_file(grf, 20.0, [(n, p) for n, p, _, _, _ in nodes])
                boot_ms = (time.monotonic() - t_boot0) * 1000.0
                conns, reqs, warmup, hpct, hiters = (32, 3000, 500, 5, 200000) if quick else (128, 30000, 2000, 5, 200000)
                hcmd = [str(ROOT / "harness" / "bench_gateway"), str(p_gw), str(conns), str(reqs), str(warmup), str(hpct), str(hiters), "4"]
            else:
                raise ValueError(f"unknown scenario: {scenario}")

            hres = subprocess.run(hcmd, capture_output=True, text=True, timeout=180)
            rss_kb = wait_and_rss(nodes, timeout=8.0)

            if hres.returncode != 0:
                errs = {}
                for name, _, _, _, _ in nodes:
                    ep = tmp / f"{name}.err"
                    if ep.exists():
                        txt = ep.read_text(errors="replace").strip()
                        if txt:
                            errs[name] = txt[:500]
                sys.stderr.write(f"HARNESS FAIL ({scenario}/{runtime}): rc={hres.returncode}\nstdout={hres.stdout}\nstderr={hres.stderr}\nnode_errs={errs}\n")
                sys.exit(1)

            data = json.loads(hres.stdout.strip().splitlines()[-1])
            data["runtime"] = runtime
            data["workers_per_node"] = workers
            data["cluster_boot_ms"] = round(boot_ms, 1)
            data["node_rss_kb"] = rss_kb
            data["total_rss_kb"] = sum(rss_kb.values())
            data["total_rss_mb"] = round(sum(rss_kb.values()) / 1024.0, 2)
            print(json.dumps(data))
        except Exception as e:
            # Dump node stderr logs on error
            for name, p, out_f, err_f, _ in nodes:
                try:
                    p.kill()
                except Exception:
                    pass
                try:
                    out_f.close()
                    err_f.close()
                except Exception:
                    pass
                ep = tmp / f"{name}.err"
                if ep.exists():
                    txt = ep.read_text(errors="replace").strip()
                    if txt:
                        sys.stderr.write(f"[{name}.err] {txt[:800]}\n")
            sys.stderr.write(f"ERROR ({scenario}/{runtime}): {e}\n")
            sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("usage: run_one.py <scenario> <runtime> [workers=4] [--quick]", file=sys.stderr)
        sys.exit(2)
    sc = sys.argv[1]
    rt = sys.argv[2]
    wk = int(sys.argv[3]) if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else 4
    qk = "--quick" in sys.argv
    run_scenario(sc, rt, wk, qk)
