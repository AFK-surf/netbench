#!/usr/bin/env python3
"""CLBG: 10 programs x 6 runtimes, whole-process wall time, CPU time and peak RSS.

run.py check                      every program at the official test size against the official output
run.py bench OUT.jsonl [ROUNDS]   timed rounds (default 5), one JSON line per run

Env: CLBG_FIXTURES, ERL_BIN, NODE_BIN, BUN_BIN; DEADLINE (epoch s) ends the wait for a quiet host (exit 7);
EXT_MAX (percent): a round counts only if other programs used less CPU than that over the round and less than EXT_MAX + 15
in every run; it is repeated up to 3 times, then the least disturbed attempt is kept (rejected ones: OUT.jsonl.rejected);
RESUME=1 keeps the finished rounds already in OUT.jsonl and runs only the missing ones.
A run that lasts over RUN_LIMIT seconds (default 120) is killed and counts as failed.
Every timed output must equal BEAM's output for the same input, byte for byte.
"""
import hashlib, json, os, pathlib, shutil, signal, sys, tempfile, threading, time

TICKS = os.sysconf("SC_CLK_TCK")
HERE = pathlib.Path(__file__).resolve().parent
FIX = pathlib.Path(os.environ["CLBG_FIXTURES"])
RUNTIMES = ["beam", "beamc", "go", "pion", "node", "bun"]
# task: (test size, timed size); "0" = reads FASTA on stdin, made by the Go fasta program for the timed size.
TASKS = {
    "binarytrees": ("10", "18"), "fannkuchredux": ("7", "11"), "fasta": ("1000", "5000000"),
    "knucleotide": ("0", "1000000"), "mandelbrot": ("200", "8000"), "nbody": ("1000", "5000000"),
    "pidigits": ("30", "5000"), "regexredux": ("0", "1000000"), "revcomp": ("0", "2500000"),
    "spectralnorm": ("100", "4000"),
}
STDIN = {"knucleotide", "regexredux", "revcomp"}


def argv(rt, task, n):
    if rt == "beam":
        a = [os.environ.get("ERL_BIN", "erl"), "-noshell"]
        if task not in ("knucleotide", "revcomp"):
            a.append("-noinput")
        return a + ["-pa", str(FIX), "-run", task, "main", n]
    if rt in ("node", "bun"):
        return [os.environ.get(rt.upper() + "_BIN", rt), str(HERE / "js" / f"{task}.js"), n]
    return [str(HERE / "bin" / rt / task), n]


def run(rt, task, n, stdin, out):
    """stdout goes to a file: the Node fasta program reuses its buffer before a pipe drains."""
    prog = argv(rt, task, n)
    if not shutil.which(prog[0]):  # its build failed
        return {"wall_ms": 0, "cpu_ms": 0, "rss_mb": 0, "exit": 127, "sha256": ""}
    rss = pathlib.Path(str(out) + ".rss"); rss.unlink(missing_ok=True)
    # A child spawned from here starts with this process's peak RSS, so the small harness/rss_wrap starts it and measures.
    a = [str(HERE.parent / "harness" / "rss_wrap"), str(rss)] + prog
    with open(stdin or os.devnull, "rb") as i, open(out, "wb") as o, open(str(out) + ".err", "wb") as e:
        t = time.monotonic()
        pid = os.posix_spawn(a[0], a, os.environ, setpgroup=0, file_actions=[
            (os.POSIX_SPAWN_DUP2, i.fileno(), 0), (os.POSIX_SPAWN_DUP2, o.fileno(), 1), (os.POSIX_SPAWN_DUP2, e.fileno(), 2)])
        limit = threading.Timer(float(os.environ.get("RUN_LIMIT", "120")), os.killpg, (pid, signal.SIGKILL))
        limit.start()
        os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)  # the pid stays ours until the timer is off
        wall = time.monotonic() - t
        limit.cancel(); limit.join()
        _, st, ru = os.wait4(pid, 0)
    h = hashlib.sha256(pathlib.Path(out).read_bytes()).hexdigest()
    return {"wall_ms": round(wall * 1e3, 2), "cpu_ms": round((ru.ru_utime + ru.ru_stime) * 1e3, 2),
            "rss_mb": round(int(rss.read_text()) / 1024, 2) if rss.exists() else 0, "exit": os.waitstatus_to_exitcode(st), "sha256": h}


