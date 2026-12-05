#!/usr/bin/env python3
"""
Generate V2 comparison PNG charts (V1 vs V2a [5568ddd1] vs V2b [4748c7b8 PR#441])
using pure HTML/CSS + headless Chromium.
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


def load_hol(path: Path):
    out = {}
    for line in open(path):
        line = line.strip()
        if line:
            r = json.loads(line)
            out[r["runtime"]] = r
    return out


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


def fmt_ms(us: float) -> str:
    return f"{us/1000:.2f} ms"


def make_delta_chart(v1, v2a, v2b):
    """Chart 05: Relative-to-BEAM throughput across V1 / V2a / V2b + P99 comparison (V1 vs V2a on pvg-office-1)."""
    scenarios = [
        ("kv_cluster", "qps", "p99_us", "1. 分片 Quorum KV (4 节点)"),
        ("pubsub_mesh", "deliveries_per_s", "remote_p99_us", "2. 三节点 Pub/Sub 扇出 (3 节点)"),
        ("raft_log", "ops_per_s", "p99_us", "3. 三节点 Raft 日志 (3 节点)"),
        ("gateway_mesh", "qps", "fast_p99_us", "4a. 混合负载网关 (4 节点)"),
    ]

    ds_colors = {
        "v1": "#94A3B8",   # Slate gray: V1 baseline
        "v2a": "#EA580C",  # Orange: V2a (5568ddd1 / 7b820308, load 11-14)
        "v2b": "#2563EB",  # Blue: V2b (4748c7b8 PR#441 / 7b820308, load 18-32)
    }

    cards = []
    for sc, tkey, pkey, title in scenarios:
        # Compute vs-BEAM ratios for beamc, go, pion across V1, V2a, V2b
        def ratio(ds, rt):
            return ds[(sc, rt)][tkey] / ds[(sc, "beam")][tkey]

        all_ratios = [
            ratio(ds, rt)
            for ds in (v1, v2a, v2b)
            for rt in ("beamc", "go", "pion")
        ]
        rmax = max(max(all_ratios), 1.2)

        rows_html = []
        for rt in ("beamc", "go", "pion"):
            r1 = ratio(v1, rt)
            r2a = ratio(v2a, rt)
            r2b = ratio(v2b, rt)
            p1 = max(2.0, r1 / rmax * 100.0)
            p2a = max(2.0, r2a / rmax * 100.0)
            p2b = max(2.0, r2b / rmax * 100.0)
            # BEAM=1.0x reference line position
            ref_pct = 1.0 / rmax * 100.0
            rows_html.append(f"""
            <div class="grp-row">
              <div class="rt-lbl" style="color:{RT_COLOR[rt]}">{RT_LABEL[rt]}</div>
              <div class="tri-bars">
                <div class="t-track">
                  <div class="ref-line" style="left:{ref_pct:.1f}%"></div>
                  <div class="t-fill" style="width:{p1:.1f}%;background:{ds_colors['v1']}"></div>
                </div>
                <div class="t-track">
                  <div class="ref-line" style="left:{ref_pct:.1f}%"></div>
                  <div class="t-fill" style="width:{p2a:.1f}%;background:{ds_colors['v2a']}"></div>
                </div>
                <div class="t-track">
                  <div class="ref-line" style="left:{ref_pct:.1f}%"></div>
                  <div class="t-fill" style="width:{p2b:.1f}%;background:{ds_colors['v2b']}"></div>
                </div>
              </div>
              <div class="tri-vals">
                <span style="color:#64748b">V1: {r1:.2f}×</span><br>
                <span style="color:#c2410c;font-weight:700">V2a: {r2a:.2f}×</span><br>
                <span style="color:#1d4ed8;font-weight:700">V2b: {r2b:.2f}×</span>
              </div>
            </div>""")

        # Also show same-host pvg-office-1 P99 delta line (V1 -> V2a)
        p99_note = " · ".join(
            f"{rt}: {v1[(sc,rt)][pkey]/1000:.1f}→{v2a[(sc,rt)][pkey]/1000:.1f}ms"
            for rt in ("beam", "beamc", "go", "pion")
        )
        p99_lbl = "跨节点 P99" if sc == "pubsub_mesh" else ("快路径 P99" if sc == "gateway_mesh" else "P99")
        cards.append(f"""
        <div class="card">
          <div class="card-title">{title}</div>
          <div class="card-sub">相对同轮 BEAM 吞吐倍数（虚线 = 1.00× BEAM，已消除不同宿主负载基线差异）</div>
          {''.join(rows_html)}
          <div class="p99-foot">同机 pvg-1 {p99_lbl} (V1→V2a): {p99_note}</div>
        </div>""")

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1220px; height: 700px; background: #fff;
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    color: #0f172a; padding: 20px 26px; overflow: hidden;
  }}
  .hdr {{ border-bottom: 1.5px solid #e2e8f0; padding-bottom: 10px; margin-bottom: 14px; }}
  .hdr-top {{ display: flex; justify-content: space-between; align-items: baseline; }}
  .title {{ font-size: 19px; font-weight: 700; color: #0f172a; }}
  .sub {{ font-size: 11.5px; color: #64748b; margin-top: 3px; }}
  .legend {{ display: flex; gap: 20px; align-items: center; margin-top: 8px; flex-wrap: wrap; }}
  .leg-item {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11.5px; font-weight: 600; color: #334155; }}
  .dot {{ width: 10px; height: 10px; border-radius: 3px; display: inline-block; flex-shrink: 0; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 15px; }}
  .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 13px 15px; }}
  .card-title {{ font-size: 13.5px; font-weight: 700; color: #1e293b; }}
  .card-sub {{ font-size: 10.5px; color: #64748b; margin: 2px 0 10px 0; }}
  .grp-row {{ display: flex; align-items: center; gap: 9px; margin-bottom: 9px; }}
  .rt-lbl {{ width: 104px; font-size: 11.5px; font-weight: 700; text-align: right; flex-shrink: 0; }}
  .tri-bars {{ flex: 1; display: flex; flex-direction: column; gap: 3px; }}
  .t-track {{ width: 100%; height: 10px; background: #e2e8f0; border-radius: 3px; position: relative; }}
  .t-fill {{ height: 100%; border-radius: 3px; position: relative; z-index: 1; }}
  .ref-line {{ position: absolute; top: -1px; bottom: -1px; width: 1.5px; border-left: 1.5px dashed #7C3AED; z-index: 2; opacity: 0.7; }}
  .tri-vals {{ width: 88px; font-size: 10.5px; line-height: 1.22; font-variant-numeric: tabular-nums; flex-shrink: 0; }}
  .p99-foot {{ margin-top: 6px; padding-top: 6px; border-top: 1px dashed #cbd5e1; font-size: 10.2px; color: #475569; font-variant-numeric: tabular-nums; }}
  .footer {{ margin-top: 12px; font-size: 10.5px; color: #94a3b8; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div class="hdr-top">
      <div class="title">版本演进对比：V1 基线 vs 最新 Pion &amp; beamc（相对同轮 BEAM 吞吐倍数）</div>
    </div>
    <div class="sub">两项历史 Bug 均 100% 修复（beamc STAT 前缀截断 + Pion tcp_connect TCP_NODELAY）· 共 156 次集群运行全部 0 错误</div>
    <div class="legend">
      <span class="leg-item"><span class="dot" style="background:#94A3B8"></span>V1 (beamc c062d4a / pion 2b82575 · pvg-1 load ~9)</span>
      <span class="leg-item"><span class="dot" style="background:#EA580C"></span>V2a (beamc 5568ddd1 / pion 7b820308 · pvg-1 load 12–14)</span>
      <span class="leg-item"><span class="dot" style="background:#2563EB"></span>V2b (beamc 4748c7b8 PR#441 / pion 7b820308 · pvg-2 load 18–32)</span>
    </div>
  </div>
  <div class="grid2">{''.join(cards)}</div>
  <div class="footer">
    <span>说明：共享宿主机负载差异大（V1 pvg-1 load~9，V2a pvg-1 load 11.6–13.7，V2b pvg-2 load 17.7–32.2），故采用同轮相对 BEAM 倍数作主横向对照</span>
    <span>github.com/AFK-surf/netbench</span>
  </div>
</body></html>"""
    render(html, CHARTS / "05_v2_latest_delta.png", 1220, 700)


