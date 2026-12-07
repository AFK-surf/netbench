#!/usr/bin/env python3
"""
Generate Official V13 benchmark PNG charts (beamc @ 4e1ec447: Stage 16 #601 + Stage 17 #609 + inline-const-tuple-eq #604/#610):
  - 27_v13_stage16_17_vs_v11_v12_delta.png : beamc evolution V10 (ba455147) -> V11/V12 (c100d3b0) -> V13 (4e1ec447) across all 10 cells
  - 28_v13_6rt_dual_regime_overview.png    : Full 6-runtime Official V13 dual-regime overview on pvg-office-2 (180 runs, 0 errors)
using pure HTML/CSS + headless Chromium at 2x DPR.
"""
import json
import os
import statistics
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "docs" / "raw"
CHARTS = ROOT / "docs" / "charts"
CHARTS.mkdir(parents=True, exist_ok=True)

RUNTIMES = ["beam", "beamc", "go", "pion", "node", "bun"]
RT_SHORT = {
    "beam": "BEAM",
    "beamc": "beamc",
    "go": "Go 1.24",
    "pion": "Pion",
    "node": "Node 24",
    "bun": "Bun 1.4",
}
RT_COLOR = {
    "beam": "#7C3AED",
    "beamc": "#EA580C",
    "go": "#0284C7",
    "pion": "#059669",
    "node": "#65A30D",
    "bun": "#DB2777",
}


def load_med(path: Path):
    by = defaultdict(list)
    for line in open(path):
        line = line.strip()
        if line:
            r = json.loads(line)
            by[(r["scenario"], r["runtime"])].append(r)
    med = {}
    for k, rows in by.items():
        agg = {}
        keys = {kk for r in rows for kk, vv in r.items() if isinstance(vv, (int, float)) and not isinstance(vv, bool)}
        for kk in keys:
            vals = [r[kk] for r in rows if kk in r]
            agg[kk] = statistics.median(vals)
            agg[kk + "_min"] = min(vals)
            agg[kk + "_max"] = max(vals)
        med[k] = agg
    return med


def load_hol_med(path: Path):
    by = defaultdict(list)
    for line in open(path):
        line = line.strip()
        if line:
            r = json.loads(line)
            by[r["runtime"]].append(r)
    med = {}
    for rt, rows in by.items():
        agg = {}
        keys = {kk for r in rows for kk, vv in r.items() if isinstance(vv, (int, float)) and not isinstance(vv, bool)}
        for kk in keys:
            vals = [r[kk] for r in rows if kk in r]
            agg[kk] = statistics.median(vals)
            agg[kk + "_min"] = min(vals)
            agg[kk + "_max"] = max(vals)
        med[rt] = agg
    return med