def cpu():
    v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]
    return sum(v), v[3] + v[4]


def others(a, b, own):
    """Percent of the machine used between two cpu() samples by anything but our own `own` ticks."""
    total = b[0] - a[0]
    return round(100 * max(0, total - (b[1] - a[1]) - own) / max(1, total), 1)


def busy(sec):
    a = cpu(); time.sleep(sec); b = cpu()
    return round(100 * (1 - (b[1] - a[1]) / max(1, b[0] - a[0])))


def gate():
    """Two samples in a row under GATE_BUSY (default 30) percent busy."""
    top = int(os.environ.get("GATE_BUSY", "30"))
    while True:
        b = busy(1)
        if b < top and (b := busy(1)) < top:
            return b
        if time.time() > float(os.environ.get("DEADLINE", "inf")):
            sys.exit(7)
        time.sleep(4)


def main():
    with tempfile.TemporaryDirectory(dir="/dev/shm" if os.path.isdir("/dev/shm") else None) as d:
        d = pathlib.Path(d); out = d / "out"; bad = 0
        if sys.argv[1] == "check":
            for task, (n, _) in TASKS.items():
                want = hashlib.sha256((FIX / "expected" / f"{task}.out").read_bytes()).hexdigest()
                for rt in RUNTIMES:
                    r = run(rt, task, n, FIX / f"{task}-input.txt" if task in STDIN else None, out)
                    ok = r["exit"] == 0 and r["sha256"] == want
                    bad += not ok
                    if not ok:
                        print("BAD", rt, task, r, (d / "out.err").read_bytes()[:300], flush=True)
            print(f"CLBG_CHECK={len(TASKS) * len(RUNTIMES) - bad}/{len(TASKS) * len(RUNTIMES)}")
            return bad > 0
        rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        done = {}
        if os.environ.get("RESUME") == "1" and os.path.exists(sys.argv[2]):
            for x in open(sys.argv[2]):
                r = json.loads(x)
                done.setdefault((r["task"], r["round"]), []).append(x)
            done = {k: v for k, v in done.items() if len(v) == len(RUNTIMES)}
        ext_max = float(os.environ.get("EXT_MAX", "inf"))
        with open(sys.argv[2], "w") as log, open(sys.argv[2] + ".rejected", "a") as rejected:
            log.writelines(x for v in done.values() for x in v)
            log.flush()
            for task, (_, n) in TASKS.items():
                todo = [k for k in range(rounds) if (task, k + 1) not in done]
                if not todo:
                    continue
                stdin = None
                if task in STDIN:
                    stdin = d / "in"
                    run("go", "fasta", n, None, stdin)
                for k in todo:
                    tries = []
                    while len(tries) < 4:
                        quiet, group, mine, start = gate(), [], 0, cpu()
                        for rt in RUNTIMES[k % 6:] + RUNTIMES[:k % 6]:
                            a = cpu(); r = run(rt, task, "0" if stdin else n, stdin, out); b = cpu()
                            own = r["cpu_ms"] / 1e3 * TICKS; mine += own
                            group.append({"task": task, "n": n, "round": k + 1, "runtime": rt, "gate_busy": quiet, "ext_cpu": others(a, b, own), **r})
                        ext = others(start, cpu(), mine)
                        tries.append((ext, group))
                        if ext < ext_max and all(r["ext_cpu"] < ext_max + 15 for r in group):
                            break
                    else:
                        print("NOT_CLEAN", task, k + 1, [t[0] for t in tries], flush=True)
                    keep = tries[-1] if len(tries) < 4 else min(tries, key=lambda t: t[0])
                    for t in tries:
                        f = log if t is keep else rejected
                        f.writelines(json.dumps(r) + "\n" for r in t[1])
                        f.flush()
        rows = [json.loads(x) for x in open(sys.argv[2])]
        total, ref = len(rows), {}
        for r in rows:
            if r["runtime"] == "beam":
                ref.setdefault(r["task"], r["sha256"])
        for r in rows:
            if r["exit"] or r["sha256"] != ref[r["task"]]:
                bad += 1
                print("BAD", {k: r[k] for k in ("task", "runtime", "round", "exit")})
        print(f"CLBG_BENCH={total - bad}/{total}")
        return bad > 0


sys.exit(main())
