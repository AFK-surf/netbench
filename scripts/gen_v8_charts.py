#!/usr/bin/env python3
"""
Generate V8 comparison PNG charts:
  - 17_v8_beamc_stage8910_delta.png  : Wave 3D-63 Stage 8+9+10 + #577 (beamc fe46a611) vs V4/V6/V7 across normal + oversub4c + 4b HoL
  - 18_v8_dual_regime_overview.png   : Full 4-runtime V8 comparison on pvg-office-2 (normal 60r + oversub4c 60r = 120r, 0 errors)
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

RUNTIMES = ["beam", "beamc", "go", "pion"]
RT_SHORT = {"beam": "BEAM", "beamc": "beamc", "go": "Go 1.24", "pion": "Pion"}
RT_COLOR = {"beam": "#7C3AED", "beamc": "#EA580C", "go": "#0284C7", "pion": "#059669"}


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


def make_stage8910_chart(v4, v6a, v7a, v8a, v5b, v6b, v7b, v8b, hol_v7a, hol_v8a, hol_v7b, hol_v8b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（4 节点）", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Mesh Pub/Sub（3 节点）", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft Quorum 日志（3 节点）", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载微服务网关（4 节点）", "快路径 P99"),
    ]

    series = [
        ("V4 常规 (38ea)", v4, "#CBD5E1", False),
        ("V6a 常规 (eb1c)", v6a, "#FDE68A", False),
        ("V7a 常规 (5cad)", v7a, "#FB923C", False),
        ("V8a 常规 (fe46)", v8a, "#EA580C", True),
        ("V6b 4核超订", v6b, "#BFDBFE", False),
        ("V7b 4核超订", v7b, "#60A5FA", False),
        ("V8b 4核超订", v8b, "#1D4ED8", True),
    ]

    cards = []
    for sc, tkey, pkey, title, plbl in scenarios:
        r_beam = [ds[(sc, "beamc")][tkey] / ds[(sc, "beam")][tkey] for _, ds, _, _ in series]
        r_go = [ds[(sc, "beamc")][tkey] / ds[(sc, "go")][tkey] for _, ds, _, _ in series]
        s_beam = max(2.1, max(r_beam) * 1.12)
        s_go = max(1.18, max(r_go) * 1.15)
        ref_beam = 1.0 / s_beam * 100.0
        ref_go = 1.0 / s_go * 100.0

        rows_b, rows_g = [], []
        for idx, (lbl, ds, col, hi) in enumerate(series):
            rb = r_beam[idx]
            rg = r_go[idx]
            tp = ds[(sc, "beamc")][tkey]
            p99 = ds[(sc, "beamc")][pkey] / 1000.0
            sep = "margin-top:6px;padding-top:6px;border-top:1px dashed #E2E8F0;" if idx == 4 else ""
            st = "font-weight:700;color:#0F172A;" if hi else "font-weight:500;color:#475569;"
            cb = "#15803D" if rb >= 1.0 else "#B91C1C"
            cg = "#15803D" if rg >= 0.95 else ("#D97706" if rg >= 0.70 else "#64748B")

            rows_b.append(f"""
              <div class="bar-row" style="{sep}">
                <div class="lbl" style="{st}">{lbl}</div>
                <div class="track"><div class="ref" style="left:{ref_beam:.1f}%"></div><div class="bar" style="width:{min(100,rb/s_beam*100):.1f}%;background:{col}"></div></div>
                <div class="val"><span style="color:{cb};font-weight:700">{rb:.2f}×</span> <span class="sub">({fmt_k(tp)})</span></div>
              </div>
            """)
            rows_g.append(f"""
              <div class="bar-row" style="{sep}">
                <div class="lbl" style="{st}">{lbl}</div>
                <div class="track"><div class="ref" style="left:{ref_go:.1f}%"></div><div class="bar" style="width:{min(100,rg/s_go*100):.1f}%;background:{col}"></div></div>
                <div class="val"><span style="color:{cg};font-weight:700">{rg:.2f}×</span> <span class="sub">({p99:.1f}ms)</span></div>
              </div>
            """)

        cards.append(f"""
        <div class="card">
          <div class="ct">{title}</div>
          <div class="sg">
            <div>
              <div class="sh">吞吐倍数 vs OTP 29 BEAM（虚线 = 1.00×）</div>
              {''.join(rows_b)}
            </div>
            <div>
              <div class="sh">吞吐倍数 vs Go 1.24（附 {plbl}，虚线 = 1.00×）</div>
              {''.join(rows_g)}
            </div>
          </div>
        </div>
        """)

    # Compact 4b HoL banner showing V7 -> V8 PR #577 + d2a4486 leap
    def hol_stat(h7, h8, tag):
        b7_beam = h7["beamc"]["qps"] / h7["beam"]["qps"]
        b8_beam = h8["beamc"]["qps"] / h8["beam"]["qps"]
        b7_go = h7["beamc"]["qps"] / h7["go"]["qps"]
        b8_go = h8["beamc"]["qps"] / h8["go"]["qps"]
        hp7 = h7["beamc"]["heavy_p99_us"] / 1000.0
        hp8 = h8["beamc"]["heavy_p99_us"] / 1000.0
        fp8 = h8["beamc"]["fast_p99_us"] / 1000.0
        return (
            f"<div class='hol-item'>"
            f"<span class='hol-tag'>{tag}</span>"
            f"<span>QPS <b>{fmt_k(h7['beamc']['qps'])} → {fmt_k(h8['beamc']['qps'])}</b> "
            f"(<b style='color:#15803D'>{b7_beam:.2f}× → {b8_beam:.2f}× BEAM</b> · "
            f"<b style='color:#15803D'>{b7_go:.2f}× → {b8_go:.2f}× Go</b>，全场第一)</span>"
            f"<span>重路径 P99 <b style='color:#EA580C'>{hp7:.1f} → {hp8:.1f}ms</b> ({(hp8/hp7-1)*100:.0f}%) · 快路径 P99 <b>{fp8:.1f}ms</b> 第一</span>"
            f"</div>"
        )

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 20px 24px; width: 1440px; height: 790px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 12px; border-bottom: 2px solid #E2E8F0; padding-bottom: 9px; }}
  h1 {{ font-size: 19.5px; font-weight: 800; }}
  .subtitle {{ font-size: 12px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #FFF7ED; border: 1px solid #FDBA74; color: #9A3412; font-size: 11.5px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 11px; padding: 12px 15px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14px; font-weight: 700; margin-bottom: 8px; }}
  .sg {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .sh {{ font-size: 10.5px; font-weight: 600; color: #64748B; margin-bottom: 6px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 4.5px; }}
  .lbl {{ width: 96px; font-size: 10.5px; white-space: nowrap; }}
  .track {{ flex: 1; height: 12px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 100px; font-size: 10.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 9.5px; }}
  .hol-box {{ margin-top: 12px; background: #FFFFFF; border: 1.5px solid #FDBA74; border-radius: 11px; padding: 10px 15px; }}
  .hol-title {{ font-size: 13px; font-weight: 700; color: #9A3412; margin-bottom: 6px; }}
  .hol-item {{ display: flex; justify-content: space-between; align-items: center; font-size: 11.5px; padding: 3px 0; gap: 12px; font-variant-numeric: tabular-nums; }}
  .hol-tag {{ background: #FEF3C7; color: #92400E; font-weight: 700; padding: 2px 8px; border-radius: 5px; font-size: 11px; min-width: 112px; text-align: center; }}
  .footer {{ margin-top: 10px; font-size: 11px; color: #64748B; display: flex; justify-content: space-between; gap: 16px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V8：beamc Stage 8/9/10 + PR #577 (fe46a611) 演进对比（V4 → V6 → V7 → V8）</h1>
      <div class="subtitle">MsgBatch 共享 HeapFrag + PortTable 原子 SSOT + poll_blocking 修复 + I64 循环拆箱 + netbench d2a4486 预计算校验 · pvg-office-2 120 轮零错误</div>
    </div>
    <div class="pill">ELF 18.36 MB (-137 KB) · 均值 RSS 66.4 / 67.4 MB · 3/10 胜 Go</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="hol-box">
    <div class="hol-title">4b. 2M 迭代 HoL 抢占隔离 — V7 → V8 跨越（PR #577 I64 拆箱 + d2a4486 预计算，双模式登顶 4 运行时总第一）</div>
    {hol_stat(hol_v7a, hol_v8a, "V8a normal")}
    {hol_stat(hol_v7b, hol_v8b, "V8b oversub4c")}
  </div>
  <div class="footer">
    <span>核心突破：常规 5 场景全线抬升（Raft 1.05× 首胜 Go、KV 双峰彻底治愈 1.07×→1.43× BEAM、Pub/Sub 0.88× Go）；超订 Pub/Sub 四连升至 0.89× BEAM。</span>
    <span>诚实短板：超订 KV 中位数 0.98× BEAM（r1 遇宿主机突发抖动 8.9k，干净 r3 为 1.39×）；超订 Pub/Sub 仍距 BEAM 差 11%，超订 Raft 1.35× BEAM 较 V7 回落。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "17_v8_beamc_stage8910_delta.png", 1440, 790)


def make_dual_overview_chart(v8a, v8b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v8a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v8b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v8a[(sc, rt)][tkey], v8a[(sc, rt)][pkey] / 1000.0
            tb, pb = v8b[(sc, rt)][tkey], v8b[(sc, rt)][pkey] / 1000.0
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
                <div class="tr"><div class="b" style="width:{tb/mx_b*100:.1f}%;background:{RT_COLOR[rt]};opacity:0.85"></div></div>
                <div class="rv"><b>{fmt_k(tb)}</b> <span class="m">· {pb:.1f}ms</span></div>
              </div>
            """)
        top_cards.append(f"""
        <div class="card">
          <div class="ct">{title} <span class="cu">({unit} · {plbl})</span></div>
          <div class="sec-lbl">V8a normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V8b oversub4c（cpuset 0-3, burners=4）</div>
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
    background: #F8FAFC; color: #0F172A; padding: 20px 24px; width: 1440px; height: 632px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 13px; border-bottom: 2px solid #E2E8F0; padding-bottom: 9px; }}
  h1 {{ font-size: 19.5px; font-weight: 800; }}
  .subtitle {{ font-size: 12px; color: #475569; margin-top: 3px; }}
  .legend {{ display: flex; gap: 14px; font-size: 12px; color: #334155; }}
  .lg-item {{ display: flex; align-items: center; gap: 5px; }}
  .dot {{ width: 11px; height: 11px; border-radius: 3px; display: inline-block; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 13px; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 11px; padding: 12px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 13.5px; font-weight: 700; margin-bottom: 7px; }}
  .cu {{ font-size: 10.5px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 10.5px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 3px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .rl {{ width: 52px; font-size: 11px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 116px; font-size: 10.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 378px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 10px; }}
  .footer {{ margin-top: 10px; font-size: 11px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V8 双模式四运行时全量对比（normal 60 轮 + oversub4c 60 轮 = 120 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc fe46a611 (Stage 8/9/10 + #577) · Go 1.24.4 · Pion e5eaa5e0 (100% PIR) · netbench d2a4486 · pvg-office-2 3 轮中位数</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#7C3AED"></i>Elixir-on-BEAM</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i>Elixir-on-beamc</span>
      <span class="lg-item"><i class="dot" style="background:#0284C7"></i>Go 1.24</span>
      <span class="lg-item"><i class="dot" style="background:#059669"></i>Pion (100% PIR)</span>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card">
      <div class="ct">4b HoL 抢占隔离 — V8a normal（5% 2M 突发 · beamc 35.7k 吞吐 & 快路径 12.6ms 双第一）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card">
      <div class="ct">4b HoL 抢占隔离 — V8b oversub4c（4 核超订 · beamc 12.2k 吞吐 & 快路径 20.9ms 双第一）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>全场第一（3/10）：beamc 拿下常规 Raft (108.1k, 1.05× Go)、常规 4b HoL (35.7k, 1.06× Go) 与超订 4b HoL (12.2k, 1.27× Go)；超订 4a 网关 0.98× Go 且 P99 更低。</span>
    <span>5 场景均值 RSS（常规/超订）：BEAM 170.0/169.0 · Go 61.2/64.0 · beamc 66.4/67.4 · Pion 12.8/14.0 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "18_v8_dual_regime_overview.png", 1440, 632)


def main():
    v4 = load_med(RAW / "results_full_v4_pvg1_38ea06c3.jsonl")
    v5b = load_med(RAW / "results_full_v5_oversub_pvg2_69a39bf8.jsonl")
    v6a = load_med(RAW / "results_full_v6_norm_pvg1_eb1c7d75.jsonl")
    v6b = load_med(RAW / "results_full_v6_oversub_pvg1_eb1c7d75.jsonl")
    v7a = load_med(RAW / "results_full_v7_norm_pvg2_5cad0f64.jsonl")
    v7b = load_med(RAW / "results_full_v7_oversub_pvg2_5cad0f64.jsonl")
    v8a = load_med(RAW / "results_full_v8_norm_pvg2_fe46a611.jsonl")
    v8b = load_med(RAW / "results_full_v8_oversub_pvg2_fe46a611.jsonl")

    hol_v7a = load_hol_med(RAW / "results_gw_hol_v7_norm_pvg2_5cad0f64.jsonl")
    hol_v7b = load_hol_med(RAW / "results_gw_hol_v7_oversub_pvg2_5cad0f64.jsonl")
    hol_v8a = load_hol_med(RAW / "results_gw_hol_v8_norm_pvg2_fe46a611.jsonl")
    hol_v8b = load_hol_med(RAW / "results_gw_hol_v8_oversub_pvg2_fe46a611.jsonl")

    make_stage8910_chart(v4, v6a, v7a, v8a, v5b, v6b, v7b, v8b, hol_v7a, hol_v8a, hol_v7b, hol_v8b)
    make_dual_overview_chart(v8a, v8b, hol_v8a, hol_v8b)
    print("Generated 17_v8_beamc_stage8910_delta.png and 18_v8_dual_regime_overview.png")


if __name__ == "__main__":
    main()
