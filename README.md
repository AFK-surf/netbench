# netbench — Distributed Network Benchmark Suite

Realistic multi-node distributed network benchmarks comparing **Elixir-on-BEAM (OTP 29)**, **Elixir-on-beamc-AOT**, **Go (1.24)**, **Pion (Native QBE + epoll)**, **Pion+aio (Linux Fibers + io_uring)**, **Node.js (v24)**, and **Bun (1.4)** over real TCP clusters driven by neutral C (`-O2`, `epoll`/`pthread`) load generators.

- **Design & Wire Protocols**: [`docs/DESIGN.md`](docs/DESIGN.md)
- **Full Benchmark Report & Analysis**: [`docs/REPORT.md`](docs/REPORT.md)
- [Linux Pion Fibers and io_uring (`pion_aio`)](docs/PION_AIO.md) covers all 4 scenarios (`kv_cluster`, `pubsub_mesh`, `raft_log`, `gateway_mesh` 4a/4b) and is wired into `run_one.py`, `run_all.sh`, and `gen_daily_charts.py` as the 7th runtime in the daily suite (with Day-1 6→7 chart transition support).
- [CLBG in the daily run](clbg/README.md): the ten Computer Language Benchmarks Game programs on the six non-aio runtimes (BEAM, beamc, Go, Pion, Node, Bun), part of the daily suite since 2026-12-27.
- **Raw Data (48 interleaved runs + HoL stress test + build logs)**: [`docs/raw/`](docs/raw/)

## Benchmark Scenarios (All Multi-Process TCP Clusters)

1. **`kv_cluster`** (4 OS processes: `1 Coordinator + 3 Shards`) — HTTP/1.1 Keep-Alive (`C=256`), 80% GET / 20% `W=2` parallel quorum PUT over persistent multiplexed TCP RPC, exact `/digest` verification.
2. **`pubsub_mesh`** (3 OS processes: `B0 <-> B1 <-> B2` full mesh) — 600 persistent TCP subscribers across 20 topics, 12 publishers generating 360,000 local + cross-node fan-out deliveries, E2E latency & exact XOR verification.
3. **`raft_log`** (3 OS processes: `1 Leader + 2 Followers`) — `C=64` concurrent clients proposing 50,000 commands, ordered `AppendEntries` replication with IEEE CRC32 WAL & 2/3 majority commit, exact 3-node state convergence.
4. **`gateway_mesh`** (4 OS processes: `1 Gateway + 1 Auth + 2 Compute Backends`) — HTTP/1.1 + JSON scatter-gather (`C=128`) mixing 95% fast requests with 5% CPU-heavy requests (tested at both `200k` sub-ms and `2M` multi-ms CPU burst regimes to measure Head-of-Line blocking vs soft real-time preemption).

## Headline Results (`pvg-office-1`, AMD Ryzen 7 PRO 8845HS 16T, 4 workers/node, median of 3 rounds)

| Scenario | Elixir-on-BEAM | Elixir-on-beamc-AOT | Go 1.24 | Pion (Native) |
|---|---:|---:|---:|---:|
| **KV Cluster** (req/s · P99 · RSS) | 93.0k · 9.36 ms · 182 MB | 115.9k · 6.68 ms · 59.5 MB | 181.5k · 4.26 ms · 37.8 MB | **285.1k · 2.59 ms · 8.8 MB** |
| **Mesh Pub/Sub** (msg/s · remP99 · RSS) | 1.22M · 47.8 ms · 158 MB | 1.32M · **22.9 ms** · 68.6 MB | **1.92M** · 23.3 ms · 146 MB | 557k · 27.7 ms · **6.1 MB** |
| **Raft Quorum Log** (ops/s · P99 · RSS) | 71.5k · 5.57 ms · 154 MB | 61.5k · 4.77 ms · 96.9 MB | **143.0k** · 2.20 ms · 52.6 MB | 99.9k · **1.26 ms · 33.1 MB** |
| **Mixed Gateway 4a** (req/s · Fast P99 · RSS) | 32.3k · 11.55 ms · 178 MB | 45.5k · 7.67 ms · 56.7 MB | 51.6k · 8.61 ms · 35.1 MB | **115.3k · 4.34 ms · 7.9 MB** |
| **Mixed Gateway 4b (HoL 2M)** (Fast P99 / P99.9) | 15.64 / **21.16 ms** | **14.51** / 22.23 ms | 26.16 / 35.86 ms | 28.84 / 39.70 ms |
| **Stripped Binary / Cold Boot** | `.beam` / 561 ms | 18.44 MB / 35 ms | 2.16 MB / 23 ms | **63 KB / 22.5 ms** |

![Throughput](docs/charts/01_throughput.png)

## Reproducing

```bash
# Required env vars for beamc and pion builds:
export BEAMC=/path/to/beamc
export BEAMRT=/path/to/libbeamrt.a
export PIONC=/path/to/pionc
export PION_RT_LIB=/path/to/libpionrt.a
export PION_QBE=/path/to/qbe
# Pion packages depend on upstream AFK-surf/pion std/net (and gateway_mesh also std/json),
# pinned in impl/pion/*/pion.toml + pion.lock; the first build fetches them into
# $PION_CACHE_DIR (needs git + network once; prefetch with `$PIONC fetch impl/pion/<pkg>`).
export ERL_BIN=/path/to/otp-29/bin/erl
export NODE_BIN=/path/to/node
export BUN_BIN=/path/to/bun

# Quick smoke run (all 7 runtimes x 4 scenarios = 28 runs):
bash scripts/run_all.sh --quick

# Full 3-round interleaved benchmark (84 normal runs, 4 workers/node; HoL runs separately):
bash scripts/run_all.sh 3 4

# Regenerate PNG charts (requires chromium):
python3 scripts/gen_charts.py results_raw.jsonl build_metrics.log docs/raw/results_gw_hol.jsonl
```
