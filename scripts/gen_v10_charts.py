#!/usr/bin/env python3
"""
Generate V10 Official benchmark PNG charts (beamc @ ba455147 on fairness-aligned bfdf6f5 baseline):
  - 21_v10_beamc_stage11_14_delta.png : beamc evolution V7 -> V8 -> V9 -> V10 (Stage 11-14 + #589) vs BEAM & vs Go across all 10 cells
  - 22_v10_dual_regime_overview.png   : Full 4-runtime V10 dual-regime overview on quiet pvg-office-2 (120 runs, 0 errors)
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


def make_beamc_delta_chart(v7a, v7b, v8a, v8b, v9a, v9b, v10a, v10b, h7a, h7b, h8a, h8b, h9a, h9b, h10a, h10b):
    items = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（常规首次超越 Go 1.16×，P99 11.0ms 优于 Go 17.2ms）", "P99", False),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Pub/Sub（常规 1.33× BEAM / 1.03× Pion；超订 0.78× BEAM 为主要缺口）", "跨节点 P99", False),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft 日志（常规 1.35× BEAM / 0.97× Pion；超订 1.05× BEAM / P99 17.5ms）", "P99", False),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载网关（常规 1.08× Go，超订 1.88× BEAM / 0.99× Go 且 P99 胜 Go）", "快路径 P99", False),
        ("gateway_mesh_hol", "qps", "fast_p99_us", "4b. 2M 突发 HoL（常规 & 超订双模式全场第一！超订快路径 P99 34.9ms 领先 Go 2.2×）", "快路径 P99", True),
    ]

    cards = []
    for sc, tk, pk, title, plbl, is_hol in items:
        def pick(ds_a, ds_b, hol_a, hol_b):
            if is_hol:
                return hol_a, hol_b
            return {rt: ds_a[(sc, rt)] for rt in RUNTIMES}, {rt: ds_b[(sc, rt)] for rt in RUNTIMES}

        d7a, d7b = pick(v7a, v7b, h7a, h7b)
        d8a, d8b = pick(v8a, v8b, h8a, h8b)
        d9a, d9b = pick(v9a, v9b, h9a, h9b)
        d10a, d10b = pick(v10a, v10b, h10a, h10b)

        rows_specs = [
            ("V8 常规 (fe46a611)", d8a, "#CBD5E1", False),
            ("V9 常规 (对齐基线)", d9a, "#94A3B8", False),
            ("V10 常规 (ba455147)", d10a, "#EA580C", True),
            ("V8 超订 (fe46a611)", d8b, "#E2E8F0", False),
            ("V9 超订 (对齐基线)", d9b, "#94A3B8", False),
            ("V10 超订 (ba455147)", d10b, "#C2410C", True),
        ]
        r_beam = [ds["beamc"][tk] / ds["beam"][tk] for _, ds, _, _ in rows_specs]
        r_go = [ds["beamc"][tk] / ds["go"][tk] for _, ds, _, _ in rows_specs]
        s_beam = max(2.2, max(r_beam) * 1.10)
        s_go = max(1.35, max(r_go) * 1.12)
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
            cg = "#047857" if rg >= 1.0 else ("#D97706" if rg >= 0.78 else "#64748B")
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
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1440px; height: 775px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 11px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 19px; font-weight: 800; }}
  .subtitle {{ font-size: 11.5px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #FFF7ED; border: 1px solid #FDBA74; color: #9A3412; font-size: 11.5px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 11px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 11px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .span2 {{ grid-column: 1 / -1; border: 1.5px solid #FDBA74; }}
  .ct {{ font-size: 13px; font-weight: 700; margin-bottom: 7px; }}
  .sg {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .sh {{ font-size: 10.5px; font-weight: 600; color: #64748B; margin-bottom: 5px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }}
  .lbl {{ width: 122px; font-size: 10.2px; white-space: nowrap; }}
  .track {{ flex: 1; height: 11.5px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 102px; font-size: 10.2px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 9.2px; }}
  .footer {{ margin-top: 9px; font-size: 10.8px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/beamc Stage 11–14 + #589 实测演进（V8/V9 fe46a611 → V10 ba455147）</h1>
      <div class="subtitle">5 枚核心 PR（56B HeapFrag / 零拷贝 ets:take / 64 分片 io_poller / 14 项 DIRECT_FAST_BIFS）· 同机 pvg-office-2 120 轮零错误（29/30 轮安静窗口 cpu_busy 3–29%）</div>
    </div>
    <div class="pill">vs BEAM 9/10 · vs Go 4/10胜+1平(0.99×) · 双模式 4b HoL #1</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>V10 最大突破：常规 KV 首次反超 Go（1.16×，P99 11.0 vs 17.2ms）；常规 4a 反超 Go（1.08×）；超订 4a 追平 Go（0.99×，P99 胜 Go）；双模式 4b HoL 包揽全场第一；均值 RSS 降至 65.5/65.2 MB（超订低于 Go）。</span>
    <span>诚实保留缺口：超订 Pub/Sub 0.78× BEAM（吞吐 387k vs BEAM 496k，尽管延迟优于 BEAM）；超订 Raft 1.05× BEAM（P99 17.5ms 偏高）；超订 4b HeavyP99 353ms（保护快路径代价）。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "21_v10_beamc_stage11_14_delta.png", 1440, 775)


def make_dual_overview_chart(v10a, v10b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v10a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v10b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v10a[(sc, rt)][tkey], v10a[(sc, rt)][pkey] / 1000.0
            tb, pb = v10b[(sc, rt)][tkey], v10b[(sc, rt)][pkey] / 1000.0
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
          <div class="sec-lbl">V10a normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V10b oversub4c（cpuset 0-3, burners=4）</div>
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
  .card-hl {{ background: #FFFFFF; border: 1.5px solid #FDBA74; border-radius: 11px; padding: 12px 14px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 13.5px; font-weight: 700; margin-bottom: 7px; }}
  .cu {{ font-size: 10.5px; font-weight: 500; color: #64748B; }}
  .sec-lbl {{ font-size: 10.5px; font-weight: 600; color: #475569; margin-bottom: 5px; background: #F1F5F9; padding: 3px 7px; border-radius: 4px; }}
  .r {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .rl {{ width: 52px; font-size: 11px; font-weight: 600; color: #334155; white-space: nowrap; }}
  .tr {{ flex: 1; height: 13px; background: #F1F5F9; border-radius: 4px; overflow: hidden; }}
  .b {{ height: 100%; border-radius: 4px; }}
  .rv {{ width: 118px; font-size: 10.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .rv2 {{ width: 382px; font-size: 11px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .m {{ color: #64748B; font-size: 10px; }}
  .footer {{ margin-top: 10px; font-size: 11px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench Official V10：双模式四运行时全量对比（beamc @ ba455147，120 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc ba455147 (Stage 11–14 + #589) · Go 1.24.4 · Pion e5eaa5e0（基于 V9 公平对齐基线 bfdf6f5）· pvg-office-2 安静窗口 3 轮中位数</div>
    </div>
    <div class="legend">
      <span class="lg-item"><i class="dot" style="background:#7C3AED"></i>Elixir-on-BEAM</span>
      <span class="lg-item"><i class="dot" style="background:#EA580C"></i>Elixir-on-beamc</span>
      <span class="lg-item"><i class="dot" style="background:#0284C7"></i>Go 1.24</span>
      <span class="lg-item"><i class="dot" style="background:#059669"></i>Pion (Aligned)</span>
    </div>
  </div>
  <div class="grid4">{''.join(top_cards)}</div>
  <div class="grid2">
    <div class="card-hl">
      <div class="ct">4b HoL 抢占隔离 — V10a normal（beamc 30.9k &amp; Fast P50/P99 1.7/14.1ms 全场第一）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card-hl">
      <div class="ct">4b HoL 抢占隔离 — V10b oversub4c（beamc 6.5k &amp; Fast P99 34.9ms 全场第一，领先 Go 2.2×）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>全场第一分布（10 项）：Pion 5/10（双模式 KV/4a、超订 Raft）· Go 3/10（双模式 Pub/Sub、常规 Raft）· beamc 2/10（双模式 4b HoL 全包揽，且常规 KV/4a 反超 Go）。</span>
    <span>5 场景均值 RSS（常规/超订）：BEAM 172.1/172.2 · Go 60.2/65.4 · beamc 65.5/65.2 · Pion 14.4/15.3 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "22_v10_dual_regime_overview.png", 1440, 632)


def main():
    v7a = load_med(RAW / "results_full_v7_norm_pvg2_5cad0f64.jsonl")
    v7b = load_med(RAW / "results_full_v7_oversub_pvg2_5cad0f64.jsonl")
    h7a = load_hol_med(RAW / "results_gw_hol_v7_norm_pvg2_5cad0f64.jsonl")
    h7b = load_hol_med(RAW / "results_gw_hol_v7_oversub_pvg2_5cad0f64.jsonl")

    v8a = load_med(RAW / "results_full_v8_norm_pvg2_fe46a611.jsonl")
    v8b = load_med(RAW / "results_full_v8_oversub_pvg2_fe46a611.jsonl")
    h8a = load_hol_med(RAW / "results_gw_hol_v8_norm_pvg2_fe46a611.jsonl")
    h8b = load_hol_med(RAW / "results_gw_hol_v8_oversub_pvg2_fe46a611.jsonl")

    v9a = load_med(RAW / "results_full_v9_norm_pvg2_aligned.jsonl")
    v9b = load_med(RAW / "results_full_v9_oversub_pvg2_aligned.jsonl")
    h9a = load_hol_med(RAW / "results_gw_hol_v9_norm_pvg2_aligned.jsonl")
    h9b = load_hol_med(RAW / "results_gw_hol_v9_oversub_pvg2_aligned.jsonl")

    v10a = load_med(RAW / "results_full_v10_norm_pvg2_ba455147.jsonl")
    v10b = load_med(RAW / "results_full_v10_oversub_pvg2_ba455147.jsonl")
    h10a = load_hol_med(RAW / "results_gw_hol_v10_norm_pvg2_ba455147.jsonl")
    h10b = load_hol_med(RAW / "results_gw_hol_v10_oversub_pvg2_ba455147.jsonl")

    make_beamc_delta_chart(v7a, v7b, v8a, v8b, v9a, v9b, v10a, v10b, h7a, h7b, h8a, h8b, h9a, h9b, h10a, h10b)
    make_dual_overview_chart(v10a, v10b, h10a, h10b)
    print("Generated 21_v10_beamc_stage11_14_delta.png and 22_v10_dual_regime_overview.png")


if __name__ == "__main__":
    main()
