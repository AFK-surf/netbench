#!/usr/bin/env python3
"""
Generate publication-grade PNG charts from netbench raw JSONL results
and build_metrics.log using pure Python HTML/SVG + headless Chromium.
"""
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHARTS_DIR = ROOT / "docs" / "charts"
CHARTS_DIR.mkdir(parents=True, exist_ok=True)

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


def load_results(path: Path):
    by_sc_rt = defaultdict(list)
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            by_sc_rt[(row["scenario"], row["runtime"])].append(row)
    med = {}
    for (sc, rt), rows in by_sc_rt.items():
        agg = {"runs": len(rows)}
        num_keys = set()
        for r in rows:
            for k, v in r.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    num_keys.add(k)
        for k in num_keys:
            vals = [r[k] for r in rows if k in r]
            agg[k] = statistics.median(vals)
            agg[k + "_min"] = min(vals)
            agg[k + "_max"] = max(vals)
        med[(sc, rt)] = agg
    return med, by_sc_rt


def load_build_metrics(path: Path):
    sizes = {}
    times = {}
    if not path.exists():
        return times, sizes
    txt = path.read_text()
    for m in re.finditer(r"(go|pion|beamc)_build_(\w+)_ms=(\d+)\s+size=(\d+)\s+stripped=(\d+)", txt):
        rt, sc, ms, sz, st = m.group(1), m.group(2), int(m.group(3)), int(m.group(4)), int(m.group(5))
        times[(sc, rt)] = ms
        sizes[(sc, rt)] = (sz, st)
    m = re.search(r"elixir_compile_ms=(\d+)", txt)
    if m:
        for sc in ["kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh"]:
            times[(sc, "beam")] = int(m.group(1))
    return times, sizes