def render(html: str, out_png: Path, w: int, h: int):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as tf:
        tf.write(html)
        tmp = tf.name
    try:
        subprocess.run(
            [
                "chromium",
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


def make_delta_chart(v10a, v10b, v12a, v12b, v13a, v13b, h10a, h10b, h12a, h12b, h13a, h13b):
    items = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（常规现双峰 51.0k/56.3k/127.1k 待查；超订 0.89x Go 稳步提升）", "P99", False),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Pub/Sub（常规跃升至 1.49x BEAM / 0.85x Go；超订 499k 略跌 17% 但 P99 降至 24.3ms）", "跨节点 P99", False),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft 日志（常规首平 Go [1.00x] 且 P99.9 6.6ms 胜 Go 3.4x；超订 1.75x BEAM / 0.92x Go）", "P99", False),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载网关（常规逼近 Go 至 0.96x [r2 达 101.8k]；超订 1.05x 持续压制 Go，P99 14.6ms）", "快路径 P99", False),
        ("gateway_mesh_hol", "qps", "fast_p99_us", "4b. 2M 突发 HoL（常规 38.9k / Fast P99 9.16ms 刷新历史纪录 #1；超订 Fast P99 25.6ms 全场最低）", "快路径 P99", True),
    ]

    cards = []
    for sc, tk, pk, title, plbl, is_hol in items:
        def pick(ds_a, ds_b, hol_a, hol_b):
            if is_hol:
                return hol_a, hol_b
            return {rt: ds_a[(sc, rt)] for rt in ("beam", "beamc", "go", "pion")}, {rt: ds_b[(sc, rt)] for rt in ("beam", "beamc", "go", "pion")}

        d10a, d10b = pick(v10a, v10b, h10a, h10b)
        d12a, d12b = pick(v12a, v12b, h12a, h12b)
        d13a, d13b = pick(v13a, v13b, h13a, h13b)

        rows_specs = [
            ("V10 常规 (ba455147)", d10a, "#CBD5E1", False),
            ("V12 常规 (c100d3b0)", d12a, "#94A3B8", False),
            ("V13 常规 (4e1ec447)", d13a, "#EA580C", True),
            ("V10 超订 (ba455147)", d10b, "#E2E8F0", False),
            ("V12 超订 (c100d3b0)", d12b, "#94A3B8", False),
            ("V13 超订 (4e1ec447)", d13b, "#C2410C", True),
        ]
        r_beam = [ds["beamc"][tk] / ds["beam"][tk] for _, ds, _, _ in rows_specs]
        r_go = [ds["beamc"][tk] / ds["go"][tk] for _, ds, _, _ in rows_specs]
        s_beam = max(2.2, max(r_beam) * 1.10)
        s_go = max(1.30, max(r_go) * 1.12)
        ref_b = 1.0 / s_beam * 100.0
        ref_g = 1.0 / s_go * 100.0

        rb_html, rg_html = [], []
        for idx, (lbl, ds, col, hi) in enumerate(rows_specs):
            rb, rg = r_beam[idx], r_go[idx]
            tp = ds["beamc"][tk]
            p99 = ds["beamc"][pk] / 1000.0
            sep = "margin-top:5px;padding-top:5px;border-top:1px dashed #E2E8F0;" if idx == 3 else ""
            st = "font-weight:700;color:#0F172A;" if hi else "font-weight:500;color:#64748B;"
            cb = "#047857" if rb >= 1.0 else "#B91C1C"
            cg = "#047857" if rg >= 1.0 else ("#D97706" if rg >= 0.85 else "#64748B")
            rb_html.append(f"""
              <div class="bar-row" style="{sep}">
                <div class="lbl" style="{st}">{lbl}</div>
                <div class="track"><div class="ref" style="left:{ref_b:.1f}%"></div><div class="bar" style="width:{min(100,rb/s_beam*100):.1f}%;background:{col}"></div></div>
                <div class="val"><span style="color:{cb};font-weight:700">{rb:.2f}×</span> <span class="sub">({fmt_k(tp)})</span></div>
              </div>
            """)
            rg_html.append(f"""
              <div class="bar-row" style="{sep}">
                <div class="lbl" style="{st}">{lbl}</div>
                <div class="track"><div class="ref" style="left:{ref_g:.1f}%"></div><div class="bar" style="width:{min(100,rg/s_go*100):.1f}%;background:{col}"></div></div>
                <div class="val"><span style="color:{cg};font-weight:700">{rg:.2f}×</span> <span class="sub">({p99:.1f}ms)</span></div>
              </div>
            """)

        span_cls = "card span2" if is_hol else "card"
        cards.append(f"""
        <div class="{span_cls}">
          <div class="ct">{title}</div>
          <div class="sg">
            <div>
              <div class="sh">beamc 吞吐倍数 vs OTP 29 BEAM（虚线 = 1.00×）</div>
              {''.join(rb_html)}
            </div>
            <div>
              <div class="sh">beamc 吞吐倍数 vs Go 1.24（附 {plbl}，虚线 = 1.00×）</div>
              {''.join(rg_html)}
            </div>
          </div>
        </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: 795px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 11px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 19px; font-weight: 800; }}
  .subtitle {{ font-size: 11.5px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #FFF7ED; border: 1px solid #FDBA74; color: #9A3412; font-size: 11.4px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .span2 {{ grid-column: 1 / -1; border: 1.5px solid #FDBA74; }}
  .ct {{ font-size: 12.5px; font-weight: 700; margin-bottom: 7px; }}
  .sg {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .sh {{ font-size: 10.5px; font-weight: 600; color: #64748B; margin-bottom: 5px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }}
  .lbl {{ width: 124px; font-size: 10.2px; white-space: nowrap; }}
  .track {{ flex: 1; height: 11.5px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 104px; font-size: 10.2px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 9.2px; }}
  .footer {{ margin-top: 9px; font-size: 10.6px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/beamc Stage 16 + Stage 17 实测演进（V10 ba455147 → V12 c100d3b0 → V13 4e1ec447）</h1>
      <div class="subtitle">PR #601（ordered_set 单分配 / 内联 PortMonitors）+ PR #609（young-heap 滞回 / yield_phase 限流 / SeqCst / PACKED 6144）+ #604/#610 · 同机 pvg-office-2 180 轮零错误</div>
    </div>
    <div class="pill">4b HoL Fast P99 9.16ms 破纪录 · 4/10 项平或胜 Go · 10/10 RSS 低于 89 MB</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>确认增益：常规 Pub/Sub 1.22→1.49x BEAM / 0.77→0.85x Go；常规 Raft 0.76→1.00x Go；常规 4a 0.82→0.96x Go；常规 4b Fast P99 15.1→9.16ms（-39%）；超订 KV 0.87→0.89x Go、4a 1.03→1.05x Go。</span>
    <span>诚实回退（待排查）：1) 常规 KV 现双峰（r1/r2 51–56k vs r3 127.1k，中位 0.71x BEAM）；2) 超订 Pub/Sub 603k→499k（0.86x BEAM，-17%，但远端 P99 改善至 24.3ms）。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "27_v13_stage16_17_vs_v11_v12_delta.png", 1480, 795)


def make_6rt_overview(v13a, v13b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v13a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v13b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v13a[(sc, rt)][tkey], v13a[(sc, rt)][pkey] / 1000.0
            tb, pb = v13b[(sc, rt)][tkey], v13b[(sc, rt)][pkey] / 1000.0
            ra.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{ta/mx_a*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
                <div class="rv"><b>{fmt_k(ta)}</b> <span class="m">· {pa:.1f}ms</span></div>
              </div>
            """)
            rb.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{tb/mx_b*100:.1f}%;background:{RT_COLOR[rt]};opacity:0.86"></div></div>
                <div class="rv"><b>{fmt_k(tb)}</b> <span class="m">· {pb:.1f}ms</span></div>
              </div>
            """)
        top_cards.append(f"""
        <div class="card">
          <div class="ct">{title} <span class="cu">({unit} · {plbl})</span></div>
          <div class="sec-lbl">V13a normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V13b oversub4c（cpuset 0-3, burners=4）</div>
          {''.join(rb)}
        </div>
        """)

    def hol_block(hds):
        mx = max(hds[rt]["qps"] for rt in RUNTIMES)
        out = []
        for rt in RUNTIMES:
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

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: 735px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 12px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 19.5px; font-weight: 800; }}
  .subtitle {{ font-size: 11.8px; color: #475569; margin-top: 3px; }}
  .legend {{ display: flex; gap: 11px; font-size: 11.5px; color: #334155; flex-wrap: nowrap; }}
  .lg-item {{ display: flex; align-items: center; gap: 4px; white-space: nowrap; }}
  .dot {{ width: 10px; height: 10px; border-radius: 3px; display: inline-block; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 11px; margin-bottom: 12px; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 13px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .card-hl {{ background: #FFFFFF; border: 1.5px solid #FDBA74; border-radius: 10px; padding: 11px 13px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 13.0px; font-weight: 700; margin-bottom: 6px; }}
  .cu {{ font-size: 10.2px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 10.2px; font-weight: 600; color: #475569; margin-bottom: 4px; background: #F1F5F9; padding: 2.5px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 5px; margin-bottom: 4px; }}
  .rl {{ width: 52px; font-size: 10.6px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 11.5px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 112px; font-size: 10.2px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 388px; font-size: 10.6px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 9.6px; }}
  .footer {{ margin-top: 9px; font-size: 10.8px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench Official V13：六运行时双模式全量对比（beamc @ 4e1ec447，180 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc 4e1ec447 (Stage 16+17) · Go 1.24.4 · Pion e5eaa5e0 · Node.js v24.22.1 · Bun 1.4.5 · pvg-office-2 3 轮中位数（27/30 轮 cpu_busy 3–28%）</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#7C3AED"></i>BEAM</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i>beamc</span>
      <span class="lg-item"><i class="dot" style="background:#0284C7"></i>Go 1.24</span>
      <span class="lg-item"><i class="dot" style="background:#059669"></i>Pion</span>
      <span class="lg-item"><i class="dot" style="background:#65A30D"></i>Node 24</span>
      <span class="lg-item"><i class="dot" style="background:#DB2777"></i>Bun 1.4</span>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card-hl">
      <div class="ct">4b HoL — V13a normal（beamc 38.9k &amp; Fast P50/P99/P99.9 1.0/9.2/14.7ms 全场第一，2.51× BEAM / 1.13× Go）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card-hl">
      <div class="ct">4b HoL — V13b oversub4c（beamc Fast P50/P99/P99.9 8.3/25.6/28.3ms 全场最低，2.06× BEAM / 1.06× Go；Pion 吞吐 11.4k）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>全场第一分布（10 项）：Pion 7/10 · Go 2/10（双模式 Pub/Sub）· beamc 1/10（常规 4b HoL，且超订 4b Fast P99 最低、8/10 胜 BEAM、4/10 平或胜 Go）。</span>
    <span>5 场景均值 RSS（常规/超订）：Pion 13.3/15.5 · Go 61.6/69.2 · beamc 68.6/70.2（全项低于 89 MB）· BEAM 170.7/170.2 · Bun 199.2/193.8 · Node 303.8/309.4 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "28_v13_6rt_dual_regime_overview.png", 1480, 735)


def main():
    v10a = load_med(RAW / "results_full_v10_norm_pvg2_ba455147.jsonl")
    v10b = load_med(RAW / "results_full_v10_oversub_pvg2_ba455147.jsonl")
    h10a = load_hol_med(RAW / "results_gw_hol_v10_norm_pvg2_ba455147.jsonl")
    h10b = load_hol_med(RAW / "results_gw_hol_v10_oversub_pvg2_ba455147.jsonl")

    v12a = load_med(RAW / "results_full_v12_norm_pvg2_6rt.jsonl")
    v12b = load_med(RAW / "results_full_v12_oversub_pvg2_6rt.jsonl")
    h12a = load_hol_med(RAW / "results_gw_hol_v12_norm_pvg2_6rt.jsonl")
    h12b = load_hol_med(RAW / "results_gw_hol_v12_oversub_pvg2_6rt.jsonl")

    v13a = load_med(RAW / "results_full_v13_norm_pvg2_4e1ec447.jsonl")
    v13b = load_med(RAW / "results_full_v13_oversub_pvg2_4e1ec447.jsonl")
    h13a = load_hol_med(RAW / "results_gw_hol_v13_norm_pvg2_4e1ec447.jsonl")
    h13b = load_hol_med(RAW / "results_gw_hol_v13_oversub_pvg2_4e1ec447.jsonl")

    make_delta_chart(v10a, v10b, v12a, v12b, v13a, v13b, h10a, h10b, h12a, h12b, h13a, h13b)
    make_6rt_overview(v13a, v13b, h13a, h13b)
    print("Generated 27_v13_stage16_17_vs_v11_v12_delta.png and 28_v13_6rt_dual_regime_overview.png")


if __name__ == "__main__":
    main()
