#!/usr/bin/env python3
"""Offline summarizer for netbench pion_aio final_bench.jsonl artifacts.

Computes:
  - Per-variant medians + [min..max], ratio-of-medians vs pion/go, CPU s, nvsw, raw KiB->MiB RSS
  - Paired same-round median deltas + W/T/L (±3% tie band) + exact-enumeration 95% bootstrap CI [p2.5, p97.5]
  - Quiet-both sensitivity subset (cpu_before < 30% AND cpu_after < 30%)
  - Kernel thread count audit (when node_threads is present) and io_uring / epoll audit
  - Optional binary size table from metadata.json
  - Optional external beamc reference rows (--ref-beamc) clearly marked as reused
"""
import argparse
from collections import Counter
import itertools
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

DEFAULT_ORDER = [
    "pion",
    "pion_aio",
    "pion_aio/0",
    "pion_aio_insched/0",
    "pion_aio/32768",
    "pion_aio/65536",
    "pion_aio/262144",
    "pion_aio_insched/262144",
    "pion_aio/524288",
    "pion_aio_epoll/262144",
    "go",
    "beamc",
]


def pct_delta(a: float, b: float) -> float:
    return 100.0 * (a / b - 1.0)


def wtl_counts(deltas: list[float], higher_is_better: bool, band: float = 3.0) -> tuple[int, int, int]:
    w = t = l = 0
    for d in deltas:
        gain = d if higher_is_better else -d
        if gain > band + 1e-9:
            w += 1
        elif gain < -band - 1e-9:
            l += 1
        else:
            t += 1
    return w, t, l


def _weighted_quantile(items: list[tuple[float, int]], total_w: int, q: float) -> float:
    # Linear interpolation matching numpy.percentile on the expanded multiset of size total_w.
    pos = q * (total_w - 1)
    lo_idx = int(math.floor(pos))
    hi_idx = int(math.ceil(pos))
    frac = pos - lo_idx

    def at(idx: int) -> float:
        acc = 0
        for val, w in items:
            acc += w
            if idx < acc:
                return val
        return items[-1][0]

    v_lo = at(lo_idx)
    if hi_idx == lo_idx:
        return v_lo
    return v_lo + frac * (at(hi_idx) - v_lo)


