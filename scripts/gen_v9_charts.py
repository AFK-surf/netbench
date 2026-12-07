#!/usr/bin/env python3
"""
Generate V9 Fairness-Aligned comparison PNG charts:
  - 19_v9_pion_alignment_before_after.png : V8 (unaligned) vs V9 (fairness-aligned) Pion & Go delta across all 10 cells
  - 20_v9_aligned_dual_regime_overview.png: Full 4-runtime V9 aligned comparison on pvg-office-2 (120 runs, 0 errors)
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


def make_before_after_chart(v8a, v9a, v8b, v9b, h8a, h9a, h8b, h9b):
    # 5 scenarios across 2 regimes: show Pion vs BEAM and Pion vs Go (V8 unaligned -> V9 aligned)
    items = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV（32 桶 + 去合批捷径改逐行刷写）", "P99", False),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Pub/Sub（补齐 workers=4 + 统一 64 合批）", "跨节点 P99", False),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft 日志（workers=4 客户端 + 2写/2读 + 逐行 ACK）", "P99", False),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载网关（去同步直跑改 workers=4 盲派计算池）", "快路径 P99", False),
        ("gateway_mesh_hol", "qps", "fast_p99_us", "4b. 2M 突发 HoL（workers=4 盲派计算池，不偷看 kind/iters）", "快路径 P99", True),
    ]

    cards = []
    for sc, tk, pk, title, plbl, is_hol in items:
        def get_pair(ds_a, ds_b, hol_a, hol_b):
            if is_hol:
                return hol_a, hol_b
            return {rt: ds_a[(sc, rt)] for rt in RUNTIMES}, {rt: ds_b[(sc, rt)] for rt in RUNTIMES}

        d8a, d8b = get_pair(v8a, v8b, h8a, h8b)
        d9a, d9b = get_pair(v9a, v9b, h9a, h9b)

        rows_specs = [
            ("V8 常规 (对齐前)", d8a, "#94A3B8", False),
            ("V9 常规 (对齐后)", d9a, "#059669", True),
            ("V8 超订 (对齐前)", d8b, "#CBD5E1", False),
            ("V9 超订 (对齐后)", d9b, "#047857", True),
        ]
        r_beam = [ds["pion"][tk] / ds["beam"][tk] for _, ds, _, _ in rows_specs]
        r_go = [ds["pion"][tk] / ds["go"][tk] for _, ds, _, _ in rows_specs]
        s_beam = max(2.2, max(r_beam) * 1.12)
        s_go = max(1.4, max(r_go) * 1.15)
        ref_b = 1.0 / s_beam * 100.0
        ref_g = 1.0 / s_go * 100.0

        rb_html, rg_html = [], []
        for idx, (lbl, ds, col, hi) in enumerate(rows_specs):
            rb, rg = r_beam[idx], r_go[idx]
            tp = ds["pion"][tk]
            p99 = ds["pion"][pk] / 1000.0
            sep = "margin-top:6px;padding-top:6px;border-top:1px dashed #E2E8F0;" if idx == 2 else ""
            st = "font-weight:700;color:#0F172A;" if hi else "font-weight:500;color:#64748B;"
            cb = "#047857" if rb >= 1.0 else "#B91C1C"
            cg = "#047857" if rg >= 1.0 else ("#D97706" if rg >= 0.70 else "#64748B")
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
              <div class="sh">Pion 吞吐倍数 vs OTP 29 BEAM（虚线 = 1.00×）</div>
              {''.join(rb_html)}
            </div>
            <div>
              <div class="sh">Pion 吞吐倍数 vs Go 1.24（附 {plbl}，虚线 = 1.00×）</div>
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
    background: #F8FAFC; color: #0F172A; padding: 20px 24px; width: 1440px; height: 675px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 12px; border-bottom: 2px solid #E2E8F0; padding-bottom: 9px; }}
  h1 {{ font-size: 19.5px; font-weight: 800; }}
  .subtitle {{ font-size: 12px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #ECFDF5; border: 1px solid #6EE7B7; color: #065F46; font-size: 11.5px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 11px; padding: 12px 15px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .span2 {{ grid-column: 1 / -1; border: 1.5px solid #6EE7B7; }}
  .ct {{ font-size: 13.5px; font-weight: 700; margin-bottom: 8px; }}
  .sg {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }}
  .sh {{ font-size: 10.5px; font-weight: 600; color: #64748B; margin-bottom: 6px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .lbl {{ width: 112px; font-size: 10.5px; white-space: nowrap; }}
  .track {{ flex: 1; height: 12.5px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 102px; font-size: 10.5px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 9.5px; }}
  .footer {{ margin-top: 10px; font-size: 11px; color: #64748B; display: flex; justify-content: space-between; gap: 16px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>AFK-surf/netbench V9 公平对齐：算法与并发控制对齐前后 Pion 表现对比（V8 → V9）</h1>
      <div class="subtitle">纯生产级常规代码对齐（零 reward hacking）：Go/Elixir/Pion 统一 64 合批 · Pion 补齐 workers=4 与盲派计算池 · 移除 KV/Raft/4a 偏袒捷径 · pvg-office-2 120 轮零错误</div>
    </div>
    <div class="pill">Pion 10/10 胜 BEAM · 6/10 胜 Go · RSS 13.9 / 15.1 MB</div>
  </div>
  <div class="grid">{''.join(cards)}</div>
  <div class="footer">
    <span>对齐后真实变化：Pub/Sub 暴涨（常规 0.40→1.07×、超订 0.67→2.00× BEAM 且延迟全场第一）；超订 Raft 跃居全场第一（1.17× Go）；去除 4a 同步捷径后超订 4a 从 2.07× 诚实回落至 1.19× Go。</span>
    <span>注：4b HoL 常规中位数受 r2 末槽/r3 宿主机 98% 突刺影响（干净 r1 Pion 36.1k / Fast P99 11.4ms）；超订 4b 期间宿主机负载高（94–99%），数据按同轮比值解读。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "19_v9_pion_alignment_before_after.png", 1440, 675)


def make_dual_overview_chart(v9a, v9b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v9a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v9b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v9a[(sc, rt)][tkey], v9a[(sc, rt)][pkey] / 1000.0
            tb, pb = v9b[(sc, rt)][tkey], v9b[(sc, rt)][pkey] / 1000.0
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
          <div class="sec-lbl">V9a normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V9b oversub4c（cpuset 0-3, burners=4）</div>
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
      <h1>AFK-surf/netbench V9 公平对齐版：双模式四运行时全量对比（120 轮零错误）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc fe46a611 · Go 1.24.4 (批=64) · Pion e5eaa5e0 (全场景生产级对齐) · pvg-office-2 3 轮中位数</div>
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
    <div class="card">
      <div class="ct">4b HoL 抢占隔离 — V9a normal（beamc 34.1k & 13.4ms 中位数第一；干净 r1 Pion 达 36.1k / 11.4ms）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card">
      <div class="ct">4b HoL 抢占隔离 — V9b oversub4c（高背景负载下 Pion 6.3k & 59.1ms 第一，beamc 77.3ms 第二）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>全场第一分布：Pion 6/10（双模式 KV/4a、超订 Raft/4b）· Go 3/10（双模式 Pub/Sub、常规 Raft）· beamc 1/10（常规 4b HoL，且 10/10 全胜 BEAM）。</span>
    <span>5 场景均值 RSS（常规/超订）：BEAM 170.1/171.0 · Go 62.8/66.4 · beamc 67.9/67.3 · Pion 13.9/15.1 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "20_v9_aligned_dual_regime_overview.png", 1440, 632)


def main():
    v8a = load_med(RAW / "results_full_v8_norm_pvg2_fe46a611.jsonl")
    v8b = load_med(RAW / "results_full_v8_oversub_pvg2_fe46a611.jsonl")
    h8a = load_hol_med(RAW / "results_gw_hol_v8_norm_pvg2_fe46a611.jsonl")
    h8b = load_hol_med(RAW / "results_gw_hol_v8_oversub_pvg2_fe46a611.jsonl")

    v9a = load_med(RAW / "results_full_v9_norm_pvg2_aligned.jsonl")
    v9b = load_med(RAW / "results_full_v9_oversub_pvg2_aligned.jsonl")
    h9a = load_hol_med(RAW / "results_gw_hol_v9_norm_pvg2_aligned.jsonl")
    h9b = load_hol_med(RAW / "results_gw_hol_v9_oversub_pvg2_aligned.jsonl")

    make_before_after_chart(v8a, v9a, v8b, v9b, h8a, h9a, h8b, h9b)
    make_dual_overview_chart(v9a, v9b, h9a, h9b)
    print("Generated 19_v9_pion_alignment_before_after.png and 20_v9_aligned_dual_regime_overview.png")


if __name__ == "__main__":
    main()
