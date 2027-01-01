#!/usr/bin/env python3
"""Analyze Wave 7 preset closure matrix JSONLs with 20k bootstrap 95% CI and preset pass/fail rules."""
from __future__ import annotations

import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

BOOT_ITERS = 20000
BOOT_SEED = 20261231

CELLS = [
    ("b1_gw_normal_60.jsonl", "gateway_mesh", "normal", "gateway_mesh"),
    ("b4_gw_oversub_20.jsonl", "gateway_mesh", "oversub4c", "gateway_mesh"),
    ("b4_hol_normal_20.jsonl", "gateway_mesh_hol", "normal", "gateway_mesh"),
    ("b4_hol_oversub_20.jsonl", "gateway_mesh_hol", "oversub4c", "gateway_mesh"),
    ("b2_raft_normal_60.jsonl", "raft_log", "normal", "raft_log"),
    ("b2_raft_oversub_40.jsonl", "raft_log", "oversub4c", "raft_log"),
    ("b3_pubsub_normal_40.jsonl", "pubsub_mesh", "normal", "pubsub_mesh"),
    ("b3_pubsub_oversub_40.jsonl", "pubsub_mesh", "oversub4c", "pubsub_mesh"),
    ("b4_kv_normal_20.jsonl", "kv_cluster", "normal", "kv_cluster"),
    ("b4_kv_oversub_20.jsonl", "kv_cluster", "oversub4c", "kv_cluster"),
]


def load_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def canon_var(v: str) -> str:
    if v == "gw_base":
        return "base"
    if v == "gw_v0158":
        return "v0158"
    return v


def boot_median_ci(ratios: list[float], iters: int = BOOT_ITERS, seed: int = BOOT_SEED) -> tuple[float, float, float]:
    med = statistics.median(ratios)
    if len(ratios) <= 1:
        return med, med, med
    rng = random.Random(seed)
    n = len(ratios)
    samples = [statistics.median([ratios[rng.randrange(n)] for _ in range(n)]) for _ in range(iters)]
    samples.sort()
    return med, samples[int(0.025 * iters)], samples[min(iters - 1, int(0.975 * iters))]


def pct(r: float) -> str:
    return f"{(r - 1.0) * 100.0:+.2f}%"


def fmt_ms(v: float | None) -> str:
    if v is None:
        return "-"
    return f"{v / 1000.0:.2f}"


def metric_key_for(scenario: str) -> str:
    if scenario == "pubsub_mesh":
        return "deliveries_per_s"
    if scenario in ("gateway_mesh", "gateway_mesh_hol", "kv_cluster"):
        return "qps"
    return "ops_per_s"


def paired_stat(by_pair: dict[int, dict[str, dict]], var: str, ref: str, fn) -> tuple[float, float, float, int, int] | None:
    rs = []
    wins = 0
    for pid in sorted(by_pair):
        m = by_pair[pid]
        if var in m and ref in m:
            a = fn(m[var])
            b = fn(m[ref])
            if a is not None and b is not None and b > 0:
                r = float(a) / float(b)
                rs.append(r)
                if r > 1.0:
                    wins += 1
    if not rs:
        return None
    med, lo, hi = boot_median_ci(rs)
    return med, lo, hi, wins, len(rs)


def load_cell(res_dir: Path, fname: str) -> list[dict]:
    rows = load_rows(res_dir / fname)
    # Also merge optional _ext.jsonl if a hitting cell was doubled
    stem = fname.replace(".jsonl", "")
    ext = res_dir / f"{stem}_ext.jsonl"
    if ext.exists():
        rows = rows + load_rows(ext)
    return rows


