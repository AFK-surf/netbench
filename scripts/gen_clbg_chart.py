#!/usr/bin/env python3
"""CLBG daily chart + report table. usage: gen_clbg_chart.py CUR.jsonl OUT.png --title-info TEXT [--prev PREV.jsonl]"""
import argparse, json, math, statistics as st
from collections import defaultdict
from pathlib import Path

from gen_daily_charts import ALL_RUNTIMES, RT_COLOR, RT_SHORT, render

RUNTIMES = [r for r in ALL_RUNTIMES if r != "pion_aio"]  # CLBG has six


def load(path):
    by, meta = defaultdict(list), {}
    for line in open(path):
        r = json.loads(line)
        by[(r["task"], r["runtime"])].append(r)
        meta[r["task"]] = r["n"]
    ref = {t: next((x["sha256"] for x in by[(t, "beam")] if x["exit"] == 0), None) for t in meta}
    for k in [k for k, v in by.items() if any(x["exit"] or x["sha256"] != ref[k[0]] for x in v)]:
        del by[k]  # a run that failed or printed something else than BEAM has no time
    return {k: {f: st.median(x[f] for x in v) for f in ("wall_ms", "cpu_ms", "rss_mb")} for k, v in by.items()}, meta, by


def geo(xs):
    return math.exp(sum(map(math.log, xs)) / len(xs))


def ms(v):
    return f"{v / 1e3:.2f} s" if v >= 1000 else f"{v:.0f} ms" if v >= 10 else f"{v:.1f} ms"


ap = argparse.ArgumentParser()
ap.add_argument("cur"); ap.add_argument("out"); ap.add_argument("--title-info", required=True); ap.add_argument("--prev")
a = ap.parse_args()
cur, size, rows = load(a.cur)
prev = load(a.prev)[0] if a.prev else {}
tasks = list(size)
rounds = max(len(v) for v in rows.values())
gates = {(r["task"], r["round"]): r["gate_busy"] for v in rows.values() for r in v}.values()
quiet = sum(g < 30 for g in gates)


def rel(d, t, rt):  # speed vs Go, > 1 = faster
    return None if (t, "go") not in d or (t, rt) not in d else d[(t, "go")]["wall_ms"] / d[(t, rt)]["wall_ms"]


def day(t, rt):  # change of the speed-vs-Go ratio against the previous day
    return rel(cur, t, rt) / rel(prev, t, rt) - 1 if rel(cur, t, rt) and rel(prev, t, rt) else None


def cell(t, rt):
    d = day(t, rt) if rt in ("beamc", "pion") else None
    return f" ({d * 100:+.0f}%)" if d is not None else ""


full = [t for t in tasks if all((t, r) in cur for r in RUNTIMES)]  # the geomeans need the same programs for every runtime
first = {t: min((r for r in RUNTIMES if (t, r) in cur), key=lambda r: cur[(t, r)]["wall_ms"]) for t in tasks}
cards = ""
for t in tasks:
    top = max(cur[(t, r)]["wall_ms"] for r in RUNTIMES if (t, r) in cur)
    bars = ""
    for r in RUNTIMES:
        if (t, r) not in cur:
            bars += f'<div class="r"><span class="n">{RT_SHORT[r]}</span><i class="dn">失败或输出不一致</i></div>'
            continue
        w = cur[(t, r)]["wall_ms"]
        d = day(t, r) if r in ("beamc", "pion") else None
        ds = "" if d is None else f'<i class="{"up" if d > 0 else "dn"}">{d * 100:+.0f}%</i>'
        bars += (f'<div class="r{" first" if first[t] == r else ""}"><span class="n">{RT_SHORT[r]}</span><span class="t"><b style="width:{max(1.5, 100 * w / top):.1f}%;background:{RT_COLOR[r]}"></b></span>'
                 f'<span class="v">{ms(w)}</span><span class="x">{f"{rel(cur, t, r):.2f}×" if rel(cur, t, r) else "–"}{ds}</span></div>')
    n = f"FASTA {int(size[t]):,}" if t in ("knucleotide", "regexredux", "revcomp") else f"N = {int(size[t]):,}"
    cards += f'<div class="card"><h2>{t}<small>{n}</small></h2>{bars}</div>'
