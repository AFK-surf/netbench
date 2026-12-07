#!/usr/bin/env python3
"""
Generate V7 comparison PNG charts:
  - 15_v7_beamc_stage67_delta.png  : Wave 3D-63 Stage 6+7 (beamc 5cad0f64) vs V4/V5/V6 across normal + oversub4c
  - 16_v7_dual_regime_overview.png : Full 4-runtime V7 comparison on pvg-office-2 (normal 60r + oversub4c 60r = 120r)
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


def make_stage67_chart(v4, v6a, v7a, v5b, v6b, v7b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（4 节点）", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Mesh Pub/Sub（3 节点）", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft Quorum 日志（3 节点）", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载微服务网关（4 节点）", "快路径 P99"),
    ]

    series = [
        ("V4 常规 (38ea)", v4, "#CBD5E1", False),
        ("V6a 常规 (eb1c)", v6a, "#FDBA74", False),
        ("V7a 常规 (5cad)", v7a, "#EA580C", True),
        ("V5b 4核超订", v5b, "#BFDBFE", False),
        ("V6b 4核超订", v6b, "#60A5FA", False),
        ("V7b 4核超订", v7b, "#1D4ED8", True),
    ]

    cards = []
    for sc, tkey, pkey, title, plbl in scenarios:
        r_beam = [ds[(sc, "beamc")][tkey] / ds[(sc, "beam")][tkey] for _, ds, _, _ in series]
        r_go = [ds[(sc, "beamc")][tkey] / ds[(sc, "go")][tkey] for _, ds, _, _ in series]
        s_beam = max(2.2, max(r_beam) * 1.12)
        s_go = max(1.15, max(r_go) * 1.15)
        ref_beam = 1.0 / s_beam * 100.0
        ref_go = 1.0 / s_go * 100.0

        rows_b, rows_g = [], []
        for idx, (lbl, ds, col, hi) in enumerate(series):
            rb = r_beam[idx]
            rg = r_go[idx]
            tp = ds[(sc, "beamc")][tkey]
            p99 = ds[(sc, "beamc")][pkey] / 1000.0
            sep = "margin-top:8px;padding-top:8px;border-top:1px dashed #E2E8F0;" if idx == 3 else ""
            st = "font-weight:700;color:#0F172A;" if hi else "font-weight:500;color:#475569;"
            cb = "#15803D" if rb >= 1.0 else "#B91C1C"
            cg = "#15803D" if rg >= 0.85 else ("#D97706" if rg >= 0.65 else "#64748B")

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

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 22px 26px; width: 1440px; height: 672px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; }}
  h1 {{ font-size: 20px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #EFF6FF; border: 1px solid #93C5FD; color: #1E40AF; font-size: 12px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 14px 16px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14.5px; font-weight: 700; margin-bottom: 9px; }}
  .sg {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .sh {{ font-size: 11px; font-weight: 600; color: #64748B; margin-bottom: 7px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5.5px; }}
  .lbl {{ width: 96px; font-size: 11px; white-space: nowrap; }}
  .track {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 102px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 10px; }}
  .footer {{ margin-top: 12px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; gap: 16px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V7：beamc Wave 3D-63 Stage 6+7 (5cad0f64) 演进对比（V4 → V6 → V7）</h1>
      <div class="subtitle">4 KiB 栈上 iodata 打包 + 零 Arc 本地投递 + OVERSUB_WAKE_LEN=4 + 零分配 binary:match/split · 同配置 Ryzen 8845HS (pvg-office-2) · 120 轮零错误</div>
    </div>
    <div class="pill">ELF 18.49 MB · 均值 RSS 68.9 MB (常规) / 70.6 MB (超订)</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>亮点：超订全线跃升（KV 1.67× / Raft 2.02× BEAM、网关 0.94× Go、Pub/Sub 0.83× 且跨节点 P99 23.3ms 第一）；常规 Raft 142.2k（P99 1.50ms 胜 Go）。</span>
    <span>短板：常规 KV/Pub/Sub 双峰回落；超订 Pub/Sub 仍 0.83× BEAM（差 17%）。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "15_v7_beamc_stage67_delta.png", 1440, 672)


def make_dual_overview_chart(v7a, v7b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v7a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v7b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v7a[(sc, rt)][tkey], v7a[(sc, rt)][pkey] / 1000.0
            tb, pb = v7b[(sc, rt)][tkey], v7b[(sc, rt)][pkey] / 1000.0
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
          <div class="sec-lbl">V7a normal（pvg-office-2, 低噪门禁）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V7b oversub4c（taskset 0-3 + 4 burners）</div>
          {''.join(rb)}
        </div>
        """)

    def hol_block(hds):
        mx = max(hds[rt]["fast_p99_us"] / 1000.0 for rt in RUNTIMES)
        out = []
        for rt in RUNTIMES:
            d = hds[rt]
            fp50, fp99, fp999, qps = d["fast_p50_us"]/1000.0, d["fast_p99_us"]/1000.0, d["fast_p999_us"]/1000.0, d["qps"]
            out.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{fp99/mx*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
                <div class="rv2">Fast P50 <b>{fp50:.1f}</b> / P99 <b>{fp99:.1f}</b> / P99.9 <b>{fp999:.1f}ms</b> <span class="m">({fmt_k(qps)} rps)</span></div>
              </div>
            """)
        return "".join(out)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 22px 26px; width: 1440px; height: 618px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; }}
  h1 {{ font-size: 20px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .legend {{ display: flex; gap: 14px; font-size: 12px; color: #334155; }}
  .lg-item {{ display: flex; align-items: center; gap: 5px; }}
  .dot {{ width: 11px; height: 11px; border-radius: 3px; display: inline-block; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 14px; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 13px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14px; font-weight: 700; margin-bottom: 8px; }}
  .cu {{ font-size: 11px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 11px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 3px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .rl {{ width: 54px; font-size: 11.5px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 116px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 310px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 10.5px; }}
  .footer {{ margin-top: 10px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V7 双模式四运行时全量对比（normal 60 轮 + oversub4c 60 轮 = 120 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc 5cad0f64 (Wave 3D-63 Stage 6+7) · Go 1.24.4 · Pion 2a516be6 (100% PIR 零回退) · pvg-office-2 3 轮中位数</div>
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
      <div class="ct">4b HoL 抢占隔离 — V7a normal（5% 2M 突发 · beamc 快路径 P99 11.2ms 全场第一）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card">
      <div class="ct">4b HoL 抢占隔离 — V7b oversub4c（4 核超订 + 2M 突发 · beamc 快路径 P99 21.3ms 第一）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>亮点：beamc 双模式 4b HoL 快路径尾延迟均第一（常规 11.2ms / 超订 21.3ms，比 BEAM 低 2.2×、比 Go 低 47%）；超订 Raft 达 2.02× BEAM。</span>
    <span>集群均值 RSS（常规/超订）：BEAM 181.5/174.7 · Go 68.5/77.6 · beamc 68.9/70.6 · Pion 14.1/15.5 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "16_v7_dual_regime_overview.png", 1440, 618)


def main():
    v4 = load_med(RAW / "results_full_v4_pvg1_38ea06c3.jsonl")
    v5b = load_med(RAW / "results_full_v5_oversub_pvg2_69a39bf8.jsonl")
    v6a = load_med(RAW / "results_full_v6_norm_pvg1_eb1c7d75.jsonl")
    v6b = load_med(RAW / "results_full_v6_oversub_pvg1_eb1c7d75.jsonl")
    v7a = load_med(RAW / "results_full_v7_norm_pvg2_5cad0f64.jsonl")
    v7b = load_med(RAW / "results_full_v7_oversub_pvg2_5cad0f64.jsonl")
    hol_a = load_hol_med(RAW / "results_gw_hol_v7_norm_pvg2_5cad0f64.jsonl")
    hol_b = load_hol_med(RAW / "results_gw_hol_v7_oversub_pvg2_5cad0f64.jsonl")

    make_stage67_chart(v4, v6a, v7a, v5b, v6b, v7b)
    make_dual_overview_chart(v7a, v7b, hol_a, hol_b)
    print("Generated 15_v7_beamc_stage67_delta.png and 16_v7_dual_regime_overview.png")


if __name__ == "__main__":
    main()
