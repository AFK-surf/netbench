#!/usr/bin/env python3
"""
Generate V5 comparison PNG charts:
  - 11_v5_rss_recovery_and_size.png : Wave 3D-60 (PR #528) Peak RSS recovery (V3a -> V4 -> V5a/V5b) & ELF shrinkage
  - 12_v5_dual_regime_overview.png  : V5a (Normal) + V5b (Controlled 4-core oversub) + 4b HoL across 4 runtimes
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
        if "node_rss_kb" in rows[0]:
            nodes = sorted(rows[0]["node_rss_kb"].keys())
            agg["nodes_mb"] = {n: statistics.median(r["node_rss_kb"][n] for r in rows) / 1024.0 for n in nodes}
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


def make_rss_chart(v3a, v4, v5a, v5b):
    scenarios = [
        ("kv_cluster", "1. 分片 Quorum KV（4 进程）"),
        ("pubsub_mesh", "2. 三节点 Mesh Pub/Sub（3 进程）"),
        ("raft_log", "3. 三节点 Raft 日志（3 进程）"),
        ("gateway_mesh", "4. 混合负载微服务网关（4 进程）"),
    ]

    cards = []
    for sc, title in scenarios:
        beam_rss = v5a[(sc, "beam")]["total_rss_mb"]
        go_rss = v5a[(sc, "go")]["total_rss_mb"]
        pion_rss = v5a[(sc, "pion")]["total_rss_mb"]
        c_v3 = v3a[(sc, "beamc")]["total_rss_mb"]
        c_v4 = v4[(sc, "beamc")]["total_rss_mb"]
        c_v5a = v5a[(sc, "beamc")]["total_rss_mb"]
        c_v5b = v5b[(sc, "beamc")]["total_rss_mb"]
        delta_v4 = (c_v5a - c_v4) / c_v4 * 100.0
        mx = max(beam_rss, go_rss, c_v4)

        items = [
            ("BEAM (OTP 29)", beam_rss, "#7C3AED", "1.00× BEAM"),
            ("beamc V3a (5a4e)", c_v3, "#94A3B8", f"{c_v3/beam_rss:.2f}× BEAM"),
            ("beamc V4 (38ea)", c_v4, "#F59E0B", f"{c_v4/beam_rss:.2f}× BEAM"),
            ("beamc V5a (#528)", c_v5a, "#EA580C", f"{delta_v4:+.1f}% vs V4 · {c_v5a/beam_rss:.2f}×"),
            ("beamc V5b (4核超订)", c_v5b, "#DC2626", f"{c_v5b/beam_rss:.2f}× BEAM"),
            ("Go 1.24", go_rss, "#0284C7", f"{go_rss/beam_rss:.2f}× BEAM"),
            ("Pion (PIR 默认)", pion_rss, "#059669", f"{pion_rss/beam_rss:.2f}× BEAM"),
        ]
        rows = []
        for idx, (lbl, val, col, note) in enumerate(items):
            w = val / mx * 100.0
            bold = "font-weight:700;color:#0F172A;" if idx == 3 else "font-weight:500;color:#334155;"
            nc = "#15803D;font-weight:700" if idx == 3 else "#64748B"
            rows.append(f"""
              <div class="r">
                <div class="rl" style="{bold}">{lbl}</div>
                <div class="tr"><div class="b" style="width:{w:.1f}%;background:{col}"></div></div>
                <div class="rv"><b>{val:.1f} MB</b> <span style="color:{nc};font-size:10.5px">({note})</span></div>
              </div>
            """)

        n4 = v4[(sc, "beamc")]["nodes_mb"]
        n5 = v5a[(sc, "beamc")]["nodes_mb"]
        node_str = " · ".join(f"{k}: {n4[k]:.1f}→<b>{n5[k]:.1f}</b>MB" for k in sorted(n5.keys()))
        cards.append(f"""
        <div class="card">
          <div class="ct">{title}</div>
          {''.join(rows)}
          <div class="nodes">单进程 V4→V5a：{node_str}</div>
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
  h1 {{ font-size: 20px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #FFF7ED; border: 1px solid #FDBA74; color: #9A3412; font-size: 12px; font-weight: 700; padding: 6px 12px; border-radius: 8px; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 14px 16px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14.5px; font-weight: 700; margin-bottom: 8px; }}
  .r {{ display: flex; align-items: center; gap: 8px; margin-bottom: 5.5px; }}
  .rl {{ width: 124px; font-size: 11.5px; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 195px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .nodes {{ margin-top: 8px; padding-top: 7px; border-top: 1px dashed #E2E8F0; font-size: 11px; color: #475569; }}
  .footer {{ margin-top: 12px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V5：beamc Wave 3D-60 (PR #528) Peak RSS 深度回收验证</h1>
      <div class="subtitle">LazyExportCache (.tbss 192 KiB→8 B/thread) + SmallBlockPool 256 KiB/thread 封顶 · 3 轮中位数 · 内核 wait4 ru_maxrss 精确采集</div>
    </div>
    <div class="pill">Stripped ELF 连续瘦身：19.34 → 19.18 → 19.10 → 18.92 MB</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>验收结论：KV (-20.0%, 0.32× BEAM)、Gateway (-20.3%, 0.33× BEAM)、Raft (-15.4%, 0.59× BEAM) 全部压回并优于 V3a 基线，完全吻合团队预测。</span>
    <span>Pub/Sub 常规负载 76.1 MB（0.45× BEAM / 0.42× Go），4 核超订态降至 60.9 MB (-22.2%)。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "11_v5_rss_recovery_and_size.png", 1440, 700)


def make_dual_regime_chart(v5a, v5b, hol_v5a):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v5a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v5b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v5a[(sc, rt)][tkey], v5a[(sc, rt)][pkey] / 1000.0
            tb, pb = v5b[(sc, rt)][tkey], v5b[(sc, rt)][pkey] / 1000.0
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
          <div class="sec-lbl">V5a 常规负载（pvg-office-2, load 15–23）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V5b 严格 4 核超订（taskset 0-3 + 4 burners）</div>
          {''.join(rb)}
        </div>
        """)

    hol_rows = []
    mx_hol = max(hol_v5a[rt]["fast_p99_us"] / 1000.0 for rt in RUNTIMES)
    for rt in RUNTIMES:
        d = hol_v5a[rt]
        fp50, fp99, fp999, qps = d["fast_p50_us"]/1000.0, d["fast_p99_us"]/1000.0, d["fast_p999_us"]/1000.0, d["qps"]
        hol_rows.append(f"""
          <div class="r">
            <div class="rl">{RT_SHORT[rt]}</div>
            <div class="tr"><div class="b" style="width:{fp99/mx_hol*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
            <div class="rv2">Fast P50 <b>{fp50:.1f}</b> / P99 <b>{fp99:.1f}</b> / P99.9 <b>{fp999:.1f}ms</b> <span class="m">({fmt_k(qps)} rps)</span></div>
          </div>
        """)

    boot_rows = []
    mx_boot = max(statistics.mean(v5b[(sc, rt)]["cluster_boot_ms"] for sc, *_ in scenarios) for rt in RUNTIMES)
    for rt in RUNTIMES:
        b_norm = statistics.mean(v5a[(sc, rt)]["cluster_boot_ms"] for sc, *_ in scenarios)
        b_over = statistics.mean(v5b[(sc, rt)]["cluster_boot_ms"] for sc, *_ in scenarios)
        r_over = statistics.mean(v5b[(sc, rt)]["total_rss_mb"] for sc, *_ in scenarios)
        boot_rows.append(f"""
          <div class="r">
            <div class="rl">{RT_SHORT[rt]}</div>
            <div class="tr"><div class="b" style="width:{b_over/mx_boot*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
            <div class="rv2">超订冷启 <b>{b_over:.0f} ms</b> <span class="m">(常规 {b_norm:.0f}ms · RSS {r_over:.1f}MB)</span></div>
          </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 22px 26px; width: 1440px; height: 635px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; border-bottom: 2px solid #E2E8F0; padding-bottom: 10px; }}
  h1 {{ font-size: 20px; font-weight: 800; }}
  .subtitle {{ font-size: 12.5px; color: #475569; margin-top: 3px; }}
  .legend {{ display: flex; gap: 14px; font-size: 12px; color: #334155; }}
  .lg-item {{ display: flex; align-items: center; gap: 5px; }}
  .dot {{ width: 11px; height: 11px; border-radius: 3px; display: inline-block; }}
  .grid4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 14px; }}
  .grid2 {{ display: grid; grid-template-columns: 1.12fr 0.88fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 13px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 14px; font-weight: 700; margin-bottom: 8px; }}
  .cu {{ font-size: 11px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 11px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 3px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .rl {{ width: 54px; font-size: 11.5px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 116px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 300px; font-size: 11.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 10.5px; }}
  .footer {{ margin-top: 10px; font-size: 11.5px; color: #64748B; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V5 双工况四运行时对比（常规负载 + 严格 4 核超订，108 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc 69a39bf8 (PR #528/#526/#523) · Go 1.24.4 · Pion 89e4ad53 (PIR 默认启用 + TCO/TRMA) · 3 轮中位数</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#7C3AED"></i>Elixir-on-BEAM</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i>Elixir-on-beamc</span>
      <span class="lg-item"><i class="dot" style="background:#0284C7"></i>Go 1.24</span>
      <span class="lg-item"><i class="dot" style="background:#059669"></i>Pion (PIR 默认)</span>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card">
      <div class="ct">4b. 重计算突发抢占隔离（5% 2M 迭代突发，3 轮中位数 · 快路径 P99 越低越好）</div>
      {''.join(hol_rows)}
    </div>
    <div class="card">
      <div class="ct">4 核超订态集群冷启动与均值 RSS（4 场景均值，越低越好）</div>
      {''.join(boot_rows)}
    </div>
  </div>
  <div class="footer">
    <span>亮点：4 核超订态 beamc 网关 4a 超过 Go (1.05× Go / 1.28× BEAM)，4b HoL 快路径 P50/P99/P99.9 蝉联全场第一；Pion (PIR 默认) 拿下超订态 3/4 场景第一。</span>
    <span>短板：4 核强超订下 beamc Pub/Sub 落至 0.57× BEAM；Raft 常规态仍 0.70× BEAM。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "12_v5_dual_regime_overview.png", 1440, 635)


def main():
    v3a = load_med(RAW / "results_full_v3_pvg2_5a4e19eb.jsonl")
    v4 = load_med(RAW / "results_full_v4_pvg1_38ea06c3.jsonl")
    v5a = load_med(RAW / "results_full_v5_norm_pvg2_69a39bf8.jsonl")
    v5b = load_med(RAW / "results_full_v5_oversub_pvg2_69a39bf8.jsonl")
    hol_v5a = load_hol_med(RAW / "results_gw_hol_v5_norm_pvg2_69a39bf8.jsonl")

    make_rss_chart(v3a, v4, v5a, v5b)
    make_dual_regime_chart(v5a, v5b, hol_v5a)
    print("Generated 11_v5_rss_recovery_and_size.png and 12_v5_dual_regime_overview.png")


if __name__ == "__main__":
    main()