foot = "".join(
    f'<div class="pill"><h3 style="color:{RT_COLOR[r]}">{RT_SHORT[r]}</h3><p><b>{geo([rel(cur, t, r) for t in full]):.2f}×</b> 速度几何均值{'' if full == tasks else f'（{len(full)} 项）'}</p>'
    f'<p>CPU 时间 {geo([cur[(t, r)]["cpu_ms"] / cur[(t, "go")]["cpu_ms"] for t in full]):.2f}× · 峰值内存 {geo([cur[(t, r)]["rss_mb"] for t in full]):.0f} MB</p></div>' for r in RUNTIMES)
delta = " · 百分比是「相对 Go 的速度」比上一次的变化" if prev else ""
html = f"""<!doctype html><meta charset=utf-8><style>
*{{box-sizing:border-box;margin:0}}body{{width:1480px;padding:22px 24px;background:#f8fafc;color:#0f172a;font:12px 'Noto Sans CJK SC','Noto Sans SC',sans-serif}}
h1{{font-size:20px}}.sub{{color:#64748b;margin:4px 0 14px;font-size:12px}}.g{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px}}
.card,.pill{{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:12px}}h2{{font-size:14px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:baseline}}small{{font-weight:400;color:#64748b;font-size:11px}}
.r{{display:flex;align-items:center;height:21px;white-space:nowrap}}.n{{width:52px;font-size:11px}}.t{{flex:1;height:10px;background:#f1f5f9;border-radius:4px}}.t b{{display:block;height:10px;border-radius:4px}}
.v{{width:52px;text-align:right}}.x{{width:76px;text-align:right;color:#64748b;font-size:11px}}.first .n,.first .v{{font-weight:700}}i{{font-style:normal;margin-left:4px}}.up{{color:#059669}}.dn{{color:#dc2626}}
.f{{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin-top:12px}}h3{{font-size:13px}}.pill p{{color:#475569;margin-top:3px;font-size:11px}}.pill b{{font-size:16px;color:#0f172a}}</style>
<h1>CLBG 十项 · 六运行时耗时</h1><div class=sub>{a.title_info} · {rounds} 轮中位数 · 静载 {quiet}/{len(gates)} · 条越短越快；× 是相对 Go 的速度，大于 1 比 Go 快{delta}</div>
<div class=g>{cards}</div><div class=f>{foot}</div>"""
render(html, Path(a.out), 1480, 582)

print("Median wall time; × = speed relative to Go (above 1 is faster)" + ("; % = change of that ratio since the previous run" if prev else "") + ".\n")
print("| Program | Size | " + " | ".join(RT_SHORT[r] for r in RUNTIMES) + " |\n|---|---:|" + "---:|" * 6)
for t in tasks:
    print(f"| {t} | {int(size[t]):,} | " + " | ".join("failed" if (t, r) not in cur else ms(cur[(t, r)]["wall_ms"]) + (f" · {rel(cur, t, r):.2f}×{cell(t, r)}" if r != "go" and rel(cur, t, r) else "") + (" **#1**" if first[t] == r else "") for r in RUNTIMES) + " |")
for name, f in (("Speed vs Go, geomean", lambda r: f"{geo([rel(cur, t, r) for t in full]):.2f}×"),
                ("CPU time vs Go, geomean", lambda r: f"{geo([cur[(t, r)]['cpu_ms'] / cur[(t, 'go')]['cpu_ms'] for t in full]):.2f}×"),
                ("Peak RSS, geomean", lambda r: f"{geo([cur[(t, r)]['rss_mb'] for t in full]):.1f} MB")):
    print(f"| {name}{'' if full == tasks else f' ({len(full)} programs)'} | | " + " | ".join(f(r) for r in RUNTIMES) + " |")
print("\nSpread over the rounds, (max - min) / median, worst programs: " + ", ".join(
    f"{t}/{r} {s:.0%}" for s, t, r in sorted(((max(x['wall_ms'] for x in v) - min(x['wall_ms'] for x in v)) / st.median(x['wall_ms'] for x in v), t, r) for (t, r), v in rows.items())[:-7:-1]))
