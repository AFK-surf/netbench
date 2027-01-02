# Wave 18 Final Closure (`ps_4shards` stop-loss — PR #19)

**2027-01-02 · Docs + raw archive closure only (zero changes to any `.pion` source, `pion.toml`, `pion.lock`, or `impl/pion_aio/verify.py`; `8938961c` binaries remain byte-identical).** Every percentage in this section uses the **Wave 15 primary statistic only** — median of per-pair ratios `(cand/ref - 1) × 100%` with 20,000-iter bootstrap 95% CI (seed `20261231`) and exact order-statistic 95% CI. Every row ran on `linux-x86_64-7745hx` with `cpu_before < 10.0%`, `errors=0`, `xor_ok=True`, `bad_exit=0`, single verified SHA-256 per variant (`all_pion e941520a6424`, `pr16 7e31f35b2f8b`, `ps_4shards c058e97dce7e`). The 2 sanitized JSONLs (108 rows) are archived in [docs/raw/pion_aio_slice8_wave18/](raw/pion_aio_slice8_wave18/); the rejected `ps_4shards` source and binary are omitted from Git.

1. **Final architectural candidate `ps_4shards` (rejected under hard stop-loss):**
   * Prototype built against the same `impl/pion_aio` source as `32c47a45` (`aio f267459a`, `pionc 0.4.2`; raw `301,472 B` / stripped `263,200 B`, SHA-256 `c058e97dce7e`): replaced the 600 per-subscriber writer fibers with 4 lock-free shard sender fibers (`id % 4` single owner per subscriber, zero per-subscriber `Mutex`), batching `io.take` + `try_drain(63)` into one `io.try_send` per dirty subscriber per batch, with lazy per-subscriber `sub_slow_drain` on real partial writes/`EAGAIN` (`slow_count` atomic fast path, 500 ms bounded `QUIT`, strict `PUBOK` `flush_try`). Passed unmodified `impl/pion_aio/verify.py --runtimes pion,pion_aio` 3 consecutive times plus dual-regime `--quick --audit-nodes` (`io_uring_fds=4/4/4`, `RSS 10.26 / 11.32 MB`).
   * **Williams 3×3 on `linux-x86_64-7745hx` (`cb>=10%=0`, `errors=0`, `xor_bad=0`):**
     * Complete `normal` (`n=20/20` pairs, 60 rows, `cb_max=9.56%`):
       * vs `all_pion`: **`del/s -14.12% [-23.34%, -11.10%]`** (`2/20`); **`p50 +54.33% [-0.14%, +131.12%]`** (`14/20`); `p95 +30.80%`; `p99 +30.32%`; **`cpu_s +12.28% [+7.70%, +18.65%]`** (`15/20`); `vcsw +62.69%`; `ivcsw -17.82%`; `rss -11.87% [-20.21%, +3.58%]` (mean `17.05` vs `18.19 MB`).
       * vs `pr16`: **`del/s -22.96% [-31.89%, -9.65%]`** (`2/20`); **`p50 +22.95% [-17.72%, +102.31%]`** (`12/20`); `p95 +43.48%`; `p99 +29.12%`; **`cpu_s +42.86% [+33.48%, +70.64%]`** (`20/20`); `vcsw +25.03%`; `ivcsw +37.12%`; **`rss -36.25% [-39.04%, -33.13%]`** (`0/20`, mean `17.05` vs `26.38 MB`).
       * Mean CPU per delivery: `all_pion` `stime 2,799.5 / utime 514.9 ns`, `pr16` `1,958.9 / 550.0 ns`, `ps_4shards` `2,824.9 / 872.0 ns`. Clean `cb&ca<10%` (`n=17`) agrees.
     * Early-stopped `oversub4c` (`n=16/20` pairs, 48 rows, `cb_max=9.89%`; stopped when `<10%` `cb` paused at round 16 after all 4 hard gates had already failed unanimously):
       * vs `all_pion`: **`del/s -24.79% [-31.45%, -16.02%]`** (`1/16`); **`p50 +320.21% [+243.66%, +526.44%]`** (`16/16`); `p95 +419.46%`; `p99 +318.53%`; **`cpu_s +30.24% [+23.47%, +34.12%]`** (`15/16`); `vcsw +61.01%`; **`ivcsw +168.40%`** (`16/16`); `rss +9.53% [-1.33%, +21.50%]` (mean `20.50` vs `18.99 MB`).
       * vs `pr16`: **`del/s -23.23% [-29.84%, -16.46%]`** (`0/16`); **`p50 +219.05% [+132.19%, +391.50%]`** (`16/16`); `p95 +396.19%`; `p99 +314.42%`; **`cpu_s +37.57% [+27.10%, +44.77%]`** (`16/16`); `vcsw +3.37%`; `ivcsw +6.00%`; **`rss -32.12% [-35.77%, -24.28%]`** (`0/16`, mean `20.50` vs `29.65 MB`).
       * Mean CPU per delivery: `all_pion` `stime 1,310.6 / utime 231.4 ns`, `pr16` `1,240.4 / 217.8 ns`, `ps_4shards` `1,633.5 / 352.2 ns`. Clean `ca<=30%` (`n=15`) agrees.

2. **Pre-set hard gate verdict (both regimes must pass both checks) & Slice 8 closeout:**
   * `normal`: `p50 vs pr16 +22.95% [-17.72%, +102.31%]` (entire CI `< 0`: **FAIL**) | `del/s vs all_pion -14.12% [-23.34%, -11.10%]` (lower bound `>= -5%`: **FAIL**).
   * `oversub4c`: `p50 vs pr16 +219.05% [+132.19%, +391.50%]` (entire CI `< 0`: **FAIL**) | `del/s vs all_pion -24.79% [-31.45%, -16.02%]` (lower bound `>= -5%`: **FAIL**).
   * **Outcome: 4/4 FAIL.** RSS dropped ~32–36% vs `pr16` as expected, but throughput, CPU, and latency all regressed sharply. Abandoned with no further candidates; **`pr16` is retained unchanged**. Across Slice 8, throughput finishes at **8 met / 1 undecided (`raft_log/normal`) / 1 missed (`raft_log/oversub4c`)**, with the remaining `pubsub_mesh` `p50`/RSS gaps and the two `raft_log` cells closed as known gaps.

---

# Wave 17 Final Closure (fixed-rate `pubsub_mesh`, `gateway_mesh_hol/normal` `n=120`, & `ps_direct_batch` stop-loss — PR #18)

**2027-01-02 · Docs + raw archive closure only (zero changes to any `.pion` source, `pion.toml`, `pion.lock`, or `impl/pion_aio/verify.py`; `8938961c` binaries remain byte-identical).** Every percentage in this section uses the **Wave 15 primary statistic only** — median of per-pair ratios `(cand/ref - 1) × 100%` with 20,000-iter bootstrap 95% CI (seed `20261231`) and exact order-statistic 95% CI; mean ratios are not mixed in here. Every row ran with `cpu_before < 10.0%`, `errors=0`, `bad_exit=0` (and `xor_ok=True` for `pubsub_mesh`), single verified SHA-256 per `(variant, app)`. The 4 sanitized JSONLs (431 rows, including the 71-row `ps_direct_batch` stop-loss trial) are archived in [docs/raw/pion_aio_slice8_wave17/](raw/pion_aio_slice8_wave17/).

1. **`gateway_mesh_hol/normal` pre-registered independent rerun (`linux-x86_64-7745hx`, `n=120` pairs, 240 rows, `cb_max=9.98%`):**
   * `pr16` vs `all_pion`: **`qps -0.01% [-3.17%, +2.53%]`** (exact `[-3.17%, +2.53%]`, rank `50,71`, `60/120`, H1 `+0.36%` / H2 `-0.18%`); **`fp50 +7.54% [+1.55%, +11.12%]`** (exact `[+1.55%, +10.93%]`, `73/120`, mean `1.70` vs `1.60 ms`); `fp95 -0.78% [-6.64%, +5.64%]` (`58/120`); `fp99 -3.74% [-10.95%, +2.71%]` (`55/120`); `hp50 +2.66% [-0.16%, +4.56%]` (`70/120`); `hp99 -0.49% [-10.91%, +9.81%]` (`60/120`); `cpu_s -0.49% [-1.79%, +0.36%]` (`55/120`); **`vcsw -13.81% [-15.74%, -11.27%]`** (`16/120`); `ivcsw +7.46% [-0.95%, +17.39%]` (`70/120`); **`rss +78.23% [+77.10%, +79.55%]`** (`120/120`, mean `12.65` vs `7.02 MB`).
   * Clean subsets match: `cb&ca<10%` (`n=91`): `qps +0.21%`, `fp50 +6.70%`, `fp95 -0.12%`, `fp99 -4.95%`, `hp99 -4.33%`, `cpu_s -1.06%`, `rss +78.22%`; `cb&ca<2%` (`n=34`): `qps +1.24%`, `fp50 +6.58%`, `fp99 -8.97%`, `hp99 -9.07%`, `cpu_s -1.72%`, `rss +80.57%`.
   * **Updated 10-cell throughput status (self-set `-5%` non-inferiority bar vs `all_pion`):** `gateway_mesh_hol/normal` moves from undecided to **met**, bringing the final count to **8 met / 1 undecided / 1 missed**. The two remaining cells are `raft_log/normal` (`-4.72% [-10.14%, +1.04%]`, `n=46`, undecided) and `raft_log/oversub4c` (`-14.52% [-18.34%, -11.39%]`, `n=50`, missed; second host `linux-x86_64-8845hs` `-11.38% [-21.14%, -5.61%]`, `n=30`).

2. **Fixed-rate `pubsub_mesh` (~75% of saturated rate, `linux-x86_64-7745hx`, `n=30` pairs × 2 regimes = 120 rows, `cb>=10%=0`):**
   * **How the rate is held:** a temporary copy of `harness/bench_pubsub.c` (not in Git, the same binary for both sides) gives each of the 12 publishers a schedule. A publisher still waits for every `PUBOK`, then sends the next `PUB` at its scheduled time, or at once when it is late. So the rate is capped, not guaranteed, and latency counts from the actual send. Reached on average: `normal` `1.87M` (`all_pion`) and `1.85M` (`pr16`) of `2.00M del/s`, `oversub4c` `1.11M` and `1.13M` of `1.15M`. Where both sides reached 95% of the target, `p50` is `+22.37% [+15.05%, +34.15%]` (`10/13`) in `normal` and `+42.89% [+25.49%, +49.23%]` (`24/27`) in `oversub4c`.
   * **`normal` (`target=66,667 pub/s`, ~`2.00M del/s`, `cb_max=9.94%`):** `del/s -0.33% [-0.90%, +1.08%]` (exact `[-0.88%, +1.07%]`, `13/30`); **`p50 +26.42% [+12.84%, +42.89%]`** (exact `[+15.05%, +37.54%]`, `23/30`, H1 `+30.98%` / H2 `+20.90%`); `p95 -11.75% [-33.99%, +8.81%]`; `p99 -12.30% [-29.98%, +11.99%]`; **`rp50 +20.11% [+6.44%, +44.13%]`**; `rp99 -10.43% [-28.16%, +13.66%]`; **`cpu_s -4.68% [-7.09%, -1.16%]`**; **`vcsw -16.97% [-20.18%, -9.27%]`**; `ivcsw +0.02% [-14.23%, +20.78%]`; **`rss +31.14% [+23.95%, +42.54%]`** (`29/30`, mean `23.52` vs `17.59 MB`). Clean subsets: `cb&ca<10%` (`n=19`) `del -0.60%`, `p50 +29.15%`, `p95 -17.90%`, `p99 -8.61%`, `cpu_s -5.47%`, `rss +32.70%`; `cb&ca<2%` (`n=9`) `p50 +30.98%`, `rss +29.58%`.
   * **`oversub4c` (`target=38,333 pub/s`, ~`1.15M del/s`, `cb_max=9.98%`):** `del/s -0.70% [-1.16%, -0.39%]` (exact `[-1.11%, -0.40%]`, `7/30`); **`p50 +40.77% [+23.94%, +49.17%]`** (exact `[+25.49%, +49.10%]`, `26/30`, H1 `+32.63%` / H2 `+43.36%`); **`p95 +24.81% [+2.55%, +41.80%]`**; `p99 +21.96% [-29.78%, +37.44%]`; **`rp50 +34.65% [+20.00%, +50.94%]`**; `rp99 +21.98% [-29.97%, +38.00%]`; **`cpu_s +3.58% [+0.98%, +6.55%]`**; **`vcsw +21.61% [+15.25%, +29.52%]`**; **`ivcsw +143.93% [+97.48%, +165.14%]`** (`30/30`); **`rss +71.11% [+50.34%, +78.22%]`** (`30/30`, mean `21.91` vs `13.87 MB`). Clean subset (`ca<=30%`, `n=16`; the 4 CPU burners set the baseline `ca` floor at `24.45%`, median `26.01%`): `del -0.70%`, `p50 +39.18%`, `p95 +18.41%`, `p99 +25.82%`, `cpu_s +2.83%`, `rss +76.08%`.
   * At matched throughput the `p50` and RSS gaps persist in both regimes, so they are not only an effect of the saturated closed loop. The `p50` point estimates are lower than in the saturated runs of the same binaries (`+26.42%` against `+49.02%`, `+40.77%` against `+57.38%`), but that difference is not significant (permutation test over pairs, `p = 0.30` and `0.10`). The extra RSS comes from the 600 per-subscriber writer fibers and their queues: the trial below removes them and RSS falls. The cause of the `p50` gap is not settled: the same trial raises `p50`.

3. **Single architectural trial `ps_direct_batch` (rejected under stop-loss; NOT committed to Git):**
   * Prototype built against the same `impl/pion_aio` source as `08cf1dca` (`aio f267459a`, `pionc 0.4.2`; raw `292,392 B` / stripped `255,008 B`, SHA-256 `dcb86f2f8780`); removed all 600 persistent subscriber writer fibers in favor of a single-lock (`sub.mu`) `io.try_send` fast path with lazy slow draining over one global `drain_ch : Channel[Sub](512)`, per-read dirty-table coalescing on `mesh_conn`, and per-read or 8-`PUB` coalescing on `client_conn` (keeping per-`PUB` `PUBOK` via `o.flush_try` and 500 ms bounded `QUIT` wait). Passed unmodified `impl/pion_aio/verify.py --runtimes pion,pion_aio` 3 consecutive times plus dual-regime `--quick --audit-nodes` (`io_uring_fds=3/3/4`, `RSS 9.91 / 10.93 MB`).
   * **Williams 3×3 on `linux-x86_64-8845hs` (`errors=0`, `xor_bad=0`, `cb>=10%=0`):**
     * Complete `normal` (`n=20` pairs, 60 rows) vs `all_pion`: **`del/s -45.79% [-50.27%, -41.63%]`** (exact `[-49.89%, -42.27%]`, `0/20`), **`p50 +219.30% [+163.72%, +310.16%]`**, `p99 +128.10%`, `rp50 +438.52%`, **`cpu_s +50.03% [+41.06%, +60.82%]`**, `vcsw +91.09%`, `ivcsw -28.26%`, **`rss -26.34%`** (mean `13.78` vs `18.58 MB`).
     * Complete `normal` (`n=20` pairs) vs `pr16`: **`del/s -47.19% [-55.21%, -43.45%]`** (exact `[-55.18%, -43.61%]`, `0/20`), **`p50 +55.30% [+1.93%, +191.33%]`**, `p99 +160.17%`, `rp50 +193.13%`, **`cpu_s +79.42% [+62.42%, +94.29%]`**, `vcsw +17.90%`, `ivcsw +30.35%`, **`rss -48.03%`** (mean `13.78` vs `26.79 MB`).
     * Clean `cb&ca<10%` triples (`n=5`): vs `all_pion` `del -43.40%`, `p50 +306.98%`, `cpu_s +41.90%`, `rss -25.92%`; vs `pr16` `del -43.61%`, `p50 -6.40%`, `cpu_s +63.44%`, `rss -47.31%`.
     * Early-stopped `oversub4c` (11 rows): vs `all_pion` (`n=3`) `del/s -55.10% [-62.21%, -54.95%]` (`0/3`), `p50 +268.69%`, `p99 +738.19%`, `cpu_s +113.53%`, `rss +7.75%` (`15.51` vs `16.11 MB`); vs `pr16` (`n=4`) `del/s -61.16% [-63.04%, -54.53%]` (`0/4`), `p50 +29.52%`, `p99 +607.37%`, `cpu_s +125.77%`, `rss -46.90%` (`15.48` vs `28.91 MB`).
   * **Outcome:** RSS dropped as intended, but throughput collapsed, and CPU and tail latency rose. Abandoned per pre-set stop-loss rule (`p50` did not improve and `del/s` lower bound `< -5%`); **`pr16` is retained unchanged**. The cause was not measured: there is no syscall trace, and the rows do not count refused or partial writes. The rows show about twice the system CPU per delivery of `pr16` (`normal` means `4,386` vs `2,243 ns`, `all_pion` `2,942 ns`). The code suggests why: a publisher has one `PUB` in flight, so each `PUB` goes out alone, as 10 local sends of one message each, and on every broker two `mesh_conn` tasks make all the sends for what the other two brokers forward, two thirds of all deliveries. The layout of the hand-written service, where each of 4 shards owns a share of the subscribers, gets messages for them through one mailbox and writes to each once per pass, was tried in Wave 18 and rejected (see above). The 71-row sanitized JSONL (`w17_3_ps_direct_8845hs_71.jsonl`) is archived in [docs/raw/pion_aio_slice8_wave17/](raw/pion_aio_slice8_wave17/); the rejected source and binary are omitted from Git.

---

# Wave 16 Closure (`8938961c` cross-host verification, `raft_log` core sweep & `pubsub_mesh` Pareto closeout — PR #17)

**2027-01-02 · Test + docs closure only (zero changes to any `.pion` source, `pion.toml` or `pion.lock`; `8938961c` binaries remain byte-identical).** All Wave 16 numbers below come from 20,000-iter paired bootstrap 95% CIs (seed `20261231`), `cpu_before < 10.0%` on every row, `errors=0`, `xor_ok=True`, `rc=0`. The 5 key JSONL files (cross-host `linux-x86_64-8845hs`, 180 rows, and `raft_log` leader core sweep, 144 rows) are archived in [docs/raw/pion_aio_slice8_wave16/](raw/pion_aio_slice8_wave16/); the `pubsub_mesh` ablation/elimination JSONLs are omitted from Git. Percentages in this section are ratios of arithmetic means with a paired bootstrap unless marked; Wave 15 and earlier use the median of per-pair ratios, so numbers from the two cannot be compared directly. With the Wave 15 method the cross-host results are: `gateway_mesh/normal` `+10.51% [+6.24%, +35.39%]` (16/20) vs `all_pion` and `+19.67% [+11.03%, +24.71%]` (16/20) vs `v0158`; `gateway_mesh/oversub4c` `+20.23% [+16.32%, +27.59%]` (18/20) and `+14.39% [+6.90%, +18.68%]` (17/20); `raft_log/oversub4c` `-11.38% [-21.14%, -5.61%]` (8/30) vs `all_pion`. All five have the same sign either way, and no interval crosses zero.

