#!/usr/bin/env python3
"""
Generate Official V12 6-Runtime PNG charts (BEAM, beamc @ c100d3b0, Go 1.24.4, Pion e5eaa5e0, Node v24.22.1, Bun 1.4.5):
  - 25_v12_6rt_dual_regime_overview.png      : Full 6-runtime dual-regime throughput & P99 overview (180 runs, 0 errors)
  - 26_v12_node_bun_footprint_and_ratios.png : Node vs Bun head-to-head ratios + 6-runtime RSS & Cold Boot comparison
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


def make_6rt_overview(v12a, v12b, hol_a, hol_b):
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "req/s", "1. 分片 Quorum KV", "P99"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "msg/s", "2. 三节点 Pub/Sub", "跨节点 P99"),
        ("raft_log", "ops_per_s", "p99_us", "ops/s", "3. 三节点 Raft 日志", "P99"),
        ("gateway_mesh", "qps", "fast_p99_us", "req/s", "4a. 混合负载网关", "快路径 P99"),
    ]

    top_cards = []
    for sc, tkey, pkey, unit, title, plbl in scenarios:
        mx_a = max(v12a[(sc, rt)][tkey] for rt in RUNTIMES)
        mx_b = max(v12b[(sc, rt)][tkey] for rt in RUNTIMES)
        ra, rb = [], []
        for rt in RUNTIMES:
            ta, pa = v12a[(sc, rt)][tkey], v12a[(sc, rt)][pkey] / 1000.0
            tb, pb = v12b[(sc, rt)][tkey], v12b[(sc, rt)][pkey] / 1000.0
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
          <div class="sec-lbl">V12a normal（cpuset 0-15, burners=0）</div>
          {''.join(ra)}
          <div class="sec-lbl" style="margin-top:8px">V12b oversub4c（cpuset 0-3, burners=4）</div>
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
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: 730px;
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
  .ct {{ font-size: 13.2px; font-weight: 700; margin-bottom: 6px; }}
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
      <h1>AFK-surf/netbench Official V12：六运行时双模式全量对比（180 轮零错误，安静宿主机）</h1>
      <div class="subtitle">OTP 29.1.2 BEAM · beamc c100d3b0 · Go 1.24.4 · Pion e5eaa5e0 · Node.js v24.22.1 · Bun 1.4.5 · pvg-office-2 3 轮中位数（29/30 轮 cpu_busy 0–29%）</div>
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
      <div class="ct">4b HoL — V12a normal（beamc 39.2k #1；Bun 26.7k 胜 Node 2.83×，HeavyP99 16.7ms 最低）</div>
      {hol_block(hol_a)}
    </div>
    <div class="card-hl">
      <div class="ct">4b HoL — V12b oversub4c（beamc 12.1k #1；Bun 9.6k 胜 Node 2.94×，HeavyP99 35.9ms 最低）</div>
      {hol_block(hol_b)}
    </div>
  </div>
  <div class="footer">
    <span>全场第一（10 项）：Pion 4/10 · Go 4/10 · beamc 2/10（双模式 4b HoL，且超订 4a 1.03× 胜 Go）。JS 运行时：Bun 4b HoL 胜 BEAM（常规 1.65×/超订 1.37×），超订 4/5 胜 BEAM；Node 超订 KV 1.08× 胜 BEAM。</span>
    <span>5 场景均值 RSS（常规/超订）：Pion 13.4/15.4 · Go 58.0/68.4 · beamc 63.8/66.1 · BEAM 171.7/172.5 · Bun 200.8/197.5 · Node 304.2/311.3 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "25_v12_6rt_dual_regime_overview.png", 1480, 730)


def make_node_bun_footprint_chart(v12a, v12b, hol_a, hol_b):
    # Left: Node vs Bun relative to BEAM across all 10 cells
    items = [
        ("kv_cluster", "qps", "1. KV Cluster", False),
        ("pubsub_mesh", "deliveries_per_s", "2. Pub/Sub Mesh", False),
        ("raft_log", "ops_per_s", "3. Raft Log", False),
        ("gateway_mesh", "qps", "4a. Gateway (200k)", False),
        ("gateway_mesh_hol", "qps", "4b. HoL (2M)", True),
    ]

    def get_tp(sc, tk, is_hol, regime, rt):
        if is_hol:
            return (hol_a if regime == "normal" else hol_b)[rt][tk]
        return (v12a if regime == "normal" else v12b)[(sc, rt)][tk]

    ratio_blocks = []
    for regime, rtitle in [("normal", "V12a normal（相对 OTP 29 BEAM = 1.00×）"), ("oversub4c", "V12b oversub4c（相对 OTP 29 BEAM = 1.00×）")]:
        rows_html = []
        scale = 1.85
        ref = 1.0 / scale * 100.0
        for sc, tk, lbl, is_hol in items:
            b_tp = get_tp(sc, tk, is_hol, regime, "beam")
            n_tp = get_tp(sc, tk, is_hol, regime, "node")
            u_tp = get_tp(sc, tk, is_hol, regime, "bun")
            rn = n_tp / b_tp
            ru = u_tp / b_tp
            ratio_ub = u_tp / n_tp
            cn = "#047857" if rn >= 1.0 else "#475569"
            cu = "#047857" if ru >= 1.0 else "#475569"
            rows_html.append(f"""
              <div class="pair">
                <div class="plbl">{lbl} <span class="badge">Bun/Node {ratio_ub:.2f}×</span></div>
                <div class="bar-row">
                  <div class="rl2">Node 24</div>
                  <div class="track"><div class="ref" style="left:{ref:.1f}%"></div><div class="bar" style="width:{min(100,rn/scale*100):.1f}%;background:#65A30D"></div></div>
                  <div class="val"><b style="color:{cn}">{rn:.2f}×</b> <span class="sub">({fmt_k(n_tp)})</span></div>
                </div>
                <div class="bar-row">
                  <div class="rl2">Bun 1.4</div>
                  <div class="track"><div class="ref" style="left:{ref:.1f}%"></div><div class="bar" style="width:{min(100,ru/scale*100):.1f}%;background:#DB2777"></div></div>
                  <div class="val"><b style="color:{cu}">{ru:.2f}×</b> <span class="sub">({fmt_k(u_tp)})</span></div>
                </div>
              </div>
            """)
        ratio_blocks.append(f"""
          <div class="card">
            <div class="ct">{rtitle}</div>
            {''.join(rows_html)}
          </div>
        """)

    # Right top: 6-runtime Mean Peak RSS (normal & oversub4c)
    sc_list = ["kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh", "gateway_mesh_hol"]
    def avg_metric(ds_full, ds_hol, rt, key):
        vals = [ds_full[(sc, rt)][key] for sc in sc_list[:4]] + [ds_hol[rt][key]]
        return statistics.mean(vals)

    rss_a = {rt: avg_metric(v12a, hol_a, rt, "total_rss_mb") for rt in RUNTIMES}
    rss_b = {rt: avg_metric(v12b, hol_b, rt, "total_rss_mb") for rt in RUNTIMES}
    boot_a = {rt: avg_metric(v12a, hol_a, rt, "cluster_boot_ms") for rt in RUNTIMES}
    boot_b = {rt: avg_metric(v12b, hol_b, rt, "cluster_boot_ms") for rt in RUNTIMES}

    max_rss = max(max(rss_a.values()), max(rss_b.values()))
    rss_rows = []
    for rt in sorted(RUNTIMES, key=lambda r: rss_a[r]):
        ra_v, rb_v = rss_a[rt], rss_b[rt]
        rss_rows.append(f"""
          <div class="fp-row">
            <div class="rl3">{RT_SHORT[rt]}</div>
            <div class="fp-bars">
              <div class="track2"><div class="bar" style="width:{ra_v/max_rss*100:.1f}%;background:{RT_COLOR[rt]}"></div></div>
              <div class="track2"><div class="bar" style="width:{rb_v/max_rss*100:.1f}%;background:{RT_COLOR[rt]};opacity:0.55"></div></div>
            </div>
            <div class="fp-val"><b>{ra_v:.1f}</b> / {rb_v:.1f} MB</div>
          </div>
        """)

    # Cold boot (cap bar visual at 300ms with overflow annotation for BEAM oversub 7,775ms!)
    boot_cap = 290.0
    boot_rows = []
    for rt in sorted(RUNTIMES, key=lambda r: boot_a[r]):
        ba_v, bb_v = boot_a[rt], boot_b[rt]
        wa = min(100.0, ba_v / boot_cap * 100.0)
        wb = min(100.0, bb_v / boot_cap * 100.0)
        bb_txt = f"{bb_v:,.0f}" if bb_v >= 1000 else f"{bb_v:.1f}"
        boot_rows.append(f"""
          <div class="fp-row">
            <div class="rl3">{RT_SHORT[rt]}</div>
            <div class="fp-bars">
              <div class="track2"><div class="bar" style="width:{wa:.1f}%;background:{RT_COLOR[rt]}"></div></div>
              <div class="track2"><div class="bar" style="width:{wb:.1f}%;background:{RT_COLOR[rt]};opacity:0.55"></div></div>
            </div>
            <div class="fp-val"><b>{ba_v:.1f}</b> / {bb_txt} ms</div>
          </div>
        """)

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    background: #F8FAFC; color: #0F172A; padding: 18px 24px; width: 1480px; height: 790px;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 12px; border-bottom: 2px solid #E2E8F0; padding-bottom: 8px; }}
  h1 {{ font-size: 19px; font-weight: 800; }}
  .subtitle {{ font-size: 11.6px; color: #475569; margin-top: 3px; }}
  .pill {{ background: #FDF2F8; border: 1px solid #F9A8D4; color: #9D174D; font-size: 11.2px; font-weight: 700; padding: 6px 12px; border-radius: 8px; white-space: nowrap; }}
  .row-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 12px 15px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .ct {{ font-size: 13.2px; font-weight: 700; margin-bottom: 8px; }}
  .pair {{ margin-bottom: 6px; padding-bottom: 5px; border-bottom: 1px dashed #F1F5F9; }}
  .pair:last-child {{ margin-bottom: 0; padding-bottom: 0; border-bottom: none; }}
  .plbl {{ font-size: 11px; font-weight: 700; color: #1E293B; margin-bottom: 3px; display: flex; justify-content: space-between; align-items: center; }}
  .badge {{ font-size: 9.8px; font-weight: 700; color: #9D174D; background: #FDF2F8; border: 1px solid #FBCFE8; padding: 1px 6px; border-radius: 4px; }}
  .bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 3px; }}
  .rl2 {{ width: 52px; font-size: 10.3px; font-weight: 600; color: #475569; white-space: nowrap; }}
  .track {{ flex: 1; height: 11px; background: #F1F5F9; border-radius: 4px; position: relative; }}
  .bar {{ height: 100%; border-radius: 4px; }}
  .ref {{ position: absolute; top: -2px; bottom: -2px; width: 1.5px; border-left: 1.5px dashed #475569; z-index: 2; }}
  .val {{ width: 112px; font-size: 10.3px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ color: #64748B; font-size: 9.4px; }}
  .fp-sub {{ font-size: 10.3px; color: #64748B; margin-bottom: 7px; }}
  .fp-row {{ display: flex; align-items: center; gap: 8px; margin-bottom: 7px; }}
  .rl3 {{ width: 56px; font-size: 11px; font-weight: 700; color: #334155; white-space: nowrap; }}
  .fp-bars {{ flex: 1; display: flex; flex-direction: column; gap: 2.5px; }}
  .track2 {{ height: 9px; background: #F1F5F9; border-radius: 3px; overflow: hidden; }}
  .fp-val {{ width: 126px; font-size: 10.8px; text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; color: #334155; }}
  .footer {{ margin-top: 2px; font-size: 10.7px; color: #64748B; display: flex; justify-content: space-between; gap: 14px; }}
</style></head><body>
  <div class="hdr">
    <div>
      <h1>Node.js v24.22.1 vs Bun 1.4.5 专题对比 &amp; 六运行时内存/冷启动全景（Official V12）</h1>
      <div class="subtitle">生产级公平对齐实现：Node (node:net + zlib.crc32 + worker_threads) vs Bun (Bun.listen/connect + Bun.hash.crc32 + Worker) · 统一 64 合批与 workers=4 盲派计算池</div>
    </div>
    <div class="pill">Bun 4b HoL 领先 Node 2.8–2.9× · 内存省 34–37% · 启动快 3.1×</div>
  </div>
  <div class="row-grid">{''.join(ratio_blocks)}</div>
  <div class="row-grid">
    <div class="card">
      <div class="ct">六运行时集群峰值内存 Peak RSS（5 场景均值，实色=normal / 浅色=oversub4c）</div>
      <div class="fp-sub">由 harness/rss_wrap（wait4 ru_maxrss）精确统计单进程含全部工作线程物理峰值</div>
      {''.join(rss_rows)}
    </div>
    <div class="card">
      <div class="ct">六运行时集群冷启动时间（5 场景均值，实色=normal / 浅色=oversub4c，轴上限 290ms）</div>
      <div class="fp-sub">含全部节点进程 + 工作线程池就绪与集群握手；BEAM 超订态因 4 核争抢达 7,775ms（超出轴上限）</div>
      {''.join(boot_rows)}
    </div>
  </div>
  <div class="footer">
    <span>架构差异解读：KV/PubSub/Raft 为单事件循环 I/O（1 核/节点），常规下 JS 落后多核 Go/Pion/beamc；超订 4 核下多核优势收敛，Bun 4/5 胜 BEAM；4b HoL 靠 4 线程 JSC Worker 池，Bun 达 0.80–0.93× Go 且 HeavyP99 全场最低。</span>
    <span>内存代价：Node gateway_mesh 达 393–398 MB（2 后端 × 4 V8 Isolate），Bun 249/230 MB（JSC Worker 更轻），beamc 56/62 MB，Pion 仅 7.8/8.9 MB。</span>
  </div>
</body></html>"""
    render(html, CHARTS / "26_v12_node_bun_footprint_and_ratios.png", 1480, 790)


def main():
    v12a = load_med(RAW / "results_full_v12_norm_pvg2_6rt.jsonl")
    v12b = load_med(RAW / "results_full_v12_oversub_pvg2_6rt.jsonl")
    h12a = load_hol_med(RAW / "results_gw_hol_v12_norm_pvg2_6rt.jsonl")
    h12b = load_hol_med(RAW / "results_gw_hol_v12_oversub_pvg2_6rt.jsonl")

    make_6rt_overview(v12a, v12b, h12a, h12b)
    make_node_bun_footprint_chart(v12a, v12b, h12a, h12b)
    print("Generated 25_v12_6rt_dual_regime_overview.png and 26_v12_node_bun_footprint_and_ratios.png")


if __name__ == "__main__":
    main()
