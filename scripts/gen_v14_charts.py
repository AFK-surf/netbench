#!/usr/bin/env python3
"""
Generate Official V14 benchmark PNG charts (beamc @ 88e0c68c: #619 + #626 InlineSlabPool + #630 Stage 20A + #632/#639/#641/#645 + #644/#647 Stage 20B):
  - 29_v14_stage20_vs_v12_v13_delta.png : beamc evolution V12 (c100d3b0) -> V13 (4e1ec447) -> V14 (88e0c68c) across all 10 cells
  - 30_v14_6rt_dual_regime_overview.png : Full 6-runtime Official V14 dual-regime overview on 30/30 quiet pvg-office-2 (180 runs, 0 errors)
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


def make_delta_chart(v12a, v12b, v13a, v13b, v14a, v14b, h12a, h12b, h13a, h13b, h14a, h14b):
    items = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（门禁通过！双峰根除 111.6–123.5k [+119% vs V13 / +47% vs V12]，P99 7.2ms）", "P99", False),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Pub/Sub（超订反弹 +31.2% 创新高 655k；常规 1.45M 降 15.4% 且 P99 升至 79ms 触发门禁预警）", "跨节点 P99", False),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft 日志（常规暴涨 +54% 至 132.6k，P99 1.23ms 全场第一；超订 44.4k [0.95x Go]）", "P99", False),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载网关（常规 1.86x BEAM，P99.9 减半至 7.4ms；超订 28.6k / P99 11.8ms 胜 Go）", "快路径 P99", False),
        ("gateway_mesh_hol", "qps", "fast_p99_us", "4b. 2M 突发 HoL（常规 40.4k / Fast P99 2.76ms 刷新历史纪录 #1 [胜 Go 5.5x]；超订反弹 +20.7% 至 12.1k）", "快路径 P99", True),
    ]

    cards = []
    for sc, tk, pk, title, plbl, is_hol in items:
        def pick(ds_a, ds_b, hol_a, hol_b):
            if is_hol:
                return hol_a, hol_b
            return {rt: ds_a[(sc, rt)] for rt in ("beam", "beamc", "go", "pion")}, {rt: ds_b[(sc, rt)] for rt in ("beam", "beamc", "go", "pion")}

        d12a, d12b = pick(v12a, v12b, h12a, h12b)
        d13a, d13b = pick(v13a, v13b, h13a, h13b)
        d14a, d14b = pick(v14a, v14b, h14a, h14b)

        rows_specs = [
            ("V12 常规 (c100d3b0)", d12a, "#CBD5E1", False),
            ("V13 常规 (4e1ec447)", d13a, "#94A3B8", False),
            ("V14 常规 (88e0c68c)", d14a, "#EA580C", True),
            ("V12 超订 (c100d3b0)", d12b, "#E2E8F0", False),
            ("V13 超订 (4e1ec447)", d13b, "#94A3B8", False),
            ("V14 超订 (88e0c68c)", d14b, "#C2410C", True),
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
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: 798px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 11px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 18.8px; font-weight: 800; }}
  .subtitle {{ font-size: 11.4px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #ECFDF5; border: 1px solid #6EE7B7; color: #065F46; font-size: 11.2px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .span2 {{ grid-column: 1 / -1; border: 1.5px solid #FDBA74; }}
  .ct {{ font-size: 12.2px; font-weight: 700; margin-bottom: 7px; }}
  .sg {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .sh {{ font-size: 10.5px; font-weight: 600; color: #64748B; margin-bottom: 5px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }}
  .lbl {{ width: 124px; font-size: 10.2px; white-space: nowrap; }}
  .track {{ flex: 1; height: 11.5px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 104px; font-size: 10.2px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 9.2px; }}
  .footer {{ margin-top: 9px; font-size: 10.5px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/beamc Stage 18B–20B 实测演进（V12 c100d3b0 → V13 4e1ec447 → V14 88e0c68c）</h1>
      <div class="subtitle">#626 InlineSlabPool + #630 Stage 20A 去锁 poll(0) + #632/#639/#641/#645 + #644/#647 Stage 20B dirty.rs 无锁直递 · 独占静载 pvg-office-2 30/30 轮 0–29% busy</div>
    </div>
    <div class="pill">门禁 1 全过：KV +119% / 超订 PubSub +31% · 门禁 2 RSS 全项小于 93 MB · 4b P99 2.76ms</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>核心突破：常规 KV 根除双峰至 123.5k（+119%）；常规 Raft 132.6k / P99 1.23ms #1；常规 4b HoL 40.4k / Fast P99 2.76ms（胜 Go 5.5×）；超订 Pub/Sub 655k 创新高；超订 4b 12.1k（+21%）；ELF 瘦身 528 KB。</span>
    <span>#626 门禁诚实触发项（≥3% vs V13）：1) 常规 Pub/Sub 1.71M→1.45M（-15.4%，r2 远端 P99 升至 79ms，建议定向二分）；2) 超订 Raft 46.6k→44.4k（-4.7% 绝对，但同期 Go -7.1%，beamc/Go 反升 0.92→0.95×）。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "29_v14_stage20_vs_v12_v13_delta.png", 1480, 798)


def make_6rt_overview(v14a, v14b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v14a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v14b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v14a[(sc, rt)][tkey], v14a[(sc, rt)][pkey] / 1000.0
            tb, pb = v14b[(sc, rt)][tkey], v14b[(sc, rt)][pkey] / 1000.0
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
          <div class="sec-lbl">V14a normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V14b oversub4c（cpuset 0-3, burners=4）</div>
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
  .ct {{ font-size: 12.8px; font-weight: 700; margin-bottom: 6px; }}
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
      <h1>AFK-surf/netbench Official V14：六运行时双模式全量对比（beamc @ 88e0c68c，180 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc 88e0c68c (Stage 18B–20B) · Go 1.24.4 · Pion e5eaa5e0 · Node.js v24.22.1 · Bun 1.4.5 · 独占 pvg-office-2 30/30 轮静载（0–29% busy）</div>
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
      <div class="ct">4b HoL — V14a normal（beamc 40.4k &amp; Fast P50/P99/P99.9 0.6/2.8/3.5ms 破纪录 #1，2.94× BEAM / 1.09× Go）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card-hl">
      <div class="ct">4b HoL — V14b oversub4c（beamc Fast P50/P99/P99.9 3.7/23.7/29.5ms 全场最低，1.67× BEAM / 1.02× Go；Pion 12.8k）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>全场第一分布（10 项）：Pion 6/10 · Go 3/10（双模式 Pub/Sub、常规 Raft）· beamc 1/10（常规 4b HoL，且 9/10 胜 BEAM、双模式 4b Fast P99 &amp; 常规 Raft P99 均为全场最低）。</span>
    <span>5 场景均值 RSS（常规/超订）：Pion 13.4/15.3 · Go 64.5/71.2 · beamc 69.9/70.5（超订低于 Go）· BEAM 171.1/172.7 · Bun 201.3/198.6 · Node 295.7/304.9 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "30_v14_6rt_dual_regime_overview.png", 1480, 735)


def main():
    v12a = load_med(RAW / "results_full_v12_norm_pvg2_6rt.jsonl")
    v12b = load_med(RAW / "results_full_v12_oversub_pvg2_6rt.jsonl")
    h12a = load_hol_med(RAW / "results_gw_hol_v12_norm_pvg2_6rt.jsonl")
    h12b = load_hol_med(RAW / "results_gw_hol_v12_oversub_pvg2_6rt.jsonl")

    v13a = load_med(RAW / "results_full_v13_norm_pvg2_4e1ec447.jsonl")
    v13b = load_med(RAW / "results_full_v13_oversub_pvg2_4e1ec447.jsonl")
    h13a = load_hol_med(RAW / "results_gw_hol_v13_norm_pvg2_4e1ec447.jsonl")
    h13b = load_hol_med(RAW / "results_gw_hol_v13_oversub_pvg2_4e1ec447.jsonl")

    v14a = load_med(RAW / "results_full_v14_norm_pvg2_88e0c68c.jsonl")
    v14b = load_med(RAW / "results_full_v14_oversub_pvg2_88e0c68c.jsonl")
    h14a = load_hol_med(RAW / "results_gw_hol_v14_norm_pvg2_88e0c68c.jsonl")
    h14b = load_hol_med(RAW / "results_gw_hol_v14_oversub_pvg2_88e0c68c.jsonl")

    make_delta_chart(v12a, v12b, v13a, v13b, v14a, v14b, h12a, h12b, h13a, h13b, h14a, h14b)
    make_6rt_overview(v14a, v14b, h14a, h14b)
    print("Generated 29_v14_stage20_vs_v12_v13_delta.png and 30_v14_6rt_dual_regime_overview.png")


if __name__ == "__main__":
    main()
