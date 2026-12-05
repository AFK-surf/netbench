#!/usr/bin/env python3
"""
Generate V3 comparison PNG charts (V1 -> V2a -> V2b -> V3a [5a4e19eb / c6c6dd79] -> V3b oversubscribed)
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
RT_LABEL = {
    "beam": "Elixir-on-BEAM",
    "beamc": "Elixir-on-beamc",
    "go": "Go 1.24",
    "pion": "Pion (Native)",
}
RT_COLOR = {
    "beam": "#7C3AED",
    "beamc": "#EA580C",
    "go": "#0284C7",
    "pion": "#059669",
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


def make_beamc_evolution_chart(v1, v2a, v2b, v3a, v3b):
    """Chart 07: beamc vs BEAM evolution across V1, V2a, V3a (moderate) and V2b -> V3b (heavy oversubscribed)."""
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（4 节点）", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Mesh Pub/Sub（3 节点）", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft Quorum 日志（3 节点）", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载微服务网关（4 节点）", "快路径 P99"),
    ]

    series = [
        ("V1 基线 (c062d4a, load ~9)", v1, "#94A3B8", "normal"),
        ("V2a (5568ddd1, load 12-14)", v2a, "#F59E0B", "normal"),
        ("V3a (5a4e19eb, load 7-15)", v3a, "#EA580C", "highlight"),
        ("V2b 超卖 (4748c7b8, load 18-32)", v2b, "#60A5FA", "normal"),
        ("V3b 重超卖 (5a4e19eb, load 27-39)", v3b, "#1D4ED8", "highlight"),
    ]

    cards = []
    for sc, tkey, pkey, title, p99_label in scenarios:
        tp_rows = []
        p99_rows = []
        tp_ratios = [ds[(sc, "beamc")][tkey] / ds[(sc, "beam")][tkey] for _, ds, _, _ in series]
        p99_ratios = [ds[(sc, "beamc")][pkey] / ds[(sc, "beam")][pkey] for _, ds, _, _ in series]
        tp_scale = max(2.5, max(tp_ratios) * 1.15)
        p99_scale = max(2.0, max(p99_ratios) * 1.15)
        tp_ref_pct = 1.0 / tp_scale * 100.0
        p99_ref_pct = 1.0 / p99_scale * 100.0

        for idx, (label, ds, col, kind) in enumerate(series):
            c_tp = ds[(sc, "beamc")][tkey]
            b_tp = ds[(sc, "beam")][tkey]
            r_tp = c_tp / b_tp
            w_tp = min(100.0, r_tp / tp_scale * 100.0)
            c_p99 = ds[(sc, "beamc")][pkey] / 1000.0
            b_p99 = ds[(sc, "beam")][pkey] / 1000.0
            r_p99 = c_p99 / b_p99
            w_p99 = min(100.0, r_p99 / p99_scale * 100.0)

            sep = "margin-top:8px;padding-top:8px;border-top:1px dashed #E2E8F0;" if idx == 3 else ""
            bold = "font-weight:700;color:#0F172A;" if kind == "highlight" else "font-weight:500;color:#475569;"
            short_lbl = ["V1 (c062)", "V2a (5568)", "V3a (5a4e)", "V2b 超卖", "V3b 重超卖"][idx]

            tp_badge_col = "#15803D" if r_tp >= 1.0 else "#B91C1C"
            p99_badge_col = "#15803D" if r_p99 <= 1.0 else "#B91C1C"

            tp_rows.append(f"""
              <div class="bar-row" style="{sep}">
                <div class="lbl" style="{bold}">{short_lbl}</div>
                <div class="track">
                  <div class="ref-line" style="left:{tp_ref_pct:.1f}%"></div>
                  <div class="bar" style="width:{w_tp:.1f}%;background:{col}"></div>
                </div>
                <div class="val"><span style="color:{tp_badge_col};font-weight:700">{r_tp:.2f}×</span> <span class="sub">({fmt_k(c_tp)})</span></div>
              </div>
            """)

            p99_rows.append(f"""
              <div class="bar-row" style="{sep}">
                <div class="lbl" style="{bold}">{short_lbl}</div>
                <div class="track">
                  <div class="ref-line" style="left:{p99_ref_pct:.1f}%"></div>
                  <div class="bar" style="width:{w_p99:.1f}%;background:{col}"></div>
                </div>
                <div class="val"><span style="color:{p99_badge_col};font-weight:700">{r_p99:.2f}×</span> <span class="sub">({c_p99:.1f}ms)</span></div>
              </div>
            """)

        cards.append(f"""
        <div class="card">
          <div class="card-title">{title}</div>
          <div class="sub-grid">
            <div>
              <div class="sub-hdr">吞吐倍数 vs BEAM（越高越好，虚线 = 1.00× BEAM）</div>
              {''.join(tp_rows)}
            </div>
            <div>
              <div class="sub-hdr">{p99_label} 延迟比 vs BEAM（越低越好，虚线 = 1.00× BEAM）</div>
              {''.join(p99_rows)}
            </div>
          </div>
        </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 24px 28px; width: 1440px; height: 690px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; gap: 16px; }}
  h1 {{ font-size: 20px; font-weight: 800; letter-spacing: -0.3px; white-space: nowrap; }}
  .subtitle {{ font-size: 13px; color: #475569; margin-top: 4px; }}
  .legend {{ display: flex; gap: 14px; flex-wrap: wrap; align-items: center; font-size: 12px; color: #334155; }}
  .lg-item {{ display: flex; align-items: center; gap: 6px; }}
  .dot {{ width: 11px; height: 11px; border-radius: 3px; display: inline-block; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 15px 17px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .card-title {{ font-size: 15px; font-weight: 700; color: #0F172A; margin-bottom: 10px; }}
  .sub-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .sub-hdr {{ font-size: 11px; font-weight: 600; color: #64748B; margin-bottom: 8px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }}
  .lbl {{ width: 66px; font-size: 11.5px; white-space: nowrap; }}
  .track {{ flex: 1; height: 14px; background: #F1F5F9; border-radius: 4px; position: relative; overflow: visible; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref-line {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 96px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 10.5px; }}
  .footer {{ margin-top: 14px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V3：Elixir-on-beamc vs OTP 29 BEAM 三代演进（V1 → V2 → V3）</h1>
      <div class="subtitle">同一套 Elixir .beam 字节码 · 同型 Ryzen 7 PRO 8845HS (16T) · 每节点 4 调度器 · 3 轮交叉中位数 · V3 = beamc 5a4e19eb (PR #445 + #448 + #451)</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#94A3B8"></i>V1 (c062d4a)</span>
      <span class="lg-item"><i class="dot" style="background:#F59E0B"></i>V2a (5568ddd1)</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i><b>V3a (5a4e19eb 中负载)</b></span>
      <span class="lg-item"><i class="dot" style="background:#60A5FA"></i>V2b 超卖 (4748c7b8)</span>
      <span class="lg-item"><i class="dot" style="background:#1D4ED8"></i><b>V3b 重超卖 (5a4e19eb)</b></span>
    </div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>核心改善：PR #451 批量唤醒/向量化 TCP + PR #445 超卖唤醒压缩 → KV 升至 1.74× / 2.35× BEAM，网关反弹至 1.28× / 1.13×，Pub/Sub 反弹至 1.01× / 1.07×（超卖跨节点 P99 从 1.83× 降至 1.34×）。</span>
    <span>诚实短板：Raft 单主小帧在重超卖下仍落后 BEAM（0.59×）。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "07_v3_beamc_evolution.png", 1440, 690)


def short_rt(rt: str) -> str:
    return {"beam": "BEAM", "beamc": "beamc", "go": "Go 1.24", "pion": "Pion"}[rt]


def make_four_runtime_chart(v3a, v3b, hol_v3a, hol_v3b):
    """Chart 08: Full 4-runtime V3 overview (V3a moderate + V3b heavy oversubscribed + 4b HoL + RSS/Cold-start)."""
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        max_tp_a = max(v3a[(sc, rt)][tkey] for rt in RUNTIMES)
        max_tp_b = max(v3b[(sc, rt)][tkey] for rt in RUNTIMES)
        rows_a = []
        rows_b = []
        for rt in RUNTIMES:
            tp_a = v3a[(sc, rt)][tkey]
            p99_a = v3a[(sc, rt)][pkey] / 1000.0
            wa = tp_a / max_tp_a * 100.0
            rows_a.append(f"""
              <div class="r">
                <div class="rl">{short_rt(rt)}</div>
                <div class="tr"><div class="b" style="width:{wa:.1f}%;background:{RT_COLOR[rt]}"></div></div>
                <div class="rv"><b>{fmt_k(tp_a)}</b> <span class="m">· {p99_a:.1f}ms</span></div>
              </div>
            """)
            tp_b = v3b[(sc, rt)][tkey]
            p99_b = v3b[(sc, rt)][pkey] / 1000.0
            wb = tp_b / max_tp_b * 100.0
            rows_b.append(f"""
              <div class="r">
                <div class="rl">{short_rt(rt)}</div>
                <div class="tr"><div class="b" style="width:{wb:.1f}%;background:{RT_COLOR[rt]};opacity:0.85"></div></div>
                <div class="rv"><b>{fmt_k(tp_b)}</b> <span class="m">· {p99_b:.1f}ms</span></div>
              </div>
            """)
        top_cards.append(f"""
        <div class="card">
          <div class="ct">{title} <span class="cu">({unit} · {plbl})</span></div>
          <div class="sec-lbl">V3a 中负载（pvg-office-2, load 7–15）</div>
          {''.join(rows_a)}
          <div class="sec-lbl" style="margin-top:8px">V3b 重超卖（pvg-office-1, load 27–39）</div>
          {''.join(rows_b)}
        </div>
        """)

    # Bottom panel 1: 4b HoL Isolation (3-round median)
    hol_rows = []
    max_fp99 = max(hol_v3a[rt]["fast_p99_us"] / 1000.0 for rt in RUNTIMES)
    for rt in RUNTIMES:
        d = hol_v3a[rt]
        fp50 = d["fast_p50_us"] / 1000.0
        fp99 = d["fast_p99_us"] / 1000.0
        hp50 = d["heavy_p50_us"] / 1000.0
        qps = d["qps"]
        w = fp99 / max_fp99 * 100.0
        hol_rows.append(f"""
          <div class="r">
            <div class="rl">{short_rt(rt)}</div>
            <div class="tr"><div class="b" style="width:{w:.1f}%;background:{RT_COLOR[rt]}"></div></div>
            <div class="rv2">Fast P50 <b>{fp50:.1f}</b> / P99 <b>{fp99:.1f}ms</b> <span class="m">(Heavy {hp50:.0f}ms, {fmt_k(qps)} rps)</span></div>
          </div>
        """)

    # Bottom panel 2: Cluster Peak RSS (V3a 4-scenario mean) & Cold Start (V3a mean)
    rss_rows = []
    max_rss = max(statistics.mean(v3a[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios) for rt in RUNTIMES)
    for rt in RUNTIMES:
        avg_rss = statistics.mean(v3a[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios)
        avg_boot = statistics.mean(v3a[(sc, rt)]["cluster_boot_ms"] for sc, *_ in scenarios)
        w = avg_rss / max_rss * 100.0
        rss_rows.append(f"""
          <div class="r">
            <div class="rl">{short_rt(rt)}</div>
            <div class="tr"><div class="b" style="width:{w:.1f}%;background:{RT_COLOR[rt]}"></div></div>
            <div class="rv2">RSS <b>{avg_rss:.1f} MB</b> <span class="m">· 集群冷启 {avg_boot:.0f} ms</span></div>
          </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 22px 26px; width: 1440px; height: 625px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; }}
  h1 {{ font-size: 21px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .legend {{ display: flex; gap: 14px; font-size: 12px; color: #334155; }}
  .lg-item {{ display: flex; align-items: center; gap: 6px; }}
  .dot {{ width: 11px; height: 11px; border-radius: 3px; display: inline-block; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 14px; }}
  .grid2 {{ display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 13px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14px; font-weight: 700; margin-bottom: 8px; }}
  .cu {{ font-size: 11px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 11px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 3px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .rl {{ width: 54px; font-size: 11.5px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 112px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 280px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 10.5px; }}
  .footer {{ margin-top: 10px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V3 四运行时全量对比（V3a 中负载 + V3b 2×+ 重超卖）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc 5a4e19eb (#445/#448/#451) · Go 1.24.4 · Pion c6c6dd79 (#402-#404) · 共 120 轮零错误（每组 3 轮中位数）</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#7C3AED"></i>Elixir-on-BEAM</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i>Elixir-on-beamc</span>
      <span class="lg-item"><i class="dot" style="background:#0284C7"></i>Go 1.24</span>
      <span class="lg-item"><i class="dot" style="background:#059669"></i>Pion (Native)</span>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card">
      <div class="ct">4b. 重计算突发抢占隔离（5% 2M 迭代突发，V3a 3 轮中位数 · 快路径 P99 越低越好）</div>
      {''.join(hol_rows)}
    </div>
    <div class="card">
      <div class="ct">集群资源开销（4 场景均值 · Peak RSS 与集群冷启动，越低越好）</div>
      {''.join(rss_rows)}
    </div>
  </div>
  <div class="footer">
    <span>Pion 拿下 KV（236.5k / 116.8k）与网关 4a（125.7k / 44.4k）全场双第一且 RSS &lt;10 MB；Go 稳居 Pub/Sub 与 Raft 吞吐第一；</span>
    <span>beamc V3 在 KV/Pub/Sub/网关全面领先 BEAM（内存 1/2.5，冷启快 10–60×），4b 抢占隔离保持一线。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "08_v3_four_runtime_overview.png", 1440, 625)


def main():
    v1 = load_med(RAW / "results_full.jsonl")
    v2a = load_med(RAW / "results_full_v2_5568ddd1.jsonl")
    v2b = load_med(RAW / "results_full_v2_4748c7b8.jsonl")
    v3a = load_med(RAW / "results_full_v3_pvg2_5a4e19eb.jsonl")
    v3b = load_med(RAW / "results_full_v3_pvg1_5a4e19eb.jsonl")
    hol_v3a = load_hol_med(RAW / "results_gw_hol_v3_pvg2_5a4e19eb.jsonl")
    hol_v3b = load_hol_med(RAW / "results_gw_hol_v3_pvg1_5a4e19eb.jsonl")

    make_beamc_evolution_chart(v1, v2a, v2b, v3a, v3b)
    make_four_runtime_chart(v3a, v3b, hol_v3a, hol_v3b)
    print("Generated 07_v3_beamc_evolution.png and 08_v3_four_runtime_overview.png")


if __name__ == "__main__":
    main()