def make_v2_detail_chart(v2a, hol_v2a, v2b, hol_v2b):
    """Chart 06: Latest V2a (pvg-office-1, load 11-14) + V2b (pvg-office-2, load 18-32) HoL 4b & Raft/PubSub/KV highlights."""
    def make_bar_card(title, sub, data_map, unit, is_ms=False, note=""):
        vmax = max(data_map.values()) or 1.0
        base = data_map["beam"] or 1.0
        rows = []
        for rt in RUNTIMES:
            v = data_map[rt]
            pct = max(2.0, v / vmax * 100.0)
            ratio = v / base
            vstr = f"{v:.2f} {unit}" if is_ms else f"{fmt_k(v)} {unit}"
            bstr = "(1.00×)" if rt == "beam" else f"({ratio:.2f}×)"
            rows.append(
                f'<div class="bar-row">'
                f'<div class="bar-lbl">{RT_LABEL[rt]}</div>'
                f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{RT_COLOR[rt]}"></div></div>'
                f'<div class="bar-val">{vstr} <span class="badge">{bstr}</span></div>'
                f'</div>'
            )
        nhtml = f'<div class="note">{note}</div>' if note else ""
        return f'<div class="card"><div class="card-title">{title}</div><div class="card-sub">{sub}</div>{"".join(rows)}{nhtml}</div>'

    def make_pair_card(title, sub, dmap, k1, k2, l1, l2, note=""):
        vmax = max(max(dmap[rt][k1], dmap[rt][k2]) for rt in RUNTIMES) or 1.0
        rows = []
        for rt in RUNTIMES:
            v1 = dmap[rt][k1]
            v2 = dmap[rt][k2]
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
                f'<div class="pair-vals">{l1}: {fmt_ms(v1)}<br>{l2}: {fmt_ms(v2)}</div>'
                f'</div>'
            )
        nhtml = f'<div class="note">{note}</div>' if note else ""
        return f'<div class="card"><div class="card-title">{title}</div><div class="card-sub">{sub}</div>{"".join(rows)}{nhtml}</div>'

    # 4 high-signal panels across V2a (moderate load) & V2b (heavy oversubscription PR#441)
    c1 = make_bar_card(
        "V2a 实测吞吐：KV 集群 (pvg-1, load 11.6)",
        "beamc 5568ddd1 (117.2k) 反超 V1 基线，相对 Go 从 0.64× 提至 0.74× (↑)",
        {rt: v2a[("kv_cluster", rt)]["qps"] for rt in RUNTIMES},
        "req/s",
        note="RSS: Pion 9.1 MB · Go 38.7 MB · beamc 63.2 MB · BEAM 192.3 MB",
    )
    c2 = make_pair_card(
        "V2a 实测尾延迟：Pub/Sub 跨节点 & Raft 提交 (pvg-1)",
        "beamc Pub/Sub 跨节点 P99 13.13 ms（全场最低），Raft P99 5.00 ms / P99.9 7.81 ms (↓)",
        {
            rt: {
                "ps_p99": v2a[("pubsub_mesh", rt)]["remote_p99_us"],
                "rf_p99": v2a[("raft_log", rt)]["p99_us"],
            }
            for rt in RUNTIMES
        },
        "ps_p99", "rf_p99", "PubSub 跨节点 P99", "Raft 提交 P99",
        note="Pion Raft 20ms Nagle 尖峰已消除（3.83 ms），但 V2a Raft 吞吐降至 41.5k（0.67× BEAM）",
    )
    c3 = make_pair_card(
        "V2a 场景 4b HoL 隔离 (pvg-1, load ~13)",
        "5% 重度 CPU 突发（2M 迭代）下，beamc 快路径 P99 / P99.9 仍为全场最低 (↓)",
        hol_v2a,
        "fast_p99_us", "fast_p999_us", "Fast P99", "Fast P99.9",
        note="beamc 29.17 / 38.64 ms · BEAM 30.68 / 68.94 ms · Go 41.38 / 58.31 ms · Pion 43.88 / 53.90 ms",
    )
    c4 = make_pair_card(
        "V2b 重度超卖实测：beamc PR #441 (pvg-2, load 25–32)",
        "1.5–2× 宿主机超卖下：beamc Raft 达 0.96× BEAM、Gateway 4a 达 1.06× BEAM；Pub/Sub 跨节点 P99 升至 89.4 ms (↓)",
        {
            rt: {
                "gw_p99": v2b[("gateway_mesh", rt)]["fast_p99_us"],
                "ps_p99": v2b[("pubsub_mesh", rt)]["remote_p99_us"],
            }
            for rt in RUNTIMES
        },
        "gw_p99", "ps_p99", "Gateway4a P99", "PubSub 跨节点 P99",
        note="高超卖冷启动：beamc 53–109 ms vs BEAM 847–5,793 ms（快 16–53×）· Pion KV/GW 仍为吞吐第一",
    )

    legend = "".join(
        f'<span class="leg-item"><span class="dot" style="background:{RT_COLOR[rt]}"></span>{RT_LABEL[rt]}</span>'
        for rt in RUNTIMES
    )
    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1220px; height: 640px; background: #fff;
    font-family: "Noto Sans CJK SC", "Noto Sans", system-ui, sans-serif;
    color: #0f172a; padding: 22px 26px; overflow: hidden;
  }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 1.5px solid #e2e8f0; padding-bottom: 10px; margin-bottom: 14px; }}
  .title {{ font-size: 19px; font-weight: 700; color: #0f172a; }}
  .sub {{ font-size: 11.5px; color: #64748b; margin-top: 3px; }}
  .legend {{ display: flex; gap: 16px; align-items: center; }}
  .leg-item {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #334155; }}
  .dot {{ width: 10px; height: 10px; border-radius: 3px; display: inline-block; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px 16px; }}
  .card-title {{ font-size: 13.5px; font-weight: 700; color: #1e293b; }}
  .card-sub {{ font-size: 10.8px; color: #64748b; margin: 2px 0 11px 0; }}
  .bar-row {{ display: flex; align-items: center; margin-bottom: 9px; gap: 9px; }}
  .bar-lbl {{ width: 108px; font-size: 11.5px; font-weight: 600; color: #334155; text-align: right; flex-shrink: 0; }}
  .bar-track {{ flex: 1; height: 21px; background: #e2e8f0; border-radius: 5px; }}
  .bar-fill {{ height: 100%; border-radius: 5px; }}
  .bar-val {{ font-size: 11.5px; font-weight: 700; color: #0f172a; width: 138px; flex-shrink: 0; font-variant-numeric: tabular-nums; }}
  .badge {{ font-size: 10px; font-weight: 600; color: #475569; }}
  .pair-row {{ display: flex; align-items: center; margin-bottom: 8px; gap: 8px; }}
  .pair-bars {{ flex: 1; display: flex; flex-direction: column; gap: 3px; }}
  .mini-track {{ width: 100%; height: 11px; background: #e2e8f0; border-radius: 3px; }}
  .mini-fill {{ height: 100%; border-radius: 3px; }}
  .pair-vals {{ width: 175px; font-size: 10.6px; font-weight: 600; color: #1e293b; font-variant-numeric: tabular-nums; line-height: 1.25; }}
  .note {{ margin-top: 7px; padding-top: 6px; border-top: 1px dashed #cbd5e1; font-size: 10.3px; color: #475569; }}
  .footer {{ margin-top: 10px; font-size: 10.5px; color: #94a3b8; display: flex; justify-content: space-between; }}
</style></head><body>
  <div class="hdr">
    <div>
      <div class="title">最新主干复测关键剖面：中等负载 (V2a) 与重度超卖 (V2b · beamc PR #441)</div>
      <div class="sub">beamc 5568ddd1 / 4748c7b8 · pion 7b820308 (PR #397 TCP_NODELAY) · OTP 29.1.2 · Go 1.24.4</div>
    </div>
    <div class="legend">{legend}</div>
  </div>
  <div class="grid2">{c1}{c2}{c3}{c4}</div>
  <div class="footer">
    <span>V2a: pvg-office-1 (16T, load 11.6–13.7, 52 runs 0 err) · V2b: pvg-office-2 (16T, load 17.7–32.2, 52 runs 0 err)</span>
    <span>github.com/AFK-surf/netbench</span>
  </div>
</body></html>"""
    render(html, CHARTS / "06_v2_latest_highlights.png", 1220, 640)


if __name__ == "__main__":
    v1 = load_med(RAW / "results_full.jsonl")
    v2a = load_med(RAW / "results_full_v2_5568ddd1.jsonl")
    v2b = load_med(RAW / "results_full_v2_4748c7b8.jsonl")
    hol_v2a = load_hol(RAW / "results_gw_hol_v2_5568ddd1.jsonl")
    hol_v2b = load_hol(RAW / "results_gw_hol_v2_4748c7b8.jsonl")
    make_delta_chart(v1, v2a, v2b)
    make_v2_detail_chart(v2a, hol_v2a, v2b, hol_v2b)
    print("Generated 05_v2_latest_delta.png and 06_v2_latest_highlights.png")