def render_html_to_png(html: str, out_png: Path, width: int, height: int):
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as tf:
        tf.write(html)
        tmp_html = tf.name
    try:
        cmd = [
            "chromium",
            "--headless",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            f"--window-size={width},{height}",
            "--force-device-scale-factor=2",
            f"--screenshot={out_png}",
            f"file://{tmp_html}",
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        os.unlink(tmp_html)


def base_html(title: str, subtitle: str, body_html: str, width: int, height: int) -> str:
    legend = "".join(
        f'<span class="leg-item"><span class="dot" style="background:{RT_COLOR[rt]}"></span>{RT_LABEL[rt]}</span>'
        for rt in RUNTIMES
    )
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: {width}px; height: {height}px;
    background: #ffffff;
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, -apple-system, sans-serif;
    color: #0f172a;
    padding: 24px 28px;
    overflow: hidden;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 16px; border-bottom: 1.5px solid #e2e8f0; padding-bottom: 12px; }}
  .title {{ font-size: 20px; font-weight: 700; letter-spacing: -0.3px; color: #0f172a; }}
  .sub {{ font-size: 12px; color: #64748b; margin-top: 3px; }}
  .legend {{ display: flex; gap: 16px; align-items: center; }}
  .leg-item {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #334155; }}
  .dot {{ width: 10px; height: 10px; border-radius: 3px; display: inline-block; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
  .card {{
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px;
    padding: 14px 16px;
  }}
  .card-title {{ font-size: 14px; font-weight: 700; color: #1e293b; margin-bottom: 2px; }}
  .card-sub {{ font-size: 11px; color: #64748b; margin-bottom: 12px; }}
  .bar-row {{ display: flex; align-items: center; margin-bottom: 8px; gap: 10px; }}
  .bar-lbl {{ width: 112px; font-size: 12px; font-weight: 600; color: #334155; text-align: right; flex-shrink: 0; }}
  .bar-track {{ flex: 1; height: 22px; background: #e2e8f0; border-radius: 5px; position: relative; overflow: visible; }}
  .bar-fill {{ height: 100%; border-radius: 5px; display: flex; align-items: center; }}
  .bar-val {{ font-size: 11.5px; font-weight: 700; color: #0f172a; width: 132px; flex-shrink: 0; font-variant-numeric: tabular-nums; }}
  .badge {{ font-size: 10px; font-weight: 600; color: #475569; margin-left: 4px; }}
  .footer {{ margin-top: 12px; font-size: 10.5px; color: #94a3b8; display: flex; justify-content: space-between; }}
  .pair-row {{ display: flex; align-items: center; margin-bottom: 9px; gap: 8px; }}
  .pair-bars {{ flex: 1; display: flex; flex-direction: column; gap: 3px; }}
  .mini-track {{ width: 100%; height: 11px; background: #e2e8f0; border-radius: 3px; }}
  .mini-fill {{ height: 100%; border-radius: 3px; }}
  .pair-vals {{ width: 155px; font-size: 11px; font-weight: 600; color: #1e293b; font-variant-numeric: tabular-nums; line-height: 1.25; }}
</style>
</head>
<body>
  <div class="hdr">
    <div>
      <div class="title">{title}</div>
      <div class="sub">{subtitle}</div>
    </div>
    <div class="legend">{legend}</div>
  </div>
  {body_html}
  <div class="footer">
    <span>Host: pvg-office-1 (AMD Ryzen 7 PRO 8845HS 16T, Linux 6.12) · 4 workers/node · Median of 3 interleaved rounds · 0 errors</span>
    <span>github.com/AFK-surf/netbench</span>
  </div>
</body>
</html>"""


def fmt_k(v: float) -> str:
    if v >= 1_000_000:
        return f"{v/1_000_000:.2f}M"
    if v >= 10_000:
        return f"{v/1_000:.1f}k"
    return f"{v:,.0f}"


def fmt_us(v: float) -> str:
    if v >= 10_000:
        return f"{v/1000:.2f} ms"
    if v >= 1000:
        return f"{v/1000:.2f} ms"
    return f"{v:.0f} µs"


def chart_throughput(med):
    panels = [
        ("kv_cluster", "qps", "1. 分片 Quorum KV 集群 (4 节点)", "HTTP/1.1 C=256 · 80% GET / 20% W=2 PUT · req/s (↑)", "req/s"),
        ("pubsub_mesh", "deliveries_per_s", "2. 三节点全互联 Pub/Sub (3 节点)", "600 订阅连接 · 360k 扇出投递 · msg/s (↑)", "msg/s"),
        ("raft_log", "ops_per_s", "3. 三节点 Raft Quorum 日志 (3 节点)", "C=64 并发提案 · CRC32 WAL 2/3 提交 · ops/s (↑)", "ops/s"),
        ("gateway_mesh", "qps", "4. 四节点混合负载微服务网关 (4 节点)", "HTTP+JSON C=128 · 95% 快路径 + 5% 重计算 · req/s (↑)", "req/s"),
    ]
    cards = []
    for sc, key, title, sub, unit in panels:
        vals = {rt: med[(sc, rt)][key] for rt in RUNTIMES}
        vmax = max(vals.values()) or 1.0
        base = vals["beam"] or 1.0
        rows = []
        for rt in RUNTIMES:
            v = vals[rt]
            pct = max(2.0, v / vmax * 100.0)
            ratio = v / base
            badge = "(1.00×)" if rt == "beam" else f"({ratio:.2f}×)"
            rows.append(
                f'<div class="bar-row">'
                f'<div class="bar-lbl">{RT_LABEL[rt]}</div>'
                f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{RT_COLOR[rt]}"></div></div>'
                f'<div class="bar-val">{fmt_k(v)} {unit} <span class="badge">{badge}</span></div>'
                f'</div>'
            )
        cards.append(f'<div class="card"><div class="card-title">{title}</div><div class="card-sub">{sub}</div>{"".join(rows)}</div>')
    html = base_html(
        "分布式网络吞吐量对比：BEAM vs beamc-AOT vs Go vs Pion",
        "4 组真实多进程 TCP 集群场景 · 越高越好（括号为相对 Elixir-on-BEAM 倍数）",
        f'<div class="grid2">{"".join(cards)}</div>',
        1180, 560,
    )
    render_html_to_png(html, CHARTS_DIR / "01_throughput.png", 1180, 560)


def chart_latency(med):
    panels = [
        ("kv_cluster", "p50_us", "p99_us", "1. 分片 Quorum KV 延迟", "P50（上条深色）与 P99（下条浅色）· 越低越好 (↓)"),
        ("pubsub_mesh", "remote_p50_us", "remote_p99_us", "2. Pub/Sub 跨节点投递延迟", "跨 Broker 端到端 P50 / P99 · 越低越好 (↓)"),
        ("raft_log", "p50_us", "p99_us", "3. Raft 多数派提交延迟", "客户端提案到 2/3 提交 P50 / P99 · 越低越好 (↓)"),
        ("gateway_mesh", "fast_p99_us", "fast_p999_us", "4. 混合负载网关：快路径尾延迟隔离", "5% 重计算干扰下 95% 快路径 P99（上）/ P99.9（下）(↓)"),
    ]
    cards = []
    for sc, k1, k2, title, sub in panels:
        vmax = max(max(med[(sc, rt)][k1], med[(sc, rt)][k2]) for rt in RUNTIMES) or 1.0
        rows = []
        l1 = "P99" if sc == "gateway_mesh" else "P50"
        l2 = "P99.9" if sc == "gateway_mesh" else "P99"
        for rt in RUNTIMES:
            v1 = med[(sc, rt)][k1]
            v2 = med[(sc, rt)][k2]
            p1 = max(2.0, v1 / vmax * 100.0)
            p2 = max(2.0, v2 / vmax * 100.0)
            col = RT_COLOR[rt]
            rows.append(
                f'<div class="pair-row">'
                f'<div class="bar-lbl">{RT_LABEL[rt]}</div>'
                f'<div class="pair-bars">'
                f'  <div class="mini-track"><div class="mini-fill" style="width:{p1:.1f}%;background:{col}"></div></div>'
                f'  <div class="mini-track"><div class="mini-fill" style="width:{p2:.1f}%;background:{col};opacity:0.45"></div></div>'
                f'</div>'
                f'<div class="pair-vals">{l1}: {fmt_us(v1)}<br>{l2}: {fmt_us(v2)}</div>'
                f'</div>'
            )
        cards.append(f'<div class="card"><div class="card-title">{title}</div><div class="card-sub">{sub}</div>{"".join(rows)}</div>')
    html = base_html(
        "分布式网络延迟与尾延迟隔离对比（P50 / P99 / P99.9）",
        "中性 C epoll/pthread 压测器实测端到端延迟 · 越低越好（场景 4 专门考察重计算干扰下的队头阻塞）",
        f'<div class="grid2">{"".join(cards)}</div>',
        1180, 580,
    )
    render_html_to_png(html, CHARTS_DIR / "02_latency.png", 1180, 580)


def chart_resources(med, build_times, build_sizes):
    # Panel 1: Cluster Peak RSS across all 4 scenarios (average & per-scenario)
    # Show 4 cards: (1) KV 4-node Peak RSS, (2) PubSub 3-node (600 conns) Peak RSS,
    # (3) Cluster Cold Boot Time (ms, avg of 4 scenarios), (4) Stripped Binary Size (KB/MB, avg)
    def make_card(title, sub, values_dict, fmt_fn):
        vmax = max(values_dict.values()) or 1.0
        rows = []
        for rt in RUNTIMES:
            v = values_dict[rt]
            pct = 0.0 if v <= 0.0 else max(2.0, v / vmax * 100.0)
            rows.append(
                f'<div class="bar-row">'
                f'<div class="bar-lbl">{RT_LABEL[rt]}</div>'
                f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{RT_COLOR[rt]}"></div></div>'
                f'<div class="bar-val">{fmt_fn(v)}</div>'
                f'</div>'
            )
        return f'<div class="card"><div class="card-title">{title}</div><div class="card-sub">{sub}</div>{"".join(rows)}</div>'

    kv_rss = {rt: med[("kv_cluster", rt)]["total_rss_mb"] for rt in RUNTIMES}
    ps_rss = {rt: med[("pubsub_mesh", rt)]["total_rss_mb"] for rt in RUNTIMES}
    boot_avg = {
        rt: statistics.mean(med[(sc, rt)]["cluster_boot_ms"] for sc in ["kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh"])
        for rt in RUNTIMES
    }
    # Binary size (stripped KB) — for BEAM show OTP ERTS + stdlib footprint note or .beam size
    bin_kb = {}
    for rt in ["beamc", "go", "pion"]:
        vals = [build_sizes[(sc, rt)][1] / 1024.0 for sc in ["kv_cluster", "pubsub_mesh", "raft_log", "gateway_mesh"] if (sc, rt) in build_sizes]
        bin_kb[rt] = statistics.mean(vals) if vals else 0.0
    # BEAM runtime is OTP 29 + Elixir (not a standalone binary); represent .beam size (~14 KB) separately or note ERTS
    bin_kb["beam"] = 0.0

    def fmt_sz(kb):
        if kb == 0.0:
            return "需 OTP+Elixir 运行时"
        if kb >= 1024.0:
            return f"{kb/1024.0:.2f} MB"
        return f"{kb:.0f} KB"

    c1 = make_card("集群总 Peak RSS：分片 KV (4 节点)", "C=256 连接 · 4 进程真实内核 ru_maxrss 之和 (↓)", kv_rss, lambda v: f"{v:.1f} MB")
    c2 = make_card("集群总 Peak RSS：Mesh Pub/Sub (3 节点)", "600 并发长连接 · 3 进程真实内核 ru_maxrss 之和 (↓)", ps_rss, lambda v: f"{v:.1f} MB")
    c3 = make_card("多节点集群冷启动时间（4 场景均值）", "从启动全部节点到 READY 并建立集群 Mesh (↓)", boot_avg, lambda v: f"{v:.1f} ms")
    c4 = make_card("单可执行产物体积（stripped，4 场景均值）", "自包含原生 ELF64（BEAM 依赖外部 OTP+Elixir 环境）(↓)", bin_kb, fmt_sz)

    html = base_html(
        "资源开销对比：集群内存（Peak RSS）、冷启动与二进制体积",
        "经轻量 C posix_spawnp 包装器采集各节点独立内核 ru_maxrss（无父进程 fork RSS 污染）",
        f'<div class="grid2">{c1}{c2}{c3}{c4}</div>',
        1180, 560,
    )
    render_html_to_png(html, CHARTS_DIR / "03_resources.png", 1180, 560)


def chart_hol_crossover(med, hol_path: Path):
    if not hol_path.exists():
        return
    hol = {}
    for line in open(hol_path):
        line = line.strip()
        if line:
            r = json.loads(line)
            hol[r["runtime"]] = r

    def make_pair_card(title, sub, data_map, k1, k2, l1, l2):
        vmax = max(max(data_map[rt][k1], data_map[rt][k2]) for rt in RUNTIMES) or 1.0
        rows = []
        for rt in RUNTIMES:
            v1 = data_map[rt][k1]
            v2 = data_map[rt][k2]
            p1 = max(2.0, v1 / vmax * 100.0)
            p2 = max(2.0, v2 / vmax * 100.0)
            col = RT_COLOR[rt]
            rows.append(
                f'<div class="pair-row">'
                f'<div class="bar-lbl">{RT_LABEL[rt]}</div>'
                f'<div class="pair-bars">'
                f'  <div class="mini-track"><div class="mini-fill" style="width:{p1:.1f}%;background:{col}"></div></div>'
                f'  <div class="mini-track"><div class="mini-fill" style="width:{p2:.1f}%;background:{col};opacity:0.45"></div></div>'
                f'</div>'
                f'<div class="pair-vals">{l1}: {fmt_us(v1)}<br>{l2}: {fmt_us(v2)}</div>'
                f'</div>'
            )
        return f'<div class="card"><div class="card-title">{title}</div><div class="card-sub">{sub}</div>{"".join(rows)}</div>'

    gw_200k = {rt: med[("gateway_mesh", rt)] for rt in RUNTIMES}
    c1 = make_pair_card(
        "场景 4a：5% 轻度重计算（200k 迭代 ≈ 0.4–1.1 ms）",
        "原生速度占优：Pion 快路径 P99 / P99.9 全面领先 (↓)",
        gw_200k, "fast_p99_us", "fast_p999_us", "Fast P99", "Fast P99.9",
    )
    c2 = make_pair_card(
        "场景 4b：5% 重度 CPU 突发（2M 迭代 ≈ 5–10 ms）",
        "抢占隔离逆转：beamc/BEAM 4000-reduction 抢占使快路径 P99 优于 Go/Pion ~2× (↓)",
        hol, "fast_p99_us", "fast_p999_us", "Fast P99", "Fast P99.9",
    )
    c3 = make_pair_card(
        "场景 4b：快路径 P50 vs 重路径 P50（抢占取舍）",
        "BEAM/beamc 主动让重任务排队（46–75 ms）换取 95% 快路径 P50 保持 3.1–3.5 ms",
        hol, "fast_p50_us", "heavy_p50_us", "Fast P50", "Heavy P50",
    )

    # Bar card for 4b QPS
    qps_4b = {rt: hol[rt]["qps"] for rt in RUNTIMES}
    vmax = max(qps_4b.values()) or 1.0
    qrows = []
    for rt in RUNTIMES:
        v = qps_4b[rt]
        pct = max(2.0, v / vmax * 100.0)
        qrows.append(
            f'<div class="bar-row">'
            f'<div class="bar-lbl">{RT_LABEL[rt]}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{RT_COLOR[rt]}"></div></div>'
            f'<div class="bar-val">{fmt_k(v)} req/s</div>'
            f'</div>'
        )
    c4 = f'<div class="card"><div class="card-title">场景 4b：重度 CPU 突发下的总吞吐</div><div class="card-sub">Go 并发吞吐最高，beamc/BEAM 优先保快路径尾延迟 (↑)</div>{"".join(qrows)}</div>'

    html = base_html(
        "软实时抢占隔离拐点：轻度 vs 重度 CPU 突发下的队头阻塞对比",
        "4 节点微服务网关（C=128，95% 快路径 + 5% CPU 重计算）· 揭示 BEAM/beamc 抢占 vs Go sysmon vs Pion epoll 的真实分水岭",
        f'<div class="grid2">{c1}{c2}{c3}{c4}</div>',
        1180, 580,
    )
    render_html_to_png(html, CHARTS_DIR / "04_hol_isolation.png", 1180, 580)


if __name__ == "__main__":
    res_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results_full.jsonl"
    bld_path = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "build_metrics.log"
    hol_path = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "docs" / "raw" / "results_gw_hol.jsonl"
    med, _ = load_results(res_path)
    b_times, b_sizes = load_build_metrics(bld_path)
    chart_throughput(med)
    chart_latency(med)
    chart_resources(med, b_times, b_sizes)
    chart_hol_crossover(med, hol_path)
    print("Charts written to", CHARTS_DIR)