def exact_bootstrap_ci(deltas: list[float], lo_q: float = 0.025, hi_q: float = 0.975) -> tuple[float, float]:
    """Exact enumeration of all n^n paired bootstrap resamples for median(deltas)."""
    n = len(deltas)
    if n == 0:
        raise ValueError("empty deltas")
    if n == 1:
        return deltas[0], deltas[0]
    if n > 8:
        raise ValueError(f"exact enumeration is scoped for n<=8, got n={n}")
    vals = sorted(deltas)
    fact_n = math.factorial(n)
    total_w = n ** n
    dist: dict[float, int] = {}
    for combo in itertools.combinations_with_replacement(range(n), n):
        counts = Counter(combo)
        denom = 1
        for c in counts.values():
            denom *= math.factorial(c)
        w = fact_n // denom
        if n % 2 == 1:
            med = vals[combo[n // 2]]
        else:
            med = 0.5 * (vals[combo[n // 2 - 1]] + vals[combo[n // 2]])
        dist[med] = dist.get(med, 0) + w
    items = sorted(dist.items())
    return _weighted_quantile(items, total_w, lo_q), _weighted_quantile(items, total_w, hi_q)


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def expected_roles(scenario: str) -> set[str]:
    return ({"coord", "shard0", "shard1", "shard2"} if scenario == "kv_cluster"
            else {"gateway", "auth", "backend0", "backend1"})


def validate_aio_row(idx: int, r: dict, roles: set[str]) -> tuple[bool, bool, bool]:
    """Validate rings, reason, banner, and thread counts for a pion_aio row.

    Returns (is_uring, is_epoll, is_pool).
    """
    sc = r["scenario"]
    ce = int(r.get("check_every", 0))
    workers = r.get("workers_per_node")
    if not isinstance(workers, int) or workers <= 0:
        raise ValueError(f"row {idx}: invalid workers_per_node={workers!r}")
    forced_epoll = bool(r.get("forced_epoll", False))
    if "in_sched" in r:
        if not isinstance(r["in_sched"], bool):
            raise ValueError(f"row {idx}: invalid in_sched={r['in_sched']!r}")
        expect_pool = (sc != "kv_cluster" and ce == 0 and not r["in_sched"])
    else:
        expect_pool = False
    aio_nodes = r.get("aio_nodes")
    if not isinstance(aio_nodes, dict) or set(aio_nodes) != roles:
        raise ValueError(f"row {idx}: aio_nodes role mismatch: {aio_nodes!r}")

    node_threads = r.get("node_threads")
    if node_threads is not None:
        if not isinstance(node_threads, dict) or set(node_threads) != roles:
            raise ValueError(f"row {idx}: node_threads role mismatch: {node_threads!r}")

    for name, node in aio_nodes.items():
        if not isinstance(node, dict):
            raise ValueError(f"row {idx}: invalid aio_nodes[{name}]={node!r}")
        rings = node.get("io_uring_fds")
        info = node.get("io_info")
        if not isinstance(rings, int) or not isinstance(info, str):
            raise ValueError(f"row {idx}: {name} missing int io_uring_fds or str io_info")
        role = name.rstrip("012")
        every = ce if role == "backend" else 0
        if "in_sched" not in r and "mode=pool" in info:
            raise ValueError(f"row {idx}: {name} has mode=pool banner without in_sched=false")
        if expect_pool and role == "backend":
            prefix = f"role=backend backend=fibers io_cores=1 compute_workers={workers} check_every=0 mode=pool reason="
        else:
            prefix = f"role={role} backend=fibers cores={workers} check_every={every} reason="
        if not info.startswith(prefix):
            raise ValueError(f"row {idx}: {name} unexpected banner {info!r} (expected prefix {prefix!r})")
        reason = info[len(prefix):]
        if forced_epoll:
            if rings != 0 or not reason.startswith("epoll"):
                raise ValueError(f"row {idx}: {name} expected forced epoll (rings=0, reason=epoll*), got rings={rings} info={info!r}")
        else:
            if rings <= 0 or "epoll" in reason.lower():
                raise ValueError(f"row {idx}: {name} expected io_uring (rings>=1, non-epoll reason), got rings={rings} info={info!r}")
        if "threads" in node:
            th = node["threads"]
            if not isinstance(th, int) or th <= 0:
                raise ValueError(f"row {idx}: {name} invalid aio_nodes threads={th!r}")
            if node_threads is not None and node_threads[name] != th:
                raise ValueError(f"row {idx}: {name} node_threads={node_threads[name]} != aio_nodes.threads={th}")
            if expect_pool and role == "backend" and th != 1 + workers + 1:
                raise ValueError(f"row {idx}: {name} pool backend threads={th}, expected {1 + workers + 1}")
            if (not expect_pool or role != "backend") and th > workers + 1:
                raise ValueError(f"row {idx}: {name} unexpected aio thread count={th} (max {workers + 1})")

    first_role = "coord" if sc == "kv_cluster" else "backend0"
    if "rings" in r and r["rings"] != aio_nodes[first_role]["io_uring_fds"]:
        raise ValueError(f"row {idx}: rings={r['rings']} != aio_nodes[{first_role}].io_uring_fds={aio_nodes[first_role]['io_uring_fds']}")
    if "aio_b0" in r and r["aio_b0"] != aio_nodes[first_role]["io_info"]:
        raise ValueError(f"row {idx}: aio_b0 mismatch with aio_nodes[{first_role}].io_info")
    return (not forced_epoll), forced_epoll, expect_pool


def validate_rows(rows: list[dict], meta: dict | None = None, *, label: str = "jsonl") -> dict:
    if not rows:
        raise ValueError(f"{label}: empty dataset")
    if meta is not None:
        if not isinstance(meta, dict):
            raise ValueError(f"{label}: metadata must be a dict")
        meta_shas = meta.get("binary_sha256")
        if not isinstance(meta_shas, dict):
            raise ValueError(f"{label}: metadata missing dict binary_sha256")
    else:
        meta_shas = None
    suites_present = [r["suite"] for r in rows if "suite" in r]
    if suites_present:
        if len(suites_present) != len(rows):
            raise ValueError(f"{label}: mixed presence of 'suite' field across rows")
        suite_set = set(suites_present)
        if len(suite_set) != 1:
            raise ValueError(f"{label}: mixed suite values {sorted(suite_set)!r}")
        dataset_suite = next(iter(suite_set))
        if dataset_suite not in ("pool", "full9728"):
            raise ValueError(f"{label}: invalid suite {dataset_suite!r}")
    else:
        has_insched_var = any("_insched" in r.get("variant", "") for r in rows)
        has_pool_banner = any(
            isinstance(node, dict) and isinstance(node.get("io_info"), str) and "mode=pool" in node["io_info"]
            for r in rows
            if r.get("runtime") == "pion_aio" and isinstance(r.get("aio_nodes"), dict)
            for node in r["aio_nodes"].values()
        )
        dataset_suite = "pool" if (has_insched_var or has_pool_banner) else "full9728"

    seen_keys: set[tuple] = set()
    sut_shas: dict[tuple[str, str], str] = {}
    harness_shas: dict[str, str] = {}
    uring_runs = epoll_runs = pool_runs = threads_checked = 0
    for idx, r in enumerate(rows):
        sc = r["scenario"]
        rt = r["runtime"]
        roles = expected_roles(sc)
        key = (r["topo"], r["round"], sc, r["variant"])
        if key in seen_keys:
            raise ValueError(f"{label} row {idx}: duplicate key {key}")
        seen_keys.add(key)

        rss = r.get("node_rss_kb")
        if not isinstance(rss, dict) or set(rss) != roles or min(rss.values()) <= 0:
            raise ValueError(f"{label} row {idx}: invalid node_rss_kb={rss!r}")
        rss_sum = sum(rss.values())
        if rss_sum != r["total_rss_kb"]:
            raise ValueError(f"{label} row {idx}: raw KiB sum {rss_sum} != total_rss_kb {r['total_rss_kb']}")

        if not isinstance(r.get("errors"), int) or r["errors"] < 0:
            raise ValueError(f"{label} row {idx}: invalid errors={r.get('errors')!r}")
        exits = r.get("node_exit")
        if not isinstance(exits, dict) or set(exits) != roles:
            raise ValueError(f"{label} row {idx}: invalid node_exit={exits!r}")

        bin_app = "kv_cluster" if sc == "kv_cluster" else "gateway_mesh"
        sut_sha = r.get("sut_binary_sha256")
        if not isinstance(sut_sha, str) or not SHA256_RE.fullmatch(sut_sha):
            raise ValueError(f"{label} row {idx}: missing or invalid sut_binary_sha256={sut_sha!r}")
        skey = (rt, bin_app)
        if skey in sut_shas and sut_shas[skey] != sut_sha:
            raise ValueError(f"{label} row {idx}: inconsistent sut_binary_sha256 for {skey}: {sut_sha} != {sut_shas[skey]}")
        sut_shas[skey] = sut_sha

        hname = "bench_kv" if sc == "kv_cluster" else "bench_gateway"
        hsha = r.get("harness_binary_sha256")
        if not isinstance(hsha, str) or not SHA256_RE.fullmatch(hsha):
            raise ValueError(f"{label} row {idx}: missing or invalid harness_binary_sha256={hsha!r}")
        if hname in harness_shas and harness_shas[hname] != hsha:
            raise ValueError(f"{label} row {idx}: inconsistent harness_binary_sha256 for {hname}: {hsha} != {harness_shas[hname]}")
        harness_shas[hname] = hsha

        if "node_threads" in r:
            nt = r["node_threads"]
            workers = r.get("workers_per_node")
            if not isinstance(nt, dict) or set(nt) != roles or any(not isinstance(v, int) or v <= 0 for v in nt.values()):
                raise ValueError(f"{label} row {idx}: invalid node_threads={nt!r}")
            if rt == "pion" and sc != "kv_cluster" and isinstance(workers, int):
                for bname in ("backend0", "backend1"):
                    if nt[bname] != 1 + workers:
                        raise ValueError(f"{label} row {idx}: pion {bname} threads={nt[bname]}, expected {1 + workers}")
            threads_checked += 1

        var = r["variant"]
        ce = int(r.get("check_every", 0))
        forced_epoll = bool(r.get("forced_epoll", False))
        if rt in ("pion", "go", "beamc"):
            if var != rt or forced_epoll or ce != 0:
                raise ValueError(
                    f"{label} row {idx}: runtime={rt!r} inconsistent with variant={var!r} "
                    f"forced_epoll={forced_epoll} check_every={ce}"
                )
        elif rt == "pion_aio":
            if ("epoll" in var) != forced_epoll:
                raise ValueError(f"{label} row {idx}: variant={var!r} inconsistent with forced_epoll={forced_epoll}")
            m = re.search(r"/(\d+)$", var)
            if m is not None:
                if int(m.group(1)) != ce:
                    raise ValueError(f"{label} row {idx}: variant={var!r} suffix != check_every={ce}")
            elif "/" in var or ce != 0:
                raise ValueError(f"{label} row {idx}: variant={var!r} inconsistent with check_every={ce}")
            is_u, is_e, is_p = validate_aio_row(idx, r, roles)
            if dataset_suite == "pool":
                if var == "pion_aio" and sc != "kv_cluster":
                    if "in_sched" in r and bool(r["in_sched"]) is not False:
                        raise ValueError(f"{label} row {idx}: variant='pion_aio' in suite='pool' on {sc} requires in_sched=false")
                    if not is_p:
                        raise ValueError(f"{label} row {idx}: variant='pion_aio' in suite='pool' on {sc} requires mode=pool")
                if "_insched" in var and ce == 0 and bool(r.get("in_sched", False)) is not True:
                    raise ValueError(f"{label} row {idx}: variant={var!r} with check_every=0 requires in_sched=true")
            else:
                if "_insched" in var:
                    raise ValueError(f"{label} row {idx}: variant={var!r} not allowed in suite='full9728'")
                if is_p:
                    raise ValueError(f"{label} row {idx}: mode=pool not allowed in suite='full9728'")
                if sc != "kv_cluster" and var in ("pion_aio", "pion_aio/0") and "in_sched" in r and r["in_sched"] is not True:
                    raise ValueError(f"{label} row {idx}: variant={var!r} in suite='full9728' requires in_sched=true when present")
            uring_runs += int(is_u)
            epoll_runs += int(is_e)
            pool_runs += int(is_p)
            if "node_threads" in r:
                workers = r["workers_per_node"]
                for name, th in r["node_threads"].items():
                    role = name.rstrip("012")
                    if is_p and role == "backend" and th != 1 + workers + 1:
                        raise ValueError(f"{label} row {idx}: {name} pool backend node_threads={th}, expected {1 + workers + 1}")
                    if (not is_p or role != "backend") and th > workers + 1:
                        raise ValueError(f"{label} row {idx}: {name} unexpected aio node_threads={th} (max {workers + 1})")
        else:
            raise ValueError(f"{label} row {idx}: unexpected runtime={rt!r}")

    checked_meta_keys = 0
    if meta_shas is not None:
        for (rt, bin_app), sut_sha in sorted(sut_shas.items()):
            meta_key = f"{rt}/{bin_app}"
            if meta_key not in meta_shas:
                raise ValueError(f"{label}: metadata binary_sha256 missing required SUT key {meta_key!r}")
            if meta_shas[meta_key] != sut_sha:
                raise ValueError(f"{label}: sut_binary_sha256 {sut_sha} != metadata[{meta_key}] {meta_shas[meta_key]}")
            checked_meta_keys += 1
        for hname, hsha in sorted(harness_shas.items()):
            hmkey = f"harness/{hname}"
            if hmkey not in meta_shas:
                raise ValueError(f"{label}: metadata binary_sha256 missing required harness key {hmkey!r}")
            if meta_shas[hmkey] != hsha:
                raise ValueError(f"{label}: harness_binary_sha256 {hsha} != metadata[{hmkey}] {meta_shas[hmkey]}")
            checked_meta_keys += 1
        if checked_meta_keys == 0:
            raise ValueError(f"{label}: metadata binary_sha256 verified 0 keys")

    return {
        "uring_runs": uring_runs,
        "epoll_runs": epoll_runs,
        "pool_runs": pool_runs,
        "threads_checked": threads_checked,
        "meta_sha_checked": checked_meta_keys > 0,
    }


def load_rows(path: Path, meta: dict | None = None) -> tuple[list[dict], dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    stats = validate_rows(rows, meta, label=str(path))
    return rows, stats


def selftest_bootstrap() -> None:
    import copy

    def must_fail(fn, label: str) -> None:
        try:
            fn()
        except ValueError:
            return
        raise AssertionError(f"expected ValueError for {label}")

    for sample in ([-2.0, 1.5, 3.0, 10.0], [-5.0, -1.0, 0.0, 2.0, 8.0]):
        n = len(sample)
        all_meds = sorted(median(tup) for tup in itertools.product(sample, repeat=n))
        for q in (0.025, 0.5, 0.975):
            pos = q * (len(all_meds) - 1)
            lo_i, hi_i = int(math.floor(pos)), int(math.ceil(pos))
            brute = all_meds[lo_i] + (pos - lo_i) * (all_meds[hi_i] - all_meds[lo_i])
            exact = exact_bootstrap_ci(sample, q, q)[0]
            if abs(brute - exact) > 1e-12:
                raise AssertionError(f"bootstrap mismatch for q={q}: brute={brute} exact={exact}")

    # Negative tampering tests for validate_rows.
    sha_aio = "1" * 64
    sha_h = "2" * 64
    valid_meta = {"binary_sha256": {"pion_aio/gateway_mesh": sha_aio, "harness/bench_gateway": sha_h}}
    good = {
        "topo": "16c", "round": 1, "scenario": "gateway_mesh", "runtime": "pion_aio",
        "variant": "pion_aio", "check_every": 0, "in_sched": False, "forced_epoll": False,
        "workers_per_node": 4, "errors": 0,
        "sut_binary_sha256": sha_aio, "harness_binary_sha256": sha_h,
        "node_rss_kb": {"gateway": 4000, "auth": 2000, "backend0": 2000, "backend1": 2000},
        "total_rss_kb": 10000,
        "node_exit": {"gateway": 0, "auth": 0, "backend0": 0, "backend1": 0},
        "node_threads": {"gateway": 5, "auth": 4, "backend0": 6, "backend1": 6},
        "rings": 1,
        "aio_b0": "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=",
        "aio_nodes": {
            "gateway": {"io_info": "role=gateway backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4, "threads": 5},
            "auth": {"io_info": "role=auth backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 3, "threads": 4},
            "backend0": {"io_info": "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=", "io_uring_fds": 1, "threads": 6},
            "backend1": {"io_info": "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=", "io_uring_fds": 1, "threads": 6},
        },
    }
    good_stats = validate_rows([good], valid_meta, label="selftest")
    if good_stats["meta_sha_checked"] is not True:
        raise AssertionError(f"expected meta_sha_checked=True, got {good_stats}")

    no_meta_stats = validate_rows([good], None, label="selftest-no-meta")
    if no_meta_stats["meta_sha_checked"] is not False:
        raise AssertionError(f"expected meta_sha_checked=False, got {no_meta_stats}")

    must_fail(lambda: validate_rows([good], {"binary_sha256": {"harness/rss_wrap": "9" * 64}}), "unrelated metadata key only")
    must_fail(lambda: validate_rows([good], {"binary_sha256": {"harness/bench_gateway": sha_h}}), "missing used SUT key in metadata")
    must_fail(lambda: validate_rows([good], {"binary_sha256": {"pion_aio/gateway_mesh": sha_aio}}), "missing used harness key in metadata")

    t_missing_hsha = copy.deepcopy(good)
    del t_missing_hsha["harness_binary_sha256"]
    must_fail(lambda: validate_rows([t_missing_hsha], valid_meta), "missing harness_binary_sha256 with metadata")
    must_fail(lambda: validate_rows([t_missing_hsha], None), "missing harness_binary_sha256 without metadata")

    t_zero_ring = copy.deepcopy(good)
    t_zero_ring["aio_nodes"]["backend0"]["io_uring_fds"] = 0
    t_zero_ring["rings"] = 0
    must_fail(lambda: validate_rows([t_zero_ring], valid_meta), "0 rings")

    t_epoll = copy.deepcopy(good)
    t_epoll["aio_nodes"]["backend0"]["io_info"] = (
        "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=epoll, fake"
    )
    must_fail(lambda: validate_rows([t_epoll], valid_meta), "epoll reason on non-forced row")

    t_12_th = copy.deepcopy(good)
    t_12_th["node_threads"]["backend0"] = 12
    t_12_th["aio_nodes"]["backend0"]["threads"] = 12
    must_fail(lambda: validate_rows([t_12_th], valid_meta), "12 threads")

    t_th_mismatch = copy.deepcopy(good)
    t_th_mismatch["node_threads"]["backend0"] = 5
    must_fail(lambda: validate_rows([t_th_mismatch], valid_meta), "node_threads vs aio_nodes mismatch")

    t_diff_sha = copy.deepcopy(good)
    t_diff_sha["round"] = 2
    t_diff_sha["sut_binary_sha256"] = "3" * 64
    must_fail(lambda: validate_rows([good, t_diff_sha], None), "inconsistent sut_binary_sha256")

    t_meta_sha = copy.deepcopy(good)
    t_meta_sha["sut_binary_sha256"] = "4" * 64
    must_fail(lambda: validate_rows([t_meta_sha], valid_meta), "metadata SHA mismatch")

    must_fail(lambda: validate_rows([good, copy.deepcopy(good)], valid_meta), "duplicate key")

    t_bad_banner = copy.deepcopy(good)
    t_bad_banner["aio_nodes"]["backend0"]["io_info"] = "role=backend backend=fibers cores=4 check_every=0 reason="
    must_fail(lambda: validate_rows([t_bad_banner], valid_meta), "legacy banner on pool row")

    t_omit_insched = copy.deepcopy(good)
    del t_omit_insched["in_sched"]
    must_fail(lambda: validate_rows([t_omit_insched], valid_meta), "omitted in_sched on pool row")

    t_epoll_nonzero = copy.deepcopy(good)
    t_epoll_nonzero["forced_epoll"] = True
    t_epoll_nonzero["in_sched"] = True
    t_epoll_nonzero["aio_nodes"]["backend0"]["io_info"] = "role=backend backend=fibers cores=4 check_every=0 reason=epoll, ENOSYS"
    t_epoll_nonzero["aio_nodes"]["backend1"]["io_info"] = "role=backend backend=fibers cores=4 check_every=0 reason=epoll, ENOSYS"
    must_fail(lambda: validate_rows([t_epoll_nonzero], valid_meta), "forced epoll with nonzero rings")

    # Swap variant labels between pool (pion_aio) and in-scheduler (pion_aio_insched/0) while keeping other fields intact.
    good_insched = copy.deepcopy(good)
    good_insched["variant"] = "pion_aio_insched/0"
    good_insched["in_sched"] = True
    good_insched["node_threads"]["backend0"] = 4
    good_insched["node_threads"]["backend1"] = 4
    good_insched["rings"] = 3
    good_insched["aio_b0"] = "role=backend backend=fibers cores=4 check_every=0 reason="
    good_insched["aio_nodes"]["backend0"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 3, "threads": 4}
    good_insched["aio_nodes"]["backend1"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 3, "threads": 4}
    validate_rows([good, good_insched], valid_meta, label="selftest-pair")

    swapped_pool = copy.deepcopy(good)
    swapped_insched = copy.deepcopy(good_insched)
    swapped_pool["variant"] = "pion_aio_insched/0"
    swapped_insched["variant"] = "pion_aio"
    must_fail(lambda: validate_rows([swapped_pool, swapped_insched], valid_meta), "swapped pion_aio vs pion_aio_insched/0 variants")
    must_fail(lambda: validate_rows([swapped_pool], valid_meta), "pool row relabeled as pion_aio_insched/0")
    swapped_insched_pool = copy.deepcopy(swapped_insched)
    swapped_insched_pool["suite"] = "pool"
    must_fail(lambda: validate_rows([swapped_insched_pool], valid_meta), "insched/0 row relabeled as pion_aio with suite=pool")
    full_4a = copy.deepcopy(good_insched)
    full_4a["suite"] = "full9728"
    full_4a["variant"] = "pion_aio"
    full_stats = validate_rows([full_4a], valid_meta, label="selftest-full9728")
    if full_stats["pool_runs"] != 0:
        raise AssertionError(f"expected pool_runs=0 for full9728, got {full_stats}")
    full_4a_bad_pool = copy.deepcopy(good)
    full_4a_bad_pool["suite"] = "full9728"
    must_fail(lambda: validate_rows([full_4a_bad_pool], valid_meta), "pool row inside suite=full9728")
    full_4a_bad_insched = copy.deepcopy(full_4a)
    full_4a_bad_insched["in_sched"] = False
    must_fail(lambda: validate_rows([full_4a_bad_insched], valid_meta), "in_sched=False inside suite=full9728")
    mixed_suite = [copy.deepcopy(full_4a), copy.deepcopy(good)]
    mixed_suite[1]["round"] = 2
    mixed_suite[1]["suite"] = "pool"
    must_fail(lambda: validate_rows(mixed_suite, valid_meta), "mixed suite values")

    print("exact_bootstrap_ci self-test OK")
    print("validate_rows tampering self-test OK")


def ordered_variants(names) -> list[str]:
    seen = set(names)
    out = [v for v in DEFAULT_ORDER if v in seen]
    out.extend(sorted(seen - set(out)))
    return out


def lat_field(scenario: str, key: str) -> str:
    prefix = "" if scenario == "kv_cluster" else "fast_"
    return f"{prefix}{key}_us"


def fmt_lat(rows: list[dict], field: str) -> str:
    if field not in rows[0]:
        return "0.00"
    return f"{median(r[field] for r in rows) / 1000.0:.2f}"


def paired_by_round(a_rows: list[dict], b_rows: list[dict]) -> list[tuple[dict, dict]]:
    am = {r["round"]: r for r in a_rows}
    bm = {r["round"]: r for r in b_rows}
    rounds = sorted(set(am) & set(bm))
    return [(am[rd], bm[rd]) for rd in rounds]


def paired_delta_stat(pairs: list[tuple[dict, dict]], getter, higher_is_better: bool) -> dict:
    ds = [pct_delta(getter(a), getter(b)) for a, b in pairs]
    lo, hi = exact_bootstrap_ci(ds)
    w, t, l = wtl_counts(ds, higher_is_better)
    return dict(med=median(ds), lo=lo, hi=hi, w=w, t=t, l=l, deltas=ds)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("jsonl", type=Path, nargs="?", help="Input final_bench.jsonl")
    ap.add_argument("metadata", type=Path, nargs="?", help="Optional metadata.json")
    ap.add_argument("--ref-beamc", type=Path,
                    help="Optional JSONL to reuse same-host beamc rows for 16c display (never mixed into raw counts)")
    ap.add_argument("--selftest", action="store_true", help="Verify exact bootstrap CI vs brute-force product")
    args = ap.parse_args()

    if args.selftest:
        selftest_bootstrap()
        return
    if args.jsonl is None:
        ap.error("jsonl is required unless --selftest is given")

    meta: dict | None = None
    if args.metadata is not None:
        if not args.metadata.is_file():
            ap.error(f"metadata file not found or unreadable: {args.metadata}")
        meta = json.loads(args.metadata.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            ap.error(f"metadata must be a JSON object: {args.metadata}")
    rows, stats = load_rows(args.jsonl, meta)
    reused_beamc_rows: list[dict] = []
    if args.ref_beamc:
        ref_rows, _ = load_rows(args.ref_beamc, meta=None)
        reused_beamc_rows = [
            r for r in ref_rows
            if r["runtime"] == "beamc" and r["topo"] == "16c"
        ]

    errors = sum(int(r.get("errors", 0)) for r in rows)
    bad_exit = sum(any(v != 0 for v in r["node_exit"].values()) for r in rows)
    before_ge = sum(r["cpu_busy_pct"] >= 30.0 for r in rows)
    after_ge = sum(r["cpu_after_pct"] >= 30.0 for r in rows)
    quiet_both = sum(r["cpu_busy_pct"] < 30.0 and r["cpu_after_pct"] < 30.0 for r in rows)

    print(f"TOTAL_ROWS={len(rows)}")
    if meta:
        print(f"HOST={meta.get('cpu_model', 'unknown')} ({meta.get('logical_cpus', '?')} logical CPUs) "
              f"kernel={meta.get('kernel', 'unknown')}")
        print(f"PIONC={meta.get('pionc_version', 'unknown')}")
        print(f"GO={meta.get('go_version', 'unknown')}")
        print(f"GCC={meta.get('gcc_version', 'unknown')} | LD={meta.get('ld_version', 'unknown')}")
    print(f"AUDIT: errors={errors} bad_exit={bad_exit} before>=30%={before_ge} "
          f"after>=30%={after_ge} quiet_both={quiet_both}/{len(rows)}")
    gates = [r["cpu_busy_pct"] for r in rows]
    afters = [r["cpu_after_pct"] for r in rows]
    loads = [r["load1"] for r in rows]
    print(f"GATE_BUSY range: {min(gates):.2f}%..{max(gates):.2f}% (med {median(gates):.2f}%)")
    print(f"AFTER_BUSY range: {min(afters):.2f}%..{max(afters):.2f}% (med {median(afters):.2f}%)")
    print(f"LOAD1 range: {min(loads):.2f}..{max(loads):.2f} (med {median(loads):.2f})")

    aio_rows = [r for r in rows if r["runtime"] == "pion_aio"]
    uring_runs = [r for r in aio_rows if not r.get("forced_epoll", False)]
    epoll_runs = [r for r in aio_rows if r.get("forced_epoll", False)]
    pool_runs = [
        r for r in aio_rows
        if r["scenario"] != "kv_cluster"
        and "mode=pool" in r["aio_nodes"]["backend0"]["io_info"]
    ]
    audit_status = "VALIDATED_OK" if (errors == 0 and bad_exit == 0) else "AUDIT_ISSUES"
    print(f"AIO_AUDIT: uring_runs={stats['uring_runs']} epoll_runs={stats['epoll_runs']} "
          f"pool_runs={stats['pool_runs']} threads_checked={stats['threads_checked']}/{len(rows)} "
          f"meta_sha_checked={stats['meta_sha_checked']} dupes=0 {audit_status}")
    if epoll_runs:
        print(f"EPOLL_BANNER: {epoll_runs[0]['aio_nodes']['backend0']['io_info']}")
    if pool_runs:
        print(f"POOL_BANNER: {pool_runs[0]['aio_nodes']['backend0']['io_info']}")

    has_threads = any("node_threads" in r for r in rows)
    if has_threads:
        print("\n=== KERNEL THREAD AUDIT (/proc/<child>/status Threads == /proc/<child>/task count) ===")
        t_groups: dict[tuple[str, str, str], list[dict]] = {}
        for r in rows:
            if "node_threads" in r:
                t_groups.setdefault((r["topo"], r["scenario"], r["variant"]), []).append(r)
        for (topo, sc, var), rs in sorted(t_groups.items()):
            roles = sorted(rs[0]["node_threads"])
            parts = []
            for role in roles:
                vals = [r["node_threads"][role] for r in rs]
                parts.append(f"{role}={min(vals)}/{median(vals):g}/{max(vals)}")
            print(f"  {topo:3s} {sc:16s} {var:23s} (n={len(rs)}): " + " ".join(parts))

    if meta and meta.get("binary_sizes"):
        print("\n=== BINARY SIZES (decimal KB / MB) ===")
        for name, info in sorted(meta["binary_sizes"].items()):
            b = info["built_bytes"]
            s = info["stripped_bytes"]
            print(f"  {name:22s}: built={b:,} B ({b / 1000:.2f} KB) stripped={s:,} B ({s / 1000:.2f} KB)")

    reused_scenarios = {r["scenario"] for r in reused_beamc_rows}
    if reused_beamc_rows:
        print(f"\nNOTE: beamc 16c rows for {sorted(reused_scenarios)} reused from {args.ref_beamc} "
              f"(same host CPU model, NOT part of TOTAL_ROWS={len(rows)}).")

    topos = [t for t in ("16c", "4c") if any(r["topo"] == t for r in rows)]
    for topo in topos:
        print(f"\n================ TOPOLOGY {topo} ================")
        scenarios = [s for s in ("kv_cluster", "gateway_mesh", "gateway_mesh_hol")
                     if any(r["topo"] == topo and r["scenario"] == s for r in rows)]
        for sc in scenarios:
            print(f"\n--- {topo} / {sc} (ALL RUNS) ---")
            sc_rows = [r for r in rows if r["topo"] == topo and r["scenario"] == sc]
            reused_here = [r for r in reused_beamc_rows if topo == "16c" and r["scenario"] == sc]
            by_var: dict[str, list[dict]] = {}
            for r in sc_rows:
                by_var.setdefault(r["variant"], []).append(r)
            reused_vars: set[str] = set()
            if reused_here and "beamc" not in by_var:
                by_var["beamc"] = reused_here
                reused_vars.add("beamc")

            vars_list = ordered_variants(by_var)
            pion_qps = median(r["qps"] for r in by_var["pion"]) if "pion" in by_var else None
            go_qps = median(r["qps"] for r in by_var["go"]) if "go" in by_var else None

            print(f"{'variant':24s} | {'n':>2s} | {'req/s med [min..max]':>30s} | {'vs pion':>7s} | "
                  f"{'vs go':>7s} | {'P50':>6s} | {'P95':>6s} | {'P99':>6s} | {'P99.9':>6s} | "
                  f"{'HP50':>6s} | {'HP99':>6s} | {'CPU s':>6s} | {'nvsw':>7s} | {'RSS MiB':>7s}")
            for v in vars_list:
                rs = by_var[v]
                qvals = [r["qps"] for r in rs]
                qm = median(qvals)
                vp = f"{pct_delta(qm, pion_qps):+.1f}%" if pion_qps is not None else "—"
                vg = f"{pct_delta(qm, go_qps):+.1f}%" if go_qps is not None else "—"
                cpu_m = median(r["cluster_usage"]["ru_utime"] + r["cluster_usage"]["ru_stime"] for r in rs)
                nvsw_m = int(round(median(r["cluster_usage"]["ru_nvcsw"] for r in rs)))
                rss_m = median(r["total_rss_kb"] for r in rs) / 1024.0
                label = f"{v}*" if v in reused_vars else v
                print(f"{label:24s} | {len(rs):>2d} | {qm:9.1f} [{min(qvals):.1f}..{max(qvals):.1f}] | "
                      f"{vp:>7s} | {vg:>7s} | {fmt_lat(rs, lat_field(sc, 'p50')):>6s} | "
                      f"{fmt_lat(rs, lat_field(sc, 'p95')):>6s} | {fmt_lat(rs, lat_field(sc, 'p99')):>6s} | "
                      f"{fmt_lat(rs, lat_field(sc, 'p999')):>6s} | {fmt_lat(rs, 'heavy_p50_us'):>6s} | "
                      f"{fmt_lat(rs, 'heavy_p99_us'):>6s} | {cpu_m:6.3f} | {nvsw_m:7d} | {rss_m:7.2f}")

            p99_key = lat_field(sc, "p99")
            for ref in ("pion", "go"):
                if ref not in by_var:
                    continue
                others = [v for v in vars_list if v != ref and (ref == "pion" or v.startswith("pion_aio"))]
                if not others:
                    continue
                print(f"  Paired same-round vs {ref} (median delta, exact 95% bootstrap CI, W/T/L at ±3%):")
                for v in others:
                    if v in reused_vars:
                        continue
                    pairs = paired_by_round(by_var[v], by_var[ref])
                    if not pairs:
                        continue
                    qs = paired_delta_stat(pairs, lambda r: r["qps"], True)
                    ps = paired_delta_stat(pairs, lambda r: r[p99_key], False)
                    cs = paired_delta_stat(pairs, lambda r: r["cluster_usage"]["ru_utime"] + r["cluster_usage"]["ru_stime"], False)
                    rs_s = paired_delta_stat(pairs, lambda r: r["total_rss_kb"], False)
                    line = (f"    {v:22s}: qps={qs['med']:+.1f}% [{qs['lo']:+.1f},{qs['hi']:+.1f}] "
                            f"({qs['w']}/{qs['t']}/{qs['l']}) "
                            f"p99={ps['med']:+.1f}% [{ps['lo']:+.1f},{ps['hi']:+.1f}]")
                    if sc != "kv_cluster":
                        hs = paired_delta_stat(pairs, lambda r: r["heavy_p99_us"], False)
                        line += f" hp99={hs['med']:+.1f}% [{hs['lo']:+.1f},{hs['hi']:+.1f}]"
                    line += f" cpu={cs['med']:+.1f}% rss={rs_s['med']:+.1f}%"
                    print(line)

            print("  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):")
            for v in vars_list:
                if v in reused_vars:
                    continue
                qrs = [r for r in by_var[v] if r["cpu_busy_pct"] < 30.0 and r["cpu_after_pct"] < 30.0]
                if not qrs:
                    continue
                qm = median(r["qps"] for r in qrs)
                p99m = median(r[p99_key] for r in qrs) / 1000.0
                hp99m = median(r["heavy_p99_us"] for r in qrs) / 1000.0 if sc != "kv_cluster" else 0.0
                extra = ""
                if v != "pion" and "pion" in by_var:
                    qp = [r for r in by_var["pion"] if r["cpu_busy_pct"] < 30.0 and r["cpu_after_pct"] < 30.0]
                    pairs = paired_by_round(qrs, qp)
                    if pairs:
                        qs = paired_delta_stat(pairs, lambda r: r["qps"], True)
                        ps = paired_delta_stat(pairs, lambda r: r[p99_key], False)
                        extra = f" | pairs={len(pairs)} vs_pion qps={qs['med']:+.1f}% p99={ps['med']:+.1f}%"
                        if sc != "kv_cluster":
                            hs = paired_delta_stat(pairs, lambda r: r["heavy_p99_us"], False)
                            extra += f" hp99={hs['med']:+.1f}%"
                print(f"    {v:22s}: n={len(qrs)}/{len(by_var[v])} qps={qm:.1f} "
                      f"p99={p99m:.2f}ms hp99={hp99m:.2f}ms{extra}")

    # 16c 4a paired fast P99 range
    rows_4a = [r for r in rows if r["topo"] == "16c" and r["scenario"] == "gateway_mesh"]
    p4a = [r for r in rows_4a if r["variant"] == "pion"]
    a4a = [r for r in rows_4a if r["variant"] == "pion_aio"]
    pairs_4a = paired_by_round(a4a, p4a)
    if pairs_4a:
        ds = [pct_delta(a["fast_p99_us"], b["fast_p99_us"]) for a, b in pairs_4a]
        lo, hi = exact_bootstrap_ci(ds)
        print("\n=== 16c 4a paired fast P99 range ===")
        print(f"  med={median(ds):+.1f}% [min={min(ds):+.1f}%..max={max(ds):+.1f}%] ci95=[{lo:+.1f},{hi:+.1f}]")
        print("  per-round: " + ", ".join(f"r{a['round']}={d:+.1f}%" for (a, _), d in zip(pairs_4a, ds)))

    # Raw KiB -> MiB ranges for pion_aio
    print("\n=== RSS RAW KiB -> MiB RANGES (pion_aio) ===")
    rss_groups: dict[tuple[str, str, str], list[float]] = {}
    for r in aio_rows:
        rss_groups.setdefault((r["topo"], r["scenario"], r["variant"]), []).append(r["total_rss_kb"] / 1024.0)
    for (topo, sc, var), vals in sorted(rss_groups.items()):
        print(f"  {topo:3s} {sc:16s} {var:23s}: {median(vals):.2f} MiB [{min(vals):.2f}..{max(vals):.2f}]")
    if uring_runs:
        uvals = [r["total_rss_kb"] / 1024.0 for r in uring_runs]
        avals = [r["total_rss_kb"] / 1024.0 for r in aio_rows]
        print(f"  all io_uring runs: {min(uvals):.2f}..{max(uvals):.2f} MiB | incl. epoll: {min(avals):.2f}..{max(avals):.2f} MiB")

    # 16c 4b epoll vs io_uring at ce=262144 (legacy suite)
    hol16 = [r for r in rows if r["topo"] == "16c" and r["scenario"] == "gateway_mesh_hol"]
    h_by: dict[str, list[dict]] = {}
    for r in hol16:
        h_by.setdefault(r["variant"], []).append(r)
    if "pion_aio_epoll/262144" in h_by and "pion_aio/262144" in h_by:
        pairs = paired_by_round(h_by["pion_aio_epoll/262144"], h_by["pion_aio/262144"])
        qs = paired_delta_stat(pairs, lambda r: r["qps"], True)
        fp = paired_delta_stat(pairs, lambda r: r["fast_p99_us"], False)
        hp = paired_delta_stat(pairs, lambda r: r["heavy_p99_us"], False)
        cu = paired_delta_stat(pairs, lambda r: r["cluster_usage"]["ru_utime"] + r["cluster_usage"]["ru_stime"], False)
        nv = paired_delta_stat(pairs, lambda r: r["cluster_usage"]["ru_nvcsw"], False)
        print("\n=== 16c 4b io_uring vs forced-epoll (ce=262144) ===")
        print(f"  epoll vs io_uring (paired): qps={qs['med']:+.1f}% [{qs['lo']:+.1f},{qs['hi']:+.1f}] "
              f"fp99={fp['med']:+.1f}% hp99={hp['med']:+.1f}% cpu={cu['med']:+.1f}% nvsw={nv['med']:+.1f}%")
        print("  per-round qps: " + ", ".join(f"r{a['round']}={d:+.1f}%" for (a, _), d in zip(pairs, qs["deltas"])))

    # 16c 4b check_every sweep vs ce=0
    if "pion_aio/0" in h_by:
        print("\n=== 16c 4b check_every sweep vs ce=0 (paired median) ===")
        for v in ordered_variants(h_by):
            if v in ("pion_aio/0", "pion", "go", "beamc") or not v.startswith("pion_aio"):
                continue
            pairs = paired_by_round(h_by[v], h_by["pion_aio/0"])
            if not pairs:
                continue
            qs = paired_delta_stat(pairs, lambda r: r["qps"], True)
            f50 = paired_delta_stat(pairs, lambda r: r["fast_p50_us"], False)
            f99 = paired_delta_stat(pairs, lambda r: r["fast_p99_us"], False)
            h50 = paired_delta_stat(pairs, lambda r: r["heavy_p50_us"], False)
            h99 = paired_delta_stat(pairs, lambda r: r["heavy_p99_us"], False)
            print(f"  {v:22s}: qps={qs['med']:+.1f}% fp50={f50['med']:+.1f}% fp99={f99['med']:+.1f}% "
                  f"hp50={h50['med']:+.1f}% hp99={h99['med']:+.1f}%")

    # 16c 4b pool vs in-sched comparisons (pool suite)
    if "pion_aio" in h_by and "pion_aio_insched/0" in h_by:
        print("\n=== 16c 4b pool vs in-sched (paired median, exact 95% bootstrap CI) ===")
        for base in ("pion_aio_insched/0", "pion_aio_insched/262144"):
            if base not in h_by:
                continue
            pairs = paired_by_round(h_by["pion_aio"], h_by[base])
            qs = paired_delta_stat(pairs, lambda r: r["qps"], True)
            f99 = paired_delta_stat(pairs, lambda r: r["fast_p99_us"], False)
            h99 = paired_delta_stat(pairs, lambda r: r["heavy_p99_us"], False)
            cu = paired_delta_stat(pairs, lambda r: r["cluster_usage"]["ru_utime"] + r["cluster_usage"]["ru_stime"], False)
            print(f"  pool vs {base:24s}: qps={qs['med']:+.1f}% [{qs['lo']:+.1f},{qs['hi']:+.1f}] ({qs['w']}/{qs['t']}/{qs['l']}) "
                  f"fp99={f99['med']:+.1f}% [{f99['lo']:+.1f},{f99['hi']:+.1f}] "
                  f"hp99={h99['med']:+.1f}% [{h99['lo']:+.1f},{h99['hi']:+.1f}] cpu={cu['med']:+.1f}%")


if __name__ == "__main__":
    main()