def main() -> None:
    res_dir = Path(sys.argv[1])
    manifest_p = res_dir / "manifest_w7.json"
    manifest = json.loads(manifest_p.read_text()) if manifest_p.exists() else {}
    bins_m = manifest.get("binaries", {})

    print("# Wave 7 Preset Closure Analysis\n")
    print(f"- Result dir: `{res_dir}`")
    if manifest:
        print(f"- Compiler: `{manifest.get('pionc_version', '?')}`")
        print(f"- netbench rev: `{manifest.get('netbench_rev', '?')}`")
        print(f"- aio base rev: `{manifest.get('aio_base_rev', '?')}` | aio v0.15.8 rev: `{manifest.get('aio_v0158_rev', '?')}`")
    print()

    q1_hits = []
    q1_soft_hits = []
    q2_summary = None
    q3_rows = []

    for fname, scenario, regime, app in CELLS:
        rows = load_cell(res_dir, fname)
        if not rows:
            print(f"## {scenario} / {regime} — MISSING ({fname})\n")
            continue
        is_gw = scenario in ("gateway_mesh", "gateway_mesh_hol")
        is_ps = scenario == "pubsub_mesh"
        mk = metric_key_for(scenario)

        by_pair: dict[int, dict[str, dict]] = defaultdict(dict)
        v_order = []
        for r in rows:
            cv = canon_var(r["variant"])
            if cv not in v_order:
                v_order.append(cv)
            by_pair[r["pair_id"]][cv] = r

        errs = sum(int(r.get("errors", 0)) for r in rows)
        cbs = [float(r["cpu_before"]) for r in rows]
        print(f"## {scenario} / {regime} (pairs={len(by_pair)}, rows={len(rows)}, errors={errs}, cpu_before={min(cbs):.1f}%..{max(cbs):.1f}%)\n")

        base_sb = bins_m.get("base", {}).get(app, {}).get("stripped_bytes")

        for ref in ("pion", "base"):
            if ref not in v_order:
                continue
            print(f"### vs `{ref}`")
            if is_gw:
                print("| var | n | QPS med | paired [95% CI] | W/n | fast p50/p95/p99/max (ms) | heavy p50/p95/p99/max (ms) | CPU s | c/w | vcsw/ivcsw | RSS MiB | stripped (Δbase) |")
                print("|---|---:|---:|---|---:|---|---|---:|---:|---|---:|---|")
            elif is_ps:
                print("| var | n | del/s med | paired [95% CI] | W/n | p50/p95/p99/max (ms) | remote p50/p95/p99 (ms) | CPU s | c/w | vcsw/ivcsw | RSS MiB | stripped (Δbase) |")
                print("|---|---:|---:|---|---:|---|---|---:|---:|---|---:|---|")
            else:
                tput_hdr = "qps med" if scenario == "kv_cluster" else "ops/s med"
                print(f"| var | n | {tput_hdr} | paired [95% CI] | W/n | p50/p95/p99/max (ms) | CPU s | c/w | vcsw/ivcsw | RSS MiB | stripped (Δbase) |")
                print("|---|---:|---:|---|---:|---|---:|---:|---|---:|---|")

            for v in v_order:
                vrows = [r for r in rows if canon_var(r["variant"]) == v]
                n = len(vrows)
                t_med = statistics.median([float(r[mk]) for r in vrows])
                cpus = [float(r["cluster_usage"]["cpu_s"]) for r in vrows]
                walls = [float(r["elapsed_s"]) for r in vrows]
                cw = statistics.median([c / max(w, 1e-9) for c, w in zip(cpus, walls)])
                vcsw = int(statistics.median([r["cluster_usage"]["ru_nvcsw"] for r in vrows]))
                ivcsw = int(statistics.median([r["cluster_usage"]["ru_nivcsw"] for r in vrows]))
                rss = statistics.median([float(r["total_rss_mb"]) for r in vrows])

                sb = bins_m.get(v, {}).get(app, {}).get("stripped_bytes")
                if sb is not None and base_sb is not None:
                    sb_s = f"{sb} B ({sb - base_sb:+d} B)"
                elif sb is not None:
                    sb_s = f"{sb} B"
                else:
                    sb_s = "-"

                if v == ref:
                    vs_s, wn_s = "baseline", "-"
                else:
                    ps = paired_stat(by_pair, v, ref, lambda r: r[mk])
                    if ps:
                        med, lo, hi, wins, cnt = ps
                        vs_s = f"{pct(med)} [{pct(lo)}, {pct(hi)}]"
                        wn_s = f"{wins}/{cnt}"
                    else:
                        vs_s, wn_s = "n/a", "0/0"

                if is_gw:
                    f_s = "/".join(fmt_ms(statistics.median([r[k] for r in vrows]) if k in vrows[0] else None) for k in ("fast_p50_us", "fast_p95_us", "fast_p99_us", "fast_max_us"))
                    h_s = "/".join(fmt_ms(statistics.median([r[k] for r in vrows]) if k in vrows[0] else None) for k in ("heavy_p50_us", "heavy_p95_us", "heavy_p99_us", "heavy_max_us"))
                    print(f"| `{v}` | {n} | {t_med:,.1f} | {vs_s} | {wn_s} | {f_s} | {h_s} | {statistics.median(cpus):.3f} | {cw:.2f}x | {vcsw:,}/{ivcsw:,} | {rss:.2f} | {sb_s} |")
                elif is_ps:
                    p_s = "/".join(fmt_ms(statistics.median([r[k] for r in vrows]) if k in vrows[0] else None) for k in ("p50_us", "p95_us", "p99_us", "max_us"))
                    r_s = "/".join(fmt_ms(statistics.median([r[k] for r in vrows]) if k in vrows[0] else None) for k in ("remote_p50_us", "remote_p95_us", "remote_p99_us"))
                    print(f"| `{v}` | {n} | {t_med:,.1f} | {vs_s} | {wn_s} | {p_s} | {r_s} | {statistics.median(cpus):.3f} | {cw:.2f}x | {vcsw:,}/{ivcsw:,} | {rss:.2f} | {sb_s} |")
                else:
                    p_s = "/".join(fmt_ms(statistics.median([r[k] for r in vrows]) if k in vrows[0] else None) for k in ("p50_us", "p95_us", "p99_us", "max_us"))
                    print(f"| `{v}` | {n} | {t_med:,.1f} | {vs_s} | {wn_s} | {p_s} | {statistics.median(cpus):.3f} | {cw:.2f}x | {vcsw:,}/{ivcsw:,} | {rss:.2f} | {sb_s} |")
            print()

            lat_keys = (
                ("fast_p50_us", "fast_p95_us", "fast_p99_us", "heavy_p50_us", "heavy_p99_us")
                if is_gw else
                (("p50_us", "p95_us", "p99_us", "max_us", "remote_p50_us", "remote_p99_us") if is_ps else ("p50_us", "p95_us", "p99_us", "max_us"))
            )
            print(f"Paired latency/CPU/RSS vs `{ref}`:")
            for v in v_order:
                if v == ref:
                    continue
                items = []
                for k in lat_keys:
                    ps = paired_stat(by_pair, v, ref, lambda r, k=k: r.get(k))
                    if ps:
                        med, lo, hi, _, _ = ps
                        items.append(f"{k}:{pct(med)}[{pct(lo)},{pct(hi)}]")
                ps_cpu = paired_stat(by_pair, v, ref, lambda r: r["cluster_usage"]["cpu_s"])
                if ps_cpu:
                    items.append(f"cpu:{pct(ps_cpu[0])}[{pct(ps_cpu[1])},{pct(ps_cpu[2])}]")
                ps_rss = paired_stat(by_pair, v, ref, lambda r: r["total_rss_kb"])
                if ps_rss:
                    items.append(f"rss:{pct(ps_rss[0])}[{pct(ps_rss[1])},{pct(ps_rss[2])}]")
                print(f"- `{v}`: " + " | ".join(items))
            print()

        # Preset Rule Evaluation for Q1: v0158 vs base
        if "v0158" in v_order and "base" in v_order:
            tput_s = paired_stat(by_pair, "v0158", "base", lambda r: r[mk])
            p99_key = "fast_p99_us" if is_gw else "p99_us"
            p99_s = paired_stat(by_pair, "v0158", "base", lambda r: r.get(p99_key))
            if tput_s and tput_s[2] < 1.0:
                q1_hits.append((f"{scenario}/{regime}", mk, tput_s))
            if p99_s and p99_s[1] > 1.0:
                q1_hits.append((f"{scenario}/{regime}", p99_key, p99_s))
            if is_ps:
                rp99_s = paired_stat(by_pair, "v0158", "base", lambda r: r.get("remote_p99_us"))
                if rp99_s and rp99_s[1] > 1.0:
                    q1_soft_hits.append((f"{scenario}/{regime}", "remote_p99_us", rp99_s))
            if is_gw:
                hp99_s = paired_stat(by_pair, "v0158", "base", lambda r: r.get("heavy_p99_us"))
                if hp99_s and hp99_s[1] > 1.0:
                    q1_soft_hits.append((f"{scenario}/{regime}", "heavy_p99_us", hp99_s))

        # Preset Rule Evaluation for Q2: gw_auth_c4 on gateway_mesh / normal
        if scenario == "gateway_mesh" and regime == "normal" and "gw_auth_c4" in v_order:
            vs_pion = paired_stat(by_pair, "gw_auth_c4", "pion", lambda r: r["qps"])
            vs_base_qps = paired_stat(by_pair, "gw_auth_c4", "base", lambda r: r["qps"])
            vs_base_fp95 = paired_stat(by_pair, "gw_auth_c4", "base", lambda r: r.get("fast_p95_us"))
            vs_base_fp99 = paired_stat(by_pair, "gw_auth_c4", "base", lambda r: r.get("fast_p99_us"))
            vs_base_hp99 = paired_stat(by_pair, "gw_auth_c4", "base", lambda r: r.get("heavy_p99_us"))
            c1 = vs_pion is not None and vs_pion[1] >= 0.95
            c2 = (
                vs_base_qps is not None and vs_base_qps[2] >= 1.0
                and (vs_base_fp95 is None or vs_base_fp95[1] <= 1.0)
                and (vs_base_fp99 is None or vs_base_fp99[1] <= 1.0)
                and (vs_base_hp99 is None or vs_base_hp99[1] <= 1.0)
            )
            q2_summary = (c1, c2, vs_pion, vs_base_qps, vs_base_fp95, vs_base_fp99, vs_base_hp99)

        # Preset Rule Evaluation for Q3: pubsub_both_try on pubsub_mesh
        if is_ps and "pubsub_both_try" in v_order and "base" in v_order:
            p_del = paired_stat(by_pair, "pubsub_both_try", "base", lambda r: r["deliveries_per_s"])
            p_p50 = paired_stat(by_pair, "pubsub_both_try", "base", lambda r: r.get("p50_us"))
            p_p95 = paired_stat(by_pair, "pubsub_both_try", "base", lambda r: r.get("p95_us"))
            p_p99 = paired_stat(by_pair, "pubsub_both_try", "base", lambda r: r.get("p99_us"))
            p_rp99 = paired_stat(by_pair, "pubsub_both_try", "base", lambda r: r.get("remote_p99_us"))
            gain = (p_p50 is not None and p_p50[2] < 1.0) or (p_p99 is not None and p_p99[2] < 1.0)
            no_reg = (
                (p_del is None or p_del[2] >= 1.0)
                and (p_p95 is None or p_p95[1] <= 1.0)
                and (p_p99 is None or p_p99[1] <= 1.0)
                and (p_rp99 is None or p_rp99[1] <= 1.0)
            )
            q3_rows.append((regime, gain, no_reg, p_del, p_p50, p_p95, p_p99, p_rp99))

    print("## Preset Rule Verdicts\n")
    print(f"### Q1: Bump `aio` to `v0.15.8` (`c9de3003`)?")
    if not q1_hits:
        print("- Primary rule (no cell with throughput CI wholly `<0%` OR `p99`/`fast_p99` CI wholly `>0%` vs `base`): **PASS**")
    else:
        print("- Primary rule: **HIT (DOUBLE REQUIRED FOR HITTING CELLS)**")
        for cell, k, s in q1_hits:
            print(f"  - {cell} `{k}`: {pct(s[0])} [{pct(s[1])}, {pct(s[2])}] (W/n={s[3]}/{s[4]})")
    if q1_soft_hits:
        print("- Secondary latency flags (informational: `remote_p99_us` / `heavy_p99_us` wholly `>0%` vs `base`):")
        for cell, k, s in q1_soft_hits:
            print(f"  - {cell} `{k}`: {pct(s[0])} [{pct(s[1])}, {pct(s[2])}] (W/n={s[3]}/{s[4]})")
    print()

    print("### Q2: Keep `gw_auth_c4` (`b344d375`)?")
    if q2_summary is None:
        print("- NO DATA")
    else:
        c1, c2, vs_pion, vs_base_qps, vs_base_fp95, vs_base_fp99, vs_base_hp99 = q2_summary
        print(f"- Overall: **{'PASS' if (c1 and c2) else 'FAIL'}**")
        print(f"  - vs `pion` `qps` lower bound >= -5%: **{'PASS' if c1 else 'FAIL'}** ({pct(vs_pion[0])} [{pct(vs_pion[1])}, {pct(vs_pion[2])}], W/n={vs_pion[3]}/{vs_pion[4]})")
        for lbl, s, good_dir in [
            ("vs `base` `qps`", vs_base_qps, "high"),
            ("vs `base` `fast_p95_us`", vs_base_fp95, "low"),
            ("vs `base` `fast_p99_us`", vs_base_fp99, "low"),
            ("vs `base` `heavy_p99_us`", vs_base_hp99, "low"),
        ]:
            if s is None:
                print(f"  - {lbl}: n/a")
            else:
                ok = (s[2] >= 1.0) if good_dir == "high" else (s[1] <= 1.0)
                print(f"  - {lbl} not wholly worse: **{'PASS' if ok else 'FAIL'}** ({pct(s[0])} [{pct(s[1])}, {pct(s[2])}], W/n={s[3]}/{s[4]})")

    if q3_rows:
        print()
        print("### Q3: Keep `pubsub_both_try` (`sub_writer_loop` `use_try=true`)?")
        for reg, gain, no_reg, p_del, p_p50, p_p95, p_p99, p_rp99 in q3_rows:
            verdict = "PASS" if (gain and no_reg) else "FAIL"
            print(f"- `{reg}`: **{verdict}** (gain_p50_or_p99={gain}, no_reg={no_reg})")
            for lbl, s in [("del/s", p_del), ("p50", p_p50), ("p95", p_p95), ("p99", p_p99), ("remote_p99", p_rp99)]:
                if s:
                    print(f"  - `{lbl}` vs `base`: {pct(s[0])} [{pct(s[1])}, {pct(s[2])}] (W/n={s[3]}/{s[4]})")

    # Optional follow-up files for gw_auth_c4 on HOL & stacking
    for extra, sc, reg in [
        ("f2_hol_normal_20_authc4.jsonl", "gateway_mesh_hol", "normal"),
        ("f2_hol_oversub_20_authc4.jsonl", "gateway_mesh_hol", "oversub4c"),
        ("f2_gw_normal_stack_20.jsonl", "gateway_mesh", "normal"),
    ]:
        rows = load_rows(res_dir / extra)
        if not rows:
            continue
        by_pair: dict[int, dict[str, dict]] = defaultdict(dict)
        v_order = []
        for r in rows:
            cv = canon_var(r["variant"])
            if cv not in v_order:
                v_order.append(cv)
            by_pair[r["pair_id"]][cv] = r
        print(f"\n## Follow-up: {extra} ({sc} / {reg}, pairs={len(by_pair)}, rows={len(rows)})\n")
        for ref in ("pion", "base", "v0158"):
            if ref not in v_order:
                continue
            print(f"### vs `{ref}`")
            for v in v_order:
                if v == ref:
                    continue
                qs = paired_stat(by_pair, v, ref, lambda r: r["qps"])
                fp95 = paired_stat(by_pair, v, ref, lambda r: r.get("fast_p95_us"))
                fp99 = paired_stat(by_pair, v, ref, lambda r: r.get("fast_p99_us"))
                hp99 = paired_stat(by_pair, v, ref, lambda r: r.get("heavy_p99_us"))
                cs = paired_stat(by_pair, v, ref, lambda r: r["cluster_usage"]["cpu_s"])
                if qs:
                    print(f"- `{v}`: qps {pct(qs[0])} [{pct(qs[1])}, {pct(qs[2])}] ({qs[3]}/{qs[4]}) | fp95 {pct(fp95[0]) if fp95 else '-'} | fp99 {pct(fp99[0]) if fp99 else '-'} | hp99 {pct(hp99[0]) if hp99 else '-'} | cpu {pct(cs[0]) if cs else '-'}")


if __name__ == "__main__":
    main()
