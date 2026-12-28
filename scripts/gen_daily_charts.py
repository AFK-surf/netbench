#!/usr/bin/env python3
"""
Generate daily netbench high-DPI PNG charts (2x DPR via headless Chromium):
  1. daily_<DATE>_overview.png : Full 6/7-runtime dual-regime overview (all 10 cells + Peak RSS + Cold Boot + host audit)
  2. daily_<DATE>_delta.png    : Day-over-day delta vs previous run across all 10 cells (beamc, Pion, Pion+aio when present, BEAM & Go anchors, flagging >=3% gains/regressions)
"""
import argparse
import json
import math
import os
import re
import statistics
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

ALL_RUNTIMES = ["beam", "beamc", "go", "pion", "pion_aio", "node", "bun"]
ALL_DELTA_RTS = ["beamc", "pion", "pion_aio", "beam", "go"]

RT_SHORT = {
    "beam": "BEAM",
    "beamc": "beamc",
    "go": "Go 1.24",
    "pion": "Pion",
    "pion_aio": "Pion+aio",
    "node": "Node 24",
    "bun": "Bun 1.4",
}
RT_COLOR = {
    "beam": "#7C3AED",
    "beamc": "#EA580C",
    "go": "#0284C7",
    "pion": "#059669",
    "pion_aio": "#4F46E5",
    "node": "#65A30D",
    "bun": "#DB2777",
}


# Bimodal cells (normal regime only): on Colab G4 the Raft cell lands in a slow (~230k) or fast (>=290k) mode
# run by run, for Go as much as for beamc (2026-12-15 A/B: 3ef55995 vs 5a8c93c5 both 12/40 fast). A 3-round
# median then flips with the draw, so these cells report the slow-mode median (all rounds if none is slow)
# plus the fast share, never the plain median. Colab G4 files only: other hosts never reach the fast mode.
BIMODAL = {"raft_log": ("ops_per_s", 290000.0)}


def _row_require_pos(r: dict, field: str, ctx: str) -> float:
    val = r.get(field)
    if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or val <= 0:
        raise ValueError(f"invalid raw field {ctx} field={field!r} value={val!r}")
    return float(val)


def _row_require_errors(r: dict, ctx: str) -> int:
    errs = r.get("errors")
    if not isinstance(errs, int) or isinstance(errs, bool) or errs < 0:
        raise ValueError(f"invalid errors field {ctx} value={errs!r}")
    return errs


SCENARIO_REQ_FIELDS = {
    "kv_cluster": ("qps", "p99_us", "total_rss_mb", "cluster_boot_ms"),
    "pubsub_mesh": ("deliveries_per_s", "remote_p99_us", "total_rss_mb", "cluster_boot_ms"),
    "raft_log": ("ops_per_s", "p99_us", "total_rss_mb", "cluster_boot_ms"),
    "gateway_mesh": ("qps", "fast_p99_us", "total_rss_mb", "cluster_boot_ms"),
}
HOL_REQ_FIELDS = ("qps", "fast_p50_us", "fast_p99_us", "fast_p999_us", "heavy_p99_us", "total_rss_mb", "cluster_boot_ms")


def load_med(path: Path, expected_regime: str, bimodal: bool = False):
    by = defaultdict(list)
    errors = 0
    count = 0
    for lineno, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        ctx = f"{path.name}:{lineno}"
        sc = r.get("scenario")
        rt = r.get("runtime")
        reg = r.get("regime")
        if sc not in SCENARIO_REQ_FIELDS:
            raise ValueError(f"unexpected scenario {sc!r} in {ctx} (expected one of {sorted(SCENARIO_REQ_FIELDS)})")
        if rt not in ALL_RUNTIMES:
            raise ValueError(f"unexpected runtime {rt!r} in {ctx}")
        if reg != expected_regime:
            raise ValueError(f"regime mismatch in {ctx}: got {reg!r}, expected {expected_regime!r}")
        for fld in SCENARIO_REQ_FIELDS[sc]:
            _row_require_pos(r, fld, f"{ctx} {sc}/{rt}")
        errors += _row_require_errors(r, ctx)
        count += 1
        by[(sc, rt)].append(r)
    med = {}
    for k, rows in by.items():
        agg = {}
        keys = {kk for r in rows for kk, vv in r.items() if isinstance(vv, (int, float)) and not isinstance(vv, bool)}
        for kk in keys:
            vals = [r[kk] for r in rows if kk in r]
            agg[kk] = statistics.median(vals)
            agg[kk + "_min"] = min(vals)
            agg[kk + "_max"] = max(vals)
        agg["round_n"] = len(rows)
        if bimodal and "colabg4" in path.name and k[0] in BIMODAL:
            tk, th = BIMODAL[k[0]]
            vals = [r[tk] for r in rows if tk in r]
            slow = [v for v in vals if v < th]
            agg[tk] = statistics.median(slow or vals)
            agg["fast_n"], agg["n"] = len(vals) - len(slow), len(vals)
        med[k] = agg
    return med, count, errors


