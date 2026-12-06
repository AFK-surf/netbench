#!/usr/bin/env python3
"""
Generate V4 comparison PNG charts:
  - 09_v4_five_way_overview.png : Full 5-way comparison on clean pvg-office-1 (load 4.9-7.7)
  - 10_v4_evolution_v1_to_v4.png: V1 -> V2a -> V3a -> V4 evolution for beamc & Pion (incl. PION_PIR=1)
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

RUNTIMES_5 = ["beam", "beamc", "go", "pion", "pion_pir"]
RT_SHORT = {
    "beam": "BEAM",
    "beamc": "beamc",
    "go": "Go 1.24",
    "pion": "Pion",
    "pion_pir": "Pion PIR",
}
RT_COLOR = {
    "beam": "#7C3AED",
    "beamc": "#EA580C",
    "go": "#0284C7",
    "pion": "#059669",
    "pion_pir": "#0D9488",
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


def make_five_way_chart(v4, hol_v4):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        max_tp = max(v4[(sc, rt)][tkey] for rt in RUNTIMES_5)
        max_p99 = max(v4[(sc, rt)][pkey] / 1000.0 for rt in RUNTIMES_5)
        rows_tp = []
        rows_p99 = []
        for rt in RUNTIMES_5:
            tp = v4[(sc, rt)][tkey]
            p99 = v4[(sc, rt)][pkey] / 1000.0
            wt = tp / max_tp * 100.0
            wp = p99 / max_p99 * 100.0
            rows_tp.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{wt:.1f}%;background:{RT_COLOR[rt]}"></div></div>
                <div class="rv"><b>{fmt_k(tp)}</b></div>
              </div>
            """)
            rows_p99.append(f"""
              <div class="r">
                <div class="rl">{RT_SHORT[rt]}</div>
                <div class="tr"><div class="b" style="width:{wp:.1f}%;background:{RT_COLOR[rt]};opacity:0.8"></div></div>
                <div class="rv"><b>{p99:.2f} ms</b></div>
              </div>
            """)
        top_cards.append(f"""
        <div class="card">
          <div class="ct">{title}</div>
          <div class="sec-lbl">吞吐 ({unit}，越高越好)</div>
          {''.join(rows_tp)}
          <div class="sec-lbl" style="margin-top:8px">{plbl}（越低越好）</div>
          {''.join(rows_p99)}
        </div>
        """)

    # Bottom 1: 4b HoL Isolation
    hol_rows = []
    max_fp99 = max(hol_v4[rt]["fast_p99_us"] / 1000.0 for rt in RUNTIMES_5)
    for rt in RUNTIMES_5:
        d = hol_v4[rt]
        fp50 = d["fast_p50_us"] / 1000.0
        fp99 = d["fast_p99_us"] / 1000.0
        fp999 = d["fast_p999_us"] / 1000.0
        qps = d["qps"]
        w = fp99 / max_fp99 * 100.0
        hol_rows.append(f"""
          <div class="r">
            <div class="rl">{RT_SHORT[rt]}</div>
            <div class="tr"><div class="b" style="width:{w:.1f}%;background:{RT_COLOR[rt]}"></div></div>
            <div class="rv2">Fast P50 <b>{fp50:.2f}</b> / P99 <b>{fp99:.2f}</b> / P99.9 <b>{fp999:.1f}ms</b> <span class="m">({fmt_k(qps)} rps)</span></div>
          </div>
        """)

    # Bottom 2: Cluster Peak RSS & Cold Start (4-scenario mean)
    rss_rows = []
    max_rss = max(statistics.mean(v4[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios) for rt in RUNTIMES_5)
    for rt in RUNTIMES_5:
        avg_rss = statistics.mean(v4[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios)
        avg_boot = statistics.mean(v4[(sc, rt)]["cluster_boot_ms"] for sc, *_ in scenarios)
        w = avg_rss / max_rss * 100.0
        rss_rows.append(f"""
          <div class="r">
            <div class="rl">{RT_SHORT[rt]}</div>
            <div class="tr"><div class="b" style="width:{w:.1f}%;background:{RT_COLOR[rt]}"></div></div>
            <div class="rv2">Peak RSS <b>{avg_rss:.1f} MB</b> <span class="m">· 集群冷启 {avg_boot:.0f} ms</span></div>
          </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 22px 26px; width: 1440px; height: 700px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; }}
  h1 {{ font-size: 20.5px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .legend {{ display: flex; gap: 12px; font-size: 12px; color: #334155; }}
  .lg-item {{ display: flex; align-items: center; gap: 5px; }}
  .dot {{ width: 11px; height: 11px; border-radius: 3px; display: inline-block; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 14px; }}
  .grid2 {{ display: grid; grid-template-columns: 1.18fr 0.82fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 13px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14px; font-weight: 700; margin-bottom: 8px; }}
  .sec-lbl {{ font-size: 11px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 3px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .rl {{ width: 58px; font-size: 11.5px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 66px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 320px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 10.5px; }}
  .footer {{ margin-top: 10px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V4 五路全量对比（pvg-office-1 低负载 load 4.9–7.7，75 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc 38ea06c3 (+71 PRs) · Go 1.24.4 · Pion 12cf4a3e (PION_PIR=0 默认 与 PION_PIR=1 新优化管线) · 每节点 4 调度器 · 3 轮中位数</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#7C3AED"></i>BEAM</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i>beamc</span>
      <span class="lg-item"><i class="dot" style="background:#0284C7"></i>Go 1.24</span>
      <span class="lg-item"><i class="dot" style="background:#059669"></i>Pion (PIR=0)</span>
      <span class="lg-item"><i class="dot" style="background:#0D9488"></i>Pion (PIR=1)</span>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card">
      <div class="ct">4b. 重计算突发抢占隔离（5% 2M 迭代突发，3 轮中位数 · 快路径 P99 越低越好）</div>
      {''.join(hol_rows)}
    </div>
    <div class="card">
      <div class="ct">集群资源开销（4 场景均值 · Peak RSS 与集群冷启动，越低越好）</div>
      {''.join(rss_rows)}
    </div>
  </div>
  <div class="footer">
    <span>亮点：beamc Pub/Sub 创 1.57M msg/s 新高 (1.24× BEAM)，4b HoL 快路径 P50/P99/P99.9 (2.55/12.13/16.77ms) 全场第一；Pion 网关创 139.1k 新高，PIR=1 零错且显著降尾延迟。</span>
    <span>短板：beamc Raft 单主相对低载 BEAM 落至 0.68×、RSS 升 +14~28%。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "09_v4_five_way_overview.png", 1440, 700)


def make_evolution_chart(v1, v2a, v3a, v4):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（4 节点）", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Mesh Pub/Sub（3 节点）", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft Quorum 日志（3 节点）", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载微服务网关（4 节点）", "快路径 P99"),
    ]

    versions = [
        ("V1 (c062, load 9)", v1, "#94A3B8", False),
        ("V2a (5568, load 12)", v2a, "#F59E0B", False),
        ("V3a (5a4e, load 10)", v3a, "#FB923C", False),
        ("V4 (38ea, load 5)", v4, "#EA580C", True),
    ]

    cards = []
    for sc, tkey, pkey, title, p99_lbl in scenarios:
        # Left: beamc vs BEAM ratio across V1..V4
        c_ratios = [ds[(sc, "beamc")][tkey] / ds[(sc, "beam")][tkey] for _, ds, _, _ in versions]
        c_scale = max(1.9, max(c_ratios) * 1.15)
        c_ref = 1.0 / c_scale * 100.0
        c_rows = []
        for lbl, ds, col, hi in versions:
            r = ds[(sc, "beamc")][tkey] / ds[(sc, "beam")][tkey]
            tp = ds[(sc, "beamc")][tkey]
            rss = ds[(sc, "beamc")]["total_rss_mb"]
            w = min(100.0, r / c_scale * 100.0)
            bcol = "#15803D" if r >= 1.0 else "#B91C1C"
            st_lbl = "font-weight:700;color:#0F172A;" if hi else "font-weight:500;color:#475569;"
            c_rows.append(f"""
              <div class="bar-row">
                <div class="lbl" style="{st_lbl}">{lbl}</div>
                <div class="track"><div class="ref-line" style="left:{c_ref:.1f}%"></div><div class="bar" style="width:{w:.1f}%;background:{col}"></div></div>
                <div class="val"><span style="color:{bcol};font-weight:700">{r:.2f}×</span> <span class="sub">({fmt_k(tp)}, {rss:.0f}M)</span></div>
              </div>
            """)

        # Right: Pion absolute throughput + P99 across V1..V4 + V4 PIR=1
        p_entries = [
            ("V1 (2b82)", v1[(sc, "pion")], "#94A3B8", False),
            ("V2a (7b82)", v2a[(sc, "pion")], "#34D399", False),
            ("V3a (c6c6)", v3a[(sc, "pion")], "#10B981", False),
            ("V4 PIR=0", v4[(sc, "pion")], "#059669", True),
            ("V4 PIR=1", v4[(sc, "pion_pir")], "#0D9488", True),
        ]
        p_max = max(d[tkey] for _, d, _, _ in p_entries)
        p_rows = []
        for lbl, d, col, hi in p_entries:
            tp = d[tkey]
            p99 = d[pkey] / 1000.0
            w = tp / p_max * 100.0
            st_lbl = "font-weight:700;color:#0F172A;" if hi else "font-weight:500;color:#475569;"
            p_rows.append(f"""
              <div class="bar-row">
                <div class="lbl2" style="{st_lbl}">{lbl}</div>
                <div class="track"><div class="bar" style="width:{w:.1f}%;background:{col}"></div></div>
                <div class="val2"><b>{fmt_k(tp)}</b> <span class="sub">({p99:.1f}ms)</span></div>
              </div>
            """)

        cards.append(f"""
        <div class="card">
          <div class="card-title">{title}</div>
          <div class="sub-grid">
            <div>
              <div class="sub-hdr">beamc vs BEAM 吞吐倍数（附绝对吞吐与集群 RSS）</div>
              {''.join(c_rows)}
            </div>
            <div>
              <div class="sub-hdr">Pion 四代吞吐演进与 {p99_lbl}（含 V4 PION_PIR=1）</div>
              {''.join(p_rows)}
            </div>
          </div>
        </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 24px 28px; width: 1440px; height: 675px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; }}
  h1 {{ font-size: 20px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 14px 16px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .card-title {{ font-size: 14.5px; font-weight: 700; margin-bottom: 9px; }}
  .sub-grid {{ display: grid; grid-template-columns: 1.08fr 0.92fr; gap: 14px; }}
  .sub-hdr {{ font-size: 11px; font-weight: 600; color: #64748B; margin-bottom: 8px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }}
  .lbl {{ width: 112px; font-size: 11px; white-space: nowrap; }}
  .lbl2 {{ width: 66px; font-size: 11px; white-space: nowrap; }}
  .track {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref-line {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 130px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .val2 {{ width: 106px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 10px; }}
  .footer {{ margin-top: 12px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench 四代演进总览（V1 → V2a → V3a → V4）：beamc 与 Pion 轨迹对比</h1>
      <div class="subtitle">同型 Ryzen 7 PRO 8845HS (16T) · V4 宿主机负载最低 (load 4.9–7.7) · beamc 已演进 +123 PRs (c062d4a → 38ea06c3)，Pion 已演进 +22 PRs (2b82575 → 12cf4a3e)</div>
    </div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>beamc V4 亮点：Pub/Sub 飙至 1.57M msg/s (1.24× BEAM 历史新高)，Raft 绝对吞吐升至 72.4k 历史新高（但低载下 BEAM 冲至 106.6k，相对落至 0.68×），RSS 因 Wave 3D-56 池化略涨 +14~28%。</span>
    <span>Pion V4：网关创 139.1k / Pub/Sub 创 585k 新高；PIR=1 全部零错且显著压低 P99/P99.9。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "10_v4_evolution_v1_to_v4.png", 1440, 675)


def main():
    v1 = load_med(RAW / "results_full.jsonl")
    v2a = load_med(RAW / "results_full_v2_5568ddd1.jsonl")
    v3a = load_med(RAW / "results_full_v3_pvg2_5a4e19eb.jsonl")
    v4 = load_med(RAW / "results_full_v4_pvg1_38ea06c3.jsonl")
    hol_v4 = load_hol_med(RAW / "results_gw_hol_v4_pvg1_38ea06c3.jsonl")

    make_five_way_chart(v4, hol_v4)
    make_evolution_chart(v1, v2a, v3a, v4)
    print("Generated 09_v4_five_way_overview.png and 10_v4_evolution_v1_to_v4.png")


if __name__ == "__main__":
    main()
