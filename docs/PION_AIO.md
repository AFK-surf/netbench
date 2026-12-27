# Linux Pion Fibers on KV and gateway

**2026-12-27 · aio `9728de52` · Pion `0.2.1` (`49b75114`) · 16-thread host + `taskset -c 0-3`.** We replaced the high-allocation Fibers hot paths with reusable byte writers, slice-based readers, and slot-pooled RPC multiplexing (`opt5_slim`), upgraded `aio` to [pion-native#663](https://github.com/AFK-surf/pion-native/pull/663) ([`9728de52`](https://github.com/AFK-surf/pion-native/commit/9728de52fd70d43db4e7bd1c1f24643a792bcb82)), fixed review correctness bugs (fragmented TCP line compaction, overflow-checked `Int64` parsing and RPC IDs, `8192 B` PUT body compaction/growth, flush-on-error batching, strict op/ACK validation, case-insensitive `Content-Length`, and safe `Call::abort` reclaim), and re-ran the full dual-topology benchmark with the fixed binaries. Both Pion implementations use the official Pion `v0.2.1` release (`49b75114`). This comparison is separate from the six-runtime daily suite (`a5f69ee`).

[Full summary table](raw/pion_aio_9728de5/results.md) · [124 runs JSONL](raw/pion_aio_9728de5/final_bench.jsonl) · [Metadata & SHA-256](raw/pion_aio_9728de5/metadata.json) · [Verification log](raw/pion_aio_9728de5/verify.log) · [Previous 4-vCPU study (`79ca3d0`)](https://github.com/AFK-surf/netbench/blob/a5f69eef81a6bc61f9a6b18c0e416bddac2d4432/docs/PION_AIO.md)

## Findings

* **KV is a decisive Fibers win on both topologies.** On 16 logical CPUs (6 alternating rounds, all 6/6 both-quiet), Fibers reached **399,671.6 req/s**, **+47.9%** by ratio of medians (**+38.5%** paired same-round, **6/0/0** W/T/L at a ±3% tie band) above hand-written Pion, **+88.3%** paired (**6/0/0**, **+88.3%** ratio of medians) above Go, and **+108.0%** paired (**6/0/0**) above beamc. KV P99 dropped from 3.54 to **1.69 ms** (−36.2% paired) and CPU time fell from 2.118 to **1.337 s** (−35.9% paired). Under `taskset -c 0-3` (4 rounds, 4/4 quiet), Fibers led hand-written Pion (**+21.4%** paired, **3/1/0**, P99 **−12.5%**, CPU **−22.0%**).
* **Gateway 4a leads on throughput and median CPU, with noisy P99 tail on 16c and slightly higher P99 on 4c.** On 16 threads, Fibers served **185,392.0 req/s** versus **174,655.2** for hand-written Pion (**+6.1%** ratio of medians, **+8.0%** paired, **4/1/1**), with CPU **−10.2%** paired (`1.415` vs `1.598 s`). Fast P99 median delta was **−29.8%** (`2.34` vs `3.15 ms`), though per-round variance was wide (**[−43.3%..+148.1%]**: `r1–r4` improved −20.1% to −43.3% while `r5–r6` spiked to +148.1% and +142.1%). Heavy P99 median delta was **+6.5%** paired (group medians `3.40` vs `3.77 ms`; per-round range `[−47.8%..+131.9%]`). Against Go on 16 threads, Fibers was **+52.5%** paired (**6/0/0**; **+40.6%** ratio of medians; **+48.5%** on the 5/5 both-quiet pairs after excluding `go` r6's 82.5% post-run burst), P99 **−25.8%**, and RSS **−67.5%**. On `4c`, Fibers led throughput (**+5.9%** paired, **3/1/0**) and CPU (**−6.8%**), while fast P99 was **+6.7%** (`3.56` vs `3.38 ms`) and heavy P99 was **+0.1%** (`3.97` vs `3.79 ms`).
* **Head-of-line blocking (4b, 2M iters) shows a sharp `check_every` trade-off — `262,144` balances fast and heavy tails.** With checks off (`ce=0`), Fibers stalled at **38,579.8 req/s** (−27.4% paired vs hand-written Pion, 0/0/6; **+0.9%** paired `1/4/1` and **+0.2%** ratio of medians vs Go). Enabling `io.check()` at **262,144** iterations recovered **+29.5%** paired QPS and cut fast P99 by **−43.1%** vs `ce=0` (**49,991.6 req/s**, **7.64 ms** fast P99, **20.06 ms** heavy P99), beating Go (**+28.3%** paired QPS, **6/0/0**, **+29.9%** ratio of medians, −49.4% fast P99, +17.5% heavy P99, −60.9% RSS) and beating beamc on heavy P99 (`20.06` vs `105.80 ms`). Against hand-written Pion (which isolates compute on dedicated threads), 16c `ce=262144` trailed by **−4.7%** paired QPS (`0/2/4`, −5.0% ratio), fast P99 **+2.0%**, and heavy P99 **+102.5%** (`20.06` vs `10.01 ms`). At `ce=65536`, median QPS reached `51,901.2` (−3.8% paired) with lower fast P99 (`5.29 ms`, −36.0%) at the expense of heavy P99 (`34.62 ms`, +239.8%). On `4c`, `ce=65536` was **+1.8%** paired QPS (`1/3/0`) with **+4.7%** fast P99 and **+101.5%** heavy P99; `ce=262144` was **−0.3%** paired QPS (`1/2/1`) with **+17.0%** fast P99 and **+45.5%** heavy P99.
* **`io_uring` vs forced `epoll` on this quieter host (16c 4b `ce=262144`).** Blocking `io_uring_setup` with a seccomp-BPF `ENOSYS` wrapper (verified `rings=0` and `reason=epoll, since io_uring_setup: Function not implemented` on every node) yielded **−3.7%** paired QPS (`2/1/3`, per-round `r1=−17.0%, r2=−5.2%, r3=+11.1%, r4=−2.2%, r5=−8.5%, r6=+8.9%`), **−7.1%** fast P99, **+21.9%** heavy P99, **+5.8%** CPU time, and **+22.9%** voluntary OS context switches, while reducing RSS from `13.75` to `11.82 MiB` without io_uring rings. On this low-background-load host, throughput differences between `epoll` and `io_uring` overlapped across rounds, while `io_uring` kept lower CPU, fewer voluntary context switches, and lower heavy P99.
* **Footprint & code size.** `opt5_slim` (after correctness fixes) uses **702 combined unique effective LOC** counting shared `wire` once (`−58.9%` vs hand-written Pion `1,709`, `−1.7%` vs Go `714`, `−11.1%` vs beamc `790`). Including `wire` per scenario gives **528 / 876 (`60.3%`, −39.7%)** for KV and **551 / 833 (`66.1%`, −33.9%)** for gateway. Per-run sum of individual node peak RSS (computed from raw `total_rss_kb` KiB before rounding) was **13.25–17.77 MiB** across all 52 `io_uring` runs (cell medians **13.42–15.87 MiB**), or **11.64–17.77 MiB** including forced-`epoll` runs (`11.82 MiB` median). That is roughly **1.8×–2.0×** hand-written Pion, **2.6×–3.1× smaller** than Go, and **4.4×–4.5× smaller** than beamc on 16c.

## Engineering conclusion: is this a typical `aio` scenario?

* **`kv_cluster` (high-concurrency RPC fan-out, short messages, I/O-bound): yes.** Plain synchronous Fibers code with reusable send buffers and slot-pooled multiplexing beats hand-written epoll Pion in throughput, tail latency, and CPU on both `16c` and `4c`, at `60.3%` of KV's line count (or `41.1%` combined unique LOC across both apps).
* **`gateway_mesh` 4a (mixed I/O + moderate 200k-iter compute): strong throughput/CPU parity with noisy tail variance.** Throughput leads hand-written Pion on both `16c` (+8.0% paired) and `4c` (+5.9% paired) with lower CPU (−10.2% / −6.8%), though `16c` fast/heavy P99 swung across rounds (`[−43.3%..+148.1%]`) and `4c` P99 was slightly higher (+6.7%).
* **`gateway_mesh_hol` 4b (heavy 2M-iter CPU mixed directly into fiber workers): not an ideal pure-fiber workload without compute isolation.** Cooperative `io.check()` (`262,144` on 16c; `65,536`–`262,144` on 4c) eliminates severe HoL stalls and beats Go decisively on throughput and fast P99, yet still loses heavy-job P99 to hand-written Pion's separated I/O loop and compute workers on both `16c` (+102.5% at `262144`) and `4c` (+45.5% to +101.5%). In production services with sustained millisecond-scale CPU jobs, keep heavy compute on a dedicated worker pool.

## 16-thread full-host results (`n=6` alternating rounds)

Host: **AMD Ryzen 7 7745HX** (16 logical CPUs, Linux 6.12.122, Debian 13), GCC 14.2.0, Go 1.24.4, `beamc @ f8a36b0a`, official Pion `v0.2.1` (`49b75114`) for both `pion` and `pion_aio`, `aio @ 9728de52`. While `/usr/bin/ld --version` reports GNU `ld` 2.44, `pionc` linked the Pion executables with **Debian LLD 19.1.7** (recorded via `.comment` in `metadata.json`).

All 96 full-host runs passed the pre-run `0.5 s` `/proc/stat < 30%` hard gate (`0.00%–25.00%`, median `6.83%` across all 124 runs) with 0 errors and 0 nonzero exits. Exactly 1 of 124 runs (`16c` r6 `gateway_mesh` `go`) had post-run `0.2 s` CPU busy ≥30% (`82.51%`); all runs are retained below alongside the both-quiet sensitivity subset (`123/124`).

Each cell gives the median across 6 runs, with `[min..max]` for throughput. Latency is in ms (fast P50/P95/P99/P99.9 for gateway; all requests for KV). `CPU s` sums `ru_utime + ru_stime` across all 4 nodes. `nvsw` sums voluntary OS context switches. `RSS MiB` is the median of the per-run sum of 4 individual node peak RSS readings (`total_rss_kb / 1024`, rounded only for display; distinct from simultaneous cluster peak RSS).

Note on comparison columns: `vs pion` / `vs go` in each absolute table are **ratio-of-medians** (`100 × (med(A)/med(B) − 1)`), while the bullet notes below and `Paired same-round` lines report the **median of same-round ratios** (`median(100 × (A_r/B_r − 1))`, W/T/L at a ±3% tie band).

### `kv_cluster` (16c)

| Variant | req/s median `[min..max]` | vs pion (med) | vs go (med) | P50 | P95 | P99 | P99.9 | CPU s | nvsw | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pion` | 270,164.0 `[257,865.9..300,900.8]` | — | +27.3% | 0.80 | 1.38 | 3.54 | 8.28 | 2.118 | 54,871 | 8.34 |
| **`pion_aio`** | **399,671.6** `[331,446.6..446,849.3]` | **+47.9%** | **+88.3%** | **0.52** | **1.25** | **1.69** | **3.61** | **1.337** | **34,976** | 15.14 |
| `go` | 212,251.0 `[206,913.9..224,244.6]` | −21.4% | — | 1.04 | 2.66 | 3.89 | 6.16 | 2.920 | 76,436 | 44.45 |
| `beamc` | 192,119.8 `[175,882.6..206,104.6]` | −28.9% | −9.5% | 1.14 | 2.42 | 5.30 | 13.37 | 2.734 | 21,393 | 67.34 |

Paired same-round vs `pion`: `pion_aio` QPS **+38.5% (6/0/0)**, P99 **−36.2%**, CPU **−35.9%**, RSS **+85.4%**. Paired vs `go`: QPS **+88.3% (6/0/0)**, P99 **−54.3%**, RSS **−65.9%**. Paired vs `beamc`: QPS **+108.0% (6/0/0)**.

### `gateway_mesh` 4a (16c, 200k heavy iters)

| Variant | req/s median `[min..max]` | vs pion (med) | vs go (med) | P50 | P95 | P99 | P99.9 | HP50 | HP99 | CPU s | nvsw | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pion` | 174,655.2 `[147,748.4..193,214.4]` | — | +32.5% | 0.54 | 1.69 | 3.15 | 5.11 | 0.81 | 3.77 | 1.598 | 33,718 | 7.01 |
| **`pion_aio`** | **185,392.0** `[159,380.6..222,974.3]` | **+6.1%** | **+40.6%** | **0.51** | **1.38** | **2.34** | 7.68 | **0.77** | **3.40** | **1.415** | 28,602 | 14.05 |
| `go` | 131,865.0 `[99,330.5..136,185.1]` | −24.5% | — | 0.82 | 1.94 | 3.18 | 7.24 | 1.06 | 3.43 | 2.152 | 33,246 | 43.15 |
| `beamc` | 127,553.5 `[106,937.4..135,112.9]` | −27.0% | −3.3% | 0.85 | 1.72 | 3.23 | 5.07 | 1.12 | 5.07 | 2.183 | 22,514 | 61.63 |

Paired same-round vs `pion`: `pion_aio` QPS **+8.0% (4/1/1)** (`[−7.8%..+31.8%]`), fast P99 **−29.8%** (wide per-round range **`[−43.3%..+148.1%]`**: `[−41.2, −39.5, −43.3, −20.1, +148.1, +142.1]`), heavy P99 **+6.5%** (`[−47.8%..+131.9%]`), CPU **−10.2%**, RSS **+101.6%**. Paired vs `go`: QPS **+52.5% (6/0/0)** (`+48.5%` on the 5/5 both-quiet pairs), fast P99 **−25.8%** (`−32.0%` quiet-5), RSS **−67.5%**. Paired vs `beamc`: QPS **+47.8% (6/0/0)**, RSS **−77.4%**.

### `gateway_mesh_hol` 4b (16c, 2M heavy iters)

| Variant | req/s median `[min..max]` | vs pion (med) | vs go (med) | FP50 | FP95 | FP99 | FP99.9 | HP50 | HP99 | CPU s | nvsw | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pion` | **52,637.5** `[48,576.6..54,511.4]` | — | +36.7% | 2.04 | 5.46 | 7.72 | 9.10 | 4.33 | **10.01** | **1.145** | 8,740 | 6.82 |
| `pion_aio/0` | 38,579.8 `[37,199.2..39,402.7]` | −26.7% | +0.2% | 2.53 | 9.32 | 13.65 | 17.21 | 5.08 | 15.46 | 1.143 | 9,974 | 13.42 |
| `pion_aio/65536` | 51,901.2 `[46,257.4..55,086.5]` | −1.4% | +34.8% | 1.17 | 3.15 | **5.29** | 7.54 | 14.29 | 34.62 | 1.183 | 11,056 | 13.52 |
| **`pion_aio/262144`** | 49,991.6 `[44,486.4..52,310.5]` | −5.0% | **+29.9%** | 1.81 | 4.66 | 7.64 | 10.77 | 7.63 | 20.06 | 1.164 | 9,459 | 13.75 |
| `pion_aio/524288` | 46,725.5 `[45,339.0..49,283.3]` | −11.2% | +21.4% | 2.00 | 5.58 | 8.50 | 10.50 | 5.80 | **15.88** | 1.151 | 9,044 | 13.49 |
| `pion_aio_epoll/262144` | 48,384.9 `[43,396.0..51,406.7]` | −8.1% | +25.7% | 1.80 | 5.49 | 7.96 | 10.82 | 7.63 | 24.57 | 1.227 | 11,358 | 11.82 |
| `go` | 38,492.1 `[36,504.7..39,926.7]` | −26.9% | — | 1.84 | 9.99 | 15.88 | 22.02 | 5.10 | 18.96 | 1.573 | 7,880 | 36.29 |
| `beamc` | 41,200.3 `[36,731.9..42,076.5]` | −21.7% | +7.0% | 0.47 | 1.12 | 2.41 | 5.42 | 34.77 | 105.80 | 1.614 | 7,240 | 59.83 |

Paired same-round vs `pion`: `ce=0` **−27.4% (0/0/6)**; `65536` **−3.8% (1/1/4)**, FP99 **−36.0%**, HP99 **+239.8%**; `262144` **−4.7% (0/2/4)**, FP99 **+2.0%**, HP99 **+102.5%**; `524288` **−9.6% (0/0/6)**, FP99 **+9.9%**, HP99 **+47.3%**; `epoll/262144` **−6.4% (0/2/4)**, FP99 **−6.6%**, HP99 **+134.2%**.

Paired same-round vs `go`: `ce=0` **+0.9% (1/4/1)** (note: ratio of medians is `+0.2%`); `65536` **+31.8% (6/0/0)**, FP99 **−63.1%**, RSS **−61.3%**; `262144` **+28.3% (6/0/0)**, FP99 **−49.4%**, HP99 **+17.5%**, RSS **−60.9%**; `524288` **+23.6% (6/0/0)**; `epoll/262144` **+24.0% (6/0/0)**.

Paired `check_every` sweep vs `pion_aio/0` (16c 4b):

| Interval / backend | req/s | Fast P50 | Fast P99 | Heavy P50 | Heavy P99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `65,536` (`io_uring`) | **+33.3%** | **−54.1%** | **−59.5%** | +182.9% | +130.6% |
| `262,144` (`io_uring`) | **+29.5%** | −28.0% | −43.1% | +52.8% | +36.8% |
| `524,288` (`io_uring`) | +21.9% | −20.4% | −40.2% | +14.2% | **−0.9%** |
| `262,144` (`epoll` forced) | +23.9% | −29.7% | −41.0% | +52.2% | +59.2% |

Paired `epoll` vs `io_uring` at `ce=262144` (same rounds): req/s **−3.7% (2/1/3)** (per-round: `r1=−17.0%, r2=−5.2%, r3=+11.1%, r4=−2.2%, r5=−8.5%, r6=+8.9%`), fast P99 **−7.1%**, heavy P99 **+21.9%**, CPU **+5.8%**, voluntary context switches **+22.9%**, RSS **11.82 vs 13.75 MiB**.

## 4-core constrained results (`taskset -c 0-3`, `n=4` alternating rounds)

**Methodology note:** both the 4 cluster nodes **and** the C load generator were pinned to logical CPUs `0-3` via `taskset -c 0-3`. This differs from `scripts/run_one.py`'s `oversub4c` mode (which pins the driver to `4-7` alongside 4 `cpu_burner` processes) and is not strictly equivalent to an isolated 4-vCPU VM. All `28/28` runs had both `cpu_before < 30%` and `cpu_after < 30%`.

| Scenario | Variant | req/s median `[min..max]` | vs pion (med) | P50 | P95 | P99 | P99.9 | HP50 | HP99 | CPU s | nvsw | RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| KV | `pion` | 192,855.8 `[180,874.9..195,407.3]` | — | 1.17 | 2.83 | 4.63 | 7.63 | — | — | 1.413 | 42,772 | 9.31 |
| KV | **`pion_aio`** | **226,832.2** `[195,052.3..240,660.2]` | **+17.6%** | **0.96** | **2.52** | **3.73** | **5.59** | — | — | **1.127** | 37,727 | 15.87 |
| 4a | `pion` | 90,256.2 `[88,502.2..95,613.9]` | — | 1.28 | 2.50 | **3.38** | 4.77 | 1.57 | **3.79** | 1.167 | 22,700 | 7.50 |
| 4a | **`pion_aio`** | **97,273.6** `[91,125.5..100,890.7]` | **+7.8%** | **1.17** | 2.64 | 3.56 | 4.93 | **1.47** | 3.97 | **1.088** | 24,677 | 15.62 |
| 4b | `pion` | 22,870.6 `[21,173.9..23,024.6]` | — | 4.82 | 12.73 | **16.13** | 21.85 | 8.60 | **22.92** | 1.037 | 9,158 | 7.46 |
| 4b | `pion_aio/65536` | **23,237.4** `[23,143.8..23,381.0]` | +1.6% | **3.78** | **12.21** | 16.73 | 24.44 | 14.76 | 48.20 | 1.039 | 8,288 | 14.64 |
| 4b | `pion_aio/262144` | 22,801.9 `[21,988.7..23,429.6]` | −0.3% | 4.28 | 13.25 | 18.64 | 25.29 | 10.92 | 33.35 | 1.040 | 8,468 | 14.86 |

Paired same-round deltas vs `pion` on `4c`:
* **KV**: QPS **+21.4% (3/1/0)**, P99 **−12.5%**, CPU **−22.0%**, nvsw **−15.6%**, RSS **+72.5%**.
* **4a**: QPS **+5.9% (3/1/0)**, P99 **+6.7%** (regression), heavy P99 **+0.1%**, CPU **−6.8%**, nvsw **+9.2%**, RSS **+107.3%**.
* **4b `65,536`**: QPS **+1.8% (1/3/0)**, fast P99 **+4.7%** (regression), heavy P99 **+101.5%** (regression), CPU **+0.4%**, nvsw **−8.4%**, RSS **+94.9%**.
* **4b `262,144`**: QPS **−0.3% (1/2/1)**, fast P99 **+17.0%** (regression), heavy P99 **+45.5%** (regression), CPU **+1.3%**, nvsw **−6.7%**, RSS **+101.0%**.

## Sensitivity to post-run background load

All 124 runs started below 30% CPU busy (`0.00%–25.00%`, median `6.83%`). Trailing 1-minute `load1` ranged `5.12–13.60` (median `7.05`). Only **1 of 124** runs saw `cpu_after_pct >= 30%`: `16c` r6 `gateway_mesh` `go` (`13.0% -> 82.5%`, `99,330.5 req/s`). Every `pion` vs `pion_aio` pair across both `16c` and `4c` is 100% quiet (6/6 on `16c`, 4/4 on `4c`). On `16c` 4a vs `go`, dropping r6 shifts paired QPS from **+52.5%** (`6/6`) to **+48.5%** (`5/5`) and fast P99 from **−25.8%** to **−32.0%**.

## Footprint and code size

Measured binaries use release builds on the benchmark host (decimal KB / MB). Although `/usr/bin/ld` reports GNU `ld` 2.44, `pionc v0.2.1` invoked **Debian LLD 19.1.7** (confirmed in `metadata.json`'s `pion_aio_elf_comment`). Effective LOC excludes blank lines and `//` or `#` comment-only lines (sensitive to multi-statement lines).

| Implementation | KV built / stripped | Gateway built / stripped | KV eff LOC | Gateway eff LOC | Combined unique eff LOC |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Pion Fibers (`opt5_slim` + `9728de52`)** | 222.44 / **192.26 KB** | 244.75 / **210.87 KB** | 528 (incl. `wire`) | 551 (incl. `wire`) | **702** |
| Pion hand-written (`v0.2.1`) | 71.12 / **59.49 KB** | 94.20 / **78.79 KB** | 876 | 833 | **1,709** |
| Go (`1.24.4`) | 3.31 / **2.18 MB** | 3.85 / **2.54 MB** | 374 | 340 | **714** |
| beamc AOT (`f8a36b0a`) | 18.83 / **18.83 MB** | 18.83 / **18.83 MB** | 387 | 403 | **790** |

* **Per-scenario LOC incl. `wire`**: KV is `528 / 876` (**60.3%**, **−39.7%** vs hand-written Pion); gateway is `551 / 833` (**66.1%**, **−33.9%**).
* **Combined unique LOC** (counting shared `wire` once): `702 / 1,709` (**41.1%**, **−58.9%** vs hand-written Pion; **−1.7%** vs Go `714`; **−11.1%** vs beamc `790`). Per-file effective/physical counts: `wire.pion` `244 / 279`, `rpc.pion` `133 / 151`, `kv_cluster/src/main.pion` `151 / 162`, `gateway_mesh/src/main.pion` `174 / 187`.
* **Binary size (stripped)**: `pion_aio` is **3.23×** (+223.2%) KV and **2.68×** (+167.6%) gateway relative to hand-written Pion, while staying **91.2%–91.7% smaller** than Go and **98.9%–99.0% smaller** than beamc. Note that `beamc` binaries are the prebuilt daily `2026-12-28` AOT artifacts (`f8a36b0ab20f1265e3704f0336acce3b36f23780`, exact SHA-256 `b0bdf0f3…` / `0c4e6c7a…`, `18,832,248` / `18,833,144 B`, 8 B larger than an earlier baseline build record).

## What changed in `impl/pion_aio`

* **Reusable buffered framing ([`wire.pion`](../impl/pion_aio/wire/src/wire.pion))**: reusable `Out` byte writer passed straight to `io.send` (avoiding per-frame `String`/`.to_bytes()` copies) and slice-based `Reader`.
  * Fixes `line_range_keep` double-subtracting `keep` across fragmented TCP reads (sets `k = 0` after the first `fill_keep`, maintaining `0 <= k <= pos <= end <= capacity`).
  * Adds overflow-checked `parse_i64` (bounds-checked before multiply-add), `Out::int` handling for `INT64_MIN`, and case-insensitive `starts_str_ci` for `Content-Length` with `0 <= n <= 8192` range enforcement and conflicting-duplicate rejection.
  * `Reader::request_range` drops parsed headers after `s2` (keeping method/path slices `0..s2` and compacting any pipelined tail) and grows `r.buf` to `s2 + n` when needed so full `8192 B` PUT bodies succeed.
* **Slot-pooled RPC multiplexer ([`rpc.pion`](../impl/pion_aio/wire/src/rpc.pion))**: fixed slot table reusing one `Channel[Int]` and byte buffer per slot, sending parallel frames before `wait_into` without spawning extra fibers for KV `W=2` or Gateway `AUTH`+`WORK`. Note: `dispatch` copies each reply into its slot buffer and `wait_into` copies it into the caller's `Out` buffer; `backend` allocates one `Out` per `WORK` task.
  * Promotes `Slot.gen` and `Call.id` to `Int64` with non-wrapping monotonic 47-bit generations (`1..140737488355327L`; `reserve` refuses allocation instead of wrapping) and full `Int64` overflow-checked parsing in `dispatch`.
  * `Call::abort` returns `c.idx` to `p.free` only when `io.take(c.ch) is Ok(_)`, keeping it safe in cancellable reusable scopes.
* **Strict protocol framing & flush-on-error ([`kv_cluster/src/main.pion`](../impl/pion_aio/kv_cluster/src/main.pion), [`gateway_mesh/src/main.pion`](../impl/pion_aio/gateway_mesh/src/main.pion))**:
  * `shard` checks exact single-byte ops, `id_hi <= id_lo`, and exact field counts; both `shard` and `auth` `break` on bad frames and flush already-completed buffered replies before closing.
  * `client` validates `Int64` IDs and full `O <id>` / `B <id>` / `N <id>` ACKs (no trailing tokens) and `V <id> <val>` (`i > 2`).
  * `backend` validates `id`, `seed`, and `iters` with overflow-checked `parse_i64` and echoes raw `id_raw` in `WOK` (preserving leading zeros such as `0007`). `query` validates `AOK` count and `WOK` digest with `parse_i64` before formatting JSON.
* **Dependency bump**: all three manifests and lockfiles pin `aio` to [`9728de52fd70d43db4e7bd1c1f24643a792bcb82`](https://github.com/AFK-surf/pion-native/commit/9728de52fd70d43db4e7bd1c1f24643a792bcb82) (`pion-native#663`: fresh-task stealing and ring flushing on multi-core `io.check()`). `gateway_mesh/pion.toml` keeps `json` pinned at `3ce68b25`.

## Known boundaries

* **RPC timeouts / link teardown**: if `AUTH` fails while a `WORK` peer stays open and never replies, the discarded slot remains occupied (no per-call timeout); sustained unresponsive peers can exhaust a link's 65,536 slots. On unknown/duplicate/mismatched reply IDs, `dispatch` closes the entire multiplexed link.
* **Protocol inheritance**: tokens containing spaces break line-based `AUTH` parsing in both baseline and `opt5_slim` `pion_aio`.
* **Harness verification scope**: the C timed harness verifies HTTP status and response digest on timed requests rather than full JSON structure, signature, and count on every single request. Forced `epoll` checks observe `rings=0` and `reason=epoll` from the node stderr banner and `/proc/<pid>/fd` rather than auditing the seccomp-BPF wrapper externally.

## Verification & reproduction

* **`verify.py` coverage ([`verify.py`](../impl/pion_aio/verify.py), [`verify.log`](raw/pion_aio_9728de5/verify.log))**:
  * `pionc check --locked` passed on all 3 packages with official Pion `v0.2.1` (`49b75114`).
  * `C=1` KV (10,000 reqs, XOR `76a116e10aec1c55`) and 256 disjoint keys across `go`, `pion`, `beamc`, and `pion_aio`.
  * Gateway HTTP checks run 5 queries per interval across `check_every ∈ {0, 32768, 65536, 262144, 524288}`; `verify_pipeline` sends 256 pipelined `WORK` frames directly to `backend`.
  * 64 reversed multiplexed GETs, `W=2` parallel fan-out / delayed ACK / wrong ACK / EOF.
  * Adversarial regression suite: deterministic `verify_abort_reclaim()` (FIFO follow-up query barrier covering both reply-first and abort-first with per-slot monotonic generation), `verify_fragmented_lines()` (`G 2 ` + `abc\n`, `G 2 key` + `abc\n`, split CRLF, byte-by-byte, `G 5 a\nBAD 6 b\n` flush-on-error, strict op rejection), `verify_protocol_guards()` (fragmented RPC reply, 32-/64-bit wrapped ACKs, trailing ACK junk, overflowed `Content-Length`, `WORK 0007` echo, `2^63`/`2^64` reject, `auth` flush-on-error), and `verify_large_puts_and_ci_headers()` (`8170 B` & `8192 B` PUT/GET with mixed-case `CoNtEnT-LeNgTh`, `8193 B` reject).
* **Benchmark coverage**: 124 formal runs (`96` on `16c` + `28` on `4c`), **3,880,000 timed requests** (elapsed `0.1089–0.4548 s` per run), **0 errors**, **496/496 clean node exits**, **52/52** `io_uring` runs (`208` nodes: 4 with 2 rings, 148 with 3 rings, 56 with 4 rings, `cores=4` per node), **6/6** forced-epoll runs (`24` nodes: `rings=0`, `reason=epoll, since io_uring_setup: Function not implemented`).
* **Isolation from daily suite**: no files under `impl/{pion,go,elixir,node,bun}` (`beam` and `beamc` share `impl/elixir`), `harness/`, or `scripts/run_one.py` were modified.
* **Build & run commands** (note: repository `scripts/bench.py` / `summary.py` remain the older runner; exact commands and `stripped_sha256` are also recorded in [`metadata.json`](raw/pion_aio_9728de5/metadata.json)):

```sh
make -C harness all
bash impl/pion/build_pion.sh
bash impl/pion_aio/build_pion_aio.sh
bash impl/go/build_go.sh
# beamc uses the prebuilt daily 2026-12-28 bin_aot artifacts (f8a36b0a)
python3 run_final_bench.py \
  --rounds-16c 6 --rounds-4c 4 \
  --max-wait-run 1200 --max-busy 30 \
  --gate-window 0.5 --after-window 0.2 --poll-sleep 1.0
# Workloads: KV (80000 reqs), 4a (30000 reqs, 200000 heavy iters), 4b (6000 reqs, 2000000 heavy iters)
python3 summarize_final.py final_bench.jsonl metadata.json
```