def load_hol_med(path: Path, expected_regime: str):
    by = defaultdict(list)
    errors = 0
    count = 0
    for lineno, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        ctx = f"{path.name}:{lineno}"
        sc = r.get("scenario")
        rt = r.get("runtime")
        reg = r.get("regime")
        if sc != "gateway_mesh_hol":
            raise ValueError(f"unexpected HoL scenario {sc!r} in {ctx} (expected 'gateway_mesh_hol')")
        if rt not in ALL_RUNTIMES:
            raise ValueError(f"unexpected runtime {rt!r} in {ctx}")
        if reg != expected_regime:
            raise ValueError(f"regime mismatch in {ctx}: got {reg!r}, expected {expected_regime!r}")
        for fld in HOL_REQ_FIELDS:
            _row_require_pos(r, fld, f"{ctx} gateway_mesh_hol/{rt}")
        errors += _row_require_errors(r, ctx)
        count += 1
        by[rt].append(r)
    med = {}
    for rt, rows in by.items():
        agg = {}
        keys = {kk for r in rows for kk, vv in r.items() if isinstance(vv, (int, float)) and not isinstance(vv, bool)}
        for kk in keys:
            vals = [r[kk] for r in rows if kk in r]
            agg[kk] = statistics.median(vals)
            agg[kk + "_min"] = min(vals)
            agg[kk + "_max"] = max(vals)
        agg["round_n"] = len(rows)
        med[rt] = agg
    return med, count, errors


def _require_pos(ds, key, metric: str, ctx: str) -> float:
    if key not in ds:
        raise ValueError(f"missing {ctx}: key={key!r}")
    val = ds[key].get(metric)
    if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or val <= 0:
        raise ValueError(f"invalid non-positive metric {ctx}: key={key!r} metric={metric!r} value={val!r}")
    return float(val)


OVERVIEW_SCENARIOS = [
    ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
    ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
    ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
    ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
]

DELTA_ITEMS = [
    ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV", "P99", False),
    ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Pub/Sub", "跨节点 P99", False),
    ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft 日志", "P99", False),
    ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载网关", "快路径 P99", False),
    ("gateway_mesh_hol", "qps", "fast_p99_us", "4b. 2M 突发 HoL（快路径隔离）", "快路径 P99", True),
]


def validate_datasets(cur_a, cur_b, hol_a, hol_b, prev_a, prev_b, phol_a, phol_b, aio_sha: str = ""):
    cur_has_pa = (
        any(rt == "pion_aio" for _, rt in cur_a)
        or any(rt == "pion_aio" for _, rt in cur_b)
        or "pion_aio" in hol_a
        or "pion_aio" in hol_b
    )
    prev_has_any_pa = (
        any(rt == "pion_aio" for _, rt in prev_a)
        or any(rt == "pion_aio" for _, rt in prev_b)
        or "pion_aio" in phol_a
        or "pion_aio" in phol_b
    )
    if (prev_has_any_pa or aio_sha) and not cur_has_pa:
        raise ValueError(
            "current dataset is missing pion_aio even though previous dataset contains pion_aio or --aio-sha was provided"
        )
    runtimes = list(ALL_RUNTIMES) if cur_has_pa else [r for r in ALL_RUNTIMES if r != "pion_aio"]

    round_counts = []
    for reg_name, ds in (("cur_norm", cur_a), ("cur_over", cur_b)):
        for sc, tk, pk, *_ in OVERVIEW_SCENARIOS:
            for rt in runtimes:
                _require_pos(ds, (sc, rt), tk, f"{reg_name} {sc}/{rt}")
                _require_pos(ds, (sc, rt), pk, f"{reg_name} {sc}/{rt}")
                round_counts.append(int(ds[(sc, rt)]["round_n"]))
    for reg_name, hds in (("cur_norm_hol", hol_a), ("cur_over_hol", hol_b)):
        for rt in runtimes:
            _require_pos(hds, rt, "qps", f"{reg_name} gateway_mesh_hol/{rt}")
            _require_pos(hds, rt, "fast_p99_us", f"{reg_name} gateway_mesh_hol/{rt}")
            round_counts.append(int(hds[rt]["round_n"]))

    # Validate previous run: all 4 core delta runtimes (beam, beamc, go, pion) finite and > 0 in all 10 cells.
    prev_core_rts = [r for r in ALL_DELTA_RTS if r != "pion_aio"]
    for reg_name, ds in (("prev_norm", prev_a), ("prev_over", prev_b)):
        for sc, tk, pk, *_ in OVERVIEW_SCENARIOS:
            for rt in prev_core_rts:
                _require_pos(ds, (sc, rt), tk, f"{reg_name} {sc}/{rt}")
                _require_pos(ds, (sc, rt), pk, f"{reg_name} {sc}/{rt}")
    for reg_name, hds in (("prev_norm_hol", phol_a), ("prev_over_hol", phol_b)):
        for rt in prev_core_rts:
            _require_pos(hds, rt, "qps", f"{reg_name} gateway_mesh_hol/{rt}")
            _require_pos(hds, rt, "fast_p99_us", f"{reg_name} gateway_mesh_hol/{rt}")

    # Check previous pion_aio completeness strictly across all 10 cells (0/10 = Day-1 baseline, 10/10 = 7->7, 1..9 = error).
    prev_pa_present = []
    prev_pa_missing = []
    for sc, tk, pk, _, _, is_hol in DELTA_ITEMS:
        for reg_name, pds in (
            ("prev_norm_hol" if is_hol else "prev_norm", phol_a if is_hol else prev_a),
            ("prev_over_hol" if is_hol else "prev_over", phol_b if is_hol else prev_b),
        ):
            key = "pion_aio" if is_hol else (sc, "pion_aio")
            if key in pds:
                _require_pos(pds, key, tk, f"{reg_name} {sc}/pion_aio")
                _require_pos(pds, key, pk, f"{reg_name} {sc}/pion_aio")
                prev_pa_present.append(f"{reg_name}:{sc}")
            else:
                prev_pa_missing.append(f"{reg_name}:{sc}")
    if prev_pa_present and prev_pa_missing:
        raise ValueError(
            f"partial prev pion_aio coverage ({len(prev_pa_present)}/10 present); missing: {', '.join(prev_pa_missing)}"
        )
    pa_has_prev = len(prev_pa_present) == 10
    if cur_has_pa:
        delta_rts = list(ALL_DELTA_RTS)
    else:
        delta_rts = [r for r in ALL_DELTA_RTS if r != "pion_aio"]

    return {
        "runtimes": runtimes,
        "delta_rts": delta_rts,
        "cur_has_pa": cur_has_pa,
        "pa_has_prev": pa_has_prev,
        "min_n": min(round_counts),
        "max_n": max(round_counts),
    }