1. **Cross-host verification (`linux-x86_64-8845hs`, same PR #16 binaries, 180 rows):**
   * `gateway_mesh/normal` (`n=20`, 60 rows, `cb_max=9.81%`): `pr16` vs `all_pion` **`+16.38% [+6.62%, +26.90%]`** (`cpu -9.85%`; `fp99 -19.40% [-34.71%, +0.28%]`, crosses zero); vs `v0158` **`+19.90% [+10.81%, +29.97%]`** (`fp95 -31.59%`, `cpu -4.05%`).
   * `gateway_mesh/oversub4c` (`n=20`, 60 rows, `cb_max=9.79%`): `pr16` vs `all_pion` **`+19.59% [+13.96%, +25.14%]`** (`cpu -10.67%`, `fp95 -8.75%`, `fp99 -13.72%`); vs `v0158` **`+14.42% [+8.27%, +22.18%]`** (`fp95 -9.63%`, `fp99 -23.46%`).
   * `raft_log/oversub4c` (`n=30`, 60 rows, `cb_max=9.72%`): `pr16` vs `all_pion` **`-13.01% [-19.54%, -5.90%]`** (`cpu -14.75%`, `p50 +9.20%`, `p95 +28.40%`), so the gap is not specific to the `linux-x86_64-7745hx` host (`-14.00%` / `-15.16%`). Both hosts are 16-thread AMD Zen 4; other CPU families are untested. The daily-board host (another machine with the same Ryzen 7 PRO 8845HS) shows no significant gap: median `-2.32% [-7.70%, +3.09%]` over its two 20-round sets (each round against the mean of its hand-written builds). It runs older `aio`, newer `pionc` builds, LLD instead of GNU `ld` and a looser background-load gate; these have not been separated, so that difference is not explained.

2. **`raft_log` leader core sweep (`aio f267459a`, `linux-x86_64-7745hx`, 144 rows — closed as known gap):**
   * `oversub4c` (`n=20`, 80 rows, `cb_max=9.25%`): `all_pion` `89,760.0 ops/s`, `pr16` (`cores=3`) `76,152.6` (`-15.16%`), `cores=4` `73,644.8` (`-17.95%` vs `all_pion`, `-3.29%` vs `c3`, `cpu +6.33%`, `vcsw +38.90%`), `cores=6` `69,691.7` (`-22.36%` vs `all_pion`, `-8.48%` vs `c3`, `cpu +15.91%`, `vcsw +98.20%`).
   * `normal` (`n=16`, 64 rows, `cb_max=7.13%`): `all_pion` `195,301.0 ops/s`, `pr16` (`cores=3`) `178,923.7` (`-8.39%`), `cores=4` `168,564.8` (`-13.69%`, `cpu 1.217 -> 1.421 s`), `cores=6` `157,347.7` (`-19.43%`, `cpu 1.217 -> 1.631 s`).
   * No other count was better on both loads, so `leader cores=3` stays. `cores=1` and `cores=2` (Wave 6, older `aio b344d375`, vs 3 cores) gave `+4.70%` (`n=10`) and `+1.10%` (`n=20`) on `oversub4c` but `-28.71%` and `-5.66%` on `normal`. `cores=4` could not be told apart from `cores=3` in throughput (median of per-pair ratios `-4.65% [-7.15%, +1.77%]` `oversub4c`, `-6.48% [-17.38%, +6.78%]` `normal`) but uses more CPU; `cores=6` was slower on `oversub4c` (`-7.86% [-15.64%, -0.34%]`). The `oversub4c` gap (`-11%` to `-16%` across the runs on these two hosts, Linux `6.12`) is recorded as a known gap; its cause is not settled. The Wave 15 and Wave 16 rows show where it sits: `pr16` uses about 13% less CPU per entry than `all_pion` (median of per-pair ratios `-12.77% [-14.60%, -10.91%]` on `7745hx`, `-13.07% [-18.52%, -9.59%]` on `8845hs`), but gets about 25% less CPU time per second (`1.41` vs `1.88` and `1.37` vs `1.83` of the 4 processors it shares with the burners). Why it gets a smaller share is not measured here.

3. **`pubsub_mesh` 5-stage root-cause & ablation (`linux-x86_64-7745hx`, 654 rows, 2 role swaps + 12 candidates — `pr16` retained unchanged):**
   * **W16-A role swap (96 rows, `n=12`×2):** the extra RSS comes from the `aio` brokers and grows with their number: means for 0 / 1 / 2 / 3 `aio` brokers are `19.93 / 22.22 / 23.44 / 25.13 MB` (`normal`) and `19.08 / 22.74 / 24.76 / 28.72 MB` (`oversub4c`). This step settles RSS only: with `n=12` the `p50` intervals are too wide to show which broker the latency gap comes from.
   * **W16-B1 capacity ablation (150 rows, `n=15`×2):** `ps_cap4` collapsed (`-28.1%/-45.1%` vs `all_pion`), `ps_cap64` matched `pr16`, and `ps_cap16` cut RSS (`18.28/19.72 MB`) and `p50` (`2.14/3.41 ms`) at the cost of throughput (`del/s 2.31M/1.28M` vs `pr16 2.83M/1.58M`) and CPU (`+16.0%/+17.8%` vs `pr16`).
   * **W16-C 1-lock `Mutex[SubState] + blit_to` & `PUBOK flush` 2×2 (150 rows, `n=15`×2):** `ps_pub_flush` regressed (`del -17.05%/-11.89%`, `cpu +9.35%/+11.95%` vs `pr16`). `ps_subbuf` (`4 MiB`, `o.flush`) beat `pr16` on `oversub4c` throughput/CPU (`+7.78%` / `-6.27%`), but bufferbloat blew up RSS (`36.25/41.98 MB`) and `p50` (`4.76/5.42 ms`). Throttling producers via `ps_subbuf_flush` cut RSS `-3.44/-6.24 MB` and `p50 -33.2%/-33.0%` at the cost of throughput/CPU.
   * **W16-D `Channel[Mutex[wire::Out]](1) + Mutex[SubMeta]` 4-sync swap (150 rows, `n=15`×2):** `sb_try_unb` cut `normal` `p50` to `2.57 ms` and dropped RSS vs `ps_subbuf` (`36.25 -> 28.18 MB`, `41.98 -> 34.81 MB`), while 2 KiB cap cut RSS to `22.38–25.11 MB`; however all 3 regressed decisively vs `pr16` (`del -14.21%..-34.13%`, `cpu +17.92%..+43.05%`).
   * **W16-E 1-lock `Mutex[SubState] + blit_to` + `cancel -1` + shrink `>16 KiB` (108/150 rows, early-stopped after `normal 75/75` refuted all 3 candidates):** on complete `normal` (`n=15`, 75 rows, `pr16 2,968,300.0 del/s / 3.42 ms / 0.840 s / 27.52 MB`), `sb1_try_unb` (`flush_try`, `4 MiB`) regressed to `2,617,209.0 (-11.83%) / 3.12 ms (-8.69%) / 1.132 s (+34.65%) / 34.46 MB (+25.20%)`, `sb1_cap2k` (`flush`, `2 KiB`) to `2,427,468.1 (-18.22%) / 2.55 ms (-25.29%) / 1.054 s (+25.42%) / 23.02 MB (-16.34%)`, and `sb1_try_cap2k` (`flush_try`, `2 KiB`) to `2,138,871.1 (-27.94%) / 2.75 ms (-19.54%) / 1.216 s (+44.66%) / 22.91 MB (-16.77%)`. On partial `oversub4c` (`33/75`, 6 complete rounds, `cb_max=7.07%`) the order by deliveries held, but `sb1_try_unb` had level CPU (`-1.51%`) and a much higher `p50` (`+63.22%`, `7.08 ms`; `rss=45.30 MB`). `flush_try` adds cost but is not the whole cause: `sb1_cap2k` uses plain `flush` and already loses `-18.22%` deliveries at `+25.42%` CPU; at the same `2 KiB` cap `flush_try` adds another `-11.89%` / `+15.33%` in `normal`.
   * **What the 12 candidates show:** none beats `pr16` on deliveries, CPU, `p50` and RSS together (at most 2 of 4, in either load), so `pr16` is kept. Scope: all 12 keep one writer fiber per subscriber. Two other layouts were not built in this wave: writing straight to the subscriber's socket from the task that received the message (tried in Wave 17 and rejected), and the layout of the hand-written service, where each worker thread owns a share of the subscribers, gets messages for them through one mailbox and writes to each once per pass (tried in Wave 18 and rejected). Every run uses the saturated closed loop and none a fixed publish rate, so these runs do not show whether the `p50` gap remains at equal load. The 7 candidates with a smaller queue or a `2 KiB` cap (`ps_cap4/16/64`, `sb_cap2k`, `sb_try_cap2k`, `sb1_cap2k`, `sb1_try_cap2k`) passed only a temporary copy of `verify.py` with its slow-subscriber case adapted.

4. **Regression test added (`impl/pion_aio/verify.py`):** `verify_pool_work_ch_full()` sends 8 heavy (`iters=2000000`) and 4,300 light (`iters=1`) `WORK` on one connection, more than the 4,096-slot job queue of the `gateway_mesh` backend pool holds, with a concurrent reader thread, and checks all 4,308 exact `WOK` IDs/digests, `QUIT -> BYE` and `rc=0`. In `pion_aio` a full queue goes through `work_ch.try_send` -> `io.put`; in `pion` the same load meets its blocking `work_ch.send`. That the queue fills depends on timing: the light jobs must arrive while the workers are still on the heavy ones.

5. **`pr16` vs `all_pion` on `linux-x86_64-7745hx`, all Wave 15 + Wave 16 pairs of the same binaries (median of per-pair ratios):** `pubsub_mesh/normal` (`n=102`) `+10.02% [+3.98%, +16.73%]` (Wave 15 alone `+20.25%`); `pubsub_mesh/oversub4c` (`n=93`) `+1.76% [-3.20%, +6.15%]` (`+5.46%`); `raft_log/normal` (`n=46`) `-4.72% [-10.14%, +1.04%]` (`-3.25%`); `raft_log/oversub4c` (`n=50`) `-14.52% [-18.34%, -11.39%]` (`-14.00%`). `pubsub_mesh` `p50` stays higher: `+49.02%` (`2.56` vs `1.63 ms`) `normal`, `+57.38%` (`3.92` vs `2.62 ms`) `oversub4c`. The count stays 7 met / 2 undecided / 1 missed.

---

# Wave 15 (`aio f267459a` / `#1060` + `gateway_mesh` `be_try_only` — PR #16)

**2027-01-01 · `pion-native` `f267459a8c0614c51eed29349f9b62ad76a40afb` (includes `aio v0.15.10`, `v0.15.11`, and merged `AFK-surf/pion-native#1060`) · `pionc 0.4.2` (`052cf6d59dfa2d7e75afd29a7776168c477fe9b7`, `compiler_id=v1:7fb4c433f6ce3c077ebd50c8121ab7f2386ca68acb1b0ce77e6cfdd3913998cc:df1d1edb8360bff9f8d5d16de21612ecd592ecb061ce1dbc31e66c4e334d00bb`, `qbe_src_id=deba96224e0f0ba0a12b4eda81f8d17a0973772969f15a5c87644d7f8d5bb4bd`) · `GNU ld 2.44` · Linux `6.12.122+deb13-amd64` x86_64 (16T).**

> **PR #16 summary (root fix + 5-line gateway change; benchmarked binaries built at `66106b51`, branch rebased cleanly onto `main` `fddf903a` with zero changes to `impl/` between `66106b51` and `fddf903a`):**
> * **Root fix (upstream, zero `WorkPool`):** `AFK-surf/pion-native#1060` (`f267459a`) fixes parallel OS-thread wakeups in `pion_aio_chan.h` via a 1-byte leaky bucket (`uint8_t slow` + `gives_back` + `woke_just_now` + `MY_WOKE`; known upstream trade-off: roughly 2–4 µs extra overhead per send that must wake an OS thread). All 5 `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` are bumped from `c9de3003` (`v0.15.8`) to `f267459a`.
> * **Minimal app change (`impl/pion_aio/gateway_mesh/src/main.pion`, `+7/-2`):** `backend_pool_writer` uses `o.flush_try(io, c)` instead of `o.flush(io, c)`, and `backend_pool_conn` tries `work_ch.try_send(job)` with fallback `io.put(work_ch, job) is Ok(true)`. The other 3 services (`kv_cluster`, `pubsub_mesh`, `raft_log`) have **zero source changes**.
> * **Headline (`gateway_mesh` fixed):** On the single-host 840-row main 10-cell table (`linux-x86_64-7745hx`, Williams 3×3 exact balanced pairing, `cpu_before < 10.0%` on all rows, `errors=0`, `bad_exit=0`, `sha_mismatch=0`, 20,000-iter bootstrap 95% CI, seed `20261231`), `gateway_mesh/normal` jumps from `-8.05%` vs `pion` (PR #15) to **`+21.68% [+12.14%, +26.13%] (34/40)` vs `all_pion`** and **`+28.98% [+16.47%, +44.98%] (37/40)` vs `v0158`** (`fp95 -45.06%`, `fp99 -35.07%`, `cpu -5.62%`). `gateway_mesh/oversub4c` reaches **`+43.50%` vs `all_pion`** and **`+18.27%` vs `v0158`**.
> * **Self-set `-5%` throughput non-inferiority bar vs `all_pion` (throughput only; NOT an official SLA):** **7 met / 2 undecided / 1 missed** (same-round `v0158`: **4 met / 5 undecided / 1 missed**; PR #15: 5 met / 3 undecided / 2 missed).
>   * **Met** (CI lower bound `>= -5%`, 7): `gateway_mesh/normal` (`+21.68%`), `gateway_mesh/oversub4c` (`+43.50%`), `gateway_mesh_hol/oversub4c` (`+2.05%`; bootstrap CI lower bound `-3.14%` passes, while exact median CI lower bound is `-5.11%`, right on the line), `kv_cluster/normal` (`+27.12%`), `kv_cluster/oversub4c` (`+24.02%`), `pubsub_mesh/normal` (`+20.25%`), `pubsub_mesh/oversub4c` (`+5.46%`).
>   * **Undecided** (median `>= -5%`, CI lower bound `< -5%`, 2): `gateway_mesh_hol/normal` (`-2.13% [-5.06%, +3.83%]`), `raft_log/normal` (`-3.25% [-12.92%, +3.63%]`).
>   * **Missed** (median `< -5%`, 1): `raft_log/oversub4c` (`-14.00% [-20.34%, -10.69%]`, `3/30`, `cpu -12.05%`, `p95 +65.78%`, `p99 +19.70%`).
> * **Archive:** [docs/raw/pion_aio_slice8_wave15/](raw/pion_aio_slice8_wave15/) — **16 JSONL files / 1,200 sanitized rows** (`840` main 10-cell + `120` `w15_2b` `kv_cluster` replication + `120` `w15_3` 3-way bisect + `120` isolated `linux-x86_64-8845hs` `kv_cluster` replication), plus `manifest.json`, `bisect_audit.json`, `w15_summary.md`, `w15_bisect_summary.md`, and `w15_8845hs_kv_summary.md`.

## Binary sizes & `.pion.prov` (`pionc 0.4.2 052cf6d5` + `GNU ld 2.44`)

| Service | `all_pion` strip | `v0158` raw / strip | `pr16` raw / strip | `pr16` vs `v0158` strip | `pr16` `.pion.prov` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `gateway_mesh` | 90,376 B (88.26 KB) | 321,904 / 279,920 B (273.36 KB) | 326,760 / 284,152 B (277.49 KB) | `+4,232 B` | 1,647 B |
| `raft_log` | 65,472 B (63.94 KB) | 287,072 / 250,936 B (245.05 KB) | 287,560 / 251,072 B (245.19 KB) | `+136 B` | 1,395 B |
| `pubsub_mesh` | 65,480 B (63.95 KB) | 283,368 / 246,816 B (241.03 KB) | 287,944 / 251,040 B (245.16 KB) | `+4,224 B` | 1,401 B |
| `kv_cluster` | 69,552 B (67.92 KB) | 287,816 / 251,008 B (245.12 KB) | 292,392 / 255,232 B (249.25 KB) | `+4,224 B` | 1,399 B |

(Bisect-only `v01510` `aio 3f4708e3`: `kv_cluster` `292,160 / 255,104 B (249.12 KB)`, `raft_log` `287,320 / 250,936 B (245.05 KB)`.)

## Main 10-cell table (`840/840`, single host `linux-x86_64-7745hx`, Williams 3×3)

| Cell | `n` | `all_pion` med | `v0158` med | `pr16` med | `pr16` vs `all_pion` paired `[95% CI]` (`W/n`) | `pr16` vs `v0158` paired `[95% CI]` (`W/n`) | `cpu_s` Δ vs `v0158` | `rss` Δ vs `v0158` |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| `gateway_mesh/normal` | 40 | 135,326.8 | 125,818.6 | 154,218.4 | `+21.68% [+12.14%, +26.13%] (34/40)` | **`+28.98% [+16.47%, +44.98%] (37/40)`** | `-5.62% [-7.30%, -2.99%]` | `+0.32% [-0.71%, +1.42%]` |
| `gateway_mesh/oversub4c` | 20 | 44,926.1 | 49,705.9 | 58,941.4 | `+43.50% [+21.32%, +59.08%] (17/20)` | **`+18.27% [+4.35%, +25.69%] (14/20)`** | `+0.72% [-8.82%, +3.64%]` | `-0.04% [-2.80%, +3.02%]` |
| `gateway_mesh_hol/normal` | 40 | 47,016.1 | 44,330.9 | 46,355.1 | `-2.13% [-5.06%, +3.83%] (18/40)` | `+3.41% [-1.15%, +8.86%] (24/40)` | `-1.09% [-3.93%, +0.64%]` | `+0.16% [-0.20%, +1.13%]` |
| `gateway_mesh_hol/oversub4c` | 20 | 15,537.6 | 15,001.5 | 15,628.5 | `+2.05% [-3.14%, +9.17%] (12/20)` | `+4.89% [-1.86%, +8.42%] (13/20)` | `-1.18% [-2.17%, +1.48%]` | `+0.45% [-2.12%, +0.97%]` |
| `kv_cluster/normal` | 20 | 216,766.5 | 283,817.8 | 271,205.5 | `+27.12% [+17.09%, +32.14%] (19/20)` | `-4.37% [-10.90%, +2.97%] (7/20)` | `+2.00% [-5.54%, +6.97%]` | `-0.18% [-0.94%, +1.15%]` |
| `kv_cluster/oversub4c` | 20 | 136,162.5 | 170,664.1 | 165,206.2 | `+24.02% [+13.25%, +39.53%] (18/20)` | `-2.80% [-11.45%, +6.44%] (8/20)` | `+1.44% [-4.14%, +7.80%]` | `+0.12% [-0.78%, +1.72%]` |
| `pubsub_mesh/normal` | 30 | 2,872,012.7 | 3,011,627.8 | 3,185,906.0 | `+20.25% [+6.32%, +29.49%] (22/30)` | `+1.30% [-5.05%, +18.92%] (17/30)` | `-7.38% [-13.33%, -2.39%]` | `-6.01% [-11.72%, +1.92%]` |
| `pubsub_mesh/oversub4c` | 30 | 1,590,821.4 | 1,587,767.8 | 1,628,708.4 | `+5.46% [-2.96%, +12.67%] (18/30)` | `+5.83% [-4.48%, +13.32%] (18/30)` | `-2.64% [-6.21%, +1.80%]` | `-2.94% [-7.37%, +3.17%]` |
| `raft_log/normal` | 30 | 191,657.6 | 182,661.0 | 178,704.8 | `-3.25% [-12.92%, +3.63%] (12/30)` | `+6.72% [-9.72%, +16.08%] (17/30)` | `-1.16% [-4.99%, +1.56%]` | `-0.25% [-0.75%, +0.91%]` |
| `raft_log/oversub4c` | 30 | 84,201.2 | 72,646.2 | 73,131.8 | **`-14.00% [-20.34%, -10.69%] (3/30)`** | `+1.07% [-2.94%, +3.46%] (16/30)` | `+1.73% [-2.45%, +4.08%]` | `+0.12% [-0.26%, +0.36%]` |

**Latency (`P50` / `P95` / `P99`, ms; `fast` requests for `gateway_mesh*`), CPU, and RSS — `pr16` vs `all_pion` (and key `pr16` vs `v0158` shifts; **bold** = entire 95% CI wholly slower than `all_pion`):**

| Cell | `n` | `P50` `pr16`/`v0158`/`all_pion` (ms) | `P95` `pr16`/`v0158`/`all_pion` (ms) | `P99` `pr16`/`v0158`/`all_pion` (ms) | `cpu_s` `pr16`/`all_pion` (paired Δ) | `rss_mb` `pr16`/`all_pion` (paired Δ) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gateway_mesh/normal` | 40 | 0.39 / 0.38 / 0.48 | 1.39 / 2.68 / 1.89 (`-45.06%` vs `v0158`) | 9.01 / 12.52 / 11.82 (`-35.07%` vs `v0158`) | 1.562 / 1.762 (`-10.99%`) | 12.55 / 7.08 (`+79.19%`) |
| `gateway_mesh/oversub4c` | 20 | 1.39 / 1.62 / 1.91 (`-12.03%` vs `v0158`) | 6.50 / 6.73 / 7.11 (`-3.70%` vs `v0158`) | 9.41 / 9.30 / 10.31 | 1.144 / 1.290 (`-13.04%`) | 13.48 / 8.10 (`+67.50%`) |
| `gateway_mesh_hol/normal` | 40 | 1.67 / 1.71 / 1.65 | 7.45 / 7.88 / 7.04 | 15.16 / 15.94 / 16.57 | 1.188 / 1.191 (`-0.01%`) | 12.54 / 7.00 (`+79.75%`) |
| `gateway_mesh_hol/oversub4c` | 20 | 6.33 / 6.74 / 6.37 (`-5.20%` vs `v0158`) | 18.71 / 19.19 / 19.45 | 24.83 / 25.20 / 25.29 | 1.053 / 1.077 (`-2.64%`) | 13.38 / 8.04 (`+68.52%`) |
| `kv_cluster/normal` | 20 | 0.40 / 0.41 / 0.59 | 1.47 / 0.90 / 2.16 | 17.70 / 18.83 / 17.12 | 1.516 / 2.068 (`-26.86%`) | 16.15 / 8.17 (`+98.46%`) |
| `kv_cluster/oversub4c` | 20 | 0.95 / 0.77 / 1.27 (`+24.12%` vs `v0158`*) | 5.28 / 5.38 / 5.79 | 8.05 / 8.46 / 8.42 | 1.172 / 1.492 (`-22.69%`) | 17.20 / 9.59 (`+80.09%`) |
| `pubsub_mesh/normal` | 30 | **2.10** / 2.02 / **1.63 (`+55.71%`)** | 20.52 / 20.19 / 24.71 | 29.85 / 29.41 / 37.87 | 0.825 / 1.148 (`-27.99%`) | 25.62 / 19.95 (`+33.21%`) |
| `pubsub_mesh/oversub4c` | 30 | **3.83** / 3.89 / **2.45 (`+60.13%`)** | **15.94** / 17.04 / **12.51 (`+35.54%`)** | **22.05** / 25.55 / **18.29 (`+33.61%`)** | 0.538 / 0.575 (`-6.45%`) | 27.70 / 16.70 (`+67.01%`) |
| `raft_log/normal` | 30 | **0.20** / 0.18 / **0.16 (`+18.32%`)** | **0.32** / 0.30 / **0.25 (`+23.43%`)** | 0.82 / 0.76 / 0.64 | 1.208 / 1.568 (`-22.05%`) | 30.15 / 29.59 (`+2.89%`) |
| `raft_log/oversub4c` | 30 | 0.53 / 0.57 / 0.51 (`-4.47%` vs `v0158`) | **3.45** / 3.10 / **2.10 (`+65.78%`; `+17.62%` vs `v0158`*)** | **6.23** / 6.11 / **5.24 (`+19.70%`)** | 0.955 / 1.107 (`-12.05%`) | 30.36 / 27.46 (`+10.42%`) |

Three additional latency metrics outside the columns above are also wholly slower than `all_pion`: `gateway_mesh_hol/oversub4c` `heavy_p50` (`+7.11% [+2.13%, +13.38%]`), `pubsub_mesh/oversub4c` `remote_p50` (`+45.89% [+30.11%, +62.09%]`), and `pubsub_mesh/oversub4c` `remote_p99` (`+32.79% [+10.21%, +61.51%]`). Across all `42` tracked latency metrics, `pr16` vs `all_pion` is **11 wholly slower / 11 wholly faster / 20 tied** (vs PR #15's 16 wholly slower / 14 wholly faster / 12 tied). \*See replication and 3-way bisect below for `kv_cluster/oversub4c` and `raft_log/oversub4c`.

## Full disclosures: load outliers, `kv_cluster` replication, and 3-way bisect

1. **Main `normal` `cpu_after >= 10%` (`31/480` rows, all retained unaltered; `cpu_before < 10.0%` on every row):**
   * `gateway_mesh/normal`: `15/120` (max `21.63%`: `r=6 s=1 v0158`, `r=0 s=2 pr16 ca=21.05%`, `r=5 s=1 all_pion ca=17.52%`)
   * `gateway_mesh_hol/normal`: `9/120` (max `54.13%`: `r=29 s=2 pr16 tput=18,295.4`, `r=37 s=1 pr16 ca=21.00%`, `r=39 s=0 pr16 ca=17.72%`)
   * `kv_cluster/normal`: `5/60` (max `45.23%`: `r=4 s=2 v0158 tput=197,195.2`, `r=9 s=2 all_pion ca=22.78%`, `r=5 s=1 all_pion ca=15.79%`)
   * `pubsub_mesh/normal`: `0/90` (max `8.33%`)
   * `raft_log/normal`: `2/90` (max `51.04%`: `r=29 s=2 pr16 tput=148,425.4`, `r=3 s=1 v0158 ca=12.54%`)
   * In `w15_2b_kv_normal_20.jsonl`: `4/60` `ca>=10%` (max `18.55%`: `r=14 s=1 all_pion qps=114,545.8`).

2. **`kv_cluster/oversub4c` — 4 cohorts + pooled `n=60` (`pr16` vs `v0158`: slower `p50` in the first run and in its repeat, not in the other two; neither confirmed nor ruled out):** `kv_cluster/src/main.pion` does not use `Channel` on its hot path (32-shard `Mutex`; `ready_ch`/`ended` used only at start/stop).

   | Cohort (host, file) | `n` | `qps` Δ `[95% CI]` (`W/n`) | `p50` Δ `[95% CI]` (`W/n`) | `cpu_s` Δ `[95% CI]` (`W/n`) |
   | --- | ---: | --- | --- | --- |
   | `7745hx` `w15_2` (main) | 20 | `-2.80% [-11.45%, +6.44%] (8/20)` | `+24.12% [+8.34%, +33.86%] (15/20)` | `+1.44% [-4.14%, +7.80%] (11/20)` |
   | `7745hx` `w15_2b` (rep) | 20 | `-7.56% [-10.98%, -2.30%] (6/20)` | `+12.56% [+1.38%, +20.10%] (14/20)` | `+2.40% [+1.09%, +5.21%] (15/20)` |
   | `7745hx` `w15_2` + `w15_2b` | 40 | `-6.43% [-9.46%, -1.05%] (14/40)` | `+16.69% [+8.90%, +24.71%] (29/40)` | `+2.25% [+0.05%, +4.14%] (26/40)` |
   | `7745hx` `w15_3` (bisect) | 20 | `+0.24% [-5.05%, +11.45%] (10/20)` | `-4.98% [-17.63%, +5.40%] (8/20)` | `-1.84% [-3.60%, +2.53%] (8/20)` |
   | **`7745hx` POOLED** | **60** | **`-4.88% [-7.64%, +0.69%] (24/60)`** | **`+10.01% [-1.74%, +14.88%] (37/60)`** | **`+1.39% [-1.63%, +3.37%] (34/60)`** |
   | `8845hs` (isolated, NOT in main table) | 20 | `+4.42% [-1.68%, +10.01%] (12/20)` | `-7.26% [-14.22%, +2.82%] (6/20)` | `-1.56% [-5.11%, -0.27%] (5/20)` |

   * Pooled `n=60` `p95`: `-2.84% [-6.54%, +1.55%] (26/60)`; `p99`: `-1.07% [-5.91%, +8.79%] (30/60)`; `rss`: `+0.12% [-0.51%, +0.59%] (31/60)`.
   * In `w15_3` 3-way bisect (`v0158` / `v01510` / `pr16`), `v01510 vs v0158` showed only `ru_nivcsw +14.83% [+5.62%, +26.61%]` (all throughput/latency/CPU CIs crossed zero), and `pr16 vs v01510` had zero non-zero CIs. On the quietest `max_cb < 3%` subset (`n=8`, `max_cb=0.99%`), medians are nearly identical: `v0158 165,194.7 / 825.0 us`, `v01510 166,681.9 / 841.0 us`, `pr16 166,044.6 / 808.5 us`. The same filter on `w15_2` keeps 19 of its 20 pairs, and `p50` is still `+22.46% [+6.32%, +34.10%] (14/19)`, so background load does not explain that run.
   * On `kv_cluster/normal`, `w15_2` (`n=20`) `-4.37%`, `w15_2b` (`n=20`) `-0.81%`, merged `n=40` `-2.87% [-9.89%, +2.49%]` (clean `cb<2% & ca<5%` `24/40`: `-5.15% [-11.04%, +0.17%]`); isolated `8845hs` `n=20`: `-4.45% [-11.23%, +0.67%]`.

3. **`raft_log/oversub4c` — remaining gap vs `all_pion` + 3-way bisect & pooled `n=50`:**
   * Vs `all_pion` (`n=30`): `ops_per_s` **`-14.00% [-20.34%, -10.69%] (3/30)`**, `p95` **`+65.78%`**, `p99` **`+19.70%`**, `cpu_s` **`-12.05%`**. The cause is not settled. Thread count is one likely factor: the leader runs 3 `aio` threads against 6 hand-written ones, and upstream measured that the hand-written service also takes 23 to 25% fewer entries with three threads. It does not explain the gap alone: on the daily-board host (Ryzen 7 PRO 8845HS, same kernel `6.12.122`, same harness binary, same 3-core leader) two 20-round A/B sets show no throughput difference, `aio c9de3003` `-2.28% [-8.46%, +4.95%]` (9/20) and `aio b344d375` `-3.55% [-14.94%, +2.90%]` (8/20); raw rows in the `ab_daily_2027-01-01` and `ab_daily_2027-01-02` files of `docs/raw/`. The CPU model does not explain the tie: the binaries of the table above lose `-11.38% [-21.14%, -5.61%]` (8/30, Wave 16) on another machine with the same Ryzen 7 PRO 8845HS. Single-variable application changes (Waves 5–14) did not close the gap on `7745hx`. Upstream measured and dropped a 0.3 ms time slice in x86-64 KVM VMs on Linux `7.3.11` (`2027-01-01`).
   * In `w15_3` 3-way bisect (`n=20`), `v01510 vs v0158` and `pr16 vs v01510` were all non-significant; `pr16 vs v0158` showed `p95 -3.65% [-11.01%, +19.97%]` and `cpu -1.82% [-3.97%, -0.59%]`.
   * **Pooled `7745hx` `n=50` (`pr16` vs `v0158`):** `ops_per_s` **`+1.07% [-2.80%, +3.61%] (26/50)`**, `p50` **`-2.64% [-7.34%, +3.82%] (22/50)`**, `p95` **`+8.26% [-2.98%, +22.15%] (29/50)`**, `p99` **`+2.09% [-1.65%, +6.52%] (30/50)`**, `cpu_s` **`-0.99% [-2.39%, +1.73%] (22/50)`**, `rss` **`+0.16% [-0.02%, +0.36%] (29/50)`** — every metric crosses zero.

4. **Runs not archived here:** the raw rows of Waves 8–14 are not in `docs/raw/`. One of them disagrees with the table above. Wave 9 compared `aio v0.15.10` (part of this bump) with `v0.15.8` on `gateway_mesh_hol/normal` (`n=80`): `qps` `-3.60% [-7.79%, -1.07%]` (28/80), `heavy_p50` `+4.18% [+1.11%, +6.25%]` (54/80), `cpu_s` `+3.13% [+1.72%, +4.83%]` (60/80). Two later runs did not show it: Wave 14 (same two versions, `n=30`) `qps` `+6.11% [-1.03%, +12.71%]`, and Wave 15 (`pr16` vs `v0158`, `n=40`) `qps` `+3.41% [-1.15%, +8.86%]`, `cpu_s` `-1.09% [-3.93%, +0.64%]`.

---

# Wave 6 + Wave 7 (`aio v0.15.8` `c9de3003` closure + P2-1/P2-2/P2-3/P2-4 — PR #15)

**2027-01-01 · `pion-native` `c9de300387720a6e0b1141eb1e194ee1b63b5830` (`aio v0.15.8`, includes merged `AFK-surf/pion-native#1023`; `runtime_code_changed: false` vs `869ae6bf`) · `pionc 0.4.2` (`052cf6d59dfa2d7e75afd29a7776168c477fe9b7`, `compiler_id=v1:7fb4c433f6ce3c077ebd50c8121ab7f2386ca68acb1b0ce77e6cfdd3913998cc:df1d1edb8360bff9f8d5d16de21612ecd592ecb061ce1dbc31e66c4e334d00bb`, `qbe_src_id=deba96224e0f0ba0a12b4eda81f8d17a0973772969f15a5c87644d7f8d5bb4bd`) · Linux 6.12 x86_64.**

> **PR #15 closure verdict (preset gates evaluated on Wave 7 1,460-row quiet matrix, `cpu_before < 10.0%` across all 1,460 rows, `errors=0`, `bad_fds=0`, 20,000-iter bootstrap 95% CI, seed `20261231`):**
> * **`Q1` (`aio v0.15.8` `c9de3003` vs `base` `b344d375`) — PASS (10/10 cells after preset doubling of the 2 initially hitting cells).** Bumped in `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` and whitelisted in `impl/pion_aio/bench_slice8.py`.
> * **`Q2` (`gw_auth_c4`) — FAIL (excluded).** `n=60` vs `pion`: `-2.88% [-8.56%, +2.00%]` (`25/60`); merged `n=120` vs `pion`: `-4.21% [-7.38%, -1.23%]` (`44/120`, entire 95% CI `< 0%`).
> * **`Q3` (`pubsub_both_try`) — FAIL (excluded).** `normal` vs `base`: `del/s -19.66% [-29.78%, -4.80%]`, `cpu +21.50% [+14.86%, +27.05%]`; `oversub4c` vs `base`: `p50 +24.13%`, `p95 +26.64%`, `p99 +20.36%`, `remote_p99 +21.03%` (all 95% CIs wholly `> 0%`).
> * **`v0158` vs hand-written `pion`, same rounds (self-chosen `-5%` throughput line): 5 met / 3 undecided / 2 missed.** Met = CI lower bound `>= -5%`; undecided = median `>= -5%` but lower bound below it; missed = median `< -5%`.
>   * Missed: `gateway_mesh/normal` `-8.05% [-11.10%, -5.54%]` (`35/120`; `fp95` `2.25` vs `1.55 ms`, `+45.5% [+37.0%, +60.6%]`; `fp99` `11.62` vs `8.86 ms`, `+29.1% [+11.7%, +47.1%]`; `hp99` `12.54` vs `11.91 ms`, `+10.5% [+0.2%, +20.8%]`) and `raft_log/oversub4c` `-16.29% [-18.16%, -10.15%]` (`5/40`; `p95` `3.33` vs `2.05 ms`, `+62.3% [+28.0%, +86.3%]`; `p99` `6.28` vs `5.21 ms`, `+18.3% [+12.3%, +32.5%]`).
>   * Undecided: `raft_log/normal`, `pubsub_mesh/oversub4c`, `gateway_mesh_hol/normal`.
>   * The old pin measured in the same rounds is also `-7.66% [-10.57%, -4.39%]` on `gateway_mesh/normal`, so the bump did not cause the miss. `Q1 PASS` means "not measurably worse than the old pin", not "on par with `pion`".
> * **Size & CPU transparency (`v0158` vs `base`):** `kv_cluster`, `pubsub_mesh`, `raft_log` stripped **`+0 B`**; `gateway_mesh` stripped **`+4,096 B`** (`275,824 -> 279,920 B`). `pubsub_mesh/normal` `cpu_s` rose **`+4.37% [+0.76%, +10.22%]`** (`0.856` vs `0.844 s`, informational; throughput CI straddles `0`).
> * **Note on `raft_log / oversub4c`:** On Linux `6.12`, no known application-layer approach closes the remaining gap vs hand-written `pion` (`-16.29% [-18.16%, -10.15%]`, `5/40` wins). This is **not** claimed as a physical ceiling; the upstream short-timeslice scheduling approach only applies on Linux `7.1+`.
> * **Load transparency:** In `normal`, `12` rows had `cpu_after >= 25%` (including `b3_pubsub_normal_40` `pair_id=10` `v0158` `100.0%` and `pion` `99.69%`), all retained unaltered. In `oversub4c`, `cpu_after` includes the 4 pinned CPU burners during/near teardown.

## Code changes in PR #15

* **Bump `aio` pin (`v0.15.8`):** `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` → `c9de300387720a6e0b1141eb1e194ee1b63b5830`; `impl/pion_aio/bench_slice8.py` adds `AIO_REV_C9DE` to `KNOWN_AIO_REV_PAIRS` and per-rev role checks (same topology as `b344d375`).
* **P2-1 (`impl/pion_aio/kv_cluster/src/main.pion` + `src/shutdown_test.pion`):** Simplified `shutdown_shards_bounded` to match `PUT`'s concurrent `reserve` + `send`-then-`wait_into` pattern under the single 2,000 ms monotonic deadline timer (removes `send_q_shard`/`wg`/fallback fibers so a silent shard 0 cannot block healthy shards 1/2 from receiving `Q` under low `tasks=7`, while keeping immediate `false` on timer `io.start` failure and `force_close` on all non-`Canceled` branches). Added `tasks=7, silent_mask=1` (`200ms` bounded `false`, all 3 shards receive `Q`) test in `shutdown_test.pion`, relaxed `:113` `150L` → `500L` (`ms_sil < 400L || ms_sil >= 1500L`), and asserted all 3 `kv_cluster` test names in `verify.py`.
* **P2-2 (`impl/pion_aio/verify.py`):** Tightened `verify_no_reply_coalescing` for `follower_writer` to enforce a single `while true { ... }` flush loop ordered `o.reset()` → `drain_frame_batch(` → `if o.len == 0 { break }` → `if !o.flush_try(io, conn)` with no nested `while`/`for` between them (`fw_nc.count("drain_frame_batch(") == 1`, no `.min(8192)` in either place).
* **P2-3 & P2-4:** This closure section plus sanitized raw archives in [docs/raw/pion_aio_slice8_wave7/](raw/pion_aio_slice8_wave7/) (12 Wave 7 JSONLs / 1,460 rows, `manifest_w7.json`, `bench_w7.py`, `analyze_w7.py`, `verify_pr15.log`, and the 2 daily-host PR #14 `pubsub_mesh` JSONLs) and [docs/raw/pion_aio_slice8_wave6/](raw/pion_aio_slice8_wave6/) (9 Wave 6 JSONLs / 653 rows + `manifest_w6.json`).

## Wave 7 preset 1,460-row matrix (all 10 cells, `v0158` vs `base` and vs `pion`)

**`Q1` (`v0158` vs `base`) doubling details (2 initially hitting cells doubled before verdict):**
* `gateway_mesh / normal`: init `n=60` (`0..59`) `-5.67% [-10.63%, -0.38%]` (`22/60`) → ext `n=60` (`60..119`) `+5.54% [-3.00%, +7.49%]` (`34/60`) → merged `n=120` **`-1.84% [-4.23%, +3.52%]` (`56/120`)**.
* `gateway_mesh_hol / normal`: init `n=20` (`0..19`) `-9.37% [-13.83%, -0.28%]` (`5/20`) → ext `n=20` (`20..39`) `+1.09% [-9.32%, +6.10%]` (`10/20`) → merged `n=40` **`-5.85% [-10.73%, +2.72%]` (`15/40`)**.

| Scenario / regime | n | `v0158` med | `v0158` vs `base` paired `[95% CI]` (`W/n`) | `v0158` vs `pion` paired `[95% CI]` (`W/n`) | Key paired deltas (`v0158` vs `base`) | Strip Δ vs `base` |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| `gateway_mesh` `normal` | 120 | 141,110.5 | `-1.84% [-4.23%, +3.52%]` (`56/120`) | `-8.05% [-11.10%, -5.54%]` (`35/120`) | `fp99 +5.81%`, `hp99 +1.07%`, `cpu +0.28%` | `+4,096 B` |
| `gateway_mesh` `oversub4c` | 20 | 55,593.3 | `+3.02% [-0.85%, +4.88%]` (`12/20`) | `+16.00% [+5.86%, +25.09%]` (`17/20`) | `fp99 -0.39%`, `hp99 -2.69%`, `cpu -0.41%` | `+4,096 B` |
| `gateway_mesh_hol` `normal` | 40 | 47,040.7 | `-5.85% [-10.73%, +2.72%]` (`15/40`) | `-2.65% [-9.56%, +0.49%]` (`16/40`) | `fp99 -0.45%`, `hp99 +5.65%`, `cpu +0.42%` | `+4,096 B` |
| `gateway_mesh_hol` `oversub4c` | 20 | 16,991.5 | `+1.68% [-0.81%, +4.61%]` (`11/20`) | `+0.08% [-3.17%, +8.26%]` (`10/20`) | `fp99 +1.99%`, `hp99 -5.62%`, `cpu -0.09%` | `+4,096 B` |
| `raft_log` `normal` | 60 | 182,988.0 | `+0.93% [-8.95%, +8.45%]` (`31/60`) | `+4.35% [-8.97%, +9.65%]` (`31/60`) | `p99 -3.01%`, `max -16.10% [-26.96%, -2.88%]`, `cpu -0.68%` | `+0 B` |
| `raft_log` `oversub4c` | 40 | 73,648.6 | `-0.59% [-3.28%, +6.46%]` (`19/40`) | `-16.29% [-18.16%, -10.15%]` (`5/40`) | `p50 -8.98% [-14.05%, -1.10%]`, `p99 +3.29%`, `cpu -1.80%` | `+0 B` |
| `pubsub_mesh` `normal` | 40 | 3,000,095.5 | `-8.64% [-14.31%, +1.19%]` (`15/40`) | `+10.41% [+1.86%, +17.45%]` (`27/40`) | `p99 +2.08%`, `rem_p99 -3.68%`, **`cpu +4.37% [+0.76%, +10.22%]`** | `+0 B` |
| `pubsub_mesh` `oversub4c` | 40 | 1,486,675.6 | `-3.88% [-10.26%, +5.88%]` (`17/40`) | `-1.56% [-12.08%, +2.07%]` (`19/40`) | `p99 +2.08%`, `rem_p99 +3.34%`, `cpu -0.54%` | `+0 B` |
| `kv_cluster` `normal` | 20 | 292,687.6 | `+3.57% [-3.58%, +19.20%]` (`12/20`) | `+29.87% [+18.93%, +48.08%]` (`19/20`) | `p95 -28.42% [-54.95%, -8.45%]`, `p99 -0.58%`, `cpu -2.42%` | `+0 B` |
| `kv_cluster` `oversub4c` | 20 | 165,683.2 | `-1.05% [-5.80%, +8.79%]` (`9/20`) | `+38.26% [+16.21%, +46.43%]` (`19/20`) | `p99 +1.72%`, `cpu +1.46%` | `+0 B` |

**`v0158` vs hand-written `pion` — latency (`P50` / `P95` / `P99`, ms; `fast` requests for `gateway_mesh` / `gateway_mesh_hol`) and total CPU (same rounds, 20k bootstrap 95% CI, seed `20261231`; **bold** = entire 95% CI wholly slower than `pion`):**

| Scenario / regime | n | `P50` `v0158`/`pion` (ms) | `P95` `v0158`/`pion` (ms) | `P99` `v0158`/`pion` (ms) | Total CPU Δ vs `pion` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | 20 | 0.39 / 0.59 | 0.99 / 2.28 | 17.05 / 15.67 | `-28.2%` |
| `kv_cluster` `oversub4c` | 20 | 0.77 / 1.20 | 5.36 / 5.95 | 8.47 / 9.73 | `-25.8%` |
| `pubsub_mesh` `normal` | 40 | **2.24 / 1.70 (`+45.6%`)** | 23.58 / 26.31 | 32.89 / 39.95 | `-24.3%` |
| `pubsub_mesh` `oversub4c` | 40 | **3.42 / 2.32 (`+50.8%`)** | **15.60 / 10.98 (`+44.8%`)** | **23.43 / 18.55 (`+24.9%`)** | `-0.7%` (tied) |
| `raft_log` `normal` | 60 | **0.19 / 0.16 (`+24.7%`)** | **0.33 / 0.27 (`+29.3%`)** | 0.95 / 1.08 | `-25.0%` |
| `raft_log` `oversub4c` | 40 | 0.52 / 0.50 | **3.33 / 2.05 (`+62.3%`)** | **6.28 / 5.21 (`+18.3%`)** | `-13.4%` |
| `gateway_mesh` `normal` | 120 | 0.34 / 0.45 | **2.25 / 1.55 (`+45.5%`)** | **11.62 / 8.86 (`+29.1%`)** | `-6.4%` |
| `gateway_mesh` `oversub4c` | 20 | 1.61 / 1.92 | 6.39 / 6.77 | 8.92 / 9.53 | `-13.1%` |
| `gateway_mesh_hol` `normal` | 40 | 1.69 / 1.62 | 7.33 / 6.88 | 15.09 / 15.17 | `-0.2%` (tied) |
| `gateway_mesh_hol` `oversub4c` | 20 | **6.30 / 5.99 (`+6.0%`)** | 15.97 / 17.45 | 20.18 / 23.12 | `-1.5%` |

Five additional latency metrics outside the columns above also have 95% CIs wholly slower than `pion`: `pubsub_mesh/normal` `remote_p50` (`+33.1%`), `pubsub_mesh/oversub4c` `remote_p50` (`+39.2%`) and `remote_p99` (`+28.8%`), `gateway_mesh/normal` `heavy_p99` (`+10.5%`), and `gateway_mesh_hol/oversub4c` `heavy_p50` (`+7.5%`). Across all `42` tracked latency metrics, `v0158` is **16 wholly slower / 14 wholly faster / 12 tied** vs `pion` (same-round old pin `base`: **15 wholly slower / 9 wholly faster / 18 tied**).

**Rejected Wave 7 candidates (`Q2` / `Q3`):**
* `Q2` `gw_auth_c4` (`gateway_mesh/normal`): init `n=60` vs `pion` `-2.88% [-8.56%, +2.00%]` (`25/60`), ext `n=60` vs `pion` `-5.95% [-8.53%, -1.88%]` (`19/60`), merged `n=120` vs `pion` **`-4.21% [-7.38%, -1.23%]` (`44/120`)** → **FAIL**. (Vs `base` `n=120`: `+2.11% [-1.52%, +8.31%]`, `fp95 -8.73% [-16.60%, -2.48%]`, `fp99 -1.87%`, `hp99 -1.12%`.)
* `Q3` `pubsub_both_try` (`pubsub_mesh`): `normal` `n=40` vs `base` **`del/s -19.66% [-29.78%, -4.80%]` (`10/40`), `cpu +21.50% [+14.86%, +27.05%]`**; `oversub4c` `n=40` vs `base` `del/s +3.70% [-1.36%, +12.96%]` but **`p50 +24.13% [+9.60%, +44.37%]`, `p95 +26.64% [+7.18%, +44.96%]`, `p99 +20.36% [+2.09%, +43.45%]`, `rem_p99 +21.03% [+1.21%, +47.90%]`** → **FAIL**.

## Wave 6 653-row elimination ledger (all `errors=0`, `cpu_before < 10%`)

Archive: [docs/raw/pion_aio_slice8_wave6/](raw/pion_aio_slice8_wave6/) (9 JSONLs + `manifest_w6.json`).
* **`raft_log` core curve (`oversub4c`, `w6b_curve_oversub` `n=10` + `w6b_c12_oversub` `n=10` + `w6b_c12_normal` `n=10`):**
  * `raft_c1` (`1` core): `normal` `-28.71%` paired vs `base` (`0/10`, `-29.78%` vs `pion`); `oversub4c` `+4.70%` vs `base` (`-11.63%` vs `pion`).
  * `raft_c2` (`2` cores): `w6b_curve_oversub` `+8.29%` vs `base` (`-9.21%` vs `pion`); `w6b_c12_normal` (`n=10`) `+13.95% [-5.70%, +21.26%]` vs `base` (`7/10`), later overturned by `w6b_c2_final_normal_20` (`n=20`) `-5.66%` vs `base` (`+2.98%` vs `pion`); `w6b_c2_final_oversub_20` (`n=20`) only `+1.10%` vs `base` (`-16.25%` vs `pion`, `1/20`).
  * `raft_c4` (`4` cores): `w6b_curve_oversub` `-6.72%` vs `base` (`-17.32%` vs `pion`); `w6b_main_oversub_partial33` (`n=6/7`) `-1.24%` vs `base` (`-15.38%` vs `pion`).
  * `raft_c6_diag` (`6` cores): `w6b_curve_oversub` `-8.42%` vs `base` (`-21.78%` vs `pion`).
  * Variants with `#1023` (`869ae6bf`) and/or `ack` tweak showed no consistent gain over `raft_base` (`raft_c2_1023`/`raft_c2_ack_1023` `oversub4c` `-12.28%`/`-12.96%` paired vs `pion`). All eliminated; `raft_log` stays at `cores=min(workers, 3)`.
* **`gateway_mesh / normal` ablations:**
  * `w6a_gw_normal_10` (`n=10`): `gw_client_try` `-3.49%` paired vs `base` (`-10.55%` vs `pion`), `gw_be_1ch` `-6.23%` vs `base` (`-10.15%` vs `pion`), `gw_1023` `+1.07%` vs `base` (`-5.16%` vs `pion`), `gw_auth_c1` `+1.06%` vs `base` (`-4.07%` vs `pion`), `gw_auth_c4` `+2.53%` vs `base` (`-4.40%` vs `pion`; later failed Wave 7 `Q2`).
  * `w6a_gw_winners_20` (`n=20`): `gw_auth_c1` `-7.82%` paired vs `base` (`-6.61%` vs `pion`), `gw_auth_c1_1023` `-14.33%` vs `base` (`-14.67%` vs `pion`).
  * `w6a_c2_final_normal_20` (`n=20`): `gw_auth_c2` `-6.83%` vs `base` (`-5.67%` vs `pion`), `gw_auth_c2_1023` `-1.29%` vs `base` (`-4.99%` vs `pion`), `gw_1023` `+0.77%` vs `base` (`-3.21%` vs `pion`).
  * No variant met the preset gate. `gw_auth_c4` lowered `fp95` vs `base` in all three batches (`-9.8%`, `-4.8%`, `-16.7%`; pooled n=130 `-9.2% [-13.7%, -2.5%]`) with no measured metric wholly worse, so it stays open for a re-test on `v0.15.8`. `#1023` ships through the `v0.15.8` bump; the others are eliminated.
  * Note: the aborted `w6a_hol_normal_20` run (3 rows) is intentionally not archived.

## Daily-host (16-thread Linux reference host) `pubsub_mesh` 20-round latency comparison (PR #14 vs Wave 3 vs `pion`)

Archive: [ab_pubsub_pr14_2027-01-01_pvg2.jsonl](raw/pion_aio_slice8_wave7/ab_pubsub_pr14_2027-01-01_pvg2.jsonl) (160 accepted rows: 40 each of `aio-5cf386fb`, `aio-c869c113`, `pion-d5e2bb32`, and `go` reference) and [ab_pubsub_pr14_2027-01-01_pvg2.rejected.jsonl](raw/pion_aio_slice8_wave7/ab_pubsub_pr14_2027-01-01_pvg2.rejected.jsonl) (24 rejected rows: 6 `oversub4c` rounds). Rejection rule is purely load-based (external CPU `< 20%` before start and across the full round, `< 35%` per single run; no outcome filtering).

| Regime | Variant | n | `del/s` med | `p50` / `p95` / `p99` (ms) | `rem p50` / `rem p99` (ms) | CPU s | RSS MiB | Paired vs Wave 3 (`aio-5cf386fb`) | Paired vs `pion-d5e2bb32` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `normal` | `aio-5cf386fb` (Wave 3) | 20 | 2,660,144.3 | 3.51 / 19.86 / 27.52 | 4.99 / 27.73 | 1.094 | 26.94 | — | — |
| `normal` | `aio-c869c113` (PR #14) | 20 | 2,710,621.9 | 2.80 / 12.52 / 17.29 | 3.39 / 18.29 | 1.102 | 24.14 | `del/s -4.26%`, `p50 -22.48%`, **`p99 -36.34%`**, `rem_p99 -37.03%` | `del/s +22.75%`, **`p50 +81.89%`, `p99 +43.66%`**, `rem_p99 +44.64%` |
| `normal` | `pion-d5e2bb32` | 20 | 2,240,988.9 | 1.40 / 7.84 / 13.44 | 1.59 / 14.01 | 1.559 | 10.77 | — | — |
| `oversub4c` | `aio-5cf386fb` (Wave 3) | 20 | 1,185,046.0 | 5.31 / 24.30 / 32.79 | 7.05 / 34.00 | 0.731 | 27.18 | — | — |
| `oversub4c` | `aio-c869c113` (PR #14) | 20 | 1,246,645.6 | 4.76 / 20.20 / 28.55 | 6.18 / 30.13 | 0.739 | 27.98 | `del/s +3.36%`, `p50 -11.27%`, **`p99 -14.73%`**, `rem_p99 -13.52%` | `del/s +5.45%`, **`p50 +68.42%`, `p99 +57.82%`**, `rem_p99 +53.69%` |
| `oversub4c` | `pion-d5e2bb32` | 20 | 1,138,779.8 | 2.75 / 11.87 / 17.35 | 3.88 / 18.76 | 0.775 | 14.29 | — | — |

PR #14 (`pubsub_peer_try`) substantially lowers `pubsub_mesh` tail latency vs Wave 3 (`p99 -36.34%` / `-14.73%`), yet remains materially slower in latency than hand-written `pion` (`p50 +81.89%` / `+68.42%`, `p99 +43.66%` / `+57.82%`).

## PR #15 binaries, sizes, SHA-256 & section parity (`pionc 0.4.2` `052cf6d5` + `aio v0.15.8` `c9de3003`)

Full gate log: [verify_pr15.log](raw/pion_aio_slice8_wave7/verify_pr15.log) (`build_pion_aio.sh`, `pionc test --locked --only-pkg --json` `raft_log` 2/2 & `kv_cluster` 3/3, `verify.py --runtimes pion,pion_aio`, `bench_slice8.py` rev-pair guard + historical archives, and `10/10` `scripts/run_one.py <sc> pion_aio 4 --quick --audit-nodes`).

| Package | Wave 7 `v0158` built / stripped (B) | PR #15 built / stripped (B) | Δ vs Wave 7 `v0158` | PR #15 unstripped SHA-256 | PR #15 stripped SHA-256 | Section parity vs Wave 7 `v0158` |
| --- | ---: | ---: | ---: | --- | --- | --- |
| `kv_cluster` | 287,968 / 251,008 | 287,944 / **251,136** | `-24` / `+128 B` | `8bd17fcbf138a876e13c20184969b3b8af8634367090ade9ea809f0daad4e55d` | `360885c272b20ced4b93b643f3957c760e8b7589a9ac9b80a64f4146faabc713` | Changed (P2-1 `shutdown_shards_bounded` + git prov note) |
| `pubsub_mesh` | 283,368 / 246,816 | 283,496 / **246,944** | `+128` / `+128 B` | `68ecc55d0f190c2b029c0e0af48f9b4e19264afbbe1a7e71d483ed5144963dd2` | `70a6081c83b4b0d14c91838ef8201989af176272ea6774b57dcf702041354747` | **6/6 code/data sections byte-identical** (`.text`/`.rodata`/`.data`/`.data.rel.ro`/`.eh_frame`/`.eh_frame_hdr`) |
| `raft_log` | 287,072 / 250,936 | 287,208 / **251,072** | `+136` / `+136 B` | `4b345e0124b716f16b122e47aaab6f2250a255228e87310a3a23f4bc311dfb83` | `e2fa5b4ca98db4aac28e97263d695c6de0396490352447b8f6cfad7873bb6e72` | **6/6 code/data sections byte-identical** |
| `gateway_mesh` | 321,904 / 279,920 | 322,040 / **280,056** | `+136` / `+136 B` | `2ca2cd5aa8aa7ad3111e2d26f27ce3195202a4f69734530f8efa15948cf61e08` | `717584a42ad7c949de60c96169e978f05b0b5e17d8869c60e71907544151701e` | **6/6 code/data sections byte-identical** |

The `+128 B` / `+136 B` difference on unchanged `pubsub_mesh`/`raft_log`/`gateway_mesh` is **solely** the embedded `pion-prov-v1` provenance record: Wave 7 built from a `.git`-less copy (`root.source: {"kind":"local"}`), whereas PR #15 built inside a git worktree (`root.source: {"kind":"git","url":"https://github.com/AFK-surf/netbench.git","rev":"4753e1996553eadc662760eaf15f7fe641f3cdb5","subdir":"impl/pion_aio/..."}`). All code/data sections, `layer1_sha256`, and package `tree_sha256` match Wave 7 `v0158` identically, and rebuilding the `.git`-less Wave 7 `pubsub_mesh` directory reproduces `6f795ed3...` / `c5b57ffe...` byte-for-byte.

`verify_pr15.log` prints `raw_len: 0` because that check asked `objcopy -O binary` for `.note.pion.prov`. The section is named `.pion.prov` and is not loaded, so the tool silently wrote an empty file and the `layer1_sha256` / `tree_sha256` assertions never ran. Reading the `.pion.prov` sections directly (`1,268 -> 1,401`, `1,265 -> 1,395`, `1,513 -> 1,647 B`) shows that only the root package's `source` differs; all other fields are equal. The binaries were built before this tree was committed, so the recorded `rev` is the parent `4753e199`; rebuilding the merged commit gives different SHA-256s.

---

# Wave 5 (`pionc 0.4.2` + `aio` `b344d375` closure fixes + `pubsub_peer_try` — quiet 920-run AB/BA)

**2026-12-31 · `pion-native` `b344d3751f278a3714c8cdda4a95ba3de398b272` (`AFK-surf/pion-native#1023` subsequently merged and bumped via `aio v0.15.8` `c9de3003` in Wave 7 / PR #15 above) · `pionc 0.4.2` (`052cf6d59dfa2d7e75afd29a7776168c477fe9b7`, `compiler_id=v1:7fb4c433f6ce3c077ebd50c8121ab7f2386ca68acb1b0ce77e6cfdd3913998cc:df1d1edb8360bff9f8d5d16de21612ecd592ecb061ce1dbc31e66c4e334d00bb`, `qbe_src_id=deba96224e0f0ba0a12b4eda81f8d17a0973772969f15a5c87644d7f8d5bb4bd`) · Linux x86_64.**

> **Status: PR #14 Wave 5 quiet 920-run (460-pair) AB/BA evaluation (`cpu_before_pct` `0.00%..9.82%`, median `0.25%`, `920/920 < 10.0%`; `cpu_during_pct` `12.28%..82.32%`, median `26.99%`; `cpu_after_pct` `0.00%..97.84%`, median `0.31%`, with `18/920` post-run spikes `>= 20%` retained unaltered).**
>
> **Important calibration note:** `>= -5%` is a **self-set** non-inferiority bar used to classify cells. **This bar covers throughput only.**
> * **`达标`** (pass): 95% bootstrap CI lower bound `>= -5%` — **`7/10`** cells (`kv_cluster` normal/oversub4c, `pubsub_mesh` normal/oversub4c, `gateway_mesh` oversub4c, `gateway_mesh_hol` normal/oversub4c).
> * **`未定`** (inconclusive): paired-median point estimate `>= -5%` but 95% CI lower bound `< -5%` — **`2/10`** cells (`raft_log` normal `-3.40% [-7.81%, +3.54%]`, `gateway_mesh` normal `-3.45% [-6.29%, -0.30%]`). Note that `gateway_mesh` `normal`'s entire 95% CI lies below `0`, so it is **statistically slower than `pion`**; `未定` means only that the `-5%` bar itself is unresolved.
> * **`未达标`** (miss): paired-median point estimate `< -5%` — **`1/10`** cell (`raft_log` oversub4c `-15.66% [-20.42%, -13.40%]`, `3/40` wins).
>
> **Latency metrics where `pion_aio` is statistically slower than `pion`** (11 of the 70 latency metrics in the archive; 19 are statistically faster; paired 95% CI, `iters=20000`, `seed=20261231`, computed by `analyze_w5c.py c3`):
> * `pubsub_mesh` `oversub4c`: P50 `+32.36% [+21.38%, +56.15%]` (`3.66` vs `2.60 ms`), remote P50 `+18.86% [+6.77%, +36.80%]` (`4.71` vs `3.78 ms`).
> * `gateway_mesh` `normal`: fast P95 `+37.65% [+23.52%, +47.14%]` (`2.05` vs `1.51 ms`), fast P99 `+40.94% [+13.54%, +53.39%]` (`11.21` vs `8.25 ms`).
> * `gateway_mesh_hol` `oversub4c`: fast P50 `+3.80% [+0.15%, +6.20%]` (`6.50` vs `6.33 ms`), heavy P50 `+8.77% [+4.93%, +10.98%]` (`12.63` vs `11.75 ms`).
> * `raft_log` `normal`: P50 `+9.31% [+5.75%, +18.98%]` (`0.19` vs `0.17 ms`), P95 `+23.98% [+13.13%, +30.08%]` (`0.32` vs `0.27 ms`).
> * `raft_log` `oversub4c`: P95 `+68.42% [+50.78%, +103.22%]` (`3.24` vs `1.83 ms`), P99 `+25.89% [+16.76%, +32.59%]` (`6.12` vs `4.84 ms`), mean `+21.34% [+16.26%, +25.41%]` (`0.84` vs `0.70 ms`).
>
> All 920 rows match the exact R2 binary SHA-256s recorded in [build_manifest.json](raw/pion_aio_slice8_wave5/build_manifest.json) (after PR #14 R2 rebuilt `kv_cluster` and `raft_log`, `kv_cluster` 120 runs and `raft_log` 260 runs were re-run against the exact R2 binaries and merged into the archive so every `(variant, app)` pair has a single SHA-256). No unproven runtime ceilings are claimed.

## What changed

* **`impl/pion_aio/wire/src/rpc.pion`**: added `Pool::force_close(p, io, lane)` to close the link socket and wake all pending callers under lock during bounded shutdown.
* **`impl/pion_aio/kv_cluster/src/main.pion` & `src/shutdown_test.pion`**:
  * Extracted `send_q_shard(io, pi, oi, di)` and added `shutdown_shards_bounded(io, pools, timeout_ms)` (`client()` passes `2000L`) using `clock_monotonic_us()` for an absolute deadline.
  * Starts the deadline timer first and returns immediately if `io.start(tg, ...)` returns `Err(_)`; treats every non-`Canceled` `match sleep_res` branch as expired and calls `force_close` on unfinished shards; falls back sequentially on the caller fiber for any shard whose `io.start(wg, ...)` returns `Err(_)`.
  * Added 2 `test "..." (w : World)` unit tests (`shutdown_test.pion`) verifying low-task caller fallback (`tasks=7` healthy -> `true`, `q==3`; `tasks=8` silent shard -> `false`, `q==3`, timer-bounded) and immediate `false` on timer start failure (`tasks=6`, `q==0`).
* **`impl/pion_aio/pubsub_mesh/src/main.pion` (`pubsub_peer_try`)**:
  * Parameterized `drain_chan_loop(..., use_try : Bool)`; `peer_writer_loop` (single-writer per peer connection) uses `o.flush_try(io, c)` while `sub_writer_loop` stays on `o.flush(io, c)`. Strict V9 per-`PUB` `PUBOK` flushing is unchanged; stripped binary delta is `+0 B`.
* **`impl/pion_aio/raft_log/src/main.pion` & `src/frame_queue_test.pion`**:
  * Extracted `drain_frame_batch(c, fid, emit : (Bytes, Int, Int) -> Unit) -> Bool` keeping the strict **64 complete frames per batch** cap (`while taken < 64`) and releasing single oversized chunks (`|| last.buf.buf.length() > 65536`) back to `16 KiB` when idle.
  * Added `frame_queue_test.pion` (2 `test` blocks covering 129×9000 B `64/64/1` dequeue with 19-chunk compaction, empty reuse, oversized chunk release, and byte-exact mixed `small + big` verification).
  * Inventory of the 7 `*_fast` helper functions retained in `raft_log/src/main.pion`: `find_sp_fast`, `parse_i64_fast`, `out_str_fast`, `out_byte_fast`, `out_int_fast`, `out_hex_fast`, and `out_bytes_fast`.
* **`impl/pion_aio/bench_slice8.py` & `impl/pion_aio/verify.py`**:
  * `bench_slice8.py`: tracks `hist_backend_modes[(var, bin_app)]` so `gateway_mesh_hol` shares backend-mode checks with `gateway_mesh`.
  * `verify.py`: `select.select` shared `< 1.0s` deadline in `verify_quorum()` (normal 3-B & 1-lane silent-shard `502` test); exact `9000 B` payloads at frames 1 & 65 in `verify_raft_adversarial()`; `.min(8192)` check in both `drain_frame_batch` and `follower_writer` with `fw_nc.count("drain_frame_batch(") == 1`; whole-group `gateway_mesh_hol` negative cases in `verify_bench_slice8_backend_mode_guard()`; `_resolve_pionc()` + `verify_pion_unit_tests()` running `pionc test --locked --only-pkg --json` for both `raft_log` and `kv_cluster` and asserting all 4 expected test names pass.

## Elimination & ablation ledger (Wave 5 Stages A / B / C-1)

| Experiment | Comparison (paired, 20k bootstrap) | Throughput med-ratio / paired-med `[95% CI]` (`W/n`) | Latency / syscall evidence | Decision |
| --- | --- | ---: | --- | --- |
| Stage A `raft_lane_batch` (`n=20`) | `raft_log` `normal` vs `pion` | `-26.23%` / `-28.85% [-31.63%, -18.72%]` (`0/20`) | `p50 +49.01%`, `p99 +223.34%`; `futex 9,382` vs `243`, `io_uring_enter 17,026` vs `5,606` (vs `raft_b344_c3`) | **Eliminated** (not merged) |
| Stage A `raft_lane_batch` (`n=20`) | `raft_log` `oversub4c` vs `pion` | `-17.70%` / `-16.94% [-22.21%, -9.53%]` (`1/20`) | `p99 +15.46%`; vs `raft_b344_c3` paired `-7.66%` (`8/20`), `cpu_s +12.98%` | **Eliminated** (not merged) |
| Stage B-1 `gw_auth_be_try` (`n=20`) | `gateway_mesh` `normal` vs `gw_base` | `-8.36%` / `-5.82% [-8.37%, -1.01%]` (`5/20`) | `auth` `io_uring_enter 29,697 -> 3,010` (`sendto 32,000`), `backend0` `8,348 -> 2,081` (`sendto 15,786`), yet `normal` 95% CI vs `gw_base` lies strictly below `0` (and `-12.58%` vs `pion`) | **Eliminated** (not merged) |
| Stage B-2 `pubsub_peer_try` (`n=20`) | `pubsub_mesh` `oversub4c` vs `pubsub_base` | `-1.49%` / `-7.62% [-21.38%, +10.42%]` (`7/20`) | `p50 -19.14% [-37.51%, -8.35%]`, `p99 -37.89% [-54.64%, -15.48%]`, `remote_p99 -36.77% [-54.29%, -13.04%]`, `RSS -3.00% [-11.72%, -0.10%]`, `cpu_s +11.09% [-2.32%, +16.71%]` vs `base` (still `-2.97% [-6.34%, +5.53%]` vs `pion`); throughput CI straddles `0` (unlike B-1) | **Kept** (`+0 B`) for `oversub4c` tail gain vs `base` |
| Stage C-1 `pubsub_peer_try` (`n=14/20`, stopped by the high-load rule) | `pubsub_mesh` `normal` vs `pubsub_base` | `+10.54%` / `-7.04% [-34.48%, +23.67%]` (`7/14`) | vs `base`: `p99 -3.76% [-26.09%, +33.15%]`, `remote_p99 -3.68% [-22.30%, +33.45%]`, `cpu_s +3.16% [-7.52%, +35.02%]` (no measurable difference; throughput CI straddles `0`). The unchanged base already shows `p99 -35.89% [-42.92%, -16.04%]`, `remote_p99 -36.09% [-43.03%, -15.80%]`, `cpu_s -23.48% [-35.14%, -16.39%]` vs `pion`. | **Kept** manually for the Stage B-2 `oversub4c` tail gain; misses the preset `>= -5%` throughput rule vs `base` |

## Final 920-run (460-pair) AB/BA table (`pion_aio` vs `pion`, `pionc 0.4.2`, `workers=4`)

**Raw archive (sanitized, PII/path-scanned):**
* [w5c_final_920.jsonl](raw/pion_aio_slice8_wave5/w5c_final_920.jsonl) (920 rows, SHA-256 `8c6657c372e6513bb1410550b0c17d6c9f2e0bbc5d90f1d99f0a0c9a4619ec22`) — 2-variant AB/BA 460-pair format validated by `python3 docs/raw/pion_aio_slice8_wave5/analyze_w5c.py c3 docs/raw/pion_aio_slice8_wave5/w5c_final_920.jsonl` (bootstrap `iters=20000`, `seed=20261231`), not the 4-variant 8-round Williams schema checked by `impl/pion_aio/bench_slice8.py`.
* [build_manifest.json](raw/pion_aio_slice8_wave5/build_manifest.json) (includes `netbench_rev`, `cpu_model`, `nproc`, `kernel`, `gcc_version`, `ld_version`, and `rusage_wrap_sha256`).
* Runner, analyzer, verification log, and pre-R2 replaced rows: [bench_w5c_final.py](raw/pion_aio_slice8_wave5/bench_w5c_final.py), [analyze_w5c.py](raw/pion_aio_slice8_wave5/analyze_w5c.py), [verify_r2.log](raw/pion_aio_slice8_wave5/verify_r2.log) (`pionc test --locked --only-pkg --json`, full `verify.py --runtimes pion,pion_aio`, and `10/10 --quick --audit-nodes`), [pre_r2_replaced_380.jsonl](raw/pion_aio_slice8_wave5/pre_r2_replaced_380.jsonl) (380 pre-R2 `kv_cluster` + `raft_log` rows replaced during SHA alignment).
* Exploration & diagnostic archives: [step1_raft_20.jsonl](raw/pion_aio_slice8_wave5/step1_raft_20.jsonl), [step2_pubsub_40.jsonl](raw/pion_aio_slice8_wave5/step2_pubsub_40.jsonl), [step2_gateway_40.jsonl](raw/pion_aio_slice8_wave5/step2_gateway_40.jsonl), [step1_strace.json](raw/pion_aio_slice8_wave5/step1_strace.json), [step2_diag.json](raw/pion_aio_slice8_wave5/step2_diag.json), [stage_a_build_manifest.json](raw/pion_aio_slice8_wave5/stage_a_build_manifest.json), [w5b_b1_gateway.jsonl](raw/pion_aio_slice8_wave5/w5b_b1_gateway.jsonl), [w5b_b2_pubsub.jsonl](raw/pion_aio_slice8_wave5/w5b_b2_pubsub.jsonl), [w5b_strace.json](raw/pion_aio_slice8_wave5/w5b_strace.json), [stage_b_build_manifest.json](raw/pion_aio_slice8_wave5/stage_b_build_manifest.json), [w5c_pubsub_normal_partial14.jsonl](raw/pion_aio_slice8_wave5/w5c_pubsub_normal_partial14.jsonl).

Checks on `w5c_final_920.jsonl`: `rows=920/920`, `errors=0`, `bad_exit=0`, `xor_bad=0`, `raft_bad=0`, `aio_nodes=1620`, `bad_fds=0`, `cpu_before_pct=0.00%..9.82% (med 0.25%)`, `cpu_after_pct=0.00%..97.84% (med 0.31%, 18/920 >= 20%)`, 8/8 `(variant, app)` single-SHA matches against `build_manifest.json`.

| Scenario / regime | n | `pion_aio` med `[min..max]` | `pion` med `[min..max]` | med-ratio | paired-med `[95% CI]` | Wins | P50 / P99 (`aio` vs `pion`, ms) | CPU s (`aio` vs `pion`) | RSS MiB (`aio` vs `pion`) | Stripped KB (`aio` vs `pion`) | Gate (`-5%`) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `kv_cluster` `normal` | 30/30 | 296,477.8 `[215.3k..361.6k]` | 224,368.8 `[177.2k..325.3k]` | +32.14% | +37.24% `[+25.82%, +44.62%]` | `29/30` | 0.37/16.18 vs 0.59/16.49 | 1.501 vs 2.010 | 16.11 vs 8.01 | 245.12 vs 67.92 | 达标 |
| `kv_cluster` `oversub4c` | 30/30 | 172,404.5 `[140.1k..212.5k]` | 135,481.3 `[90.3k..152.7k]` | +27.25% | +26.30% `[+22.83%, +32.08%]` | `30/30` | 0.76/8.33 vs 1.23/8.54 | 1.187 vs 1.518 | 17.52 vs 9.46 | 245.12 vs 67.92 | 达标 |
| `pubsub_mesh` `normal` | 40/40 | 2,951,827.6 `[1.82M..4.82M]` | 2,795,092.4 `[1.42M..3.27M]` | +5.61% | +5.41% `[-2.30%, +18.12%]` | `23/40` | 3.41/33.95 vs 2.87/40.22 (`rem`) | 0.876 vs 1.094 | 25.98 vs 19.68 | 241.03 vs 63.95 | 达标 |
| `pubsub_mesh` `oversub4c` | 50/50 | 1,664,458.0 `[1.06M..2.23M]` | 1,557,484.8 `[535.8k..1.99M]` | +6.87% | +7.66% `[-2.56%, +14.19%]` | `29/50` | 4.71/22.90 vs 3.78/24.57 (`rem`) | 0.551 vs 0.573 | 28.91 vs 17.38 | 241.03 vs 63.95 | 达标 |
| `raft_log` `normal` | 90/90 | 183,786.2 `[116.3k..267.4k]` | 197,242.6 `[124.7k..257.5k]` | -6.82% | -3.40% `[-7.81%, +3.54%]` | `41/90` | 0.19/0.77 vs 0.17/1.07 | 1.194 vs 1.509 | 30.14 vs 29.97 | 245.05 vs 63.94 | 未定 |
| `raft_log` `oversub4c` | 40/40 | 73,569.5 `[37.9k..84.8k]` | 88,922.2 `[66.2k..106.1k]` | -17.27% | -15.66% `[-20.42%, -13.40%]` | `3/40` | 0.52/6.12 vs 0.50/4.84 | 0.945 vs 1.090 | 30.38 vs 27.46 | 245.05 vs 63.94 | 未达标 |
| `gateway_mesh` `normal` | 60/60 | 151,496.8 `[100.5k..185.7k]` | 154,143.0 `[98.1k..210.8k]` | -1.72% | -3.45% `[-6.29%, -0.30%]` | `22/60` | 0.34/11.21 (`H:13.32`) vs 0.45/8.25 (`H:10.97`) | 1.529 vs 1.663 | 12.66 vs 6.68 | 269.36 vs 88.26 | 未定 |
| `gateway_mesh` `oversub4c` | 40/40 | 54,648.6 `[20.5k..62.9k]` | 49,751.1 `[13.1k..62.5k]` | +9.84% | +9.19% `[+5.05%, +12.89%]` | `33/40` | 1.58/9.05 (`H:9.62`) vs 1.87/9.46 (`H:9.81`) | 1.097 vs 1.252 | 13.48 vs 7.78 | 269.36 vs 88.26 | 达标 |
| `gateway_mesh_hol` `normal` | 40/40 | 47,385.8 `[37.2k..53.9k]` | 48,227.9 `[29.3k..54.2k]` | -1.75% | +0.24% `[-4.33%, +4.32%]` | `21/40` | 1.65/13.28 (`H:15.74`) vs 1.68/15.53 (`H:18.93`) | 1.155 vs 1.164 | 12.59 vs 6.64 | 269.36 vs 88.26 | 达标 |
| `gateway_mesh_hol` `oversub4c` | 40/40 | 16,045.3 `[7.9k..17.6k]` | 16,294.5 `[10.8k..17.8k]` | -1.53% | -0.98% `[-3.54%, +0.77%]` | `16/40` | 6.50/22.81 (`H:34.23`) vs 6.33/24.39 (`H:35.91`) | 1.021 vs 1.043 | 13.41 vs 7.78 | 269.36 vs 88.26 | 达标 |

Median `vcsw` / `ivcsw` (`pion_aio` vs `pion`): `kv_cluster/normal` `28,266 / 62` vs `58,404 / 93`; `kv_cluster/oversub4c` `17,842 / 5,435` vs `44,184 / 28,830`; `pubsub_mesh/normal` `7,949 / 2,910` vs `6,364 / 4,666`; `pubsub_mesh/oversub4c` `6,409 / 2,862` vs `4,048 / 1,178`; `raft_log/normal` `13,848 / 28` vs `46,956 / 56`; `raft_log/oversub4c` `14,977 / 4,545` vs `42,141 / 21,214`; `gateway_mesh/normal` `31,654 / 320` vs `39,616 / 486`; `gateway_mesh/oversub4c` `21,554 / 6,054` vs `34,960 / 13,586`; `gateway_mesh_hol/normal` `8,564 / 207` vs `9,780 / 243`; `gateway_mesh_hol/oversub4c` `7,226 / 1,864` vs `7,030 / 1,892`.

Pre-R2 rows replaced for SHA alignment ([pre_r2_replaced_380.jsonl](raw/pion_aio_slice8_wave5/pre_r2_replaced_380.jsonl), 380 rows, same verdicts):

| Replaced cell (pre-R2) | n | `pion_aio` med | `pion` med | med-ratio | paired-med `[95% CI]` | Wins | Pre-R2 `pion_aio` SHA prefix |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `kv_cluster` `normal` | 30 | 294,586.9 | 230,073.5 | +28.04% | +30.74% `[+27.20%, +39.03%]` | `27/30` | `af5c8f4acbee` |
| `kv_cluster` `oversub4c` | 30 | 166,660.3 | 136,063.0 | +22.49% | +20.20% `[+17.18%, +28.53%]` | `30/30` | `af5c8f4acbee` |
| `raft_log` `normal` | 90 | 196,986.8 | 194,597.3 | +1.23% | -2.29% `[-6.19%, +4.80%]` | `43/90` | `628d0d2fe8f5` |
| `raft_log` `oversub4c` | 40 | 72,906.1 | 88,412.0 | -17.54% | -16.77% `[-21.05%, -14.85%]` | `1/40` | `628d0d2fe8f5` |

## Code size, binaries & SHA-256 (`pionc 0.4.2` `052cf6d5` + `aio b344d375`, R2 rebuild)

| Variant / Package | built / stripped (B) | Size note vs R1 / `main` (`5cf386fb`) | Unstripped SHA-256 | Stripped SHA-256 |
| --- | ---: | --- | --- | --- |
| `pion_aio` `kv_cluster` | 287,968 / **251,008** | `+0 B` stripped vs R1; vs `main` (`5cf386fb`): `+4,736 B` unstripped (`283,232 -> 287,968`), `+4,096 B` stripped (`246,912 -> 251,008`, `+1.66%`) | `3944260b2ef195e819a077111e7127a024dcb1b59d726058ccf82af111b83e6c` | `9e61ed0cbef3675f611ba91b35e9ff64785aac71e9ad54f57830c7a5b2770ca2` |
| `pion_aio` `pubsub_mesh` | 283,368 / **246,816** | Byte-identical to R1 (`+0 B` vs base) | `d660c1baf7093369f7820276a040fb8bda54dac57fa5823d69eb7a2bc4f5979b` | `719f9fda84044afac63838473187b48e2ac83bcb34171bbb7ce3890300107f36` |
| `pion_aio` `raft_log` | 287,072 / **250,936** | `+0 B` stripped (deterministic rebuild across 4 builds after R2 test edit) | `238b72fd1fa12bff2dceffa5c50bdb7a7b23121dde385175d0b271efa3053a6d` | `7173e4740f278af8ef7cf3fe9567f649759ed3ca13292a2503a9d6fd325f6626` |
| `pion_aio` `gateway_mesh` | 317,808 / **275,824** | Byte-identical to R1 | `d5e1b22af162e8b630daacdbac3098a53b9445c3917edf7220ee6cd97a4350ac` | `0c2146abf0e7d8b82f5c54ec00203c15137ef4cfbc8bcf8524c67c3030d81491` |
| `pion` `kv_cluster` | 82,408 / **69,552** | Byte-identical to R1 | `8d89e4170ae040e933668fb57b010ff5dfff2956b2c45c1643e859496e1b031d` | `447d464902c1555b87c0c44a4dce84215cfa14d7e8cde38119de901057c6bc70` |
| `pion` `pubsub_mesh` | 77,440 / **65,480** | Byte-identical to R1 | `e941520a64241e00457f314e05686b3b07e5a728d04e2f5b2ad33d3872ad50e0` | `5f807adb24316291b3cc4d472ebd06138b4dd4df22b3e5469a5397870b0894b6` |
| `pion` `raft_log` | 77,904 / **65,472** | Byte-identical to R1 | `93f24f17094d67a905e7b63dcec182fee6c23a95a212e76215b59447a4b82fdc` | `6dbf1b936911a080b4dddf0a912a6883b3cec1705d1e88d7593a78b6bdc358ff` |
| `pion` `gateway_mesh` | 107,080 / **90,376** | Byte-identical to R1 | `4f65d3b8555d7d59dd09fb447d40cfb58bc6d3672a4edd4d0d212a68a997c068` | `3d2be8dc0c63338f7657ec2b0870ce780ba0071b07b19a47465e1a568d4e51ca` |

Note: Stage B-2 and C-1 tested `pubsub_peer_try` binary `06b98dc9223c31cd935606a5e77a0c964213ad592694e17d24ab6ea76d8d1b4b` (`stripped 246,816 B`), whereas the final 920-run archive tested `d660c1baf7093369f7820276a040fb8bda54dac57fa5823d69eb7a2bc4f5979b` (which also carries `wire::Pool::force_close`, same stripped size `246,816 B`, `+0 B`).

---

# Wave 3 (`aio` `b344d375` / `#1009` v3 + `kv_cluster` lanes + `raft_log` C3/F2 64-frame chunked queue — quiet 320-run Williams A/B)

**2026-12-31 · `pion-native` `b344d3751f278a3714c8cdda4a95ba3de398b272` (includes `#968`, `#992`, `#977`, `aio-v0.15.7`, and `#1009` v3) · Pion `0.3.3` (`4c83b2b7a2d3cbca29de5e73acd630a435b48377`, GCC 14.2.0 / GNU ld 2.44) · Go `1.24.4` · AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122+deb13-amd64.**

> **Status: PR #13 quiet 320-run evaluation (`cpu_before` `0.00%..9.73%`, median `0.56%`, `320/320 < 10.0%`).** Primary criterion `median_r(aio_new_r / pion_r - 1) >= -5%` passes **`8/10`** cells by paired same-round median (**`7/10`** by ratio-of-medians), beats `go` (`go1.24.4`) **`10/10`** (`+8.1%` to `+125.2%`), and beats `pion_aio_base` (`2c446ac5`) in **`5/10`** cells (with major gains on `kv_cluster/oversub4c +29.8% / +32.9%` `8/8`, `pubsub_mesh/oversub4c +35.4% / +36.5%` `5/8`, and `raft_log/normal +9.4% / +10.8%` `7/8`). Two cells remain below `-5%` on paired median and are queued for Wave 4: `raft_log/oversub4c` (`-25.7% / -31.0%`, `0/8`, despite lower CPU and 60% fewer `vcsw` / 77% fewer `ivcsw` than `pion`) and `gateway_mesh/normal` (`-13.2% / -9.8%`, `2/8`; source unchanged vs `2c446ac5`).

## What changed

* **Bumped `aio` pin** in `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` from `2c446ac5fa198d68ade2ddc1208d700e8de49dc1` to **`b344d3751f278a3714c8cdda4a95ba3de398b272`**.
* **`impl/pion_aio/kv_cluster/src/main.pion`**: switched `coord` and `shard*` to `share_port=true` multi-lane (`cores=<workers> lanes=<workers>`, `io_uring_fds == workers`).
* **`impl/pion_aio/raft_log/src/main.pion`**:
  * `leader` runs `cores=min(workers, 3)` (no `lanes=`); `follower*` stay `cores=1`.
  * `f2` hot-loop optimizations + chunked `FrameChunk` outbound queue (`f_q` / `f_qhead` / `f_frames`) with overflow-safe 64 KiB chunking, strict **64 complete frames per batch** cap (`while taken < 64`) in `follower_writer` matching Go and hand-written Pion, and steady-state zero-alloc reuse of the final chunk.
  * Strict canonical decimal `idx_canon` guard in `run_follower` so leading zeros (`001`) and tab-padded indices (`\t2`, `3\t`) compute canonical CRC32 and ACK output.
* **`scripts/run_one.py`, `impl/pion_aio/verify.py`, & `impl/pion_aio/bench_slice8.py`**:
  * `scripts/run_one.py`: allows `shard`/`coord` `lanes=`; allows `leader` `cores in (min(workers, 3), workers)` for legacy `2c446ac5` baseline compatibility.
  * `impl/pion_aio/verify.py`: regex static guard verifying `follower_writer` retains `while taken < 64` + `taken = taken + 1` with no `.min(8192)` truncation; 129-frame backlog test with paused `follower1` asserting exact `AE 1 <i> <i-1> <i-1> <op>` on both followers and strict `QUIT`/`BYE` exit; deterministic 1-lane `kv_cluster` PUT-EOF & `/shutdown` `502` test (no `BYE`, immediate port rebind) with 4-lane `verify_quorum` scoped to `success`/`wrong ACK`; `select`-based `verify_rpc`; non-canonical AE follower regression test; banner matrix `20 ok / 25 bad` (incl. `workers=2/3`).
  * `impl/pion_aio/bench_slice8.py`: explicit 40-hex `KNOWN_AIO_REV_PAIRS` whitelist checked pre-run and offline; universal `lanes=<N> -> io_uring_fds == N` check plus per-rev role checks for `9728de52`, `5299ae32`, `2c446ac5`, and `b344d375`; `--max-cpu-before` (default `15.0`, exclusive with subcommands) and `--validate` alias; default `--max-busy 10.0`; `busy_pct` validates `0 <= di <= dt` (`None` otherwise), `wait_cpu_gate` compares `round(b, 4) < max_busy`, bounded `cpu_after_pct` retry, and optional `cpu_during_pct` omitted when invalid.

**Raw data (single host, zero cross-host mixing):**
* Experiment (320 runs, 10/10 2-cycle Williams 8-round A/B, SHA-256 `b9941b132b7e4b58253707a02741b89c90207740b70fef2629a2f53fc9f1e714`): [ab_8r_balanced.jsonl](raw/pion_aio_slice8_wave3/ab_8r_balanced.jsonl)

## Balanced 10/10 2-cycle Williams 8-round A/B (320 runs)

Verification:
* `python3 impl/pion_aio/bench_slice8.py --validate docs/raw/pion_aio_slice8_wave3/ab_8r_balanced.jsonl --max-cpu-before 10` — `VALIDATION PASS: ab_8r_balanced rows=320 cells=10/10 Williams(full-cell started_utc verified, pos=2/2/2/2, pair=4:4)`, `AIO_NODES_VERIFIED=576`, `errors=0`, `CPU_BEFORE=0.00%..9.73% (med 0.56%)`, `CPU_AFTER=0.00%..51.84% (med 0.62%)`, `CPU_DURING=11.69%..43.73% (med 28.00%)`. Nine runs ended with `cpu_after_pct >= 20%` (retained unaltered).
* Historical archive regression check: Wave 2 `docs/raw/pion_aio_slice8_wave2/ab_8r_balanced.jsonl` passes with `--max-cpu-before 30`; Wave 1 `docs/raw/pion_aio_slice8_balanced/ab_8r_balanced.jsonl` passes with `--max-cpu-before 30`.

| Scenario / regime | Variant | Throughput med `[min..max]` | `new` vs ref med-ratio / paired-med (`W/8`) | P50 / P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw | Stripped KB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | `pion_aio_base` | 280,358.2 `[260.7k..317.2k]` | +5.7% / +7.8% (`5/8`) | 0.33 / 15.54 | 1.886 (`0.418/1.452`) | 15.69 | 41,126 / 88 | 238.75 |
| `kv_cluster` `normal` | `pion_aio_new` | 296,463.0 `[197.0k..343.5k]` | — | 0.42 / 14.98 | 1.495 (`0.314/1.221`) | 15.98 | 26,212 / 76 | 247.01 |
| `kv_cluster` `normal` | `pion` | 211,523.2 `[196.8k..244.4k]` | +40.2% / +37.1% (`7/8`) | 0.60 / 17.84 | 2.112 (`0.343/1.767`) | 8.35 | 60,257 / 148 | 65.50 |
| `kv_cluster` `normal` | `go` | 207,414.0 `[190.0k..218.7k]` | +42.9% / +48.0% (`7/8`) | 0.92 / 7.02 | 2.910 (`0.796/2.103`) | 40.08 | 66,654 / 463 | 2179.36 |
| `kv_cluster` `oversub4c` | `pion_aio_base` | 126,280.3 `[116.3k..143.8k]` | +29.8% / +32.9% (`8/8`) | 1.26 / 9.90 | 1.402 (`0.301/1.093`) | 16.70 | 32,764 / 10,803 | 238.75 |
| `kv_cluster` `oversub4c` | `pion_aio_new` | 163,971.3 `[144.2k..197.8k]` | — | 0.82 / 9.02 | 1.204 (`0.200/0.983`) | 17.55 | 16,869 / 5,021 | 247.01 |
| `kv_cluster` `oversub4c` | `pion` | 132,874.3 `[117.6k..148.0k]` | +23.4% / +26.9% (`8/8`) | 1.37 / 8.71 | 1.559 (`0.252/1.306`) | 9.71 | 45,502 / 30,850 | 65.50 |
| `kv_cluster` `oversub4c` | `go` | 72,802.9 `[67.3k..81.3k]` | +125.2% / +122.1% (`8/8`) | 2.60 / 14.18 | 1.863 (`0.471/1.383`) | 41.75 | 29,336 / 6,546 | 2179.36 |
| `pubsub_mesh` `normal` | `pion_aio_base` | 2,718,260.1 `[2.00M..4.25M]` | -1.3% / -9.8% (`3/8`) | 2.06 / 31.76 (`rem`) | 0.807 (`0.164/0.634`) | 25.17 | 9,530 / 2,580 | 242.85 |
| `pubsub_mesh` `normal` | `pion_aio_new` | 2,682,659.6 `[1.51M..4.50M]` | — | 2.62 / 43.99 (`rem`) | 0.945 (`0.170/0.754`) | 27.11 | 7,128 / 2,343 | 246.94 |
| `pubsub_mesh` `normal` | `pion` | 2,544,624.2 `[1.38M..2.85M]` | +5.4% / +19.5% (`5/8`) | 1.52 / 34.43 (`rem`) | 1.193 (`0.194/0.997`) | 17.76 | 8,490 / 4,030 | 61.42 |
| `pubsub_mesh` `normal` | `go` | 2,182,987.1 `[1.86M..2.36M]` | +22.9% / +20.0% (`7/8`) | 1.27 / 43.19 (`rem`) | 1.425 (`0.396/1.054`) | 150.48 | 2,978 / 2,994 | 2146.60 |
| `pubsub_mesh` `oversub4c` | `pion_aio_base` | 1,279,410.2 `[1.22M..1.86M]` | +35.4% / +36.5% (`5/8`) | 4.25 / 36.53 (`rem`) | 0.631 (`0.101/0.518`) | 28.37 | 7,822 / 4,274 | 242.85 |
| `pubsub_mesh` `oversub4c` | `pion_aio_new` | 1,732,315.2 `[1.48M..1.96M]` | — | 4.93 / 32.03 (`rem`) | 0.517 (`0.078/0.442`) | 31.93 | 5,640 / 2,634 | 246.94 |
| `pubsub_mesh` `oversub4c` | `pion` | 1,698,748.0 `[1.43M..1.98M]` | +2.0% / -4.9% (`3/8`) | 2.43 / 18.52 (`rem`) | 0.557 (`0.083/0.476`) | 16.35 | 3,686 / 1,115 | 61.42 |
| `pubsub_mesh` `oversub4c` | `go` | 1,137,716.8 `[1.07M..1.32M]` | +52.3% / +44.6% (`8/8`) | 4.28 / 73.71 (`rem`) | 0.891 (`0.223/0.647`) | 181.07 | 1,760 / 527 | 2146.60 |
| `raft_log` `normal` | `pion_aio_base` | 162,404.3 `[143.2k..209.3k]` | +9.4% / +10.8% (`7/8`) | 0.19 / 1.98 | 1.424 (`0.438/0.969`) | 30.41 | 24,939 / 32 | 238.75 |
| `raft_log` `normal` | `pion_aio_new` | 177,692.6 `[150.6k..232.2k]` | — | 0.19 / 1.38 | 1.220 (`0.361/0.857`) | 30.22 | 13,187 / 30 | 246.94 |
| `raft_log` `normal` | `pion` | 185,465.9 `[126.9k..202.4k]` | -4.2% / -1.8% (`4/8`) | 0.17 / 0.84 | 1.609 (`0.340/1.266`) | 29.87 | 48,637 / 54 | 65.51 |
| `raft_log` `normal` | `go` | 153,638.1 `[111.7k..164.3k]` | +15.7% / +29.1% (`8/8`) | 0.27 / 2.62 | 1.635 (`0.438/1.162`) | 53.61 | 21,354 / 56 | 2171.17 |
| `raft_log` `oversub4c` | `pion_aio_base` | 71,568.6 `[66.4k..84.0k]` | -7.3% / -8.3% (`2/8`) | 0.54 / 5.71 | 1.009 (`0.238/0.785`) | 30.61 | 20,437 / 6,678 | 238.75 |
| `raft_log` `oversub4c` | `pion_aio_new` | 66,333.1 `[41.7k..81.6k]` | — | 0.47 / 6.22 | 0.964 (`0.196/0.744`) | 30.55 | 15,500 / 4,353 | 246.94 |
| `raft_log` `oversub4c` | `pion` | 89,330.6 `[78.8k..105.3k]` | -25.7% / -31.0% (`0/8`) | 0.51 / 4.75 | 1.048 (`0.208/0.827`) | 27.58 | 39,084 / 19,188 | 65.51 |
| `raft_log` `oversub4c` | `go` | 51,330.9 `[38.1k..56.9k]` | +29.2% / +37.9% (`6/8`) | 0.72 / 7.57 | 1.223 (`0.400/0.826`) | 53.58 | 10,174 / 2,728 | 2171.17 |
| `gateway_mesh` `normal` | `pion_aio_base` | 133,741.5 `[100.6k..160.9k]` | -3.3% / +1.9% (`4/8`) | 0.35 / 12.17 (`H:11.81`) | 1.598 (`0.711/0.903`) | 12.65 | 32,368 / 281 | 275.93 |
| `gateway_mesh` `normal` | `pion_aio_new` | 129,385.4 `[120.2k..153.1k]` | — | 0.35 / 11.23 (`H:12.14`) | 1.614 (`0.686/0.934`) | 12.80 | 34,321 / 336 | 275.93 |
| `gateway_mesh` `normal` | `pion` | 148,976.4 `[132.8k..163.1k]` | -13.2% / -9.8% (`2/8`) | 0.46 / 8.48 (`H:8.97`) | 1.697 (`0.690/0.999`) | 7.10 | 40,140 / 522 | 86.33 |
| `gateway_mesh` `normal` | `go` | 119,714.3 `[105.6k..132.6k]` | +8.1% / +10.2% (`8/8`) | 0.72 / 6.96 (`H:7.54`) | 2.178 (`1.109/1.054`) | 36.20 | 30,646 / 342 | 2543.91 |
| `gateway_mesh` `oversub4c` | `pion_aio_base` | 46,535.3 `[17.4k..55.5k]` | +7.0% / -0.7% (`4/8`) | 1.92 / 10.33 (`H:11.05`) | 1.117 (`0.581/0.557`) | 13.60 | 20,085 / 5,190 | 275.93 |
| `gateway_mesh` `oversub4c` | `pion_aio_new` | 49,806.0 `[26.4k..55.1k]` | — | 1.92 / 9.61 (`H:10.71`) | 1.096 (`0.548/0.551`) | 13.59 | 19,476 / 5,504 | 275.93 |
| `gateway_mesh` `oversub4c` | `pion` | 49,594.4 `[15.6k..54.2k]` | +0.4% / +1.6% (`5/8`) | 2.03 / 8.93 (`H:9.44`) | 1.262 (`0.526/0.724`) | 8.14 | 29,856 / 11,010 | 86.33 |
| `gateway_mesh` `oversub4c` | `go` | 31,078.6 `[11.5k..34.3k]` | +60.3% / +59.2% (`7/8`) | 3.21 / 14.33 (`H:14.34`) | 1.568 (`0.907/0.635`) | 44.14 | 13,190 / 3,158 | 2543.91 |
| `gateway_mesh_hol` `normal` | `pion_aio_base` | 46,734.8 `[33.8k..52.1k]` | -8.6% / -1.6% (`4/8`) | 2.03 / 14.12 (`H:21.91`) | 1.198 (`0.967/0.227`) | 12.69 | 8,700 / 220 | 275.93 |
| `gateway_mesh_hol` `normal` | `pion_aio_new` | 42,694.2 `[39.6k..47.6k]` | — | 2.01 / 15.24 (`H:18.93`) | 1.206 (`0.984/0.223`) | 12.87 | 8,688 / 182 | 275.93 |
| `gateway_mesh_hol` `normal` | `pion` | 46,045.7 `[37.2k..50.8k]` | -7.3% / +1.8% (`5/8`) | 1.71 / 17.11 (`H:18.10`) | 1.221 (`0.957/0.231`) | 7.01 | 9,890 / 212 | 86.33 |
| `gateway_mesh_hol` `normal` | `go` | 30,472.9 `[19.6k..35.5k]` | +40.1% / +42.9% (`8/8`) | 2.28 / 19.89 (`H:24.47`) | 1.778 (`1.449/0.320`) | 36.42 | 7,972 / 329 | 2543.91 |
| `gateway_mesh_hol` `oversub4c` | `pion_aio_base` | 16,201.5 `[15.0k..17.0k]` | -3.8% / -2.3% (`2/8`) | 6.40 / 21.96 (`H:33.29`) | 1.037 (`0.881/0.153`) | 13.57 | 8,108 / 2,319 | 275.93 |
| `gateway_mesh_hol` `oversub4c` | `pion_aio_new` | 15,586.7 `[14.4k..16.2k]` | — | 6.90 / 22.05 (`H:34.12`) | 1.052 (`0.904/0.156`) | 13.52 | 7,618 / 1,850 | 275.93 |
| `gateway_mesh_hol` `oversub4c` | `pion` | 15,824.6 `[13.0k..16.3k]` | -1.5% / -3.2% (`3/8`) | 6.29 / 25.95 (`H:35.11`) | 1.062 (`0.911/0.161`) | 8.19 | 7,375 / 1,878 | 86.33 |
| `gateway_mesh_hol` `oversub4c` | `go` | 11,669.8 `[10.8k..12.6k]` | +33.6% / +33.3% (`8/8`) | 8.00 / 39.32 (`H:49.03`) | 1.364 (`1.224/0.159`) | 37.44 | 4,167 / 1,338 | 2543.91 |

## Code size, binaries & SHA-256 (`pionc 0.3.3` `4c83b2b7` + `GNU ld 2.44` + `aio b344d375`)

| Variant / Package | built / stripped (B) | Δ stripped vs `2c446ac5` | Unstripped SHA-256 (JSONL match) |
| --- | ---: | ---: | --- |
| `pion_aio_new` `kv_cluster` | 283,128 / **247,008** | +8,256 B (`+3.46%`) | `cca4b16eba003d922f1cddad73e95ece0cadb59fb68036891cfde3e33df0f777` |
| `pion_aio_new` `pubsub_mesh` | 283,424 / **246,944** | +4,096 B (`+1.69%`) | `165e50456f0e49bbe307f584a5c85a96e85a08b09cf5774de562c31ada33470b` |
| `pion_aio_new` `raft_log` | 282,976 / **246,944** | +8,192 B (`+3.43%`) | `8031e716566f50d049560c44e0bd4c6c1ca60ae643b1fbf297982ff5b1df2fd5` |
| `pion_aio_new` `gateway_mesh` | 317,616 / **275,928** | +0 B (`0.00%`) | `314444ef51097d2fa0ee87443d56475fe6afc1806c47edfbb5198fcd9f37e793` |

Same-build stripped reference sizes:
* `pion_aio_base` (`2c446ac5`): `kv_cluster` `238,752 B`, `pubsub_mesh` `242,848 B`, `raft_log` `238,752 B`, `gateway_mesh` `275,928 B`.
* Hand-written `pion`: `kv_cluster` `65,504 B`, `pubsub_mesh` `61,424 B`, `raft_log` `65,512 B`, `gateway_mesh` `86,328 B`.
* `go` (`go1.24.4`): `kv_cluster` `2,179,364 B`, `pubsub_mesh` `2,146,596 B`, `raft_log` `2,171,172 B`, `gateway_mesh` `2,543,908 B`.

---

# Wave 2 (`aio` `2c446ac5`: #963 `share_port` lanes + `P1` + strict-V9 `R2` — balanced 320-run Williams A/B)

**2026-12-30 · `pion-native` `2c446ac5fa198d68ade2ddc1208d700e8de49dc1` (includes PR #963 `share_port=true`, PR #961 −4 KB `.bss`, PR #935 −4.65 KB `.text`, PR #933 `Io::try_send`, PR #936 `BatchWaker`, plus #944 `aio v0.15.3`, #941, #929, #914) · Pion `0.3.1` (`fad3cb8cf7`) · Go `1.24.4` · AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122+deb13-amd64, glibc 2.41.**

> **Status: Evaluation snapshot (all four services pure `aio::Backend::Fibers`, strict V9 per-line/per-ACK parity).** Primary criterion `median_r(aio_new_r / pion_r - 1) >= -5%` passed in **`4/10`** cells (`6/10` missed; **`6/10`** pass / `4/10` missed by ratio-of-medians). Beats `pion_aio_base` (`5299ae32`) in **`9/10`** cells by paired median (**`7/10`** by ratio-of-medians; CPU lower in `6/10`, RSS lower in `5/10`) and beats `go` (`go1.24.4`) in **`10/10`** cells on throughput, CPU, and RSS. All 10 cells and all post-run spikes are reported unaltered below. Note: background load during this run (`cpu_before` median **`20.93%`**, `83/320 < 15%`) was notably higher than the earlier quieter capture (`9.76%`), contributing to wider variance (e.g., `kv_cluster oversub4c` — KV and `wire` source unchanged, rebuilt for this run with a different execution host and background load, so not attributed to background load alone — shifted from `+1.4% / +0.5%` to `-23.3% / -24.9%`).

## What changed

* **Bumped `aio` pin** in `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` from `5299ae3233c00f5b2b4256cbf2cbf22cdb0e6c24` to **`2c446ac5fa198d68ade2ddc1208d700e8de49dc1`** (`wire = { path = "../wire" }` sibling reference unchanged; zero external `path =` overrides).
* **`impl/pion_aio/wire/src/wire.pion` (`275 / 313` eff/phys LOC)**:
  * Switched `Out::str` to `copy_from_string` (with zero-length early return).
  * Added single-writer `Out::flush_try(io, c)` (tries `io.try_send` first, falls back to `io.send` for any unsent tail).
  * Added opt-in auto-growing `max_line~ : Int = 0` to `wire::reader` and `Reader::grow_to` (reusing `Reader::has_line`, which already existed at `44deb770` `wire/src/wire.pion:196`) so short-line connections stay small while long lines up to `16384 B` still pass.
* **`impl/pion_aio/pubsub_mesh/src/main.pion` (`381 / 402` eff/phys LOC — `P1`)**:
  * Starts client connections at `wire::reader(io, c, capacity=512, max_line=16384)` (retaining `wire::out(4096)` for `sub_writer_loop`), calls `r.grow_to(16384)` after the first `PUBOK` flush so the **12 publishers (`3 brokers × 4`)** get full `16 KiB` pipelined reads while the 600 subscribers stay at `512 B`, and uses `o.flush_try(io, c)` only on `PUBOK` replies (`sub_writer_loop` and `peer_writer_loop` keep `o.flush`). Preserves strict V9 per-`PUB` `PUBOK` flushing.
* **`impl/pion_aio/raft_log/src/main.pion` (`465 / 487` eff/phys LOC — strict-V9 `R2`)**:
  * Runs single-connection `follower` nodes at `cores=1` (`leader` keeps CLI `workers`), replaces `waiters` `Map` with an `Array[Option[Channel[CommitResult]]]` indexed 1:1 with the WAL, calls `on_ack(ld, fid, idx, wakes)` **immediately on every parsed `ACK` line** (zero `pending_ack` or `has_line` coalescing; strict V9 parity matching Go and hand-written Pion), uses `o.flush_try(io, c)` on outbound replies/AE frames, and breaks **both** loops in `follower_writer` via `write_ok` on `flush_try` failure so `mark_follower_dead` + `io.close(conn)` run immediately.
* **`impl/pion_aio/gateway_mesh/src/main.pion` (`472 / 515` eff/phys LOC — `#963` `share_port` lanes)**:
  * Pure `Fibers` design: `auth` and `gateway` open `workers` independent `cores=1` `aio::Backend::Fibers` lanes listening on the same port with `share_port=true`, each with its own `Io`, clients, and upstream connections (`backend` stays `mode=pool` with `io_cores=1 compute_workers=<workers>`, preserving `PION_AIO_IN_SCHED=1` and `check_every > 0` paths).
  * Checks `info.backend != aio::Backend::Fibers || info.reason.length() > 0` on **every** opened lane (catches Linux silent `epoll` fallback even when `info.backend` remains `Fibers`), emits the failing lane's real `backend_name` and `reason`, calls `shutdown_lanes(open)`, and exits non-zero; emits `role=<role> backend=<name> cores=<workers> lanes=<workers> check_every=0 reason=<reason>`.
  * Waits for all lanes to finish `wire::dial` over `ready_ch` before writing `READY`; records the first lane error (`record_lane_err`) and calls `close_all(lanes)` on `lets_in`/`io.group`/`io.shutdown` errors, and checks `slot.err` + writes `READY` inside the same `init_err.with_lock` critical section (with `close_all(lanes)` outside the lock; startup-only structural fix verified by code review, zero hot-path change, no production fault-injection hook).
  * Strictly validates `auth` (`args.length() == 5`) and `gateway` (`args.length() == 8`) with explicit `is_gateway = args[1] == "gateway"`. On `/shutdown`, sends `QUIT` to all three upstreams best-effort, replies `"BYE"` only if all three succeed or `"502 Bad Gateway"` (`close=true`) otherwise, and unconditionally calls `close_all(lanes)`.
* **`scripts/run_one.py`, `impl/pion_aio/bench_slice8.py`, & `impl/pion_aio/verify.py`**:
  * `scripts/run_one.py` `validate_aio_banner()` enforces single-line banners, exact per-mode key sets, no duplicate keys, unique trailing ` reason=` with no `=` inside and no `epoll`/`threads`/`single` fallback, canonical `_ROLE_SCENARIO` role-to-scenario mapping (no digits in `role=`), `check_every == 0` strictly required for `mode=pool`, `raft_log` `follower` `cores in ("1", str(workers))`, and `lanes=<workers>` strictly on `gateway_mesh` `auth`/`gateway`; `aio_info()` also enforces `io_uring_fds == lanes` whenever a banner declares `lanes=<N>`.
  * `impl/pion_aio/bench_slice8.py` adds strict non-bool numeric/range checks (`errors == 0`, `node_exit` values int `0`, `burners_alive` int, `cpu_before_pct in [0, 30)`, `cpu_after_pct`/`cpu_during_pct in [0, 100]`, `cluster_usage >= 0`, table-displayed latency fields finite `>= 0`, `node_rss_kb` summing to `total_rss_kb` and matching `total_rss_mb`, `sut_built_bytes` consistency, exact `Decimal` harness-rounding throughput check, full workload invariants for `kv_cluster`/`gateway_mesh`/`gateway_mesh_hol`/`raft_log`/`pubsub_mesh`, valid & matching `normal` cpulists consistent across the JSONL without hardcoding core numbers), binds row `io_uring_fds == node_min_rings`, and enforces Wave 2 `2c446ac5` `pion_aio_new` exact config (`follower cores=1` & `1` fd, `auth`/`gateway` `lanes == wpn` & `io_uring_fds == wpn`, `backend` `mode=pool` & `io_uring_fds == 1`) while preserving historical `aio_rev` compatibility.
  * `impl/pion_aio/verify.py` renames the hand-written Pion node in `verify_pool_backend()` to `pion_backend` (eliminating a shared `backend.err` log-truncation race with the `pion_aio` node), hardens `verify_no_reply_coalescing()` (forbids `has_line`, `pending_ack`, `max_ack` in `raft_log/src/main.pion` and asserts direct `on_ack(ld, fid, idx, wakes)` in `follower_reader`'s `ACK` branch), adds `4b` Raft single-write & split-packet 2-ACK tests with bounded `_expect_raft_quit()` (`4c` `socketpair` EOF unit tests), and adds `verify_banner_and_gateway_guards()` (`14 ok / 19 bad` banner cases, `aio_info` `lanes` fd-count mock test, `auth` extra-args `rc=2`, and partial `/shutdown` asserting HTTP `502` / no `BYE` with timeouts and immediate port rebind).

**Raw data (single execution host, zero cross-host mixing):**
* Experiment (320 runs, 10/10 2-cycle Williams 8-round A/B, SHA-256 `f589c565da1dcb93c4000be6ab2e66c15a43534dc0e1d3e3a1fc1902706fe95c`): [ab_8r_balanced.jsonl](raw/pion_aio_slice8_wave2/ab_8r_balanced.jsonl)

## Balanced 10/10 2-cycle Williams 8-round A/B (320 runs)

Hardware & toolchain: all 16 binaries were built together on one **AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122+deb13-amd64, glibc 2.41** host with the exact same **`pionc 0.3.1` (`fad3cb8cf7`)** (`compiler_id=v1:717380581fe8a2ae4594fb6f0d4f6d7d6c44189b330c3b9a701da85534230481:5a499e89197cefc6168278d76f4574757b7e03a605d102e6a6038a011d7ee911`, `qbe_src_id=deba96224e0f0ba0a12b4eda81f8d17a0973772969f15a5c87644d7f8d5bb4bd`) and **`go1.24.4`**. Gate 1 and Gate 2 ran on that build host; because it stayed saturated (`>90%` busy), the exact same 16 binaries + C harnesses (verified by SHA-256) were transferred to a second matching **AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122+deb13-amd64, glibc 2.41** host where **all 320 balanced runs** executed on that single host (zero cross-host mixing). Variants: `A = pion_aio_base` (`44deb770` + `aio 5299ae32`), `B = pion_aio_new` (Wave 2 strict-V9 + `aio 2c446ac5`), `C = pion` (hand-written epoll), `D = go` (`go1.24.4`), `4` workers/node.

Verification gates:
* **Gate 1**: `python3 impl/pion_aio/verify.py --runtimes pion_aio` — PASS (static V9 fairness guard clean across all 4 packages with direct Raft `on_ack`, `kv_cluster`/`pubsub_mesh`/`raft_log`/`gateway_mesh`, `4b` single-write & split-packet 2-ACKs with bounded `_expect_raft_quit()` / `4c` early-EOF `socketpair` tests, `verify_banner_and_gateway_guards()` `14 ok / 19 bad` + `aio_info` `lanes` guard + `auth` `rc=2` + partial `/shutdown` HTTP `502`, `verify_pool_backend()` `mode=pool` `(6, 5)` threads + 256 pipelined `SHUT_WR` + RST + flush-on-error, `verify_insched_env()`, `check_every` sweep, quorum, abort reclaim, fragmented lines, protocol guards, large PUTs, and `gen_daily_charts` validation). Note on earlier missing-banner failure: `verify_pool_backend()` previously passed the same node name `"backend"` to both the `pion_aio` and hand-written `pion` spawns in the same temp dir, creating a log-truncation race on `backend.err`; renaming the hand-written Pion node log prefix to `"pion_backend"` fixed the root cause. Note on post-capture startup fix: `gateway_mesh/src/main.pion` added the startup-only `init_err.with_lock` serialization around `READY` publication after the 320-run capture (zero hot-path change; the JSONL and table below record the captured binary unstripped SHA-256 `3199a5f8...`, and the rebuilt `gateway_mesh` re-passed Gate 1 and `gateway_mesh*` Gate 2).
* **Gate 2**: 10/10 `python3 scripts/run_one.py <sc> pion_aio 4 --quick --audit-nodes --regime <normal|oversub4c>` — PASS (all `errors == 0`, `follower cores=1` / `1` fd, `auth`/`gateway lanes=4` / `4` fds, `backend mode=pool` / `1` fd, banner check PASS); `gateway_mesh` and `gateway_mesh_hol` (`normal`/`oversub4c`) re-passed on the rebuilt post-lock-fix `gateway_mesh` binary.
* **Gate 3**: `python3 impl/pion_aio/bench_slice8.py --summarize docs/raw/pion_aio_slice8_wave2/ab_8r_balanced.jsonl --max-cpu-before 30` — `VALIDATION PASS: ab_8r_balanced rows=320 cells=10/10 Williams(full-cell started_utc verified, pos=2/2/2/2, pair=4:4)`, `AIO_NODES_VERIFIED=576 (all io_uring_fds >= 1; hist={1: 164, 2: 36, 3: 222, 4: 154})`, `errors=0`, `cpu_before_max=29.97% (<30%)`, `CPU_BEFORE=1.13%..29.97% (med 20.93%; 83/320 < 15%)`, `CPU_AFTER=0.00%..93.82% (med 22.60%; 238/320 < 30%, 310/320 < 60%)`. Ten runs ended with `cpu_after_pct >= 60%` (retained unaltered): `kv_cluster normal r1 pion` (`21.55%→61.32%`), `kv_cluster normal r8 pion_aio_base` (`7.20%→66.57%`), `kv_cluster normal r8 pion` (`23.62%→64.35%`), `kv_cluster oversub4c r6 pion_aio_new` (`27.66%→68.17%`), `pubsub_mesh oversub4c r8 pion_aio_new` (`26.11%→93.82%`), `raft_log oversub4c r6 pion_aio_new` (`12.66%→70.18%`), `raft_log oversub4c r8 go` (`16.24%→63.35%`), `gateway_mesh normal r5 pion` (`27.42%→74.31%`), `gateway_mesh oversub4c r2 go` (`15.23%→65.20%`), and `gateway_mesh oversub4c r7 pion_aio_base` (`25.66%→80.39%`).

| Scenario / regime | Variant | Throughput med `[min..max]` | `new` vs ref med-ratio / paired-med (`W/8`) | P50 / P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw | Stripped KB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | `pion_aio_base` | 236,317.7 `[98.0k..289.1k]` | -2.2% / +5.3% (`5/8`) | 0.40 / 18.89 | 1.980 (`0.474/1.525`) | 15.62 | 40,568 / 524 | 242.59 |
| `kv_cluster` `normal` | `pion_aio_new` | 231,114.9 `[176.9k..284.1k]` | — | 0.34 / 20.26 | 2.153 (`0.507/1.616`) | 15.29 | 44,114 / 395 | 242.59 |
| `kv_cluster` `normal` | `pion` | 195,738.2 `[124.5k..220.3k]` | +18.1% / +17.5% (`6/8`) | 0.60 / 19.92 | 2.189 (`0.375/1.849`) | 7.99 | 53,761 / 357 | 65.26 |
| `kv_cluster` `normal` | `go` | 148,732.1 `[64.4k..168.2k]` | +55.4% / +65.5% (`8/8`) | 1.22 / 15.62 | 3.122 (`0.839/2.198`) | 38.95 | 56,161 / 2,540 | 2181.06 |
| `kv_cluster` `oversub4c` | `pion_aio_base` | 89,657.9 `[56.8k..108.1k]` | -7.1% / +1.3% (`4/8`) | 1.41 / 21.26 | 1.695 (`0.389/1.340`) | 16.71 | 39,190 / 10,020 | 242.59 |
| `kv_cluster` `oversub4c` | `pion_aio_new` | 83,288.9 `[60.3k..112.6k]` | — | 1.56 / 21.58 | 1.880 (`0.407/1.472`) | 16.40 | 39,038 / 12,000 | 242.59 |
| `kv_cluster` `oversub4c` | `pion` | 108,563.5 `[91.1k..129.2k]` | -23.3% / -24.9% (`0/8`) | 1.45 / 11.84 | 1.719 (`0.285/1.438`) | 9.64 | 42,264 / 19,918 | 65.26 |
| `kv_cluster` `oversub4c` | `go` | 62,374.6 `[50.3k..73.2k]` | +33.5% / +50.5% (`7/8`) | 2.87 / 20.14 | 2.249 (`0.637/1.590`) | 45.47 | 29,690 / 7,806 | 2181.06 |
| `pubsub_mesh` `normal` | `pion_aio_base` | 1,844,839.2 `[869.6k..2.31M]` | +3.5% / +18.1% (`6/8`) | 4.55 / 42.80 (`rem`) | 1.033 (`0.193/0.843`) | 37.97 | 7,332 / 5,533 | 242.59 |
| `pubsub_mesh` `normal` | `pion_aio_new` | 1,909,801.4 `[1.33M..2.67M]` | — | 4.17 / 46.10 (`rem`) | 0.987 (`0.241/0.751`) | 28.27 | 9,112 / 5,376 | 242.59 |
| `pubsub_mesh` `normal` | `pion` | 1,969,199.9 `[1.68M..2.53M]` | -3.0% / -7.5% (`3/8`) | 2.46 / 51.36 (`rem`) | 1.168 (`0.179/0.987`) | 19.72 | 6,239 / 7,904 | 65.28 |
| `pubsub_mesh` `normal` | `go` | 1,674,278.2 `[1.35M..1.97M]` | +14.1% / +13.2% (`5/8`) | 3.00 / 51.59 (`rem`) | 1.369 (`0.384/1.000`) | 167.31 | 3,028 / 7,346 | 2145.09 |
| `pubsub_mesh` `oversub4c` | `pion_aio_base` | 1,033,270.3 `[559.7k..1.73M]` | +11.1% / +4.3% (`5/8`) | 5.47 / 39.43 (`rem`) | 0.816 (`0.163/0.646`) | 37.46 | 9,680 / 4,436 | 242.59 |
| `pubsub_mesh` `oversub4c` | `pion_aio_new` | 1,148,218.9 `[379.2k..1.30M]` | — | 5.61 / 35.54 (`rem`) | 0.663 (`0.110/0.550`) | 28.87 | 7,814 / 3,973 | 242.59 |
| `pubsub_mesh` `oversub4c` | `pion` | 1,183,506.6 `[983.6k..1.42M]` | -3.0% / -12.4% (`3/8`) | 3.39 / 29.72 (`rem`) | 0.665 (`0.098/0.575`) | 16.68 | 4,188 / 1,310 | 65.28 |
| `pubsub_mesh` `oversub4c` | `go` | 1,003,528.4 `[690.9k..1.20M]` | +14.4% / +9.4% (`5/8`) | 4.31 / 59.84 (`rem`) | 1.019 (`0.268/0.743`) | 178.78 | 1,778 / 580 | 2145.09 |
| `raft_log` `normal` | `pion_aio_base` | 129,132.1 `[69.4k..162.5k]` | +18.6% / +24.9% (`7/8`) | 0.31 / 3.35 | 1.380 (`0.325/1.020`) | 29.26 | 21,152 / 76 | 238.50 |
| `raft_log` `normal` | `pion_aio_new` | 153,210.2 `[86.7k..191.3k]` | — | 0.23 / 3.15 | 1.535 (`0.466/1.088`) | 29.64 | 23,512 / 49 | 238.50 |
| `raft_log` `normal` | `pion` | 179,367.2 `[127.6k..204.1k]` | -14.6% / -20.1% (`2/8`) | 0.17 / 3.19 | 1.609 (`0.342/1.276`) | 28.35 | 39,190 / 152 | 65.30 |
| `raft_log` `normal` | `go` | 117,873.0 `[78.9k..132.0k]` | +30.0% / +34.0% (`6/8`) | 0.28 / 5.50 | 1.827 (`0.549/1.283`) | 53.33 | 22,666 / 110 | 2165.25 |
| `raft_log` `oversub4c` | `pion_aio_base` | 60,350.6 `[45.9k..65.5k]` | -19.2% / -19.1% (`2/8`) | 0.59 / 6.81 | 1.138 (`0.269/0.870`) | 30.42 | 21,440 / 7,466 | 238.50 |
| `raft_log` `oversub4c` | `pion_aio_new` | 48,759.1 `[40.9k..65.5k]` | — | 0.48 / 20.23 | 1.166 (`0.301/0.876`) | 30.48 | 26,064 / 8,579 | 238.50 |
| `raft_log` `oversub4c` | `pion` | 61,890.9 `[46.7k..75.5k]` | -21.2% / -12.3% (`3/8`) | 0.43 / 20.16 | 1.269 (`0.230/1.051`) | 27.65 | 52,026 / 19,027 | 65.30 |
| `raft_log` `oversub4c` | `go` | 43,050.5 `[32.3k..50.5k]` | +13.3% / +15.2% (`8/8`) | 0.78 / 10.01 | 1.424 (`0.526/0.941`) | 53.32 | 11,060 / 3,056 | 2165.25 |
| `gateway_mesh` `normal` | `pion_aio_base` | 67,969.4 `[39.5k..84.8k]` | +7.8% / +19.0% (`7/8`) | 0.60 / 21.44 (`H:22.00`) | 2.019 (`0.880/1.149`) | 12.62 | 40,858 / 1,782 | 271.41 |
| `gateway_mesh` `normal` | `pion_aio_new` | 73,254.9 `[54.2k..111.1k]` | — | 0.57 / 21.02 (`H:21.12`) | 1.784 (`0.766/1.015`) | 12.48 | 30,502 / 1,724 | 275.60 |
| `gateway_mesh` `normal` | `pion` | 89,299.9 `[67.7k..105.2k]` | -18.0% / -12.6% (`3/8`) | 0.67 / 20.63 (`H:21.36`) | 1.953 (`0.755/1.164`) | 6.78 | 36,227 / 2,248 | 90.07 |
| `gateway_mesh` `normal` | `go` | 64,001.4 `[36.3k..76.9k]` | +14.5% / +21.2% (`7/8`) | 1.07 / 21.72 (`H:22.19`) | 2.504 (`1.206/1.279`) | 35.40 | 26,320 / 2,596 | 2545.50 |
| `gateway_mesh` `oversub4c` | `pion_aio_base` | 35,117.3 `[21.3k..45.3k]` | +19.3% / +28.6% (`6/8`) | 2.36 / 16.92 (`H:20.89`) | 1.489 (`0.713/0.783`) | 13.29 | 31,054 / 9,463 | 271.41 |
| `gateway_mesh` `oversub4c` | `pion_aio_new` | 41,896.1 `[31.3k..52.8k]` | — | 1.87 / 19.09 (`H:19.15`) | 1.308 (`0.645/0.665`) | 13.55 | 23,528 / 6,542 | 275.60 |
| `gateway_mesh` `oversub4c` | `pion` | 43,351.9 `[30.8k..47.3k]` | -3.4% / +13.3% (`5/8`) | 2.13 / 11.37 (`H:12.04`) | 1.390 (`0.601/0.800`) | 8.02 | 33,919 / 12,753 | 90.07 |
| `gateway_mesh` `oversub4c` | `go` | 23,634.0 `[12.8k..33.4k]` | +77.3% / +66.4% (`8/8`) | 3.58 / 22.52 (`H:23.01`) | 1.855 (`1.035/0.796`) | 42.08 | 16,118 / 3,664 | 2545.50 |
| `gateway_mesh_hol` `normal` | `pion_aio_base` | 23,097.7 `[16.3k..39.1k]` | +36.2% / +20.7% (`7/8`) | 2.86 / 28.07 (`H:34.74`) | 1.369 (`1.077/0.281`) | 12.30 | 11,182 / 551 | 271.41 |
| `gateway_mesh_hol` `normal` | `pion_aio_new` | 31,465.7 `[20.5k..41.6k]` | — | 2.71 / 21.00 (`H:23.63`) | 1.282 (`1.024/0.245`) | 12.31 | 8,188 / 555 | 275.60 |
| `gateway_mesh_hol` `normal` | `pion` | 32,464.3 `[23.6k..45.3k]` | -3.1% / -1.0% (`3/8`) | 2.34 / 20.51 (`H:24.17`) | 1.273 (`0.998/0.274`) | 6.70 | 9,094 / 894 | 90.07 |
| `gateway_mesh_hol` `normal` | `go` | 25,367.0 `[14.3k..30.3k]` | +24.0% / +23.2% (`6/8`) | 2.74 / 23.36 (`H:28.47`) | 1.752 (`1.458/0.307`) | 34.55 | 7,187 / 1,254 | 2545.50 |
| `gateway_mesh_hol` `oversub4c` | `pion_aio_base` | 12,525.9 `[7.2k..15.3k]` | +21.8% / +22.3% (`6/8`) | 7.02 / 28.03 (`H:42.83`) | 1.132 (`0.938/0.199`) | 13.01 | 10,062 / 2,766 | 271.41 |
| `gateway_mesh_hol` `oversub4c` | `pion_aio_new` | 15,259.1 `[12.0k..16.6k]` | — | 7.17 / 21.89 (`H:34.49`) | 1.089 (`0.935/0.154`) | 13.39 | 6,875 / 1,892 | 275.60 |
| `gateway_mesh_hol` `oversub4c` | `pion` | 14,274.1 `[10.2k..18.6k]` | +6.9% / +2.3% (`4/8`) | 6.96 / 27.38 (`H:37.28`) | 1.150 (`0.910/0.202`) | 7.79 | 7,588 / 2,362 | 90.07 |
| `gateway_mesh_hol` `oversub4c` | `go` | 10,325.5 `[6.6k..11.3k]` | +47.8% / +51.8% (`8/8`) | 8.32 / 42.03 (`H:54.84`) | 1.458 (`1.277/0.176`) | 37.16 | 4,718 / 1,518 | 2545.50 |

### Primary criterion check (`median_r(aio_new_r / pion_r - 1) >= -5%`): `4/10` PASS, `6/10` FAIL (`6/10` PASS / `4/10` FAIL by ratio-of-medians)

* **PASS by paired median (`4/10`)**: `kv_cluster normal` (**`+17.54%`**, `+18.07%` med, `6/8`), `gateway_mesh oversub4c` (**`+13.31%`**, `-3.36%` med, `5/8`), `gateway_mesh_hol oversub4c` (**`+2.29%`**, `+6.90%` med, `4/8`, P99 `21.89 vs 27.38 ms`), and `gateway_mesh_hol normal` (`-1.02%`, `-3.08%` med, `3/8`).
* **FAIL by paired median (`6/10`)**: `pubsub_mesh normal` (`-7.52%` paired / **`-3.02%` med**, `3/8`, CPU `-15.51%` vs `pion` / `-4.50%` vs `aio_base`, RSS `-25.56%` vs `aio_base`), `pubsub_mesh oversub4c` (`-12.38%` paired / **`-2.98%` med**, `3/8`, CPU `-0.34%` vs `pion` / `-18.75%` vs `aio_base`, RSS `-22.95%` vs `aio_base`), `raft_log oversub4c` (`-12.27%` paired / `-21.22%` med, `3/8`, CPU `-8.16%` vs `pion` / `+2.46%` vs `aio_base`), `gateway_mesh normal` (`-12.60%` paired / `-17.97%` med, `3/8`, CPU `-8.69%` vs `pion` / `-11.65%` vs `aio_base`), `raft_log normal` (`-20.12%` paired / `-14.58%` med, `2/8`, CPU `-4.60%` vs `pion` / `+11.22%` vs `aio_base`), and `kv_cluster oversub4c` (`-24.89%` paired / `-23.28%` med, `0/8`; KV and `wire` source unchanged vs the earlier quieter capture where it measured `+1.4% / +0.5%`, rebuilt here with different binary SHA-256, execution host, and background load, so not attributed to background load alone).
* **vs `pion_aio_base` (`5299ae32`)**: wins **`9/10`** by paired median (only `raft_log oversub4c` `-19.11%` misses) and **`7/10`** by ratio-of-medians (misses `kv_cluster normal -2.20%`, `kv_cluster oversub4c -7.10%`, `raft_log oversub4c -19.21%`); CPU lower vs `aio_base` in `6/10`, RSS lower vs `aio_base` in `5/10`. All four `gateway_mesh*` cells beat `pion_aio_base` (`+7.8%` to `+36.2%` med, `+19.0%` to `+28.6%` paired, `6/8–7/8` wins, CPU `-3.8%` to `-12.1%` vs `aio_base`), and both `pubsub_mesh` cells beat `pion_aio_base` (`+3.5% / +11.1%` med, `+18.1% / +4.3%` paired, RSS **`−25.6% / −23.0%`** vs `aio_base`).
* **vs `go` (`go1.24.4`)**: wins **`10/10`** on throughput (**`+13.3%` to `+77.3%`** med-ratio, `5/8` to `8/8` wins), **`10/10`** on CPU (**`−16.0%` to `−34.9%`** vs `go`), and **`10/10`** on RSS (**`−42.8%` to `−83.9%`** vs `go`).
* **Strict-V9 note**: an earlier revision of Wave 2 coalesced consecutive buffered `ACK` lines in `raft_log` via `pending_ack` / `has_line`; that violated V9 and has been removed. Its Raft cells are excluded from this dataset and should not be cited as strict-V9 evidence.

## Code size, binaries & SHA-256 (`pionc 0.3.1` `fad3cb8cf7` + `aio 2c446ac5`)

`Unstripped SHA-256` matches `ab_8r_balanced.jsonl` across all 320 runs; `Stripped SHA-256` was recorded on the build host right after `strip` (stripped binaries are not archived in Git). The `gateway_mesh` row (`470 / 513` LOC, `3199a5f8...`) reflects the 320-run captured revision; the current source after the startup-only `READY` lock fix is `472 / 515` LOC (rebuilt SHA-256 `c50a309d...`).

| Variant / Package | eff / phys LOC | built / stripped (B) | Δ stripped vs `5299ae32` | Δ stripped vs `9728de52` | Unstripped SHA-256 (JSONL match) | Stripped SHA-256 (build log) |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `pion_aio_new` `kv_cluster` | 150 / 161 (+`wire`) | 277,680 / **242,592** | 0 B (`0.0%`) | +44,800 B (`+22.7%`) | `8dd3749d4a6360d3a36126b36bd2a517715711325ae59b764aff5ab0490745b5` | `10bfd16c03977e41e4a0374a1577d724cd6fc61ad02c84378a187cef38897634` |
| `pion_aio_new` `pubsub_mesh` | 381 / 402 (+`wire`) | 278,712 / **242,592** | 0 B (`0.0%`) | +44,800 B (`+22.7%`) | `cfd015bf2bf064d9712eb1a17da38e39b8ad0d54e6346c4d91080694c02f77a1` | `4c2527bb8bb3c7d220c1ac190e4ad8d69385b60c5025529a975e66741f7c4a5a` |
| `pion_aio_new` `raft_log` | 465 / 487 (+`wire`) | 274,248 / **238,496** | 0 B (`0.0%`) | +40,704 B (`+20.6%`) | `8953b2ffc891172ae831fa8855c6104ed5baf0456641ef5e10934cf782214f5d` | `9f21460c977813c60dd9581b1cee5d9db412eed9a2ad619b04c8b71a2589893a` |
| `pion_aio_new` `gateway_mesh` | 470 / 513 (+`wire`) | 316,888 / **275,600** | +4,192 B (`+1.5%`) | +44,792 B (`+19.4%`) | `3199a5f839d0fbaba5e716dc3e80e9a87a5a6468a0c556b5ab140a44bfb6d976` | `d412c9dfe9397a7582cf2cd0400847bee99e919ac161f1b943746df8d686108e` |

Same-build reference stripped binaries (`pionc 0.3.1` `fad3cb8cf7` / `go1.24.4`):
* `pion_aio_base` (`44deb770` + `aio 5299ae32`): `kv_cluster` `242,592 B`, `pubsub_mesh` `242,592 B`, `raft_log` `238,496 B`, `gateway_mesh` `271,408 B`.
* Hand-written `pion`: `kv_cluster` `65,264 B`, `pubsub_mesh` `65,280 B`, `raft_log` `65,296 B`, `gateway_mesh` `90,072 B`.
* `go`: `kv_cluster` `2,181,056 B`, `pubsub_mesh` `2,145,088 B`, `raft_log` `2,165,248 B`, `gateway_mesh` `2,545,504 B`.

---

# `aio` `5299ae32` (#918 + #923) + PR #11 (`pubsub_mesh` single `Channel(4096)`, balanced 320-run Williams A/B)

**2026-12-30 · `pion-native` `5299ae3233c00f5b2b4256cbf2cbf22cdb0e6c24` (269 commits ahead of `9728de52`: 267 through PR #918 `cca9177e`, plus `7af02aa5` and PR #923 `5299ae32`) · Pion `0.3.1` (`fad3cb8cf7`) · Go `1.24.4` · AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122+deb13-amd64, glibc 2.41.**

## What changed in this PR

* **Bumped `aio` pin** in `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` from `cca9177e970548b7a4c698d67d9f570317118436` to **`5299ae3233c00f5b2b4256cbf2cbf22cdb0e6c24`** (`pion-native` `main` = PR #918 multi-core fast small send + PR #923 33-task batching and started-first scheduling).
* **Simplified `impl/pion_aio/pubsub_mesh/src/main.pion` (`455 / 480` → `376 / 397` eff/phys LOC, −79 / −83 lines; −4,096 B stripped vs dual-channel at the same `aio` rev)**:
  * Verified in `pion_aio_chan.h` (`CELLS = 16`, identical at `cca9177e` and `5299ae32`): `__wrap_pion_chan_new` allocates 16 slots initially and grows on demand by doubling, so `Channel(128)` and `Channel(4096)` allocate identical initial storage; the dual-channel upgrade saved 0 B upfront while adding per-message atomic loads, an upgrade mutex, and two queues.
  * Deleted `FAST_CAP`, `SLOW_CAP`, `SubUpgrade`, `fast`, `upgraded`, `up_mu`, `get_or_upgrade_slow`, `send_sub_slow`, and `close_sub_all`, replacing them with a single `Channel(4096)` per subscriber (no outer `up_mu` mutex or dual-channel upgrade; `SUB_CAP = 4096`, `Sub { id, ch, send_bye : AtomicInt }`).
  * Preserved all real gains and concurrency invariants: `sub_writer_loop` uses `wire::out(4096)` and `drain_chan_loop` (64-item batch drain) and emits `"BYE\n"` once only when `drain_chan_loop` returns `true` and `send_bye != 0` (normal EOF never emits `"BYE\n"`); `client_conn` keeps `wire::reader(..., capacity=16384)`, `wire::out(256)`, and lazy `tmp_opt`/`cache_opt`; `QUIT` calls `unsubscribe_all` and clears `sub_topics`, then stores `send_bye = 1` and closes `sub.ch` (happens-before via channel close lock), with a 500 ms bounded wait on `done_opt`.
  * Strict V9 parity preserved: per-`PUB` `PUBOK` flush; `raft_log`, `kv_cluster`, `gateway_mesh`, `wire`, and `scripts/run_one.py` are unchanged.
* **Hardened `impl/pion_aio/verify.py`**:
  * Tightened the concurrent `PUB+QUIT` race regression (3 iterations): `pub_loop` validates exact `PUBOK <seq>\n` (recording any mismatch or pre-`QUIT` EOF/socket error into `pub_errs` instead of swallowing errors) and signals `first_pubok` after the first verified `PUBOK`; the subscriber waits for both at least one real `MSG race ` line (removing the blind `sleep(0.02)`) and `first_pubok.wait(timeout=3.0)`, sets `quit_sent`, sends `QUIT\n`, reads to EOF, and asserts `not t.is_alive()`, `pub_errs == []`, `pub_ok_count[0] >= 1`, `lines.count(b"BYE\n") == 1` (exact 1, not `<= 1`), `lines[-1] == b"BYE\n"`, and every line before `BYE\n` starts with `b"MSG race "`.
  * `fill_slow_sub_until_backpressured` asserts `sent_n >= 1` (at least one `PUB` received `PUBOK` before backpressure timed out), and added a standalone stopped-reader `QUIT` bounded-timeout regression (`workers=4`, slow subscriber filled until backpressured, asserts `broker0` exits `0` in `<= 2.5 s` and peer brokers exit `0`).
* **Added sanitized benchmark runner & validator `impl/pion_aio/bench_slice8.py`** (`run-ablation`, `run-balanced` with resume config/SHA/`gate_sample_s` verification, strict required stripped binary paths, and `--overwrite`, and `--summarize` checking completeness, full-cell `started_utc` order against the exact planned `(round, pos, variant)` sequence, Williams/ablation position and pairwise balance, cross-row `workers_per_node`/`gate_sample_s`/`aio_rev`/`sut_stripped_bytes` consistency, positive-int `pubsub_mesh` `delivered == expected == 360000`, strict `variant` ↔ `runtime` ↔ `aio_nodes` node-count binding, compiler and binary SHA-256 consistency, quiet gate, `io_uring_fds >= 1`, `xor_ok`, and `raft_ok`, printing ratio-of-medians, median paired same-round ratio, and same-round wins `W/N`).

**Raw data (single quiet host, zero cross-host mixing):**
* Experiment A (16 runs, `pubsub_mesh` dual vs single @ `5299ae32`): [pubsub_ablation_5299ae32.jsonl](raw/pion_aio_slice8_balanced/pubsub_ablation_5299ae32.jsonl)
* Experiment B (320 runs, 10/10 2-cycle Williams 8-round A/B): [ab_8r_balanced.jsonl](raw/pion_aio_slice8_balanced/ab_8r_balanced.jsonl)

## Experiment A: same-pin `5299ae32` `pubsub_mesh` dual-channel vs single `Channel(4096)` (16 runs)

Compiled with the exact same **`pionc 0.3.1` (`fad3cb8cf7`)** and pinned identically to **`aio 5299ae3233c00f5b2b4256cbf2cbf22cdb0e6c24`**. Alternating `AB, BA, AB, BA` across rounds `1–4` (`A = pubsub_dual` from `07f2c718` bumped only to `5299ae32`; `B = pubsub_single` from PR #11).

Audit: **16/16** runs passed `cpu_before_pct < 30.0%` (`6.39%–27.45%`, median `14.08%`, `9/16 < 15%`), `errors == 0`, all `node_exit == 0`, all `48` `pion_aio` nodes `io_uring_fds >= 1`, and all `xor_ok == true`. `cpu_after_pct` was `6.25%–88.54%` (median `12.68%`, `14/16 < 30%`; two `pubsub_dual` runs spiked post-run: `normal r4` `13.46%→88.54%` at `2.09M`, and `oversub4c r1` `18.42%→63.89%` at `0.65M`).

| Regime | Variant | Throughput med `[min..max]` | `single` vs `dual` med-ratio / paired-med (`W/4`) | P50 / rem P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw | Stripped KB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `normal` | `pubsub_dual` | 2,074,700.5 `[1.94M..2.49M]` | — | 1.72 / 35.62 | 0.915 (`0.222/0.728`) | 33.95 | 7,384 / 3,673 | 246.94 |
| `normal` | `pubsub_single` | 2,050,497.4 `[1.85M..2.46M]` | −1.2% / −5.6% (`1/4`) | 2.10 / 37.67 | 0.959 (`0.184/0.794`) | 33.25 | 9,506 / 2,241 | 242.85 |
| `oversub4c` | `pubsub_dual` | 1,170,477.3 `[0.65M..1.41M]` | — | 5.23 / 46.34 | 0.688 (`0.117/0.571`) | 38.44 | 9,688 / 5,638 | 246.94 |
| `oversub4c` | `pubsub_single` | 1,090,397.9 `[0.80M..1.28M]` | −6.8% / −4.3% (`2/4`) | 5.48 / 60.14 | 0.727 (`0.125/0.615`) | 39.21 | 8,530 / 4,642 | 242.85 |

Takeaway: single `Channel(4096)` does not claim a speedup over dual-channel at `n=4` (`−1.2%` / `−5.6%` `1/4` on `normal`, `−6.8%` / `−4.3%` `2/4` on `oversub4c`, overlapping `[min..max]` ranges); it is kept strictly as a simplification that deletes `79 / 83` eff/phys LOC, the upgrade mutex, atomic checks, and dual queues, and shrinks the stripped binary by `4,096 B` (`246,944 → 242,848 B`). Note also that in the larger `n=8` Experiment B below, `pion_aio_new` (single-channel at `5299ae32`) cuts `pubsub_mesh normal` RSS by `−13.5%` and outperforms `pion_aio_base` on `pubsub_mesh oversub4c` by `+19.9%` / `+22.0%` (`7/8`).

## Experiment B: balanced 10/10 2-cycle Williams 8-round A/B (320 runs)

Host: **AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122+deb13-amd64, glibc 2.41, Python 3.13.5**, `4` workers/node. Variants: `A = pion_aio_base` (`1332916` + `aio 9728de52`), `B = pion_aio_new` (PR #11 + `aio 5299ae32`), `C = pion` (hand-written epoll), `D = go` (`go1.24.4`). All three Pion variants were compiled with the exact same **`pionc 0.3.1` (`fad3cb8cf7`)** and executed with identical binaries across all 320 runs (SHA-256 verified by `--summarize`).

Each of the 10 `(scenario, regime)` cells ran two full 4-round Williams cycles independently: cycle 1 (`r1: A B D C`, `r2: B C A D`, `r3: C D B A`, `r4: D A C B`) and cycle 2 (`r5..r8` repeating the cycle). `--summarize` verified **position counts `[2, 2, 2, 2]`** and **pairwise precedence `4:4`** for every variant pair in every cell.

Audit & quiet gate: **320/320** runs passed `cpu_before_pct < 30.0%` (`0.00%–28.94%`, median **`2.08%`**; **`280/320 < 15%`**), `cpu_after_pct` `0.00%–82.57%` (median **`0.94%`**; **`313/320 < 30%`**, **`319/320 < 60%`**; single `>= 60%` run: `gateway_mesh oversub4c r1 go`, `11.69%→82.57%`, retained unaltered), `errors == 0`, all `node_exit == 0`, all **`576`** `pion_aio` nodes `io_uring_fds >= 1`, all `pubsub_mesh` `xor_ok == true`, all `raft_log` 3-node state hashes verified via `run_one.validate_raft_stat`, and all `oversub4c` runs verified `cluster_cpuset=0-3`, `harness_cpuset=4-7`, `burners_alive=4`.

Comparison column reports **`ratio of medians` / `median of same-round paired ratios` (`same-round wins W/8`)** for `pion_aio_new` vs each reference. `CPU s` is summed `ru_utime + ru_stime`; `RSS MiB` is median `total_rss_mb`; `Stripped KB` uses decimal KB (`bytes / 1000`). For `pubsub_mesh`, P50 covers all deliveries and P99 (`rem`) covers cross-node deliveries only; for `gateway_mesh*`, `H:` is median heavy P99 (ms).

| Scenario / regime | Variant | Throughput med `[min..max]` | `new` vs ref med-ratio / paired-med (`W/8`) | P50 / P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw | Stripped KB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | `pion_aio_base` | **287,755.8** `[220.5k..327.6k]` | −10.0% / −16.6% (`2/8`) | 0.34 / 16.91 | **1.816** (`0.418/1.401`) | 15.32 | 38,720 / 124 | 197.79 |
| `kv_cluster` `normal` | **`pion_aio_new`** | 258,968.1 `[184.0k..323.4k]` | — | **0.32** / 18.81 | 1.895 (`0.447/1.460`) | 15.60 | 43,704 / 104 | 242.85 |
| `kv_cluster` `normal` | `pion` | 220,955.4 `[166.5k..230.4k]` | **+17.2% / +30.9%** (`6/8`) | 0.58 / 19.39 | 2.100 (`0.343/1.763`) | **7.80** | 58,170 / 165 | 65.50 |
| `kv_cluster` `normal` | `go` | 171,142.0 `[133.7k..217.3k]` | **+51.3% / +39.9%** (`8/8`) | 0.89 / **16.27** | 2.904 (`0.764/2.121`) | 44.23 | 66,195 / 702 | 2,183.46 |
| `kv_cluster` `oversub4c` | `pion_aio_base` | 125,520.9 `[113.4k..144.6k]` | +2.3% / +4.7% (`5/8`) | 1.34 / 9.23 | 1.421 (`0.276/1.128`) | 16.20 | 28,840 / 8,849 | 197.79 |
| `kv_cluster` `oversub4c` | **`pion_aio_new`** | 128,457.6 `[108.3k..145.9k]` | — | **1.18** / 9.13 | **1.383** (`0.268/1.077`) | 16.71 | 30,936 / 9,883 | 242.85 |
| `kv_cluster` `oversub4c` | `pion` | **129,310.2** `[124.6k..152.8k]` | −0.7% / +1.8% (`5/8`) | 1.24 / **8.40** | 1.534 (`0.256/1.256`) | **9.49** | 44,417 / 29,346 | 65.50 |
| `kv_cluster` `oversub4c` | `go` | 70,828.1 `[22.1k..75.0k]` | **+81.4% / +85.8%** (`8/8`) | 2.69 / 14.19 | 1.878 (`0.535/1.379`) | 45.46 | 29,284 / 5,924 | 2,183.46 |
| `pubsub_mesh` `normal` | `pion_aio_base` | 2,180,996.8 `[1.64M..3.23M]` | −3.5% / −2.2% (`4/8`) | 1.35 / **32.35** (`rem`) | 0.917 (`0.145/0.770`) | 38.54 | 7,864 / 914 | 197.79 |
| `pubsub_mesh` `normal` | **`pion_aio_new`** | 2,104,147.4 `[1.57M..3.16M]` | — | 1.45 / 35.74 (`rem`) | **0.895** (`0.195/0.700`) | 33.35 | 10,488 / 1,545 | 242.85 |
| `pubsub_mesh` `normal` | `pion` | **2,950,015.1** `[2.40M..3.13M]` | −28.7% / −20.7% (`1/8`) | 1.28 / 33.62 (`rem`) | 1.114 (`0.186/0.914`) | **19.49** | 6,218 / 5,553 | 65.52 |
| `pubsub_mesh` `normal` | `go` | 2,269,418.5 `[1.92M..2.67M]` | −7.3% / +0.3% (`4/8`) | **0.99** / 35.29 (`rem`) | 1.333 (`0.414/0.953`) | 154.37 | 3,356 / 4,342 | 2,146.60 |
| `pubsub_mesh` `oversub4c` | `pion_aio_base` | 1,181,374.2 `[1.06M..1.58M]` | **+19.9% / +22.0%** (`7/8`) | 3.07 / 27.95 (`rem`) | 0.738 (`0.107/0.641`) | 38.87 | 8,804 / 5,892 | 197.79 |
| `pubsub_mesh` `oversub4c` | **`pion_aio_new`** | 1,416,645.7 `[1.09M..1.68M]` | — | 4.41 / 33.26 (`rem`) | 0.653 (`0.103/0.547`) | 39.14 | 8,072 / 5,136 | 242.85 |
| `pubsub_mesh` `oversub4c` | `pion` | **1,714,155.6** `[1.39M..2.13M]` | −17.4% / −19.8% (`1/8`) | **2.64** / **23.37** (`rem`) | **0.555** (`0.072/0.483`) | **17.20** | 3,700 / 1,349 | 65.52 |
| `pubsub_mesh` `oversub4c` | `go` | 1,225,900.3 `[1.09M..1.33M]` | **+15.6% / +7.7%** (`7/8`) | 3.76 / 59.74 (`rem`) | 0.838 (`0.219/0.632`) | 196.60 | 1,651 / 482 | 2,146.60 |
| `raft_log` `normal` | `pion_aio_base` | 140,898.6 `[123.6k..153.9k]` | **+6.9% / +10.2%** (`6/8`) | 0.35 / 1.57 | **1.103** (`0.238/0.844`) | **29.50** | 18,474 / 43 | 197.79 |
| `raft_log` `normal` | **`pion_aio_new`** | 150,687.0 `[128.8k..175.1k]` | — | 0.29 / **1.09** | 1.179 (`0.270/0.879`) | 29.83 | 20,540 / 35 | 238.75 |
| `raft_log` `normal` | `pion` | **193,388.4** `[164.9k..225.5k]` | −22.1% / −21.2% (`1/8`) | **0.17** / 1.14 | 1.554 (`0.301/1.237`) | 30.25 | 46,308 / 52 | 65.53 |
| `raft_log` `normal` | `go` | 158,843.0 `[142.8k..178.6k]` | −5.1% / +0.0% (`4/8`) | 0.26 / 2.69 | 1.568 (`0.428/1.175`) | 57.41 | 22,793 / 50 | 2,171.17 |
| `raft_log` `oversub4c` | `pion_aio_base` | 45,242.6 `[26.2k..75.0k]` | +13.8% / +3.5% (`4/8`) | 0.91 / 8.31 | 0.982 (`0.246/0.732`) | 30.14 | 14,698 / 5,702 | 197.79 |
| `raft_log` `oversub4c` | **`pion_aio_new`** | 51,469.2 `[24.6k..74.9k]` | — | **0.73** / 10.79 | **0.978** (`0.227/0.747`) | 30.66 | 17,146 / 5,763 | 238.75 |
| `raft_log` `oversub4c` | `pion` | **52,033.2** `[32.2k..92.9k]` | −1.1% / −20.1% (`2/8`) | 0.80 / **7.66** | 1.059 (`0.214/0.836`) | **27.44** | 31,750 / 10,854 | 65.53 |
| `raft_log` `oversub4c` | `go` | 37,724.6 `[18.2k..57.8k]` | **+36.4% / +36.2%** (`6/8`) | 1.10 / 10.07 | 1.272 (`0.430/0.842`) | 59.96 | 9,227 / 1,836 | 2,171.17 |
| `gateway_mesh` `normal` | `pion_aio_base` | 108,668.4 `[91.1k..150.5k]` | +1.0% / +6.9% (`5/8`) | 0.45 / 15.09 (`H:15.07`) | 1.788 (`0.745/1.058`) | 12.06 | 44,600 / 294 | 230.81 |
| `gateway_mesh` `normal` | **`pion_aio_new`** | 109,764.8 `[81.3k..135.6k]` | — | **0.39** / 14.21 (`H:15.19`) | 1.838 (`0.783/1.071`) | 12.88 | 48,337 / 405 | 271.77 |
| `gateway_mesh` `normal` | `pion` | **141,174.5** `[124.5k..164.5k]` | −22.2% / −22.5% (`0/8`) | 0.45 / 9.63 (`H:12.94`) | **1.711** (`0.699/1.020`) | **6.73** | 41,083 / 506 | 90.42 |
| `gateway_mesh` `normal` | `go` | 118,806.6 `[103.4k..133.0k]` | −7.6% / −11.0% (`3/8`) | 0.71 / **6.59** (`H:8.06`) | 2.191 (`1.128/1.085`) | 43.04 | 30,622 / 396 | 2,543.91 |
| `gateway_mesh` `oversub4c` | `pion_aio_base` | 46,662.7 `[42.0k..54.1k]` | +2.5% / +1.6% (`6/8`) | 2.06 / **9.37** (`H:9.94`) | **1.239** (`0.594/0.649`) | 12.90 | 27,352 / 8,146 | 230.81 |
| `gateway_mesh` `oversub4c` | **`pion_aio_new`** | 47,826.2 `[43.6k..50.5k]` | — | **1.85** / 10.74 (`H:11.55`) | 1.246 (`0.599/0.678`) | 13.32 | 30,467 / 8,857 | 271.77 |
| `gateway_mesh` `oversub4c` | `pion` | **48,991.5** `[20.5k..53.2k]` | −2.4% / −0.7% (`4/8`) | 1.94 / 9.85 (`H:9.91`) | 1.285 (`0.562/0.724`) | **7.91** | 32,874 / 13,314 | 90.42 |
| `gateway_mesh` `oversub4c` | `go` | 29,822.0 `[12.3k..32.4k]` | **+60.4% / +60.0%** (`8/8`) | 3.49 / 13.95 (`H:15.11`) | 1.623 (`0.966/0.719`) | 43.91 | 14,282 / 3,140 | 2,543.91 |
| `gateway_mesh_hol` `normal` | `pion_aio_base` | 44,129.9 `[31.6k..46.7k]` | +0.4% / +1.5% (`4/8`) | 1.73 / **15.61** (`H:17.20`) | **1.202** (`0.982/0.223`) | 12.48 | 11,170 / 180 | 230.81 |
| `gateway_mesh_hol` `normal` | **`pion_aio_new`** | 44,285.1 `[38.2k..49.1k]` | — | **1.62** / 17.80 (`H:21.15`) | 1.241 (`0.990/0.263`) | 12.37 | 12,604 / 244 | 271.77 |
| `gateway_mesh_hol` `normal` | `pion` | **46,272.1** `[41.8k..50.8k]` | −4.3% / −7.2% (`2/8`) | 1.72 / 16.05 (`H:20.99`) | 1.240 (`0.982/0.260`) | **6.62** | 9,351 / 225 | 90.42 |
| `gateway_mesh_hol` `normal` | `go` | 32,970.6 `[19.0k..35.6k]` | **+34.3% / +32.6%** (`8/8`) | 2.04 / 18.48 (`H:20.55`) | 1.618 (`1.335/0.280`) | 36.36 | 7,559 / 318 | 2,543.91 |
| `gateway_mesh_hol` `oversub4c` | `pion_aio_base` | 15,206.2 `[12.8k..16.3k]` | +3.3% / +4.2% (`6/8`) | 6.71 / 24.45 (`H:34.64`) | 1.073 (`0.904/0.163`) | 12.85 | 8,212 / 2,416 | 230.81 |
| `gateway_mesh_hol` `oversub4c` | **`pion_aio_new`** | 15,714.5 `[14.8k..16.4k]` | — | 6.67 / 25.15 (`H:33.95`) | 1.083 (`0.905/0.175`) | 13.19 | 8,768 / 2,378 | 271.77 |
| `gateway_mesh_hol` `oversub4c` | `pion` | **16,310.4** `[14.7k..18.1k]` | −3.7% / −4.0% (`3/8`) | **6.51** / **22.91** (`H:32.48`) | **1.055** (`0.882/0.173`) | **7.90** | 6,726 / 1,676 | 90.42 |
| `gateway_mesh_hol` `oversub4c` | `go` | 12,028.1 `[7.8k..12.6k]` | **+30.6% / +31.8%** (`8/8`) | 8.25 / 38.49 (`H:52.54`) | 1.365 (`1.210/0.155`) | 37.21 | 4,434 / 1,463 | 2,543.91 |

Key observations (replacing PR #10's unbalanced estimates):
* **vs `pion_aio_base` (`9728de52`)**: `pion_aio_new` leads median throughput in **8/10** cells, though several cells are modest once run order is balanced: **`pubsub_mesh` `oversub4c` (`+19.9%` / `+22.0%`, `7/8`, CPU `−11.5%`, rem P99 `+19.0%`)**, **`raft_log` `normal` (`+6.9%` / `+10.2%`, `6/8`, P99 `1.57 → 1.09 ms`)**, `raft_log` `oversub4c` (`+13.8%` / `+3.5%`, `4/8`), `gateway_mesh` `oversub4c` (`+2.5%` / `+1.6%`, `6/8`), `gateway_mesh_hol` `oversub4c` (`+3.3%` / `+4.2%`, `6/8`), `gateway_mesh` `normal` (`+1.0%` / `+6.9%`, `5/8`), `kv_cluster` `oversub4c` (`+2.3%` / `+4.7%`, `5/8`), and `gateway_mesh_hol` `normal` (`+0.4%` / `+1.5%`, `4/8`). Two cells trail: **`kv_cluster` `normal` (`−10.0%` / `−16.6%`, `2/8`)** and `pubsub_mesh` `normal` (`−3.5%` / `−2.2%`, `4/8`, though RSS drops **`−13.5%`**, `38.54 → 33.35 MiB`, CPU `−2.4%`, rem P99 `+10.5%`).
* **vs `go` (`go1.24.4`)**: wins **10/10** on **CPU (`−16.1%` to `−34.7%`)** and **RSS (`−48.0%` to `−80.1%`)**, and **7/10** on median throughput (**8/8** on `kv_cluster` `normal`/`oversub4c`, `gateway_mesh` `oversub4c`, `gateway_mesh_hol` `normal`/`oversub4c`; `7/8` on `pubsub_mesh` `oversub4c` with rem P99 `−44.3%`; `6/8` on `raft_log` `oversub4c`). Three `normal` cells are close/lower: `pubsub_mesh` `normal` (`−7.3%` med / `+0.3%` paired, `4/8`), `raft_log` `normal` (`−5.1%` med / `+0.0%` paired, `4/8`), and `gateway_mesh` `normal` (`−7.6%` med / `−11.0%` paired, `3/8`).
* **vs hand-written `pion` (same `pionc 0.3.1`)**: leads `kv_cluster` `normal` (`+17.2%` / `+30.9%`, `6/8`, CPU `−9.7%`) and ties `kv_cluster` `oversub4c` (`−0.7%` / `+1.8%`, `5/8`, CPU `−9.8%`) and `gateway_mesh` `oversub4c` (`−2.4%` / `−0.7%`, `4/8`, CPU `−3.1%`). Trails on `pubsub_mesh` `normal` (`−28.7%` / `−20.7%`, `1/8`), `gateway_mesh` `normal` (`−22.2%` / `−22.5%`, `0/8`), `raft_log` `normal` (`−22.1%` / `−21.2%`, `1/8`), `pubsub_mesh` `oversub4c` (`−17.4%` / `−19.8%`, `1/8`), `raft_log` `oversub4c` (`−1.1%` / `−20.1%`, `2/8`), `gateway_mesh_hol` `normal` (`−4.3%` / `−7.2%`, `2/8`), and `gateway_mesh_hol` `oversub4c` (`−3.7%` / `−4.0%`, `3/8`). RSS is higher than hand-written `pion` in 9/10 cells (`+11.8%` to `+127.5%`; `raft_log normal` is `−1.4%`, `29.83` vs `30.25 MiB`).

## Attribution boundaries (must read before citing deltas)

1. **`9728de52 → 5299ae32` spans 269 `pion-native` commits plus app changes**: 267 commits from `9728de52` to `cca9177e` (incl. PR #918), plus `7af02aa5` (`release(ffmpeg_web): v0.3.15`) and PR #923 (`5299ae32`), alongside application changes in `raft_log` and `pubsub_mesh`. Deltas reflect the combined stack — do not attribute all gains solely to PR #918.
2. **`gateway_mesh` `backend` nodes run with `io_cores=1`**: `run_backend_pool` opens `aio::Io::open(..., cores=1)` (`mode=pool`, `compute_workers=4`), so backend nodes do **not** meet PR #918's multi-core fast-path condition. `gateway`, `auth`, `raft_log`, `kv_cluster`, and `pubsub_mesh` all run with `cores=4`, so sends of `<= 1500 B` satisfying `!others_can(s)` and `LINE_ONE` are eligible for PR #918's fast path (per-workload hit rates were not separately instrumented).
3. **Disabling spin entirely is not a verdict on adaptive backoff**: setting `AWAKE_NS=0, LOOK_ON_NS=0` unconditionally regressed and was abandoned; that result does not prove adaptive spin backoff is ineffective.
4. **Channel initial allocation and batch draining**: `pion_aio_chan.h` starts at `CELLS = 16` slots (`sizeof *c + 16*8` bytes) and doubles on demand, and `pubsub_mesh`'s writer loop already drains up to 64 messages per batch.

## Code size, binaries & SHA-256 (`pionc 0.3.1` `fad3cb8cf7` + `aio 5299ae32`)

| Variant / Package | eff / phys LOC | built / stripped (B) | Unstripped SHA-256 (JSONL match) | Stripped SHA-256 |
| --- | ---: | ---: | --- | --- |
| `pion_aio_new` `kv_cluster` | 150 / 161 (+`wire`) | 277,432 / **242,848** | `60f14567d86f0771e81d746cd5895a753864a850481428d45be53fadd3ef7909` | `1133c0003b8071ac6b40affe7bef6c8c7b0e83d1b783ec1f8b0bb4ae440603ff` |
| `pion_aio_new` `pubsub_mesh` (single) | **376 / 397** (+`wire`) | 278,128 / **242,848** | `79ddfe21dbb51d1dd85c180dd20a9190bdd9c2f06442b85e3a3323a33634ad2d` | `129f174cec238008397744da7ada61f1c49b158c6e2505e8b285ddb867458f74` |
| `pubsub_dual` `pubsub_mesh` (ablation) | 455 / 480 (+`wire`) | 282,440 / 246,944 | `2ee7f64ac52b97f1e37d1b636f6d7ae9ba54dd6226878ab85b33fb0ca1e33e96` | `d914c8f81cacede56e0022279fd940dd9aec34ce76ffc03898fca2a2a20d7d0f` |
| `pion_aio_new` `raft_log` | 460 / 482 (+`wire`) | 274,328 / **238,752** | `af6b5c8e033a1d2752beb84ea52707b8790cc92893584c6e9c5a2638f3ba2210` | `83f8a5ecc6abba20b8040f12ac36a29a501b38eab719ba62ed42d13910a81c5d` |
| `pion_aio_new` `gateway_mesh` | 325 / 357 (+`wire`) | 311,808 / **271,768** | `0aec7a4e4d29b4621925576482e84d32c0ffa304058ebbc35fbc99e10d0cb869` | `7d1b59c10eb71bafa5417c0f06193657dbd58f6b68ecc663f33e4fe38acb436a` |

Reference binaries (same `pionc 0.3.1` `fad3cb8cf7` / `go1.24.4`):
* `pion_aio_base` (`1332916` + `aio 9728de52`) stripped: `kv_cluster` `197,792 B`, `pubsub_mesh` `197,792 B`, `raft_log` `197,792 B`, `gateway_mesh` `230,808 B` (`pion_aio_new` adds `+40,960` to `+45,056 B` over `9728de52` across the 269 `pion-native` commits).
* Hand-written `pion` stripped: `kv_cluster` `65,504 B`, `pubsub_mesh` `65,520 B`, `raft_log` `65,528 B`, `gateway_mesh` `90,424 B`.
* `go` stripped: `kv_cluster` `2,183,460 B`, `pubsub_mesh` `2,146,596 B`, `raft_log` `2,171,172 B`, `gateway_mesh` `2,543,908 B`.

---

# [Superseded by PR #11 balanced 8-round run] `aio` `cca9177e` (multi-core fast small send) + PR #10 (`raft_log` & `pubsub_mesh`, all 10/10 cells)

> **Historical warning (run-order bias — superseded):** The PR #10 dataset ([paired_10x10.jsonl](raw/pion_aio_pr10_cca9177e/paired_10x10.jsonl), retained untouched for auditability) had unbalanced execution ordering: `raft_log` (`normal`/`oversub4c`), `gateway_mesh` (`normal`/`oversub4c`), and `gateway_mesh_hol` (`normal`/`oversub4c`) all executed `pion_aio_base` before `pion_aio_new` **30/30** times (`5/5` per cell), and `gateway_mesh_hol` repeated the exact same variant order **10/10** times (`unique_orders=1`). In addition, the `vs hand-written pion` bullet below omitted `gateway_mesh_hol` `oversub4c` (`+13.1%`, `3/5`), and on `raft_log` `oversub4c` vs `pion`, the ratio-of-medians (`+15.6%`) diverged in sign from the paired same-round median ratio (`−11.9%`, `1/5` wins). All PR #10 comparisons are superseded by the balanced 2-cycle Williams 8-round benchmark above.

**2026-12-30 · `pion-native` `cca9177e970548b7a4c698d67d9f570317118436` (267 commits ahead of `9728de52`, incl. `aio` v0.15.0/v0.15.1 and PR #918 multi-core `io_uring` `fiber_send()` small-packet nonblocking fast path) · Pion `0.3.1` (`fad3cb8cf7`) · Go `1.24.4` · AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122.**

## What changed in this PR

* **Bumped `aio` pin** in `impl/pion_aio/{wire,kv_cluster,pubsub_mesh,raft_log,gateway_mesh}/{pion.toml,pion.lock}` from `9728de52fd70d43db4e7bd1c1f24643a792bcb82` to **`cca9177e970548b7a4c698d67d9f570317118436`**.
* **`impl/pion_aio/raft_log/src/main.pion` (`459 / 481` → `460 / 482` eff/phys LOC)**:
  * Keeps `io.start(group, fn() { run_follower(io, l, c, crc_tab, fstate) })` with `Mutex[FollowerState]` (no inline blocking inside `wire::serve`, so concurrent connections/reconnects never deadlock).
  * Keeps `cores=workers` (`4`) for followers after a 3-round ablation on `aio @ cca9177e` (PR #918's `fiber_send()` fast path only activates when `s->seats != NULL`, i.e., `cores >= 2`):
    * `normal` (median): `c1` `131,926.1` ops/s (`p50=308 us`, `p99=3,529 us`, `s=1.040 s`, `vcsw=20,531`, `ivcsw=68`), `c2` `127,766.1` (`p50=313 us`, `p99=2,370 us`, `s=1.050 s`, `vcsw=20,255`, `ivcsw=46`), **`c4` `128,944.3` (`p50=302 us`, `p99=3,716 us`, `s=0.933 s`, `vcsw=18,551`, `ivcsw=43`)**.
    * `oversub4c` (median): `c1` `43,030.0` ops/s (`p99=20,447 us`, `s=0.807 s`, `ivcsw=9,142`), `c2` `40,818.5` (`p99=10,917 us`, `s=0.834 s`, `ivcsw=8,831`), **`c4` `64,005.8` (+48.7% vs `c1`, `p99=5,719 us` −72.0%, `s=0.751 s`, `ivcsw=7,802`)**.
  * Eliminates the per-`PROP` `req_id` heap `String` copy in `leader_client` by retaining `(req_lo, req_hi)` indices into `r.buf` until `io.take(ch)` returns and emitting via `o.bytes(r.buf, req_lo, req_hi)`; uses `out_str_fast` (`copy_from_string`) for hot reply/AE prefixes.
  * Strict V9 parity preserved: per-line `ACK` `o.flush(io, c)` and per-`ACK` `on_ack`. `scripts/run_one.py` stays identical to `main`.
* **`impl/pion_aio/pubsub_mesh/src/main.pion` (`344 / 362` → `455 / 480` eff/phys LOC)**:
  * Replaces upfront `Channel::new(4096)` per subscriber with `Channel::new(128)` + FIFO-safe lazy upgrade to `Channel::new(4096)` on saturation (closing `fast` while retaining buffered items so late producers cannot jump ahead of `slow`).
  * Shrinks `writer_loop` out buffer `16 KiB` → `4 KiB` and `client_conn` out buffer `4 KiB` → `256 B`, keeps `client_conn` reader at `capacity=16384` (hard line-length limit for up to 16 KiB `PUB` lines), and lazily allocates publisher `tmp`/`cache`.
  * Hardens subscriber `QUIT` concurrency (no `"BYE\n"` enqueued into potentially full channels): calls `unsubscribe_all(b, sub_id, sub_topics)` and clears `sub_topics` **outside** `up_mu` (no lock-order inversion with `b.topics`), then inside `up_mu.with_lock` sets `u.closed = true`, `u.send_bye = true`, and `sub.upgraded.store(1)` and immediately closes `sub.fast` (and `sch` if upgraded); `sub_writer_loop` drains `sub.fast` and `u.slow` completely and only then writes `"BYE\n"` once directly when `u.send_bye` is `true` (and normal EOF never emits `"BYE\n"`).
  * Strict V9 parity preserved: per-`PUB` `PUBOK` `o.flush(io, c)`.

**Raw data:** [200 runs JSONL](raw/pion_aio_pr10_cca9177e/paired_10x10.jsonl)

## Paired benchmarks: all 10/10 cells (`n=5` alternating rounds, 4 variants)

Host: **AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122**, `4` workers/node. `pion_aio_base` (`64833f65` + `aio 9728de52`), `pion_aio_new` (PR #10 + `aio cca9177e`), and hand-written `pion` were all compiled with the exact same **`pionc 0.3.1` (`fad3cb8cf7`)**; `go` used **`go1.24.4`**. Scenario order and variant rotation shifted every round and regime order alternated across odd/even rounds.

Audit & quiet gate: **200/200** runs satisfied `cpu_before_pct < 30.0%` (`6.29%–29.96%`, median `18.30%`; `84/200 < 15%`), `cpu_after_pct` `6.07%–51.95%` (median `18.35%`; `168/200 < 30%`, `200/200 < 60%`), `errors == 0`, all `node_exit == 0`, all **360** `pion_aio` nodes `io_uring_fds >= 1`, all `pubsub_mesh` `xor_ok == true`, and all `raft_log` 3-node state hashes verified via `run_one.validate_raft_stat`.

Percentages compare ratios of 5-round medians; `(W x/5)` is same-round throughput wins for `pion_aio_new` over that column. `CPU s` is summed `ru_utime + ru_stime`; `RSS MiB` is median `total_rss_mb`. For `pubsub_mesh`, P50 covers all deliveries and P99 (`rem`) covers cross-node deliveries only; for `gateway_mesh*`, `H:` is median heavy P99 (ms).

| Scenario / regime | Variant | Throughput med `[min..max]` | `new` vs ref (`W/5`) | P50 / P99 (ms) | CPU s (`u/s`) | RSS MiB | vcsw / ivcsw |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | `pion_aio_base` | **274,690.0** `[200.8k..290.2k]` | −6.0% (`2/5`) | **0.37** / 17.00 | 1.956 (`0.435/1.519`) | 15.05 | 38,347 / 219 |
| `kv_cluster` `normal` | **`pion_aio_new`** | 258,183.2 `[168.2k..342.5k]` | — | 0.38 / 17.17 | **1.941** (`0.433/1.471`) | 15.64 | 41,340 / 371 |
| `kv_cluster` `normal` | `pion` | 203,858.1 `[145.0k..242.9k]` | **+26.6%** (`4/5`) | 0.54 / 20.00 | 2.097 (`0.335/1.720`) | **7.77** | 53,679 / 316 |
| `kv_cluster` `normal` | `go` | 187,318.8 `[154.8k..204.2k]` | **+37.8%** (`5/5`) | 0.92 / **10.39** | 2.830 (`0.791/2.027`) | 44.31 | 62,492 / 1,241 |
| `kv_cluster` `oversub4c` | `pion_aio_base` | 114,485.6 `[74.6k..125.1k]` | −4.3% (`2/5`) | 1.29 / 11.18 | **1.485** (`0.314/1.173`) | 16.17 | 32,395 / 9,077 |
| `kv_cluster` `oversub4c` | **`pion_aio_new`** | 109,572.3 `[65.4k..124.7k]` | — | **1.20** / 11.95 | 1.549 (`0.327/1.233`) | 16.69 | 39,319 / 8,886 |
| `kv_cluster` `oversub4c` | `pion` | **115,204.8** `[94.8k..135.2k]` | −4.9% (`1/5`) | 1.31 / **10.82** | 1.710 (`0.291/1.437`) | **9.25** | 42,512 / 25,979 |
| `kv_cluster` `oversub4c` | `go` | 65,044.0 `[47.3k..80.6k]` | **+68.5%** (`5/5`) | 2.74 / 15.56 | 1.888 (`0.547/1.389`) | 45.39 | 28,153 / 7,062 |
| `pubsub_mesh` `normal` | `pion_aio_base` | **2,436,280.9** `[1.45M..2.63M]` | −14.5% (`2/5`) | 3.15 / 46.30 (`rem`) | **0.821** (`0.131/0.695`) | 39.11 | 8,902 / 1,918 |
| `pubsub_mesh` `normal` | **`pion_aio_new`** | 2,083,500.4 `[1.37M..3.11M]` | — | 3.65 / **34.34** (`rem`) | 0.940 (`0.208/0.690`) | 35.12 | 9,358 / 2,746 |
| `pubsub_mesh` `normal` | `pion` | 2,266,220.9 `[1.73M..2.61M]` | −8.1% (`2/5`) | 4.30 / 48.41 (`rem`) | 1.101 (`0.199/0.919`) | **20.78** | 6,588 / 7,934 |
| `pubsub_mesh` `normal` | `go` | 1,973,986.3 `[1.66M..2.45M]` | +5.5% (`3/5`) | **2.11** / 42.74 (`rem`) | 1.225 (`0.350/0.877`) | 163.63 | 3,056 / 6,832 |
| `pubsub_mesh` `oversub4c` | `pion_aio_base` | 1,101,057.5 `[665.7k..1.43M]` | +0.6% (`3/5`) | 2.98 / **24.65** (`rem`) | 0.834 (`0.121/0.723`) | 39.11 | 7,683 / 4,968 |
| `pubsub_mesh` `oversub4c` | **`pion_aio_new`** | 1,107,474.5 `[850.3k..1.33M]` | — | 3.87 / 35.56 (`rem`) | 0.735 (`0.122/0.599`) | 37.12 | 9,737 / 4,463 |
| `pubsub_mesh` `oversub4c` | `pion` | **1,255,932.3** `[830.1k..1.66M]` | −11.8% (`2/5`) | **2.91** / 32.13 (`rem`) | **0.690** (`0.091/0.599`) | **14.16** | 6,354 / 1,496 |
| `pubsub_mesh` `oversub4c` | `go` | 1,063,689.9 `[843.3k..1.13M]` | +4.1% (`4/5`) | 3.72 / 75.20 (`rem`) | 0.948 (`0.313/0.658`) | 189.43 | 1,774 / 505 |
| `raft_log` `normal` | `pion_aio_base` | 114,757.8 `[105.2k..143.6k]` | **+35.4%** (`5/5`) | 0.39 / 3.78 | **1.139** (`0.257/0.892`) | 29.54 | 16,423 / 60 |
| `raft_log` `normal` | **`pion_aio_new`** | 155,363.8 `[141.4k..156.7k]` | — | 0.28 / **2.30** | 1.281 (`0.255/0.978`) | 29.48 | 20,887 / 55 |
| `raft_log` `normal` | `pion` | **177,161.8** `[142.7k..195.2k]` | −12.3% (`1/5`) | **0.20** / 2.44 | 1.555 (`0.369/1.175`) | **28.52** | 42,089 / 171 |
| `raft_log` `normal` | `go` | 145,777.1 `[139.0k..173.0k]` | +6.6% (`3/5`) | 0.27 / 3.79 | 1.669 (`0.463/1.160`) | 56.98 | 24,195 / 74 |
| `raft_log` `oversub4c` | `pion_aio_base` | 60,694.6 `[32.6k..69.6k]` | +6.5% (`3/5`) | 0.57 / **6.53** | **1.094** (`0.248/0.833`) | 30.31 | 19,522 / 8,411 |
| `raft_log` `oversub4c` | **`pion_aio_new`** | **64,611.6** `[23.2k..65.1k]` | — | 0.60 / 6.92 | 1.103 (`0.253/0.840`) | 30.47 | 22,908 / 7,130 |
| `raft_log` `oversub4c` | `pion` | 55,869.4 `[45.8k..86.6k]` | +15.6% (`1/5`) | **0.43** / 20.20 | 1.291 (`0.248/1.094`) | **27.89** | 47,683 / 16,696 |
| `raft_log` `oversub4c` | `go` | 52,506.0 `[37.1k..54.4k]` | **+23.1%** (`4/5`) | 0.79 / 8.21 | 1.281 (`0.451/0.864`) | 59.71 | 11,174 / 2,779 |
| `gateway_mesh` `normal` | `pion_aio_base` | 118,446.7 `[90.0k..131.5k]` | −11.2% (`1/5`) | **0.45** / 14.65 (`H:16.77`) | **1.732** (`0.774/0.977`) | 12.19 | 45,834 / 628 |
| `gateway_mesh` `normal` | **`pion_aio_new`** | 105,201.8 `[70.6k..140.7k]` | — | 0.54 / 12.11 (`H:13.78`) | 1.824 (`0.777/0.969`) | 12.49 | 39,724 / 693 |
| `gateway_mesh` `normal` | `pion` | **125,858.1** `[107.7k..162.6k]` | −16.4% (`2/5`) | 0.54 / 12.36 (`H:11.29`) | 1.747 (`0.672/1.056`) | **6.67** | 39,375 / 1,162 |
| `gateway_mesh` `normal` | `go` | 101,858.2 `[86.0k..114.7k]` | +3.3% (`3/5`) | 0.81 / **9.43** (`H:9.56`) | 2.203 (`1.130/1.080`) | 42.94 | 28,065 / 865 |
| `gateway_mesh` `oversub4c` | `pion_aio_base` | 32,128.7 `[29.1k..47.6k]` | **+37.7%** (`5/5`) | **2.02** / 21.14 (`H:21.91`) | 1.486 (`0.630/0.796`) | 13.05 | 31,870 / 8,970 |
| `gateway_mesh` `oversub4c` | **`pion_aio_new`** | **44,253.6** `[39.1k..50.8k]` | — | 2.07 / **11.17** (`H:12.68`) | **1.309** (`0.630/0.656`) | 13.09 | 28,838 / 9,231 |
| `gateway_mesh` `oversub4c` | `pion` | 42,842.8 `[29.8k..51.8k]` | +3.3% (`4/5`) | 2.13 / 12.73 (`H:14.60`) | 1.416 (`0.594/0.809`) | **7.85** | 34,662 / 13,497 |
| `gateway_mesh` `oversub4c` | `go` | 26,656.3 `[18.3k..29.2k]` | **+66.0%** (`5/5`) | 3.42 / 22.34 (`H:22.87`) | 1.744 (`1.003/0.715`) | 43.95 | 15,940 / 3,489 |
| `gateway_mesh_hol` `normal` | `pion_aio_base` | 32,276.8 `[30.0k..45.6k]` | +11.9% (`3/5`) | 2.65 / **17.70** (`H:19.27`) | 1.237 (`0.986/0.248`) | 12.11 | 10,318 / 640 |
| `gateway_mesh_hol` `normal` | **`pion_aio_new`** | 36,118.3 `[32.1k..40.2k]` | — | **2.03** / 18.27 (`H:19.55`) | 1.239 (`1.000/0.240`) | 12.38 | 10,424 / 454 |
| `gateway_mesh_hol` `normal` | `pion` | **39,530.2** `[32.8k..42.8k]` | −8.6% (`1/5`) | 2.08 / 18.38 (`H:20.92`) | **1.235** (`0.995/0.228`) | **6.54** | 9,473 / 418 |
| `gateway_mesh_hol` `normal` | `go` | 30,865.6 `[21.4k..31.8k]` | **+17.0%** (`5/5`) | 2.63 / 22.63 (`H:26.99`) | 1.660 (`1.376/0.325`) | 34.75 | 6,684 / 511 |
| `gateway_mesh_hol` `oversub4c` | `pion_aio_base` | **13,201.7** `[11.0k..16.7k]` | −4.7% (`2/5`) | 7.72 / 26.71 (`H:41.65`) | **1.115** (`0.940/0.172`) | 13.00 | 8,355 / 2,740 |
| `gateway_mesh_hol` `oversub4c` | **`pion_aio_new`** | 12,581.6 `[9.5k..15.7k]` | — | 7.85 / 32.35 (`H:52.66`) | 1.168 (`0.954/0.189`) | 13.67 | 9,723 / 2,744 |
| `gateway_mesh_hol` `oversub4c` | `pion` | 11,125.0 `[6.1k..16.3k]` | +13.1% (`3/5`) | **6.87** / **25.51** (`H:42.03`) | 1.127 (`0.940/0.183`) | **7.89** | 8,123 / 2,190 |
| `gateway_mesh_hol` `oversub4c` | `go` | 10,629.3 `[7.6k..11.5k]` | **+18.4%** (`5/5`) | 9.40 / 40.81 (`H:52.90`) | 1.471 (`1.266/0.176`) | 37.33 | 4,064 / 1,407 |

Key observations:
* **vs `pion_aio_base` (`9728de52`)**: clear wins on **`raft_log` `normal` (+35.4%, 5/5; P50 −29.5%, P99 −39.1%)** and **`gateway_mesh` `oversub4c` (+37.7%, 5/5; P99 −47.2%, HP99 −42.1%, CPU −11.9%)**; `gateway_mesh_hol` `normal` is `+11.9%` (`3/5`) and `raft_log` `oversub4c` is `+6.5%` (`3/5`). On the re-measured `pubsub_mesh` cells (`capacity=16384` reader, writer-direct `"BYE\n"`): `normal` cuts **RSS −10.2%** (`35.12` vs `39.11 MiB`) and **rem P99 −25.8%** (`34.34` vs `46.30 ms`) at lower median throughput (`−14.5%`, `2/5`; P50 `+15.8%`, CPU `+14.5%`); `oversub4c` has flat throughput (**`+0.6%`, `3/5`**), **RSS −5.1%** (`37.12` vs `39.11 MiB`), and **CPU −11.9%** (`ivcsw −10.2%`), while **P50 rises `+29.9%`** (`3.87` vs `2.98 ms`) and rem P99 rises `+44.3%` (`35.56` vs `24.65 ms`). Four other cells are lower: `kv_cluster` `normal` (`−6.0%`, `2/5`), `kv_cluster` `oversub4c` (`−4.3%`, `2/5`), `gateway_mesh` `normal` (`−11.2%`, `1/5`, though P99 −17.3%/HP99 −17.8%), and `gateway_mesh_hol` `oversub4c` (`−4.7%`, `2/5`).
* **vs `go` (`go1.24.4`)**: **10/10** cells win on throughput (`+3.3%` to `+68.5%`; `5/5` on `kv_cluster` `normal`/`oversub4c`, `gateway_mesh` `oversub4c`, `gateway_mesh_hol` `normal`/`oversub4c`; `4/5` on `raft_log` `oversub4c` and `pubsub_mesh` `oversub4c`), **CPU (−13.9% to −31.4%)**, and **RSS (−48.3% to −80.4%)**. `pubsub_mesh` cuts rem P99 by `−19.6%` (`normal`) / `−52.7%` (`oversub4c`).
* **vs hand-written `pion` (same `pionc 0.3.1`)**: leads `kv_cluster` `normal` (`+26.6%`, `4/5`) and `gateway_mesh` `oversub4c` (`+3.3%`, `4/5`); on `raft_log` `oversub4c` (`+15.6%` median, `1/5`), `pion` hit ~20 ms scheduling stalls in 3/5 rounds vs 2/5 for `pion_aio_new`. Trails in `gateway_mesh` `normal` (`−16.4%`, `2/5`), `raft_log` `normal` (`−12.3%`, `1/5`), `pubsub_mesh` `oversub4c` (`−11.8%`, `2/5`), `gateway_mesh_hol` `normal` (`−8.6%`, `1/5`), `pubsub_mesh` `normal` (`−8.1%`, `2/5`, rem P99 −29.1%, CPU −14.6%), and `kv_cluster` `oversub4c` (`−4.9%`, `1/5`). RSS remains higher than hand-written `pion` in all 10 cells (`+3.4%` to `+162.1%`).

## Code size, binaries & SHA-256 (`pionc 0.3.1` `fad3cb8cf7` + `aio cca9177e`)

| Package | `pion_aio_new` eff / phys | `pion_aio_new` built / stripped | Unstripped SHA-256 (JSONL match) | Stripped SHA-256 |
| --- | ---: | ---: | --- | --- |
| `kv_cluster` | 150 / 161 (+`wire`) | 267,016 / **233,744 B** | `d6f1bd177865eef706d9df57952d4cf7351f156e754d07fe8bbf14755de7fd2f` | `a9dde444c58bb677fe1c5e88888dc779f38a508bacaf00632e2ede0f188acaa7` |
| `pubsub_mesh` | **455 / 480** (+`wire`) | 272,568 / **238,352 B** | `72c1c3c1aceb055f56390b6303fac6a206a13344743ffb14394c611d20223c85` | `3d6dfbf1bb998d2d7ec54a856dfde4259c3f0f6c535e5a555cc01002e5956404` |
| `raft_log` | **460 / 482** (+`wire`) | 263,088 / **228,816 B** | `c19b8719a6a5a5d4b2ab667a63a0c3911ca6090df22e0d9251230c93620985db` | `44a5cce415ae99ad653b1376d3bd605ef75650dbdb33c4187b3771940b545dad` |
| `gateway_mesh` | 325 / 357 (+`wire`) | 300,568 / **261,808 B** | `085a80b706101b1d766855f6ac8d1d9214cfbd785eb3c2f1e9a3300a6d622bad` | `9175bfba0c4f9cae3a2b713693690d6c0e1aad6d86ba5154adcfa4f6a45ccdf6` |

Baseline reference binaries (same `pionc 0.3.1` `fad3cb8cf7` + `aio 9728de52` / hand-written `pion`; `go1.24.4`):
* `pion_aio_base` stripped: `kv_cluster` `192,128 B`, `pubsub_mesh` `193,824 B`, `raft_log` `192,000 B`, `gateway_mesh` `219,840 B` (+`~37–45 KB` from the 267 commits between `aio 9728de52` and `cca9177e`).
* Hand-written `pion` stripped: `kv_cluster` `59,336 B`, `pubsub_mesh` `57,400 B`, `raft_log` `61,680 B`, `gateway_mesh` `78,688 B`.
* `go` stripped: `kv_cluster` `2,179,364 B`, `pubsub_mesh` `2,146,596 B`, `raft_log` `2,171,172 B`, `gateway_mesh` `2,543,908 B`.

---

# [Previous V9 baseline (`aio 9728de52`)] V9 fairness alignment: per-reply flush and per-ACK parity (all 10/10 cells)

**2026-12-28 · V9 fairness alignment (`impl/pion_aio/*` + static guard) · aio `9728de52` · Pion `0.2.1` (`ea02ee82`) · AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122.** To align strictly with `docs/REPORT.md §13.1 / §13.1.1` across all 7 runtimes, we removed all remaining application-level reply/ACK coalescing shortcuts in `impl/pion_aio/`:

* `kv_cluster` shard, `gateway_mesh` auth, `raft_log` follower, and `pubsub_mesh` `PUBOK`: replaced `if (!r.has_line() || o.len >= 4096) && !o.flush(io, c)` with unconditional per-reply `if !o.flush(io, c)` (removed dead `flush_if_tail` and redundant trailing flushes).
* `gateway_mesh` `backend_pool_writer`: removed `done_ch.try_drain(batch, 63)` batching; processes and flushes one `WorkDone` item per `io.take(done_ch)`.
* `raft_log` `follower_reader`: removed `max_ack` coalescing; invokes `on_ack(ld, fid, idx, wakes)` immediately for every parsed `ACK` line (matching Go and hand-written Pion).
* `pubsub_mesh` `writer_loop` (subscriber/peer outbound): **retained** `ch.try_drain(batch, 63)` (cap `64`), matching Go, Elixir, and hand-written Pion identically.
* `impl/pion_aio/verify.py`: added static guard `verify_no_reply_coalescing()` checking all 4 `impl/pion_aio/*/src/main.pion` files for `(!r.has_line(`, `flush_if_tail`, `max_ack`, and `done_ch.try_drain`.

**V9 fairness raw data:** [90 runs JSONL](raw/pion_aio_v9_fair/paired_bench.jsonl)

## Paired benchmarks: all 10/10 cells (`n=3` alternating rounds, median `[min..max]`)

Host: **AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122**, `4` workers/node. Rotation orders alternated across `r1..r3`: `(pion_aio, pion, go)`, `(pion, go, pion_aio)`, `(go, pion_aio, pion)`.

Quiet gate (same thresholds for every runtime): every run required `cpu_before_pct < 30.0%` (`--gate-window 0.5 --poll-sleep 1.0 --max-wait-slot 600.0`). The second condition, which discards and retries any run finishing with `cpu_after_pct >= 60.0%` (up to 3 retries), was added after the first 49 rows had been collected, when their throughput was already visible. Applied back to those rows, it removed three (`cpu_after_pct`; throughput before → after the re-run): `r2_gateway_mesh_normal_pion` (`69.87%`; 170,926.8 → 123,752.4), `r2_kv_cluster_oversub4c_pion_aio` (`67.3%`; 52,077.7 → 98,676.1), and `r2_pubsub_mesh_oversub4c_pion` (`96.45%`; 392,010.7 → 1,055,969.3). One later attempt (`r3_gateway_mesh_hol_oversub4c_pion_aio`, `73.9%`) was also discarded and re-run. With the three original rows kept, throughput vs `pion` would read **−11.8%** instead of −8.5% on `gateway_mesh` `normal`, **−24.6%** instead of −24.0% on `kv_cluster` `oversub4c`, and **+33.1%** instead of −7.8% on `pubsub_mesh` `oversub4c`. All **90/90** final rows satisfy `cpu_before_pct < 30%` (`2.6%–29.9%`, median `18.6%`), `cpu_after_pct < 60%` (`3.1%–50.2%`, median `18.9%`; **69/90** both `<30%`), `errors == 0`, all `node_exit == 0`, all `108` `pion_aio` nodes `io_uring_fds >= 1`, all `pubsub_mesh` `xor_ok == true`, and all `raft_log` 3-node state hashes verified via `run_one.validate_raft_stat`.

Percentages compare ratios of medians. `CPU s` is summed `ru_utime + ru_stime` across cluster nodes; `RSS MiB` is median `total_rss_mb`. For `pubsub_mesh`, P50 covers all deliveries and P99 (`rem`) covers cross-node deliveries only.

| Scenario / regime | Variant | Throughput med `[min..max]` | vs `pion` | vs `go` | P50 / P99 (ms) | CPU s | RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | **`pion_aio`** | **262,763.9** `[231.4k..294.4k]` | **+4.9%** | **+53.8%** | **0.61** / 5.95 | **1.956** | 14.87 |
| `kv_cluster` `normal` | `pion` | 250,578.1 `[242.0k..265.3k]` | — | +46.7% | 0.84 / **4.26** | 2.262 | **8.00** |
| `kv_cluster` `normal` | `go` | 170,856.4 `[131.8k..208.2k]` | −31.8% | — | 1.19 / 5.78 | 3.070 | 37.71 |
| `pubsub_mesh` `normal` | **`pion_aio`** | **3,182,749.0** `[2.81M..3.95M]` | **+28.1%** | **+65.2%** | 4.49 / 25.35 (`rem`) | **0.797** | 37.70 |
| `pubsub_mesh` `normal` | `pion` | 2,484,604.0 `[2.42M..2.72M]` | — | +29.0% | 3.73 / 45.12 (`rem`) | 1.103 | **15.31** |
| `pubsub_mesh` `normal` | `go` | 1,926,416.6 `[1.91M..2.52M]` | −22.5% | — | **1.14 / 21.74** (`rem`) | 1.347 | 140.27 |
| `raft_log` `normal` | **`pion_aio`** | 162,259.5 `[152.0k..165.0k]` | −25.0% | **+3.9%** | 0.37 / **0.86** | **1.221** | 28.94 |
| `raft_log` `normal` | `pion` | **216,429.0** `[191.6k..233.0k]` | — | +38.5% | **0.26** / 1.18 | 1.506 | **27.42** |
| `raft_log` `normal` | `go` | 156,231.3 `[138.4k..174.5k]` | −27.8% | — | 0.33 / 1.98 | 1.747 | 53.56 |
| `gateway_mesh` `normal` | **`pion_aio`** | 120,447.3 `[78.7k..150.1k]` | −8.5% | **+21.2%** | 0.72 / 6.29 | 1.765 | 12.32 |
| `gateway_mesh` `normal` | `pion` | **131,580.6** `[123.8k..136.5k]` | — | +32.4% | **0.64** / 7.48 | **1.677** | **6.89** |
| `gateway_mesh` `normal` | `go` | 99,381.5 `[74.1k..115.0k]` | −24.5% | — | 0.96 / **5.27** | 2.349 | 34.27 |
| `gateway_mesh_hol` `normal` | **`pion_aio`** | **45,856.8** `[33.6k..50.7k]` | **+24.6%** | **+29.4%** | **2.07 / 9.70** (`H:21.11`) | **1.236** | 12.09 |
| `gateway_mesh_hol` `normal` | `pion` | 36,802.5 `[25.6k..46.6k]` | — | +3.9% | 2.61 / 15.88 (`H:18.60`) | 1.243 | **6.98** |
| `gateway_mesh_hol` `normal` | `go` | 35,436.2 `[30.3k..36.8k]` | −3.7% | — | 2.27 / 16.96 (`H:20.26`) | 1.631 | 25.19 |
| `kv_cluster` `oversub4c` | **`pion_aio`** | 98,676.1 `[97.8k..124.1k]` | −24.0% | **+56.4%** | 1.55 / 11.69 | **1.606** | 16.35 |
| `kv_cluster` `oversub4c` | `pion` | **129,753.4** `[85.7k..136.0k]` | — | +105.7% | **1.36 / 9.13** | 1.695 | **9.54** |
| `kv_cluster` `oversub4c` | `go` | 63,090.6 `[58.3k..67.9k]` | −51.4% | — | 3.01 / 15.51 | 2.084 | 40.43 |
| `pubsub_mesh` `oversub4c` | **`pion_aio`** | 973,626.9 `[738.6k..1.07M]` | −7.8% | **+17.0%** | 4.33 / 33.67 (`rem`) | 0.882 | 38.80 |
| `pubsub_mesh` `oversub4c` | `pion` | **1,055,969.3** `[731.7k..1.46M]` | — | +26.9% | **3.15 / 24.25** (`rem`) | **0.853** | **14.87** |
| `pubsub_mesh` `oversub4c` | `go` | 832,401.9 `[624.2k..957.4k]` | −21.2% | — | 4.66 / 70.08 (`rem`) | 1.262 | 187.00 |
| `raft_log` `oversub4c` | **`pion_aio`** | 70,423.7 `[27.7k..72.2k]` | −21.3% | **+53.2%** | 0.62 / **5.94** | **1.025** | 30.29 |
| `raft_log` `oversub4c` | `pion` | **89,445.2** `[66.5k..97.2k]` | — | +94.6% | **0.51** / 6.68 | 1.108 | **28.90** |
| `raft_log` `oversub4c` | `go` | 45,969.4 `[37.4k..59.0k]` | −48.6% | — | 0.97 / 8.32 | 1.302 | 53.97 |
| `gateway_mesh` `oversub4c` | **`pion_aio`** | 36,414.5 `[29.6k..43.3k]` | −16.7% | **+45.4%** | 2.60 / 12.17 | 1.436 | 12.88 |
| `gateway_mesh` `oversub4c` | `pion` | **43,722.6** `[28.1k..53.4k]` | — | +74.6% | **2.26 / 10.26** | **1.366** | **7.84** |
| `gateway_mesh` `oversub4c` | `go` | 25,046.5 `[19.6k..30.9k]` | −42.7% | — | 4.21 / 15.15 | 1.955 | 38.09 |
| `gateway_mesh_hol` `oversub4c` | **`pion_aio`** | 12,017.5 `[10.3k..15.3k]` | −8.1% | **+15.6%** | 8.30 / 31.57 (`H:39.85`) | 1.199 | 13.12 |
| `gateway_mesh_hol` `oversub4c` | `pion` | **13,070.8** `[11.8k..13.9k]` | — | +25.7% | **7.98 / 28.82** (`H:42.37`) | **1.130** | **8.10** |
| `gateway_mesh_hol` `oversub4c` | `go` | 10,399.6 `[8.0k..11.4k]` | −20.4% | — | 9.85 / 38.05 (`H:54.92`) | 1.507 | 27.48 |

Key observations:
* **vs `go`**: CPU (**−20.4% to −40.8%**) and RSS (**−43.9% to −79.3%**) are lower in all 10 cells and in every round. Median throughput is higher in all 10 cells (**+3.9% to +65.2%**), and higher in all 3 rounds in 8 of them; `raft_log` `normal` (+3.9%) is a tie, faster in 1 of 3 rounds, and `raft_log` `oversub4c` is faster in 2 of 3. Median P99 is worse than `go` in 3 cells: `kv_cluster` `normal` (5.95 vs 5.78 ms), `pubsub_mesh` `normal` (25.35 vs 21.74 ms), and `gateway_mesh` `normal` (6.29 vs 5.27 ms).
* **vs hand-written `pion`, throughput**: only three cells point the same way in all 3 rounds: `raft_log` is slower (**−25.0%** `normal`, **−21.3%** `oversub4c`) and `pubsub_mesh` `normal` is faster (**+28.1%**). The `pubsub_mesh` result is not settled: publishers wait for each `PUBOK`, so this change does not affect that path, yet the Slice 7 table below measured **−19.3%** on the same host (`n=4`, slower in 3 of 4 rounds). The other seven cells change sign between rounds, so `n=3` establishes neither a lead nor a loss. In `normal`: `kv_cluster` +4.9% (faster in 2 of 3 rounds), `gateway_mesh` −8.5% (1 of 3), and `gateway_mesh_hol` +24.6% (1 of 3; `pion`'s r2 ran at 25.6k against 46.6k and 36.8k, which pulls its median down). In `oversub4c`: `kv_cluster` −24.0% (1 of 3), `pubsub_mesh` −7.8% (1 of 3), `gateway_mesh` −16.7% (1 of 3), and `gateway_mesh_hol` −8.1% (2 of 3).
* **vs hand-written `pion`, cost**: RSS is higher in all 10 cells and in every round, by about **5%** on `raft_log` and by **62% to 161%** elsewhere. CPU is lower in every round on `kv_cluster` `normal` (**−13.5%**), `pubsub_mesh` `normal` (**−27.8%**), and `raft_log` (**−18.9%** / **−7.5%**). In the other six cells CPU changes sign between rounds, with medians from −5.2% (`kv_cluster` `oversub4c`) to +6.2% (`gateway_mesh_hol` `oversub4c`). P99 changes sign between rounds in 9 of 10 cells; only `pubsub_mesh` `normal` is lower in all three (−6.8%, −2.0%, −61.3%).
* **Transparency note on `aio` transport coalescing**: the application layer now strictly issues one `send` per reply (and per-ACK `on_ack` in `raft_log`). Note that `aio`'s `Io::send` itself coalesces concurrent queued sends on the same connection (`aio/API.md:440`: *"each part goes out whole and in the order of the calls, and those that had to wait go out together"*).

## Code size, binaries & SHA-256 (`ea02ee82` + `aio 9728de52`, V9-aligned)

| Package | `pion_aio` eff / phys | `pion_aio` built / stripped | Unstripped SHA-256 (JSONL match) | Stripped SHA-256 |
| --- | ---: | ---: | --- | --- |
| `kv_cluster` | **150 / 161** (+`wire`) | 229,240 / **197,792 B** | `b75371d1f9806b1aece0fd7f2e8d317944feebc3f13a0e6b59f8ba97e01e3bf0` | `e92d5ea9a95e30dc08c82371482fdd12412b8d3673c7d894ff176232064aff81` |
| `pubsub_mesh` | **344 / 362** (+`wire`) | 233,592 / **201,888 B** | `dc8c9699298a0adfb07b1a155fe8fc16ec5432694f3f0a8ae92923af6b8eb867` | `3a5430466f589b3e0a400ddcfbe1f2b8035cdc92033b114173814a53277c0e52` |
| `raft_log` | **459 / 481** (+`wire`) | 230,432 / **197,792 B** | `5737d2fffa6b656eb7744e2514fa638df548180618259f40632bf702722e290f` | `5bc27807bbea09022f2862efa36228c47246cafb8723b1164795e197207fb011` |
| `gateway_mesh` | **325 / 357** (+`wire`) | 267,640 / **230,808 B** | `cd3d8c49c9f764bcef7f6b254e4935c773460ad8d4bf62d7aff82508ac3cb405` | `8009ac9a8378d56d2b3dbf34083ef5c8668c6dbeb8681e8d136e6275c2ffeb67` |

Shared `impl/pion_aio/wire`: `wire.pion` `244 / 279`, `rpc.pion` `133 / 151` (unchanged). Total unique effective LOC across all 4 scenarios (incl. `wire+rpc` and both `pool` + legacy `in-sched` paths in `gateway_mesh`): **1,655**. The binaries were built from this tree before it was committed, so their `.pion.prov` section records the parent `d1e5e28b`; rebuilding the merged commit gives different SHA-256s but identical `.text` and `.rodata`.

## Operational notes & known boundaries

* **`aio` version pin**: `aio` is pinned to `9728de52` in `impl/pion_aio/*/pion.lock` and upgraded via PR when `pion-native/packages/aio` ships a release; day-to-day chart deltas otherwise reflect Pion compiler changes.
* **Hosts without `io_uring`**: on hosts where `io_uring` is unavailable (e.g., Colab `EPERM`), the daily script automatically degrades to the 6-column chart with an explicit note, and re-baselines (`首日`) the next day when back on an `io_uring`-capable host.
* **Raft `STAT` timeout / shutdown EOF**: `STAT` has no timeout against a silent follower, and an in-flight `STAT` overlapping shutdown may return EOF.

---

# [Pre-V9-alignment coalesced-flush study] Slice 7 (`d1e5e28b`): Linux Pion Fibers on all four scenarios (7-runtime daily integration)

> **Historical note:** Data below (`d1e5e28b`, `b594632a` / `pool`, and `9728de52` baseline) were collected **before** the V9 per-reply flush / per-ACK alignment above and included application-level coalesced flushing and `max_ack` batching. They are retained verbatim for historical reference only.

**2026-12-28 · Slice 7 (`pubsub_mesh` + `raft_log` + 7-runtime daily suite wiring) · aio `9728de52` · Pion `0.2.1` (`ea02ee82`) · AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122.** We implemented `impl/pion_aio/pubsub_mesh` and `impl/pion_aio/raft_log` on top of the untouched `impl/pion_aio/wire` crate and wired `pion_aio` as the 7th runtime into `impl/pion_aio/build_pion_aio.sh`, `scripts/run_one.py`, `scripts/run_all.sh`, `scripts/gen_daily_charts.py`, and `impl/pion_aio/verify.py`. All 54 alternating quiet-gated (`<30%` CPU) benchmark runs completed cleanly (`0` errors, all node exits `0`, all `io_uring_fds >= 1`, all `raft_log` 3-node state hashes verified via `run_one.validate_raft_stat`; `cpu_before_pct` `10.7%–29.6%`, median `21.0%`; `cpu_after_pct` `11.3%–31.3%`, median `21.4%`).

**Slice 7 raw data:** [54 runs JSONL](raw/pion_aio_7rt/paired_bench.jsonl)

## Paired benchmarks: `pubsub_mesh` & `raft_log` (`n=4` alternating rounds, median `[min..max]`)

Host: **AMD Ryzen 7 7745HX (16 threads), Linux 6.12.122**, `4` workers/node. Rotation orders alternated across `r1..r4`: `(pion_aio, pion, go)`, `(go, pion_aio, pion)`, `(pion, go, pion_aio)`, `(pion_aio, go, pion)`. Percentages compare ratios of medians. `CPU s` is summed `ru_utime + ru_stime` across cluster nodes; `RSS MiB` is median `total_rss_mb`.

| Scenario / regime | Variant | Throughput med `[min..max]` | vs `pion` | vs `go` | P50 / P99 (ms) | CPU s | RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `pubsub_mesh` `normal` | **`pion_aio`** | **2,151,131.6** `[1.65M..2.82M]` | **−19.3%** | −4.1% | 2.19 / 17.41 (`rem`) | **0.974** | 37.41 |
| `pubsub_mesh` `normal` | `pion` | 2,666,929.3 `[2.55M..2.77M]` | — | +18.9% | 1.99 / 16.07 (`rem`) | 1.083 | **13.39** |
| `pubsub_mesh` `normal` | `go` | 2,243,038.7 `[2.11M..2.89M]` | −15.9% | — | 2.75 / 18.63 (`rem`) | 1.254 | 149.76 |
| `raft_log` `normal` | **`pion_aio`** | **185,590.4** `[157.1k..216.6k]` | −6.1% | **+30.3%** | 0.27 / 1.95 | **0.861** | 28.39 |
| `raft_log` `normal` | `pion` | 197,556.8 `[171.4k..234.0k]` | — | +38.7% | 0.26 / **1.44** | 1.588 | **26.57** |
| `raft_log` `normal` | `go` | 142,385.0 `[121.6k..159.8k]` | −27.9% | — | 0.35 / 2.65 | 1.791 | 53.40 |
| `pubsub_mesh` `oversub4c` | **`pion_aio`** | **952,442.2** `[832.0k..1.13M]` | **+1.5%** | **+10.7%** | 4.47 / 28.12 (`rem`) | 0.860 | 38.84 |
| `pubsub_mesh` `oversub4c` | `pion` | 938,138.1 `[876.5k..1.18M]` | — | +9.0% | 4.70 / 27.53 (`rem`) | **0.793** | **15.13** |
| `pubsub_mesh` `oversub4c` | `go` | 860,609.1 `[763.5k..893.9k]` | −8.3% | — | 5.97 / 60.88 (`rem`) | 1.227 | 163.76 |
| `raft_log` `oversub4c` | **`pion_aio`** | **89,684.9** `[80.4k..117.0k]` | **+31.2%** | **+114.4%** | 0.43 / **5.22** | **0.644** | 30.63 |
| `raft_log` `oversub4c` | `pion` | 68,366.1 `[61.4k..75.0k]` | — | +63.4% | 0.48 / 7.22 | 1.260 | **27.28** |
| `raft_log` `oversub4c` | `go` | 41,838.8 `[38.1k..45.5k]` | −38.8% | — | 0.96 / 8.93 | 1.448 | 53.82 |

Key observations (reported without omissions):
* **`raft_log`**: wins decisively under `oversub4c` (**+31.2%** throughput, **−27.7%** P99, **−48.9%** CPU vs hand-written `pion`; **+114.4%** throughput, **−41.5%** P99, **−43.1%** RSS vs `go`) and stays close under `normal` (**−6.1%** throughput, **+35.7%** P99, **−45.8%** CPU vs `pion`; **+30.3%** throughput, **−26.4%** P99, **−46.8%** RSS vs `go`).
* **`pubsub_mesh`**: matches/beats both baselines under `oversub4c` (**+1.5%** vs `pion`, **+10.7%** and **−53.8%** `remP99` vs `go`, **−76.3%** RSS vs `go`). Under `normal`, `pion_aio` is **−19.3%** vs `pion` (`−4.1%` vs `go`, `−6.5%` `remP99`, `−75.0%` RSS vs `go`) with wider round-to-round spread (`r1: 2,822,661`, `r2: 2,120,607`, `r3: 2,181,656`, `r4: 1,645,996` vs `pion`'s `2.55M–2.77M`). Total RSS is **37.41 / 38.84 MiB** (**+179.4% / +156.6%** vs `pion`'s `13.39 / 15.13 MiB`, **−75.0% / −76.3%** vs `go`). We kept the reviewed `.pion` binaries untouched for this PR to land the 7-runtime daily suite cleanly; tuning `pubsub_mesh` `normal` variance and RSS is left for a focused follow-up PR.

## `pion_aio` remaining 6-cell smoke (`n=1`, same host, `<30%` CPU)

All 10/10 `pion_aio` cells (`5` scenarios × `normal` / `oversub4c`) completed with `errors=0`, clean exits (`0`), and `io_uring_fds >= 1`.

| Scenario / regime | Throughput | Latency | RSS MiB | Boot ms | CPU before→after |
| --- | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` `normal` | 295,267.4 req/s | P99 13.72 ms | 15.07 | 23.7 | 19.8%→21.9% |
| `gateway_mesh` `normal` | 154,169.0 req/s | fast P99 3.53 ms | 12.42 | 21.9 | 20.4%→28.0% |
| `gateway_mesh_hol` `normal` | 40,228.1 req/s | fast P50/99/999 2.41/11.24/13.90 ms, heavy P99 12.74 ms | 12.11 | 22.8 | 29.2%→26.1% |
| `kv_cluster` `oversub4c` | 98,564.9 req/s | P99 9.33 ms | 16.25 | 23.3 | 29.6%→20.4% |
| `gateway_mesh` `oversub4c` | 45,485.2 req/s | fast P99 9.73 ms | 12.94 | 33.2 | 20.5%→29.6% |
| `gateway_mesh_hol` `oversub4c` | 14,521.5 req/s | fast P50/99/999 6.79/27.29/32.42 ms, heavy P99 38.81 ms | 12.88 | 23.4 | 18.1%→16.9% |

## Slice 7 code size, stripped binaries & SHA-256 (`ea02ee82` + `aio 9728de52`)

Effective LOC excludes blank lines and `//` or `#` comment-only lines.

| Package | `pion_aio` eff / phys | Hand-written `pion` eff / phys | `go` eff / phys | `pion_aio` built / stripped | `pion` stripped | `go` stripped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `kv_cluster` | 151 / 162 (+`wire`) | 876 (total) | 374 (total) | 229,312 / **197,792 B** | 65,520 B | 2,181,216 B |
| `pubsub_mesh` | **344 / 362** (+`wire`) | 882 / 934 | 205 / 224 | 233,664 / **201,888 B** | 65,536 B | 2,145,248 B |
| `raft_log` | **475 / 498** (+`wire`) | 1,050 / 1,105 | 285 / 307 | 230,504 / **197,792 B** | 65,528 B | 2,169,504 B |
| `gateway_mesh` | 351 / 383 (+`wire`) | 833 (total) | 340 (total) | 267,896 / **230,808 B** | 90,440 B | 2,545,664 B |

Shared `impl/pion_aio/wire`: `wire.pion` `244 / 279`, `rpc.pion` `133 / 151` (unchanged). Benchmark binary SHA-256s (exact match to `docs/raw/pion_aio_7rt/paired_bench.jsonl`):
* `impl/pion_aio/bin/kv_cluster`: `d3067067617dc70ebc9804735255ec0e5cd6baeaf9fedb0e8ce0ebdc8a6a6ced`
* `impl/pion_aio/bin/pubsub_mesh`: `cdb351a40a8e8c86ce3f3ccc75ea9cc705a8a3897758292bb8ba79e344f5cf53`
* `impl/pion_aio/bin/raft_log`: `e39391124be68c52c296fe803835b20624588204f495b2dfa0bc7891244d74c0`
* `impl/pion_aio/bin/gateway_mesh`: `558a01801535cceff58ad76574d06949f04bffb634f733744fd89d02b23dcef7`

---

# [Pre-V9-alignment coalesced-flush study] Linux Pion Fibers on KV and gateway

**2026-12-27 · compute-isolated `pool` default backend + reproducible scripts · aio `9728de52` · Pion `0.2.1` (`49b75114`) · 16-thread host + `taskset -c 0-3`.** We switched the `pion_aio` `gateway_mesh` `backend` default path (`check_every == 0` and `PION_AIO_IN_SCHED != 1`) to a **compute-isolated worker pool** (`1` `aio::Fibers` I/O thread + `workers` OS compute threads + a shared bounded `Channel` of capacity `4096`), dispatching **every `WORK` request blindly** (regardless of `kind` or `iters`) onto the compute pool while preserving the legacy in-scheduler path (`cores=workers`) behind `PION_AIO_IN_SCHED=1` or `check_every > 0` for direct comparison. We also checked in the sanitized collector (`bench_final.py`), offline summarizer (`summarize_final.py`, with exact-enumeration 95% paired bootstrap CIs and raw-KiB RSS summation), and seccomp-BPF `epoll` wrapper (`no_uring.c`). Both Pion implementations use the official Pion `v0.2.1` release (`49b75114`). Historically separate from the six-runtime daily suite (`a5f69ee`); `pion_aio` is now wired as the 7th runtime in the daily suite (see top section).

**New pool study:** [Summary table](raw/pion_aio_pool/results.md) · [84 runs JSONL](raw/pion_aio_pool/final_bench.jsonl) · [Metadata & SHA-256](raw/pion_aio_pool/metadata.json) · [Verification log](raw/pion_aio_pool/verify.log)  
**Baseline `9728de52` in-scheduler study:** [Summary table](raw/pion_aio_9728de5/results.md) · [124 runs JSONL](raw/pion_aio_9728de5/final_bench.jsonl) · [Metadata & SHA-256](raw/pion_aio_9728de5/metadata.json) · [Verification log](raw/pion_aio_9728de5/verify.log) · [Previous 4-vCPU study (`79ca3d0`)](https://github.com/AFK-surf/netbench/blob/a5f69eef81a6bc61f9a6b18c0e416bddac2d4432/docs/PION_AIO.md)

## Headline findings (compute-isolated `pool` default, base `7e31df13`)

* **4b (`gateway_mesh_hol`, 2M heavy iters) now matches hand-written Pion on both topologies and cuts heavy P99 by more than half vs in-scheduler `ce=262144`.**
  * On **16 logical CPUs** (`n=6`, 6/6 both-quiet `<30%`): `pion_aio` (pool) reached **49,008.1 req/s** vs **48,671.0** for hand-written Pion (**+0.7%** ratio of medians; **+2.7% `[−3.7, +9.4]`** paired same-round, **3/2/1** W/T/L at a ±3% band), fast P99 **8.22 vs 7.89 ms** (**+4.2% `[−14.7, +17.5]`**), heavy P99 **10.46 vs 11.27 ms** (**−4.7% `[−14.8, +15.5]`**), CPU **1.167 vs 1.183 s** (**−1.0%**), and RSS **12.09 MiB**. Compared head-to-head against in-scheduler `pion_aio_insched/262144` in the same rounds, pool cut heavy P99 by **−56.8% `[−65.3, −37.0]`** (all 6/6 rounds faster: `−59.8%, −41.1%, −63.6%, −67.0%, −32.9%, −53.8%`) with **+7.5% `[−0.5, +16.4]`** QPS (**4/1/1**) and **−11.0%** fast P99. Compared against `pion_aio_insched/0`, pool gained **+29.2% `[+26.6, +43.1]`** QPS (**6/0/0**), **−42.1%** fast P99, and **−30.8%** heavy P99.
  * On **`4c` (`taskset -c 0-3`, `n=4`)**: `pion_aio` (pool) reached **21,721.2 req/s** vs **21,869.4** for hand-written Pion (**−0.7%** ratio and paired `[−16.6, +6.2]`, **1/2/1**), fast P99 **15.63 vs 16.09 ms** (**+2.9% `[−16.3, +28.0]`**), heavy P99 **22.40 vs 22.87 ms** (**−2.1% `[−25.0, +27.4]`**), CPU **−1.1%**, and RSS **12.63 MiB** (down from `15.02 MiB` for `insched/262144`). Against `insched/262144` in the same rounds, pool improved QPS **+13.0% `[+0.3, +18.6]` (3/1/0)**, fast P99 **−21.1%**, and heavy P99 **−42.7% `[−47.1, −31.5]`** (`r1–r2` of `insched/262144` had post-run bursts `44.2%/44.1%`; on the two quiet rounds `r3–r4`, pool heavy P99 was `22.95/19.12 ms` vs `insched/262144` `33.53/36.13 ms`).
* **4a (`gateway_mesh`, 200k heavy iters) leads hand-written Pion on both topologies and beats Go on `16c`.** On `16c` (`n=6`, 6/6 both-quiet `<20%`), `pion_aio` (pool) served **198,152.3 req/s** vs **156,960.1** (**+26.2%** ratio, **+24.5% `[+12.4, +39.0]`** paired, **5/1/0**), fast P99 **3.14 vs 4.49 ms** (**−42.8% `[−47.8, +24.8]`**, per-round `[−50.2%..+46.6%]`), heavy P99 **3.14 vs 5.10 ms** (**−47.8% `[−57.2, +11.0]`**, per-round `[−59.5%..+11.2%]`), CPU **1.379 vs 1.667 s** (**−18.4%**), and RSS **12.04 MiB**. On `4c` (`n=4`, 4/4 both-quiet `<20%`), pool reached **81,186.8 vs 74,656.8 req/s** (**+8.7%** ratio, **+8.2% `[−13.8, +22.8]`** paired, **3/0/1**), fast P99 **4.53 vs 5.50 ms** (**−6.0%**), heavy P99 **5.14 vs 6.03 ms** (**−6.9%**), and CPU **−10.4%**.
* **Wins versus Go are scoped to `16c` (Go was not benchmarked on `4c`).** On `16c`, `pion_aio` (pool) beat Go in **6/6** rounds on both 4a (**+70.7% `[+50.8, +84.5]`** QPS, **−36.5%** fast P99, **−40.4%** CPU, **−65.8%** RSS) and 4b (**+39.6% `[+27.0, +55.0]`** QPS, **−47.8%** fast P99, **−45.9%** heavy P99, **−27.5%** CPU, **−55.3%** RSS). Reused `beamc` daily `2026-12-28` rows (`f8a36b0a`, marked `beamc*`, excluded from `TOTAL_ROWS=84`) trailed `pion_aio` (pool) by ratio of medians on 16c 4a (**127,553.5 vs 198,152.3 req/s**, **+55.3%** for pool) and 16c 4b (**41,200.3 vs 49,008.1 req/s**, **+19.0%**, heavy P99 **105.80 vs 10.46 ms**).
* **Kernel thread audit (active business threads `1 + 4` equal; total snapshot `6` vs `5` due to detached `stall_watch`).** Every run audited `/proc/<child>/status` `Threads:` against `/proc/<child>/task` count:
  * Hand-written `pion` `backend`: **`5/5/5`** total OS threads (`1` epoll I/O + `4` OS compute).
  * `pion_aio` `pool` `backend`: **`1 + 4` active business threads** (`1` `io_cqring_wait` I/O scheduler thread with `io_cores=1` + `4` OS compute threads with `compute_workers=4`, equal to hand-written `pion`), and **`6/6/6` total OS threads in the startup snapshot** across all `20` pool runs (`40` backend nodes, `1` `io_uring` ring each). Total threads are **not** claimed equal (`6` vs `5`): the 6th thread is `aio`'s process-level detached **`stall_watch`** monitor/reaper thread (`pion-native` `9728de52`: `pion_aio_fiber.h:2486-2493,1653,1693,1712-1727`, `pion_aio.c:1841-1849`), which exits when `g_watched`, `g_stacks.n`, and `rings_left()` are all zero. `127.0.0.1` uses `AI_NUMERICHOST | AI_NUMERICSERV` and does not enter `fiber_lookup` (correcting an earlier `verify.log` label; see the errata note below).
  * `pion_aio` legacy `in-sched` `backend`: **`4/4/4`** (`cores=4`).
* **KV (`kv_cluster`) was not changed in this PR**; see the `9728de52` baseline section below for full KV results (**399,671.6 req/s**, **+38.5%** paired `6/0/0` vs `pion` on `16c`; **+21.4%** paired `3/1/0` on `4c`).
* **Footprint & effective LOC.** Keeping both the new `pool` default and the legacy in-scheduler path gives **`879` combined unique effective LOC** (`975` physical) counting shared `wire` and `rpc` once (`−48.6%` vs hand-written Pion `1,709`; `+23.1%` vs Go `714`; `+11.3%` vs `beamc` `790`). Per-scenario effective LOC incl. `wire+rpc`: KV **`528 / 876`** (`60.3%`, `−39.7%`), gateway **`728 / 833`** (`87.4%`, `−12.6%`). Stripped binaries: `pion_aio/kv_cluster` **`192.38 KB`** (`192,384 B`, `3.23×` hand-written Pion, `−91.2%` vs Go) and `pion_aio/gateway_mesh` **`221.95 KB`** (`221,952 B`, `2.81×` hand-written Pion, `−91.3%` vs Go). Per-run summed peak RSS across all `52` `io_uring` pool-suite runs (raw `total_rss_kb / 1024`) ranged **`11.86–15.48 MiB`** (pool medians **`12.04–12.81 MiB`**, ~`1.7×` hand-written Pion, `55%–66%` smaller than Go, and `~80%` smaller than `beamc*` on `16c`).

## Engineering conclusion: is this a typical `aio` scenario?

* **`kv_cluster` (high-concurrency RPC fan-out, short messages, I/O-bound): yes.** Plain synchronous Fibers code with reusable send buffers and slot-pooled multiplexing beats hand-written epoll Pion in throughput, tail latency, and CPU on both `16c` and `4c`, at `60.3%` of KV's line count.
* **`gateway_mesh` 4a (mixed I/O + moderate 200k-iter compute): strong win with pool isolation.** With `backend` running on `1` Fibers I/O thread + `workers` compute threads, 4a leads hand-written Pion in throughput (`+24.5%` paired `5/1/0` on `16c`, `+8.2%` `3/0/1` on `4c`), CPU (`−18.4%` / `−10.4%`), and median fast/heavy P99 (`−42.8%`/`−47.8%` on `16c`, `−6.0%`/`−6.9%` on `4c`).
* **`gateway_mesh_hol` 4b (heavy 2M-iter CPU): isolate heavy compute on a dedicated worker pool.** Cooperative `io.check()` inside I/O scheduler threads (`ce=262144`) avoids severe HoL stalls and beats Go on `16c`, yet still suffers `+102.5%`–`+119.7%` heavy P99 vs hand-written Pion on `16c` and `+45.5%`–`+61.3%` on `4c`. Offloading all `WORK` requests blindly to `workers` OS threads via a bounded `Channel(4096)` keeps synchronous `aio::Fibers` framing and matches hand-written Pion's throughput, fast P99, and heavy P99 on both `16c` and `4c`.

## Compute-isolated `pool` suite (`84` runs, `base 7e31df13`)

Host: **AMD Ryzen 7 7745HX** (16 logical CPUs, Linux 6.12.122, Debian 13), GCC 14.2.0, Go 1.24.4, official Pion `v0.2.1` (`49b75114`) for both `pion` and `pion_aio`, `aio @ 9728de52`. While `/usr/bin/ld --version` reports GNU `ld` 2.44, `pionc` linked Pion executables with **Debian LLD 19.1.7** (recorded via `.comment` in `metadata.json`).

Gate & audit: slots `1–10` ran under `--max-busy 15 --gate-window 1.0 --poll-sleep 2.0`; resumed slots `11–84` ran under `--max-busy 20 --gate-window 0.5 --poll-sleep 1.0 --max-wait-run 600` (exact `gate_sample_s`, `cpu_busy_pct`, `cpu_during_pct`, `cpu_after_pct`, `load1`, and `load1_after` are stored on every row). All `84/84` runs started below `20%` busy (`6.40%–19.90%`, median `10.96%`), trailing `load1` ranged `6.78–13.12` (median `9.65`), `errors=0`, `336/336` clean node exits, `1,512,000` timed requests (`elapsed_s` `0.1109–0.4358 s`), `52/52` `io_uring` runs (`208` nodes: `40`×1 ring [all `40` pool backends], `4`×2, `112`×3, `52`×4). **82/84** runs had both `cpu_before < 30%` and `cpu_after < 30%`; the only 2 rows with `cpu_after >= 30%` were `4c` `r1–r2` `gateway_mesh_hol` `pion_aio_insched/262144` (`44.2%`, `44.1%`). All `16c` 4a/4b pairs and all `4c` `pion` vs `pion_aio` (pool) pairs are 100% `<30%` both-quiet (`80/84` are also `<20%` both-quiet).

Notation: `vs pion` / `vs go` columns in the absolute tables are **ratio of medians** (`100 × (med(A)/med(B) − 1)`). `Paired same-round` lines report the **median of same-round ratios**, **exact-enumeration 95% bootstrap CI `[p2.5, p97.5]`**, and **W/T/L at a ±3% tie band**. `CPU s` sums `ru_utime + ru_stime` across all 4 nodes; `nvsw` sums voluntary OS context switches; `RSS MiB` is the median of per-run `sum(node_rss_kb) / 1024` (distinct from simultaneous cluster peak RSS). Rows marked `beamc*` reuse the prebuilt daily `2026-12-28` artifacts (`f8a36b0a`) from [`raw/pion_aio_9728de5/final_bench.jsonl`](raw/pion_aio_9728de5/final_bench.jsonl) (same host CPU model, **not** included in `TOTAL_ROWS=84`).

### `gateway_mesh` 4a (`16c`, `n=6`, 200k heavy iters)

| Variant | req/s median `[min..max]` | vs pion (med) | vs go (med) | P50 | P95 | P99 | P99.9 | HP50 | HP99 | CPU s | nvsw | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pion` | 156,960.1 `[137,823.0..190,427.8]` | — | +34.5% | 0.56 | 1.85 | 4.49 | 9.25 | 0.84 | 5.10 | 1.667 | 34,724 | 6.99 |
| **`pion_aio` (pool)** | **198,152.3** `[173,220.0..211,912.2]` | **+26.2%** | **+69.8%** | **0.47** | **1.40** | **3.14** | 6.69 | **0.73** | **3.14** | **1.379** | 29,449 | 12.04 |
| `pion_aio_insched/0` | 180,240.6 `[167,429.8..199,927.5]` | +14.8% | +54.5% | 0.52 | 1.55 | 3.24 | **5.75** | 0.78 | 3.46 | 1.562 | 30,535 | 14.00 |
| `pion_aio_insched/262144` | 186,350.1 `[165,143.3..199,414.4]` | +18.7% | +59.7% | 0.50 | 1.44 | 3.58 | 8.10 | 0.77 | 3.78 | 1.501 | **29,297** | 14.03 |
| `go` | 116,663.2 `[101,252.6..130,699.1]` | −25.7% | — | 0.86 | 2.34 | 4.22 | 7.22 | 1.12 | 4.41 | 2.279 | 32,742 | 35.18 |
| `beamc*` | 127,553.5 `[106,937.4..135,112.9]` | −18.7% | +9.3% | 0.85 | 1.72 | 3.23 | 5.07 | 1.12 | 5.07 | 2.183 | 22,514 | 61.63 |

Paired same-round vs `pion`:
* `pion_aio` (pool): QPS **+24.5% `[+12.4, +39.0]` (5/1/0)**, fast P99 **−42.8% `[−47.8, +24.8]`** (`r1=−50.2%, r2=+3.0%, r3=−45.5%, r4=−40.5%, r5=+46.6%, r6=−45.0%`), heavy P99 **−47.8% `[−57.2, +11.0]`**, CPU **−18.4%**, RSS **+73.0%**.
* `pion_aio_insched/0`: QPS **+18.4% `[+0.1, +31.6]` (5/0/1)**, fast P99 **−12.7% `[−51.4, +35.2]`**, heavy P99 **−22.2%**, CPU **−12.3%**, RSS **+101.8%**.
* `pion_aio_insched/262144`: QPS **+24.6% `[−4.4, +36.7]` (5/0/1)**, fast P99 **−25.7% `[−56.3, +86.6]`**, heavy P99 **−38.9%**, CPU **−12.1%**, RSS **+98.5%**.
* `go`: QPS **−28.9% `[−31.9, −15.8]` (0/0/6)**, fast P99 **+16.3% `[−13.8, +47.3]`**, heavy P99 **+5.6%**, CPU **+37.2%**, RSS **+406.5%**.

Paired same-round vs `go`: `pion_aio` (pool) QPS **+70.7% `[+50.8, +84.5]` (6/0/0)**, fast P99 **−36.5% `[−57.1, −7.8]`**, heavy P99 **−38.3% `[−58.7, +1.5]`**, CPU **−40.4%**, RSS **−65.8%**.

### `gateway_mesh_hol` 4b (`16c`, `n=6`, 2M heavy iters)

| Variant | req/s median `[min..max]` | vs pion (med) | vs go (med) | FP50 | FP95 | FP99 | FP99.9 | HP50 | HP99 | CPU s | nvsw | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pion` | 48,671.0 `[42,313.9..52,583.5]` | — | +33.7% | 2.19 | 5.84 | 7.89 | 9.56 | **4.52** | 11.27 | 1.183 | 8,322 | 6.95 |
| **`pion_aio` (pool)** | **49,008.1** `[47,526.8..54,092.9]` | **+0.7%** | **+34.6%** | 2.14 | 6.67 | 8.22 | 10.29 | 4.57 | **10.46** | **1.167** | 9,222 | 12.09 |
| `pion_aio_insched/0` | 37,236.8 `[35,795.7..40,566.7]` | −23.5% | +2.3% | 2.48 | 9.67 | 14.39 | 17.97 | 5.19 | 15.79 | 1.187 | 9,764 | 13.65 |
| `pion_aio_insched/262144` | 46,338.1 `[42,741.8..49,023.8]` | −4.8% | +27.3% | **1.87** | **5.63** | 8.66 | 11.10 | 7.87 | 24.10 | 1.221 | 9,235 | 13.65 |
| `go` | 36,411.3 `[30,809.5..38,269.8]` | −25.2% | — | 2.08 | 10.42 | 15.95 | 21.92 | 5.44 | 19.36 | 1.625 | 7,414 | 27.12 |
| `beamc*` | 41,200.3 `[36,731.9..42,076.5]` | −15.3% | +13.2% | 0.47 | 1.12 | 2.41 | 5.42 | 34.77 | 105.80 | 1.614 | 7,240 | 59.83 |

Paired same-round vs `pion`:
* `pion_aio` (pool): QPS **+2.7% `[−3.7, +9.4]` (3/2/1)**, fast P99 **+4.2% `[−14.7, +17.5]`**, heavy P99 **−4.7% `[−14.8, +15.5]`**, CPU **−1.0%**, RSS **+74.7%**.
* `pion_aio_insched/0`: QPS **−20.6% `[−31.5, −15.0]` (0/0/6)**, fast P99 **+82.2% `[+26.8, +127.6]`**, heavy P99 **+42.0% `[+16.5, +79.9]`**, CPU **+0.7%**, RSS **+95.4%**.
* `pion_aio_insched/262144`: QPS **−2.5% `[−15.8, +6.1]` (2/1/3)**, fast P99 **+10.4% `[−20.2, +48.0]`**, heavy P99 **+119.7% `[+71.8, +166.6]`**, CPU **+2.8%**, RSS **+96.5%**.
* `go`: QPS **−25.8% `[−36.6, −15.6]` (0/0/6)**, fast P99 **+99.6% `[+84.7, +135.1]`**, heavy P99 **+71.8% `[+54.7, +109.0]`**, CPU **+37.7%**, RSS **+295.6%**.

Paired same-round vs `go`: `pion_aio` (pool) QPS **+39.6% `[+27.0, +55.0]` (6/0/0)**, fast P99 **−47.8% `[−57.8, −45.7]`**, heavy P99 **−45.9% `[−54.0, −32.0]`**, CPU **−27.5%**, RSS **−55.3%**.

Paired same-round `pool` vs `in-sched` (`16c` 4b):
* vs `pion_aio_insched/0`: QPS **+29.2% `[+26.6, +43.1]` (6/0/0)**, fast P99 **−42.1% `[−48.9, −33.0]`**, heavy P99 **−30.8% `[−42.8, −19.2]`**, CPU **−2.2%**.
* vs `pion_aio_insched/262144`: QPS **+7.5% `[−0.5, +16.4]` (4/1/1)**, fast P99 **−11.0% `[−28.3, +28.4]`**, heavy P99 **−56.8% `[−65.3, −37.0]`**, CPU **−3.8%**.

### `4c` constrained (`taskset -c 0-3`, `n=4` alternating rounds)

Both the 4 cluster nodes and the C load generator were pinned to logical CPUs `0-3` via `taskset -c 0-3` (distinct from `scripts/run_one.py`'s `oversub4c` mode and from an isolated 4-vCPU VM). Go was not run on `4c`.

| Scenario | Variant | req/s median `[min..max]` | vs pion (med) | P50 | P95 | P99 | P99.9 | HP50 | HP99 | CPU s | nvsw | RSS MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4a | `pion` | 74,656.8 `[68,833.3..90,338.8]` | — | 1.48 | 3.25 | 5.50 | 7.83 | 1.83 | 6.03 | 1.275 | 24,192 | 7.65 |
| 4a | **`pion_aio` (pool)** | 81,186.8 `[76,001.6..85,471.1]` | +8.7% | 1.35 | 3.29 | **4.53** | **6.19** | 1.66 | **5.14** | **1.150** | 25,738 | 12.81 |
| 4a | `pion_aio_insched/262144` | **84,268.5** `[74,438.1..90,827.0]` | **+12.9%** | **1.26** | **3.15** | 5.13 | 8.48 | **1.60** | 5.80 | 1.248 | 27,073 | 15.37 |
| 4b | `pion` | **21,869.4** `[21,374.0..22,541.4]` | — | **4.92** | 12.51 | 16.09 | 19.56 | **8.84** | 22.87 | 1.095 | 9,708 | 7.66 |
| 4b | **`pion_aio` (pool)** | 21,721.2 `[18,798.9..22,704.1]` | −0.7% | 4.96 | **12.22** | **15.63** | **18.68** | 8.93 | **22.40** | **1.085** | **8,644** | 12.63 |
| 4b | `pion_aio_insched/262144` | 19,769.9 `[15,850.7..21,401.8]` | −9.6% | 5.09 | 14.28 | 18.18 | 26.09 | 12.19 | 38.12 | 1.174 | 8,762 | 15.02 |

Paired same-round vs `pion` on `4c`:
* **4a `pion_aio` (pool)**: QPS **+8.2% `[−13.8, +22.8]` (3/0/1)**, fast P99 **−6.0% `[−56.7, +31.1]`**, heavy P99 **−6.9% `[−48.6, +28.4]`**, CPU **−10.4%**, RSS **+66.8%**.
* **4a `insched/262144`**: QPS **+9.4% `[+0.5, +15.2]` (3/1/0)**, fast P99 **−2.6% `[−24.9, +14.7]`**, heavy P99 **−6.0%**, CPU **−5.5%**, RSS **+100.2%**.
* **4b `pion_aio` (pool)**: QPS **−0.7% `[−16.6, +6.2]` (1/2/1)**, fast P99 **+2.9% `[−16.3, +28.0]`**, heavy P99 **−2.1% `[−25.0, +27.4]`**, CPU **−1.1%**, RSS **+64.9%**.
* **4b `insched/262144`**: QPS **−8.6% `[−29.7, −1.9]` (0/1/3)**, fast P99 **+18.2% `[+6.7, +93.7]`**, heavy P99 **+61.3% `[+41.7, +112.1]`**, CPU **+7.3%**, RSS **+96.2%**.

Paired same-round `pool` vs `insched/262144` on `4c`: 4a QPS **−1.0% `[−14.3, +6.6]` (1/1/2)**, fast P99 **−2.1%**, heavy P99 **−7.9%**; 4b QPS **+13.0% `[+0.3, +18.6]` (3/1/0)**, fast P99 **−21.1%**, heavy P99 **−42.7% `[−47.1, −31.5]`**.

## [Pre-V9-alignment coalesced-flush study] Baseline `9728de52` in-scheduler study (`124` runs, `base a5f69ee`)

Retained verbatim in [`raw/pion_aio_9728de5/`](raw/pion_aio_9728de5/) for KV, `check_every` sweep, and forced-`epoll` comparisons (`errors=0`, `496/496` clean exits, `123/124` both-quiet `<30%`; only `16c` `r6` `gateway_mesh` `go` had `cpu_after_pct=82.51%`). Offline recomputation via `impl/pion_aio/summarize_final.py` matches all `42` table rows and `25` paired rows identically while adding exact 95% bootstrap CIs and `vs go` `hp99`/`cpu`. Note: `beamc` binaries in this dataset are the prebuilt daily `2026-12-28` AOT artifacts (`f8a36b0a`, exact SHA-256 `b0bdf0f3…` / `0c4e6c7a…`, `18,832,248` / `18,833,144 B`).

### `kv_cluster` (`16c`, `n=6`, 6/6 both-quiet)

| Variant | req/s median `[min..max]` | vs pion (med) | vs go (med) | P50 | P95 | P99 | P99.9 | CPU s | nvsw | RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pion` | 270,164.0 `[257,865.9..300,900.8]` | — | +27.3% | 0.80 | 1.38 | 3.54 | 8.28 | 2.118 | 54,871 | 8.34 |
| **`pion_aio`** | **399,671.6** `[331,446.6..446,849.3]` | **+47.9%** | **+88.3%** | **0.52** | **1.25** | **1.69** | **3.61** | **1.337** | **34,976** | 15.14 |
| `go` | 212,251.0 `[206,913.9..224,244.6]` | −21.4% | — | 1.04 | 2.66 | 3.89 | 6.16 | 2.920 | 76,436 | 44.45 |
| `beamc` | 192,119.8 `[175,882.6..206,104.6]` | −28.9% | −9.5% | 1.14 | 2.42 | 5.30 | 13.37 | 2.734 | 21,393 | 67.34 |

Paired same-round vs `pion`: `pion_aio` QPS **+38.5% `[+28.2, +56.2]` (6/0/0)**, P99 **−36.2% `[−52.7, +8.6]`**, CPU **−35.9%**, RSS **+85.4%**. Paired vs `go` (`16c` only): QPS **+88.3% `[+58.1, +101.0]` (6/0/0)**, P99 **−54.3%**, RSS **−65.9%**. Paired vs `beamc`: QPS **+108.0% (6/0/0)**.

### Key `9728de52` 4a, 4b sweep, forced-`epoll`, and `4c` KV notes

* **`16c` 4a (in-scheduler `pion_aio`)**: **185,392.0 vs 174,655.2 req/s** (**+8.0% `[−2.6, +23.6]`** paired, `4/1/1`), **fast P99** median delta **−29.8%** (wide **fast P99** per-round range **`[−43.3%..+148.1%]`**: `[−41.2, −39.5, −43.3, −20.1, +148.1, +142.1]`, CI `[−42.3, +145.1]`), whereas **heavy P99** median delta was **+6.5%** (per-round **`[−47.8%..+131.9%]`**, CI `[−43.9, +98.0]`). Against `go` on `16c`: **+52.5% (6/0/0)** (`+48.5%` on the 5/5 both-quiet pairs excluding `go` `r6`).
* **`16c` 4b `check_every` sweep vs `ce=0`** (paired median): `65,536` (`io_uring`) **+33.3%** QPS, **−59.5%** fast P99, **+130.6%** heavy P99 (`34.62` vs `10.01 ms` `pion`, **+239.8%**); `262,144` (`io_uring`) **+29.5%** QPS, **−43.1%** fast P99, **+36.8%** heavy P99 (`20.06` vs `10.01 ms` `pion`, **+102.5%**); `524,288` (`io_uring`) **+21.9%** QPS, **−40.2%** fast P99, **−0.9%** heavy P99 (`15.88` vs `10.01 ms` `pion`, **+47.3%**).
* **`io_uring` vs forced `epoll` (`16c` 4b `ce=262144`)**: seccomp-BPF `no_uring.c` (`ENOSYS` on `io_uring_setup`, verified `rings=0` and `reason=epoll, since io_uring_setup: Function not implemented` on every node) yielded **−3.7%** paired QPS (`2/1/3`: `r1=−17.0%, r2=−5.2%, r3=+11.1%, r4=−2.2%, r5=−8.5%, r6=+8.9%`), **−7.1%** fast P99, **+21.9%** heavy P99, **+5.8%** CPU, **+22.9%** voluntary OS context switches, and RSS `11.82` vs `13.75 MiB`.
* **`4c` KV (`n=4`, 4/4 both-quiet)**: `pion_aio` **226,832.2** vs `pion` **192,855.8 req/s** (**+17.6%** ratio, **+21.4%** paired, `3/1/0`), P99 **−12.5%** (`3.73 vs 4.63 ms`), CPU **−22.0%**, RSS `15.87 vs 9.31 MiB`. Full `4c` 4a/4b in-scheduler rows remain in [`raw/pion_aio_9728de5/results.md`](raw/pion_aio_9728de5/results.md).

## Footprint and code size

Measured binaries are release builds on the benchmark host (decimal KB / MB). Although `/usr/bin/ld` reports GNU `ld` 2.44, `pionc v0.2.1` invoked **Debian LLD 19.1.7** (confirmed in `metadata.json`'s `pion_aio_elf_comment`). Effective LOC excludes blank lines and `//` or `#` comment-only lines (sensitive to multi-statement lines).

| Implementation | KV built / stripped | Gateway built / stripped | KV eff LOC | Gateway eff LOC | Combined unique eff LOC |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Pion Fibers (`pool` + `in-sched`, `9728de52`)** | 222.58 / **192.38 KB** | 257.74 / **221.95 KB** | 528 (incl. `wire+rpc`) | 728 (incl. `wire+rpc`) | **879** |
| Pion hand-written (`v0.2.1`) | 71.25 / **59.62 KB** | 94.33 / **78.92 KB** | 876 | 833 | **1,709** |
| Go (`1.24.4`) | 3.31 / **2.18 MB** | 3.85 / **2.54 MB** | 374 | 340 | **714** |
| `beamc` AOT (`f8a36b0a`, daily artifact) | 18.83 / **18.83 MB** | 18.83 / **18.83 MB** | 387 | 403 | **790** |

* **Per-file `pion_aio` effective / physical LOC**: `wire/src/wire.pion` `244 / 279`, `wire/src/rpc.pion` `133 / 151`, `kv_cluster/src/main.pion` `151 / 162`, `gateway_mesh/src/main.pion` `351 / 383` (up from `174 / 187` because the legacy `check_every`/`PION_AIO_IN_SCHED=1` path is kept alongside the new `pool` path).
* **Binary size (stripped)**: `pion_aio` is **3.23×** (`+222.7%`) KV and **2.81×** (`+181.2%`) gateway relative to hand-written Pion, while staying **91.2%–91.3% smaller** than Go and **98.8%–99.0% smaller** than `beamc`.

## What changed in this PR

* **Compute-isolated `pool` backend ([`gateway_mesh/src/main.pion`](../impl/pion_aio/gateway_mesh/src/main.pion))**:
  * Default mode (`check_every == 0` and `PION_AIO_IN_SCHED != 1`) opens `aio::Io::open(w, backend=aio::Backend::Fibers, cores=1)` (printing `role=backend backend=fibers io_cores=1 compute_workers=<workers> check_every=0 mode=pool reason=<reason>`) and spawns exactly `workers` OS compute threads in `scope(w, ...)` draining a shared bounded `work_ch : Channel[WorkJob]::new(4096)`.
  * Every `WORK` request is blindly enqueued (no `kind`/`iters` routing) and computed with `compute_work_plain(seed, iters)` (zero `io.check()` yields), sending `WorkDone { kind, id_raw, digest }` back to the connection's bounded `done_ch : Channel[WorkDone]::new(4096)`.
  * Each TCP connection runs one reader fiber + one writer fiber inside `io.group`: the writer takes the first reply via `io.take(done_ch)`, non-blockingly drains up to `63` additional immediately ready items with `done_ch.try_drain(batch, 63)`, formats into a reusable `wire::Out`, and calls `o.flush(io, c)` once per batch.
  * Disconnect/EOF/bad-frame handling closes `done_ch` on exit (in Pion `0.2.1`, `Channel::send` on a closed channel returns `false` immediately without blocking or panicking) and flushes already-submitted legal replies via an `END` sentinel (`kind: 2`) before closing. `QUIT` routes `BYE <id>\n` through `done_ch` (`kind: 1`), closes the listener, runs `io.shutdown()`, closes `work_ch`, and joins all `workers` compute threads cleanly before exiting `0`. Matching hand-written `pion` and the benchmark harness contract, `QUIT` assumes prior in-flight responses have already been received (it does not guarantee draining still-in-flight `WORK` on the same link before sending `BYE`).
  * Legacy in-scheduler mode (`cores=workers`) remains available via `PION_AIO_IN_SCHED=1` or `check_every > 0`.
* **Runner & legacy validator banner checks ([`scripts/run_one.py`](../scripts/run_one.py), [`impl/pion_aio/bench.py`](../impl/pion_aio/bench.py))**: `scripts/run_one.py:385-386` invokes `aio_info()` whenever `runtime == "pion_aio"` (not only when `audit_nodes` is set); `aio_info()` was updated to accept `io_cores=1 compute_workers={workers} check_every=0 mode=pool` while still requiring `rings >= 1`. `impl/pion_aio/bench.py`'s `validate()` (shared with `summary.py` and `send_control.py`) now accepts both legacy `cores={workers}` and `pool` banners for `backend` nodes when `check_every == 0`, while still rejecting bad roles, wrong worker counts, nonzero `check_every` mixed with `pool`, and `io_uring_fds <= 0`. Zero changes to the 6 daily runtimes, `harness/`, or any other path.
* **Reproducible tooling checked in**:
  * [`impl/pion_aio/bench_final.py`](../impl/pion_aio/bench_final.py): sanitized alternating paired collector with `/proc/stat` CPU gate, strict JSONL resume validation (checking `sut_binary_sha256`, `harness_binary_sha256`, `workers_per_node`, `cluster_cpuset`/`harness_cpuset`, `in_sched`, and `aio` banner/rings), `(r - 1) % 3` scenario rotation in `full9728` matching `9728de52` 124/124, `/proc/<child>/status` `Threads:` == `/proc/<child>/task` audit, `io_uring` fd check, metadata/SHA-256 writer, and `--selftest` regression checks.
  * [`impl/pion_aio/summarize_final.py`](../impl/pion_aio/summarize_final.py): offline summarizer with strict row validation (duplicate keys, per-node `rings`/`reason`/`banner`/thread counts, `sut_binary_sha256`/`harness_binary_sha256` consistency and `metadata.json` SHA cross-check; prints `VALIDATED_OK` only when clean), exact-enumeration paired 95% bootstrap CIs, raw-KiB RSS summation before rounding, quiet-both sensitivity subset, kernel thread audit, `--ref-beamc` external reference flag, and `--selftest` (bootstrap vs brute-force `n^n` plus negative tampering cases).
  * [`impl/pion_aio/no_uring.c`](../impl/pion_aio/no_uring.c): seccomp-BPF wrapper denying `io_uring_setup(2)` with `ENOSYS`.
* **Prior `9728de52` foundations retained unchanged**: reusable `wire::Out` and slice-based `wire::Reader` (`wire.pion`), slot-pooled RPC multiplexer (`rpc.pion`) with non-wrapping 47-bit `Int64` generations and safe `Call::abort` reclaim, strict protocol guards, and `aio` pinned to [`9728de52`](https://github.com/AFK-surf/pion-native/commit/9728de52fd70d43db4e7bd1c1f24643a792bcb82).

## Known boundaries

* **Detached `stall_watch` thread (total snapshot `6` vs `5`)**: active business threads on `pion_aio` `pool` backends are `1 + 4` (equal to hand-written `pion`), but startup snapshots report `6` vs `5` total OS threads because `aio` creates one process-level detached `stall_watch` monitor/reaper thread (`pion-native` `9728de52`: `pion_aio_fiber.h:2486-2493,1653,1693,1712-1727`, `pion_aio.c:1841-1849`, exits when `g_watched`, `g_stacks.n`, and `rings_left()` are all zero). `127.0.0.1` uses `AI_NUMERICHOST | AI_NUMERICSERV` and does not enter `fiber_lookup`. *Errata*: the preserved raw `docs/raw/pion_aio_pool/verify.log` printed `resting fiber_aside lookup` from the original run; `metadata.json`, `bench_final.py`, `verify.py`, and this document carry the corrected `stall_watch` attribution.
* **`QUIT` draining precondition & slow-client backpressure**: matching hand-written `pion` and the benchmark harness contract, `QUIT` is intended for shutdown after prior in-flight responses have been received (it does not guarantee draining still-in-flight `WORK` jobs on the same connection before sending `BYE`). In addition, a single very slow client that fills its `4,096`-slot `done_ch` can backpressure and block the shared OS compute workers; this pool implementation is a same-budget benchmark counterpart, not a production server guaranteeing isolation under arbitrary slow-client backpressure.
* **RPC timeouts / link teardown**: if `AUTH` fails while a `WORK` peer stays open and never replies, the discarded slot stays occupied (no per-call timeout); sustained unresponsive peers can exhaust a link's 65,536 slots. On unknown/duplicate/mismatched reply IDs, `dispatch` closes the entire multiplexed link.
* **Protocol inheritance**: tokens containing spaces break line-based `AUTH` parsing in both baseline and `pion_aio`.
* **Harness vs `verify.py` verification scope**:
  * In the concurrent C KV harness (`harness/bench_kv.c`), each timed request checks HTTP `200` and expected body length (`2 B` for `PUT`, `192 B` for `GET`), accumulates an FNV-1a XOR `resp_hash`, and checks that `GET /digest` returns HTTP `200` (it does **not** compare `resp_hash` or `/digest` against a known reference).
  * In the concurrent C gateway harness (`harness/bench_gateway.c`), `expected_digest` is precomputed per request before the timed loop, and every timed request checks HTTP `200` and exact `digest` match.
  * Exact KV correctness is verified separately in `impl/pion_aio/verify.py` via two checks: **10,000 sequential (`C=1`) requests** verifying exact `resp_hash` XOR `76a116e10aec1c55` alongside `reqs`/`errors`/`puts`/`gets`/`digest` (`verify.py:106-110`), and **256 disjoint keys** verifying each `PUT`/`GET` HTTP `200` response body and the final `GET /digest` shard digest (`verify.py:118-143`).
  * Forced-`epoll` checks observe `rings=0` and `reason=epoll` from the node stderr banner and `/proc/<pid>/fd` rather than auditing the seccomp-BPF filter externally.

## Verification & reproduction

* **`verify.py` coverage ([`verify.py`](../impl/pion_aio/verify.py), [`verify.log`](raw/pion_aio_pool/verify.log))**:
  * `pionc check --locked` passed on all 3 packages (`wire`, `kv_cluster`, `gateway_mesh`) with official Pion `v0.2.1` (`49b75114`).
  * `summarize_final.py --selftest` and `bench_final.py --selftest` pass (exact bootstrap vs brute-force `n^n`, `summarize_final.py` tampering rejections, `bench.validate` legacy/pool banner regressions, `full9728` 106/124 rotation parity, and `bench_final.py` resume rejections).
  * `verify.py --runtimes go,pion,pion_aio` passed end-to-end (note: the preserved `verify.log` contains the pre-errata `resting fiber_aside lookup` print string; `verify.py` now logs `detached stall_watch` and compares the concurrent `WORK 0007` + `WORK 42` echo as an unordered pair): `C=1` KV exact XOR `76a116e10aec1c55`, 256 disjoint keys, `verify_pool_backend()` (256 mixed fast/slow pipelined `WORK` with `SHUT_WR` and out-of-order completion `ooo=True`, thread audit `aio=6->6` vs `pion=5`, `rings=1`, two abrupt RST bursts with 32× 2M-iter jobs in flight, healthy follow-up + `WORK 0007`/`WORK 42` echo, flush-on-error, overflow/malformed frame rejection, clean `QUIT` exit `0`), `verify_insched_env()` (`PION_AIO_IN_SCHED=1`, `cores=4`), `check_every ∈ {32768, 65536, 262144, 524288}`, quorum, `abort_reclaim`, `fragmented_lines`, `protocol_guards`, and `large_puts_and_ci_headers`.
* **Offline recomputation of checked-in datasets** (read-only; does not write to `docs/raw/`):

```sh
python3 impl/pion_aio/summarize_final.py --selftest
python3 impl/pion_aio/bench_final.py --selftest
python3 impl/pion_aio/summarize_final.py \
  docs/raw/pion_aio_pool/final_bench.jsonl \
  docs/raw/pion_aio_pool/metadata.json \
  --ref-beamc docs/raw/pion_aio_9728de5/final_bench.jsonl
python3 impl/pion_aio/summarize_final.py \
  docs/raw/pion_aio_9728de5/final_bench.jsonl \
  docs/raw/pion_aio_9728de5/metadata.json
```

* **Fresh build & collection commands** (always write to a fresh `mktemp -d`; never point `bench_final.py` at checked-in `docs/raw/.../final_bench.jsonl`, because resume skips completed rows and immediately prints `DONE`):

```sh
make -C harness all
gcc -O2 -Wall -Wextra impl/pion_aio/no_uring.c -o impl/pion_aio/no_uring
bash impl/pion/build_pion.sh
bash impl/pion_aio/build_pion_aio.sh
bash impl/go/build_go.sh
python3 impl/pion_aio/verify.py --runtimes go,pion,pion_aio

out=$(mktemp -d)
# Fresh pool comparison suite (84 runs; writes into $out, never into docs/raw/)
python3 impl/pion_aio/bench_final.py "$out/pool.jsonl" \
  --metadata "$out/pool_meta.json" \
  --suite pool --rounds-16c 6 --rounds-4c 4 \
  --max-wait-run 600 --max-busy 20 \
  --gate-window 0.5 --after-window 0.2 --poll-sleep 1.0

# Fresh full9728 matrix: 106 runs by default; 124 runs when both beamc bin_aot binaries are present
# and --include-beamc is passed.
python3 impl/pion_aio/bench_final.py "$out/full9728.jsonl" \
  --metadata "$out/full9728_meta.json" \
  --suite full9728 --rounds-16c 6 --rounds-4c 4 \
  --max-wait-run 600 --max-busy 30 \
  --gate-window 0.5 --after-window 0.2 --poll-sleep 1.0
```