def parse_host_log(path: Path):
    busies = []
    node_v, bun_v, otp_v = "v24", "1.4", "29"
    if path and path.exists():
        for line in open(path, encoding="utf-8", errors="replace"):
            m = re.search(r"GATE \[[^\]]+\] cpu_busy=(\d+)%", line)
            if m:
                busies.append(int(m.group(1)))
            mn = re.search(r"node_version=(\S+)", line)
            if mn:
                node_v = mn.group(1)
            mb = re.search(r"bun_version=(\S+)", line)
            if mb:
                bun_v = mb.group(1)
            if line.startswith("OTP="):
                m2 = re.search(r"OTP=([^\s]+)", line)
                if m2:
                    otp_v = m2.group(1)
    quiet_n = sum(1 for b in busies if b < 30)
    total_n = len(busies)
    bmin = min(busies) if busies else 0
    bmax = max(busies) if busies else 0
    return {
        "quiet_n": quiet_n,
        "total_n": total_n,
        "bmin": bmin,
        "bmax": bmax,
        "node_v": node_v,
        "bun_v": bun_v,
        "otp_v": otp_v,
    }


def render(html: str, out_png: Path, w: int, h: int):
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tf.write(html)
        tmp = tf.name
    try:
        subprocess.run(
            [
                os.environ.get("CHROMIUM", "chromium"),
                "--headless",
                "--disable-gpu",
                "--no-sandbox",
                "--hide-scrollbars",
                f"--window-size={w},{h}",
                "--force-device-scale-factor=2",
                f"--screenshot={out_png}",
                f"file://{tmp}",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        os.unlink(tmp)


def fmt_k(v: float) -> str:
    if v >= 1_000_000:
        return f"{v/1_000_000:.2f}M"
    if v >= 10_000:
        return f"{v/1_000:.1f}k"
    return f"{v:,.0f}"


def fmt_ms(us: float) -> str:
    ms = us / 1000.0
    if ms >= 100:
        return f"{ms:.0f}ms"
    if ms >= 10:
        return f"{ms:.1f}ms"
    return f"{ms:.2f}ms"


def make_overview(args, cur_a, cur_b, hol_a, hol_b, host_info, total_runs, total_errs, audit):
    scenarios = OVERVIEW_SCENARIOS
    runtimes = audit["runtimes"]
    n_rt = len(runtimes)
    rt_word = {6: "六运行时", 7: "七运行时"}.get(n_rt, f"{n_rt} 运行时")
    canvas_h = 678 + max(0, n_rt - 6) * 44
    min_n, max_n = audit["min_n"], audit["max_n"]
    denom_runs = total_runs if min_n == max_n else n_rt * 10 * max_n
    round_lbl = f"全部 {min_n} 轮" if min_n == max_n else f"轮次不齐（{min_n}–{max_n} 轮）"

    # Count #1 winners across all 10 cells
    wins = defaultdict(int)
    for sc, tkey, _, _, _, _ in scenarios:
        for ds in (cur_a, cur_b):
            best_rt = max(runtimes, key=lambda r: ds[(sc, r)][tkey])
            wins[best_rt] += 1
    for hds in (hol_a, hol_b):
        best_rt = max(runtimes, key=lambda r: hds[r]["qps"])
        wins[best_rt] += 1

    # Mean RSS and Cold Boot across all 5 scenarios
    rss_a, rss_b, boot_a = {}, {}, {}
    for rt in runtimes:
        vals_ra = [cur_a[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios] + [hol_a[rt]["total_rss_mb"]]
        vals_rb = [cur_b[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios] + [hol_b[rt]["total_rss_mb"]]
        vals_ba = [cur_a[(sc, rt)]["cluster_boot_ms"] for sc, *_ in scenarios] + [hol_a[rt]["cluster_boot_ms"]]
        rss_a[rt] = statistics.mean(vals_ra)
        rss_b[rt] = statistics.mean(vals_rb)
        boot_a[rt] = statistics.mean(vals_ba)

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(cur_a[(sc, rt)][tkey] for rt in runtimes)
        mx_b = max(cur_b[(sc, rt)][tkey] for rt in runtimes)
        ra, rb = [], []
        for rt in runtimes:
            ta, pa = cur_a[(sc, rt)][tkey], cur_a[(sc, rt)][pkey]
            tb, pb = cur_b[(sc, rt)][tkey], cur_b[(sc, rt)][pkey]
            ra.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{ta/mx_a*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
                <div class="rv"><b>{fmt_k(ta)}</b> <span class="m">· {fmt_ms(pa)}</span></div>
              </div>
            """)
            rb.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{tb/mx_b*100:.1f}%;background:{RT_COLOR[rt]};opacity:0.86"></div></div>
                <div class="rv"><b>{fmt_k(tb)}</b> <span class="m">· {fmt_ms(pb)}</span></div>
              </div>
            """)
        top_cards.append(f"""
        <div class="card">
          <div class="ct">{title} <span class="cu">({unit} · {plbl})</span></div>
          <div class="sec-lbl">normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">oversub4c（cpuset 0-3, burners=4）</div>
          {''.join(rb)}
        </div>
        """)

    def hol_block(hds):
        mx = max(hds[rt]["qps"] for rt in runtimes)
        out = []
        for rt in runtimes:
            d = hds[rt]
            fp50, fp99, fp999, hp99, qps = (
                d["fast_p50_us"] / 1000.0,
                d["fast_p99_us"] / 1000.0,
                d["fast_p999_us"] / 1000.0,
                d["heavy_p99_us"] / 1000.0,
                d["qps"],
            )
            out.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{qps/mx*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
                <div class="rv2"><b>{fmt_k(qps)} rps</b> · Fast <b>{fp50:.1f}/{fp99:.1f}/{fp999:.1f}ms</b> <span class="m">(HeavyP99 {hp99:.0f}ms)</span></div>
              </div>
            """)
        return "".join(out)

    # Dynamic 4b titles
    ha_top = max(runtimes, key=lambda r: hol_a[r]["qps"])
    hb_top = max(runtimes, key=lambda r: hol_b[r]["qps"])
    ha_bc_beam = hol_a["beamc"]["qps"] / hol_a["beam"]["qps"]
    hb_bc_beam = hol_b["beamc"]["qps"] / hol_b["beam"]["qps"]

    # Win summary
    win_parts = [f"{RT_SHORT[rt]} {wins[rt]}/10" for rt in runtimes if wins[rt] > 0]
    win_str = " · ".join(win_parts)
    bc_beats_beam = sum(
        1 for sc, tkey, *_ in scenarios for ds in (cur_a, cur_b) if ds[(sc, "beamc")][tkey] > ds[(sc, "beam")][tkey]
    ) + sum(1 for hds in (hol_a, hol_b) if hds["beamc"]["qps"] > hds["beam"]["qps"])

    # RSS + boot strip
    rss_cells = []
    for rt in runtimes:
        rss_cells.append(
            f'<div class="mchip"><i class="dot" style="background:{RT_COLOR[rt]}"></i><b>{RT_SHORT[rt]}</b> '
            f'RSS <b>{rss_a[rt]:.1f}/{rss_b[rt]:.1f}</b> <span class="m">MB · {boot_a[rt]:.0f}ms</span></div>'
        )
    legend_html = "".join(
        f'<span class="lg-item"><i class="dot" style="background:{RT_COLOR[rt]}"></i>{RT_SHORT[rt]}</span>'
        for rt in runtimes
    )
    aio_sub = f" (aio {args.aio_sha})" if args.aio_sha else ""
    mchip_fs = "9.2px" if n_rt >= 7 else "10.0px"

    quiet_badge = f"{host_info['quiet_n']}/{host_info['total_n']} 轮静载（{host_info['bmin']}–{host_info['bmax']}% busy）"
    badge_bg = "#ECFDF5" if host_info["quiet_n"] >= 27 and total_errs == 0 and min_n == max_n else "#FEF3C7"
    badge_bd = "#6EE7B7" if host_info["quiet_n"] >= 27 and total_errs == 0 and min_n == max_n else "#FCD34D"
    badge_fg = "#065F46" if host_info["quiet_n"] >= 27 and total_errs == 0 and min_n == max_n else "#92400E"

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", "PingFang SC", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: {canvas_h}px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 14px; margin-bottom: 11px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 19.2px; font-weight: 800; }}
  .subtitle {{ font-size: 10.2px; color: #475569; margin-top: 3px; white-space: nowrap; }}
  .hdr-r {{ display: flex; flex-direction: column; align-items: flex-end; gap: 5px; flex-shrink: 0; }}
  .pill {{ background: {badge_bg}; border: 1px solid {badge_bd}; color: {badge_fg}; font-size: 10.8px; font-weight: 700; padding: 4px 10px; border-radius: 7px; white-space: nowrap; }}
  .legend {{ display: flex; gap: 11px; font-size: 11.2px; color: #334155; flex-wrap: nowrap; }}
  .lg-item {{ display: flex; align-items: center; gap: 4px; white-space: nowrap; }}
  .dot {{ width: 9.5px; height: 9.5px; border-radius: 3px; display: inline-block; flex-shrink: 0; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 11px; margin-bottom: 11px; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 11px; margin-bottom: 10px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 13px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .card-hl {{ background: #FFFFFF; border: 1.5px solid #FDBA74; border-radius: 10px; padding: 11px 13px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 12.6px; font-weight: 700; margin-bottom: 6px; }}
  .cu {{ font-size: 10.2px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 10.0px; font-weight: 600; color: #475569; margin-bottom: 4px; background: #F1F5F9; padding: 2.5px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 5px; margin-bottom: 4px; }}
  .rl {{ width: 58px; font-size: 10.2px; font-weight: 600; color: #334155; white-space: nowrap; flex-shrink: 0; }}
  .tr {{ flex: 1; height: 11.5px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 114px; font-size: 9.8px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
  .rv2 {{ width: 390px; font-size: 10.4px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
  .m {{ color: #64748B; font-size: 9.0px; }}
  .mstrip {{ display: grid; grid-template-columns: repeat({n_rt}, 1fr); gap: 6px; margin-bottom: 8px; }}
  .mchip {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 7px; padding: 5px 6px; font-size: {mchip_fs}; display: flex; align-items: center; justify-content: center; gap: 4px; white-space: nowrap; font-variant-numeric: tabular-nums; overflow: hidden; }}
  .footer {{ font-size: 10.6px; color: #475569; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench 每日全量实测（{args.date}）：{rt_word}双模式对比（{total_runs}/{denom_runs} 轮 · {total_errs} 错误）</h1>
      <div class="subtitle">OTP {host_info['otp_v']} BEAM · beamc {args.beamc_sha} · Go 1.24 · Pion {args.pion_sha}{aio_sub} · Node {host_info['node_v']} · Bun {host_info['bun_v']} · 压测机 {args.host}</div>
    </div>
    <div class="hdr-r">
      <div class="pill">静载审计：{quiet_badge} · {total_runs} 轮 {total_errs} 错误</div>
      <div class="legend">{legend_html}</div>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card-hl">
      <div class="ct">4b HoL (2M 突发) — normal（{RT_SHORT[ha_top]} {fmt_k(hol_a[ha_top]['qps'])} #1 · beamc {fmt_k(hol_a['beamc']['qps'])} / {ha_bc_beam:.2f}× BEAM · Fast P99 {fmt_ms(hol_a['beamc']['fast_p99_us'])}）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card-hl">
      <div class="ct">4b HoL (2M 突发) — oversub4c（{RT_SHORT[hb_top]} {fmt_k(hol_b[hb_top]['qps'])} #1 · beamc {fmt_k(hol_b['beamc']['qps'])} / {hb_bc_beam:.2f}× BEAM · Fast P99 {fmt_ms(hol_b['beamc']['fast_p99_us'])}）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="mstrip">{''.join(rss_cells)}</div>
  <div class="footer">
    <span>全场第一分布（10 格）：{win_str} · beamc 相对 OTP 29 BEAM {bc_beats_beam}/10 格领先。</span>
    <span>上方资源条为 5 场景均值集群 Peak RSS（常规/超订，MB）与常规冷启耗时（ms）；{round_lbl}交替轮换取中位数。</span>
  </div>
</body></html>"""
    render(html, Path(args.out_overview), 1480, canvas_h)


def make_delta(args, prev_a, prev_b, phol_a, phol_b, cur_a, cur_b, hol_a, hol_b, host_info, audit):
    items = DELTA_ITEMS
    delta_rts = audit["delta_rts"]
    tracked_rts = [rt for rt in ("beamc", "pion", "pion_aio") if rt in delta_rts]
    has_pa = audit["cur_has_pa"]
    pa_has_prev = has_pa and audit["pa_has_prev"]

    # Collect stats for beamc, pion (and pion_aio when present)
    stats = {rt: {"up": 0, "flat": 0, "down": 0, "regs": [], "gains": [], "base": 0} for rt in tracked_rts}

    def get_pair(sc, is_hol, regime):
        if is_hol:
            return (phol_a, hol_a) if regime == "normal" else (phol_b, hol_b)
        pa = {rt: prev_a[(sc, rt)] for rt in delta_rts if (sc, rt) in prev_a}
        ca = {rt: cur_a[(sc, rt)] for rt in delta_rts if (sc, rt) in cur_a}
        pb = {rt: prev_b[(sc, rt)] for rt in delta_rts if (sc, rt) in prev_b}
        cb = {rt: cur_b[(sc, rt)] for rt in delta_rts if (sc, rt) in cur_b}
        return (pa, ca) if regime == "normal" else (pb, cb)

    # First pass: compute max abs pct for nice scaling + summary stats
    all_pcts = []
    short_sc = {
        "kv_cluster": "KV",
        "pubsub_mesh": "PubSub",
        "raft_log": "Raft",
        "gateway_mesh": "4a GW",
        "gateway_mesh_hol": "4b HoL",
    }
    for sc, tk, pk, title, plbl, is_hol in items:
        for reg in ("normal", "oversub4c"):
            pds, cds = get_pair(sc, is_hol, reg)
            for rt in delta_rts:
                if rt not in pds:
                    if rt in stats:
                        stats[rt]["base"] += 1
                    continue
                pv, cv = pds[rt][tk], cds[rt][tk]
                pct = (cv - pv) / pv * 100.0
                all_pcts.append(abs(pct))
                if rt in stats:
                    tag = f"{'常规' if reg == 'normal' else '超订'}/{short_sc[sc]} {pct:+.1f}%"
                    if pct >= 3.0:
                        stats[rt]["up"] += 1
                        stats[rt]["gains"].append((pct, tag))
                    elif pct <= -3.0:
                        stats[rt]["down"] += 1
                        stats[rt]["regs"].append((pct, tag))
                    else:
                        stats[rt]["flat"] += 1

    scale = max(25.0, min(60.0, (max(all_pcts) if all_pcts else 25.0) * 1.12))

    cards = []
    for sc, tk, pk, title, plbl, is_hol in items:
        cols_html = []
        for reg, reg_lbl in (("normal", "normal（cpuset 0-15）"), ("oversub4c", "oversub4c（cpuset 0-3 + 4 burners）")):
            pds, cds = get_pair(sc, is_hol, reg)
            rows = []
            for rt in delta_rts:
                cv = cds[rt][tk]
                cp = cds[rt][pk]
                is_anchor = rt in ("beam", "go")
                rt_lbl = RT_SHORT[rt] + ("*" if is_anchor else "")
                row_cls = "drow anchor" if is_anchor else "drow"
                if rt not in pds:
                    # Day-1 baseline transition (e.g. 6 -> 7 runtimes)
                    c_go = cv / cds["go"][tk] if "go" in cds else 0.0
                    go_badge = f'<span class="gbadge" style="color:#4F46E5">vs Go {c_go:.2f}× (首日)</span>' if "go" in cds else '<span class="gbadge" style="color:#4F46E5">首日基线</span>'
                    rows.append(f"""
                      <div class="{row_cls}">
                        <div class="dlbl"><i class="dot" style="background:{RT_COLOR[rt]}"></i>{rt_lbl}</div>
                        <div class="dtrack">
                          <div class="zero"></div>
                          <div class="dbase">首日基线</div>
                        </div>
                        <div class="dpct" style="color:#4F46E5">基线</div>
                        <div class="dval"><b>{fmt_k(cv)}</b> <span class="m" style="color:#64748B">({fmt_ms(cp)})</span></div>
                        {go_badge}
                      </div>
                    """)
                    continue
                pv = pds[rt][tk]
                pp = pds[rt][pk]
                pct = (cv - pv) / pv * 100.0
                bar_w = min(50.0, abs(pct) / scale * 50.0)
                if pct >= 3.0:
                    bcol = "#059669" if not is_anchor else "#86EFAC"
                    tcol = "#047857" if not is_anchor else "#64748B"
                    left = 50.0
                elif pct <= -3.0:
                    bcol = "#DC2626" if not is_anchor else "#FCA5A5"
                    tcol = "#B91C1C" if not is_anchor else "#64748B"
                    left = 50.0 - bar_w
                else:
                    bcol = "#94A3B8"
                    tcol = "#475569"
                    left = 50.0 if pct >= 0 else 50.0 - bar_w

                p99_delta_col = "#047857" if cp < pp * 0.95 else ("#B91C1C" if cp > pp * 1.10 else "#64748B")
                if not is_anchor and "go" in pds and "go" in cds:
                    p_go = pv / pds["go"][tk]
                    c_go = cv / cds["go"][tk]
                    rel_go = (c_go / p_go - 1.0) * 100.0
                    rcol = "#047857" if rel_go >= 3.0 else ("#B91C1C" if rel_go <= -3.0 else "#475569")
                    go_badge = f'<span class="gbadge" style="color:{rcol}">vs Go {c_go:.2f}× ({rel_go:+.0f}%)</span>'
                else:
                    go_badge = '<span class="gbadge" style="color:#94A3B8">同机锚点</span>'
                rows.append(f"""
                  <div class="{row_cls}">
                    <div class="dlbl"><i class="dot" style="background:{RT_COLOR[rt]}"></i>{rt_lbl}</div>
                    <div class="dtrack">
                      <div class="zero"></div>
                      <div class="dbar" style="left:{left:.1f}%;width:{max(1.2, bar_w):.1f}%;background:{bcol}"></div>
                    </div>
                    <div class="dpct" style="color:{tcol}">{pct:+.1f}%</div>
                    <div class="dval">{fmt_k(pv)}→<b>{fmt_k(cv)}</b> <span class="m" style="color:{p99_delta_col}">({fmt_ms(pp)}→{fmt_ms(cp)})</span>{f' <span class="m">慢档·快档 {cds[rt]["fast_n"]}/{cds[rt]["n"]}</span>' if "fast_n" in cds[rt] else ''}</div>
                    {go_badge}
                  </div>
                """)
            cols_html.append(f"""
              <div class="reg-blk">
                <div class="sh">{reg_lbl} · 附 {plbl}</div>
                {''.join(rows)}
              </div>
            """)

        span_cls = "card span2" if is_hol else "card"
        sg_cls = "sg2" if is_hol else "sg1"
        cards.append(f"""
        <div class="{span_cls}">
          <div class="ct">{title}</div>
          <div class="{sg_cls}">{''.join(cols_html)}</div>
        </div>
        """)

    # Format footer highlights & regressions honestly (both absolute and vs-Go normalized)
    def fmt_list(lst, reverse=False, limit=6):
        if not lst:
            return "无"
        s = sorted(lst, key=lambda x: x[0], reverse=reverse)[:limit]
        return "、".join(tag for _, tag in s)

    bc_s, pi_s = stats["beamc"], stats["pion"]
    pill_parts = [
        f"beamc +{bc_s['up']}/{bc_s['flat']}/-{bc_s['down']}",
        f"Pion +{pi_s['up']}/{pi_s['flat']}/-{pi_s['down']}",
    ]
    if has_pa:
        pa_s = stats["pion_aio"]
        if pa_has_prev:
            pill_parts.append(f"Pion+aio +{pa_s['up']}/{pa_s['flat']}/-{pa_s['down']}")
        else:
            pill_parts.append("Pion+aio 首日基线")
    pill_txt = "绝对值 " + " · ".join(pill_parts) + "（±3%）"
    has_reg = any(stats[rt]["down"] > 0 for rt in tracked_rts)
    pill_bg = "#FEF2F2" if has_reg else "#ECFDF5"
    pill_bd = "#FCA5A5" if has_reg else "#6EE7B7"
    pill_fg = "#991B1B" if has_reg else "#065F46"
    if args.host_note:
        pill_txt = args.host_pill
        pill_bg, pill_bd, pill_fg = "#FFFBEB", "#FCD34D", "#92400E"

    quiet_note = f"{args.host} {host_info['quiet_n']}/{host_info['total_n']} 轮静载（{host_info['bmin']}–{host_info['bmax']}% busy）"
    aio_sub = ""
    if has_pa and not pa_has_prev:
        aio_sub = f" · aio {args.aio_sha}（首日）" if args.aio_sha else " · aio 首日"
    elif has_pa and pa_has_prev and args.aio_sha:
        aio_sub = f" · aio {args.prev_aio_sha} → {args.aio_sha}" if args.prev_aio_sha else f" · aio {args.aio_sha}"
    pa_footer = ""
    if has_pa:
        pa_s = stats["pion_aio"]
        if pa_has_prev:
            pa_footer = (
                f'<div class="frow">'
                f'<span><b>Pion+aio 绝对值 ≥+3%：</b>{fmt_list(pa_s["gains"], reverse=True, limit=6)}</span>'
                f'<span><b>Pion+aio 绝对值 ≤-3%：</b>{fmt_list(pa_s["regs"], reverse=False, limit=6)}</span>'
                f'</div>'
            )
        else:
            pa_footer = (
                '<div class="frow"><span><b>Pion+aio：</b>首日基线（前日数据不含 pion_aio，仅展示今日绝对值与 vs Go 比值）。</span></div>'
            )
    delta_h = 910 + max(0, len(delta_rts) - 4) * 95

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", "PingFang SC", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: {delta_h}px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 14px; margin-bottom: 11px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 18.8px; font-weight: 800; }}
  .subtitle {{ font-size: 10.0px; color: #475569; margin-top: 3px; white-space: nowrap; }}
  .pill {{ background: {pill_bg}; border: 1px solid {pill_bd}; color: {pill_fg}; font-size: 11.0px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; flex-shrink: 0; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); overflow: hidden; }}
  .span2 {{ grid-column: 1 / -1; border: 1.5px solid #FDBA74; }}
  .ct {{ font-size: 12.6px; font-weight: 700; margin-bottom: 7px; }}
  .sg1 {{ display: flex; flex-direction: column; gap: 8px; }}
  .sg2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
  .sh {{ font-size: 10.2px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 2px 7px; border-radius: 4px; }}
  .drow {{ display: flex; align-items: center; gap: 7px; margin-bottom: 4.5px; }}
  .drow.anchor {{ opacity: 0.80; }}
  .dlbl {{ width: 72px; font-size: 10.2px; font-weight: 700; color: #1E293B; display: flex; align-items: center; gap: 4px; white-space: nowrap; flex-shrink: 0; }}
  .dot {{ width: 8px; height: 8px; border-radius: 2px; display: inline-block; flex-shrink: 0; }}
  .dtrack {{ flex: 1; height: 11.5px; background: #F1F5F9; border-radius: 4px; position: relative; min-width: 100px; }}
  .zero {{ position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1.5px; background: #64748B; z-index: 2; }}
  .dbar {{ position: absolute; top: 1px; bottom: 1px; border-radius: 3px; }}
  .dbase {{ position: absolute; left: 50%; transform: translateX(-50%); top: -2px; bottom: -2px; padding: 0 8px; background: #EEF2FF; border: 1px dashed #818CF8; border-radius: 3px; font-size: 8.5px; line-height: 1; display: flex; align-items: center; justify-content: center; color: #4338CA; font-weight: 700; white-space: nowrap; z-index: 3; }}
  .dpct {{ width: 48px; font-size: 10.4px; font-weight: 800; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
  .dval {{ width: 204px; font-size: 9.8px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; color: #334155; flex-shrink: 0; }}
  .gbadge {{ width: 112px; font-size: 9.6px; font-weight: 700; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
  .m {{ font-size: 9.2px; }}
  .footer {{ margin-top: 10px; font-size: 10.4px; color: #475569; display: flex; flex-direction: column; gap: 4px; }}
  .frow {{ display: flex; justify-content: space-between; gap: 16px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench 逐日变化（{args.prev_label} → {args.date}）：全 10 格吞吐、P99 与相对 Go 锚点涨跌</h1>
      <div class="subtitle">beamc {args.prev_beamc_sha} → {args.beamc_sha} · Pion {args.prev_pion_sha} → {args.pion_sha}{aio_sub} · {quiet_note} · 标 * 为未改动同机锚点 · ±{scale:.0f}% 标尺</div>
    </div>
    <div class="pill">{pill_txt}</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <div class="frow">
      <span><b>beamc 绝对值 ≥+3%：</b>{fmt_list(bc_s['gains'], reverse=True, limit=6)}</span>
      <span><b>beamc 绝对值 ≤-3%：</b>{fmt_list(bc_s['regs'], reverse=False, limit=6)}</span>
    </div>
    <div class="frow">
      <span><b>Pion 绝对值 ≥+3%：</b>{fmt_list(pi_s['gains'], reverse=True, limit=6)}</span>
      <span><b>Pion 绝对值 ≤-3%：</b>{fmt_list(pi_s['regs'], reverse=False, limit=6)}</span>
    </div>
    {pa_footer}
    <div class="frow" style="color:#64748B;">
      <span>说明：右列「vs Go」为同轮未改动 Go 1.24 锚点归一化比值及相对变化，用以区分宿主机底噪波动与真实代码演进。</span>
    </div>
    {f'<div class="frow" style="color:#B45309;font-weight:700;"><span>注意：{args.host_note}</span></div>' if args.host_note else ''}
    <div class="frow" style="display:none;">
    </div>
  </div>
</body></html>"""
    render(html, Path(args.out_delta), 1480, delta_h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--host", required=True)
    ap.add_argument("--beamc-sha", required=True)
    ap.add_argument("--pion-sha", required=True)
    ap.add_argument("--aio-sha", default="")
    ap.add_argument("--prev-label", required=True)
    ap.add_argument("--prev-beamc-sha", required=True)
    ap.add_argument("--prev-pion-sha", required=True)
    ap.add_argument("--prev-aio-sha", default="")
    ap.add_argument("--cur-norm", required=True)
    ap.add_argument("--cur-norm-hol", required=True)
    ap.add_argument("--cur-over", required=True)
    ap.add_argument("--cur-over-hol", required=True)
    ap.add_argument("--prev-norm", required=True)
    ap.add_argument("--prev-norm-hol", required=True)
    ap.add_argument("--prev-over", required=True)
    ap.add_argument("--prev-over-hol", required=True)
    ap.add_argument("--host-log", required=True)
    ap.add_argument("--host-note", default="", help="shown prominently on the delta chart, e.g. when the bench host changed")
    ap.add_argument("--host-pill", default="换机日：绝对值含硬件差异，看 vs Go 列", help="badge text shown when --host-note is set")
    ap.add_argument("--out-overview", required=True)
    ap.add_argument("--out-delta", required=True)
    args = ap.parse_args()

    cur_a, ca_n, ca_e = load_med(Path(args.cur_norm), "normal", bimodal=True)
    hol_a, ha_n, ha_e = load_hol_med(Path(args.cur_norm_hol), "normal")
    cur_b, cb_n, cb_e = load_med(Path(args.cur_over), "oversub4c")
    hol_b, hb_n, hb_e = load_hol_med(Path(args.cur_over_hol), "oversub4c")

    prev_a, _, _ = load_med(Path(args.prev_norm), "normal", bimodal=True)
    phol_a, _, _ = load_hol_med(Path(args.prev_norm_hol), "normal")
    prev_b, _, _ = load_med(Path(args.prev_over), "oversub4c")
    phol_b, _, _ = load_hol_med(Path(args.prev_over_hol), "oversub4c")

    audit = validate_datasets(cur_a, cur_b, hol_a, hol_b, prev_a, prev_b, phol_a, phol_b, aio_sha=args.aio_sha)
    host_info = parse_host_log(Path(args.host_log))
    total_runs = ca_n + ha_n + cb_n + hb_n
    total_errs = ca_e + ha_e + cb_e + hb_e

    make_overview(args, cur_a, cur_b, hol_a, hol_b, host_info, total_runs, total_errs, audit)
    make_delta(args, prev_a, prev_b, phol_a, phol_b, cur_a, cur_b, hol_a, hol_b, host_info, audit)
    print(f"Generated {args.out_overview} and {args.out_delta} (runs={total_runs}, errs={total_errs}, rounds={audit['min_n']}-{audit['max_n']}, quiet={host_info['quiet_n']}/{host_info['total_n']})")


if __name__ == "__main__":
    main()
