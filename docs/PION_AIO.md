# Linux Pion Fibers on KV and gateway

**2026-12-27 · aio 0.13.1 · 4 vCPUs.** We updated the opt-in Fibers implementation and removed two application send locks. Both Pion implementations were rebuilt with Pion 0.2.0 for aio's closure ABI. This comparison is separate from the six-runtime daily suite.

[Full results](raw/pion_aio_79ca3d0/results.md) · [168 runs](raw/pion_aio_79ca3d0/formal.jsonl) · [204 paired comparisons](raw/pion_aio_79ca3d0/pairs.csv) · [Send controls](raw/pion_aio_79ca3d0/control.jsonl) · [Per-node data](raw/pion_aio_79ca3d0/nodes.jsonl) · [Build](raw/pion_aio_79ca3d0/build.log)

## Findings

* **KV favored Fibers on this host.** It served 35,318 requests/s, 13.3% above hand-written Pion. P99 fell from 24.50 to 19.56 ms. Fibers won 7 of 12 throughput pairs, tied 3 and lost 2. Its combined peak RSS rose from 8.84 to 16.92 MiB.
* **Keep hand-written Pion as the gateway reference.** It had the highest median throughput in both gateway cases. With cooperative checks off, Fibers served 9.9% fewer requests/s in 4a and 14.9% fewer in 4b. In 4b, fast P99 was 56.74 ms with Fibers and 30.75 ms with hand-written Pion.
* **Choose the check interval based on which requests can wait.** At 65,536 iterations per check, 4b fast P99 fell to 29.91 ms. Heavy P99 rose to 107.71 ms, compared with 61.33 ms with checks off and 48.29 ms for hand-written Pion. Every matched round showed this trade-off against checks off.
* Fibers had higher median throughput than Go and beamc across all five configurations. With checks off in 4b, its fast P99 was higher than both. In every paired comparison its RSS was lower than Go and beamc and higher than hand-written Pion.

**How far these results reach.** In the [previous study](https://github.com/AFK-surf/netbench/blob/3a0e90339f2f987295aff86b9291dfe151e58995/docs/PION_AIO.md) on a 16-thread host, Fibers lost all 70 throughput pairs against Go. With normal affinity and checks off, its median throughput was 33.6% lower in KV, 50.5% lower in 4a and 40.7% lower in 4b. On this four-vCPU VM, the same old source rebuilt with Pion 0.2.0 trailed Go by only 0.3%, 9.8% and 9.1%, respectively. Much of the gap had already closed before the aio changes. This is a rough comparison across two series, and both the host and the Pion toolchain changed between studies. We cannot isolate the host's contribution. The new build has yet to be measured on 16 threads.

Against hand-written Pion, we used the [same paired bootstrap method as for #1559](#limits-of-the-hand-written-pion-comparison) to estimate 95% intervals for the median of 12 same-round changes with checks off. Fibers had higher KV throughput (+9.1%, +0.6% to +20.7%) and higher 4b fast P99 (+81.3%, +19.0% to +101.5%). The throughput intervals span zero in both 4a (−7.1%, −12.4% to +9.0%) and 4b (−14.0%, −28.0% to +15.4%), so neither throughput difference is conclusive. Both Pion implementations used Pion 0.2.0, which already includes [#1559](https://github.com/AFK-surf/pion/pull/1559).

## Throughput, latency and memory

Each cell is the median of 12 runs. A fourth decimal place in milliseconds preserves a half-microsecond median of two whole-microsecond readings. Throughput counts all timed requests. P99 and P99.9 cover all KV requests or only the fast gateway requests. Heavy latency is shown separately. Bare `pion_aio` has checks off. A suffix gives the number of iterations per check. In 4a a heavy job does 200,000 iterations. In the head-of-line (HoL) case 4b it does 2,000,000.

| Case | Implementation | req/s ↑ | P99 ms | P99.9 ms | Heavy P50 ms | Heavy P99 ms | RSS MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| KV | go | 21,209.6 | 36.901 | 51.5745 | — | — | 40.57 |
| KV | pion | 31,176.4 | 24.5035 | 36.8755 | — | — | 8.84 |
| KV | beamc | 23,555.0 | 24.9745 | 32.5245 | — | — | 69.00 |
| KV | pion_aio | 35,317.5 | 19.5645 | 28.3225 | — | — | 16.92 |
| 4a | go | 12,128.8 | 25.712 | 36.286 | 10.143 | 27.7445 | 37.24 |
| 4a | pion | 19,348.6 | 16.5845 | 23.6195 | 6.5305 | 17.3605 | 7.11 |
| 4a | beamc | 15,364.9 | 18.7415 | 25.720 | 8.677 | 21.9275 | 64.94 |
| 4a | pion_aio | 17,442.2 | 17.6325 | 24.2635 | 7.099 | 18.551 | 16.28 |
| 4b | go | 7,100.6 | 51.7545 | 75.1895 | 29.0865 | 73.753 | 27.44 |
| 4b | pion | 9,453.1 | 30.749 | 36.704 | 22.8675 | 48.2905 | 7.22 |
| 4b | beamc | 7,124.2 | 37.8105 | 47.0615 | 51.563 | 219.176 | 63.00 |
| 4b | pion_aio | 8,044.3 | 56.7385 | 73.9745 | 21.409 | 61.3305 | 15.59 |
| 4b | pion_aio/32768 | 9,292.6 | 29.4245 | 38.723 | 44.6525 | 148.695 | 15.38 |
| 4b | pion_aio/65536 | 9,334.8 | 29.906 | 37.6795 | 34.388 | 107.7065 | 15.29 |

Each entry below gives the Fibers change in **req/s / P99 / RSS**, calculated as 100 × (Fibers median / reference median − 1). Negative values favor Fibers for latency and memory. See [per-round wins, ties and losses](raw/pion_aio_79ca3d0/results.md#aio-versus-each-reference) for each comparison.

| Case | Checks | vs hand Pion | vs Go | vs beamc |
| --- | --- | --- | --- | --- |
| KV | off | +13.3% / -20.2% / +91.4% | +66.5% / -47.0% / -58.3% | +49.9% / -21.7% / -75.5% |
| 4a | off | -9.9% / +6.3% / +129.0% | +43.8% / -31.4% / -56.3% | +13.5% / -5.9% / -74.9% |
| 4b | off | -14.9% / +84.5% / +115.8% | +13.3% / +9.6% / -43.2% | +12.9% / +50.1% / -75.3% |
| 4b | 32,768 | -1.7% / -4.3% / +113.0% | +30.9% / -43.1% / -43.9% | +30.4% / -22.2% / -75.6% |
| 4b | 65,536 | -1.3% / -2.7% / +111.6% | +31.5% / -42.2% / -44.3% | +31.0% / -20.9% / -75.7% |

## Head-of-line blocking in 4b

The following percentages are medians of **same-round changes** from checks off. Win / tie / loss (W/T/L) uses a descriptive ±3% tie band. Higher throughput and lower latency or RSS count as wins. Rounds can share a reference measurement, so the counts are correlated. The [round table](raw/pion_aio_79ca3d0/results.md#4b-by-round) gives each observation.

| Interval | req/s | Fast P99 | Fast P99.9 | Heavy P50 | Heavy P99 | Fast P99 W/T/L | Heavy P99 W/T/L |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 32,768 | +11.6% | -44.6% | -41.8% | +103.3% | +154.2% | 11/0/1 | 0/0/12 |
| 65,536 | +12.6% | -45.9% | -49.3% | +53.7% | +77.2% | 12/0/0 | 0/0/12 |

* **65,536** improved fast P99 by 21.7–56.8% in all 12 rounds. Throughput improved in 11 of 12. Heavy P99 worsened by 25.9–251.2%. This was the more consistent of the two intervals for fast requests and had the smaller increase in heavy P99.
* **32,768** had a slightly lower fast P99 median. In round 7, however, fast P99 went from 49.580 to 71.425 ms (+44.1%) even though both post-run CPU readings were below 13%. The median paired increase in heavy P99 was about twice that at the longer interval.

Only 4b varies the interval. The same [compute loop](../impl/pion_aio/gateway_mesh/src/main.pion#L38-L53) runs in chunks. Each fast job has 64 iterations and never calls `io.check()`. At intervals of 32,768 and 65,536, each two-million-iteration job checks 61 and 30 times, respectively. That gives 19,337 or 9,510 opportunities to yield in the timed phase.

[The native check](https://github.com/AFK-surf/pion-native/blob/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio/native/pion_aio.c#L3464-L3469) calls [`fiber_turn`](https://github.com/AFK-surf/pion-native/blob/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio/native/pion_aio_fiber.h#L813-L822) and checks for cancellation. If another task is ready, the current one can go back on the queue. The next task could be another heavy job. The driver measures response time including queuing and computation. It cannot tell how often a check resulted in a switch.

## What changed

All three manifests and lockfiles point to [aio 0.13.1](https://github.com/AFK-surf/pion-native/tree/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio). The [main branch checked on December 27](https://github.com/AFK-surf/pion-native/compare/79ca3d019cd6c168ee1a296a2212ff538595224c...17deffadbb06d1a0d09abd498be3ab00f6ae187c) retains the same send contract and queue. Since 0.13.0, [`Io::send`](https://github.com/AFK-surf/pion-native/blob/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio/src/aio.pion#L716-L740) serializes whole buffers on one connection and can combine queued writes. Each RPC frame fits in **one** send. The [native queue](https://github.com/AFK-surf/pion-native/blob/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio/native/pion_aio_send.h#L1-L24) can gather up to 64 parts or 256 KiB at a time, with a larger part going alone. The old application locks let only one caller at a time reach this queue. We measured end-to-end effects without counting actual batches.

* The [RPC pool](../impl/pion_aio/wire/src/rpc.pion) serves both applications. It registers the request ID and response channel under the pending-map mutex, releases it and sends the frame. One reader per link routes replies by ID. Send failure closes the link without retrying a potentially delivered frame. The reader closes outstanding channels on disconnect.
* Each [compute backend](../impl/pion_aio/gateway_mesh/src/main.pion) can finish work out of order. Tasks now send a full `WOK` reply directly, and the shutdown path sends `BYE` the same way. Neither path takes an application send lock.
* [KV](../impl/pion_aio/kv_cluster/src/main.pion) reads the primary and sends writes in parallel to the primary and next shard. Both acknowledgements must arrive. The gateway overlaps Auth with WORK on backend `seed & 1`. These protocols, the four links per peer, [C clients](../harness) and [node runner](../scripts/run_one.py) are unchanged.

## Separating the dependency upgrade from the send change

We measured three builds in a [separate 12-round series](raw/pion_aio_79ca3d0/control-batches.csv), with checks off and identical compiler, driver and workload. `old` uses the original [9ec636c3](https://github.com/AFK-surf/pion-native/tree/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio) dependency. `locked` upgrades only aio. `current` also removes the two send locks. All six execution orders occur twice. Compare builds within this series, since the current binaries ran at different times from the main table.

* Upgrading aio while retaining the locks increased RSS in all 36 comparisons. The median paired throughput change was +2.5% in KV, −6.6% in 4a and +9.1% in 4b. Fast P99 rose 13.5% in 4a and fell 19.3% in 4b.
* Removing the application locks on **the same aio version** improved throughput and P99 in **all 12 rounds** of both KV and 4a. Median paired throughput rose by 68.9% and 90.2%, respectively. KV peak RSS increased by 2.8%. In 4a, heavy P99 fell by 62.5% and RSS by 4.0%.
* The benefit was smaller in 4b. Throughput rose by 18.2% (10 wins, 1 tie, 1 loss), fast P99 fell by 15.5% and heavy P99 fell by 15.0%. Both latencies worsened in two rounds each. In pairs with both post-run CPU readings below 30%, the throughput changes were +69.6% for KV (11 pairs), +92.5% for 4a (9) and +19.2% for 4b (8).
* With both changes, throughput rose 76.4% in KV, 80.3% in 4a and 25.4% in 4b compared with the original build. RSS also rose by 12.1%, 7.5% and 6.5%, respectively.

In round 12 of 4a, the old binary started 423 seconds after the current binary while we waited for a quiet window. Dropping this round changes the paired throughput / fast P99 medians for the upgrade alone from −6.6% / +13.5% to −3.6% / +12.6%, and for both changes together from +80.3% / −58.4% to +79.1% / −57.9%. The two 0.13.1 builds started 5.5 seconds apart in that round. All tables retain all 12 rounds.

| Case | Build | req/s | P99 ms | Heavy P99 ms | RSS MiB |
|---|---:|---:|---:|---:|---:|
| KV | old | 21,144.0 | 54.7015 | — | 15.088 |
| KV | locked | 22,360.3 | 65.453 | — | 16.447 |
| KV | current | 35,921.4 | 19.8955 | — | 16.973 |
| 4a | old | 10,942.9 | 38.519 | 37.511 | 15.023 |
| 4a | locked | 10,784.9 | 42.1615 | 41.0095 | 16.848 |
| 4a | current | 20,331.0 | 14.561 | 15.711 | 16.090 |
| 4b | old | 6,455.1 | 80.694 | 80.368 | 14.723 |
| 4b | locked | 7,073.2 | 60.3435 | 67.864 | 16.838 |
| 4b | current | 8,282.4 | 54.082 | 60.5625 | 15.436 |

Each cell below gives the median same-round change for the second build and its W/T/L counts. These percentage changes cannot be added to infer the combined effect.

| Case | From | To | req/s | P99 | Heavy P99 | RSS |
|---|---:|---:|---:|---:|---:|---:|
| KV | old | locked | +2.5% (5/4/3) | +5.4% (5/0/7) | — | +9.0% (0/0/12) |
| KV | locked | current | +68.9% (12/0/0) | -69.3% (12/0/0) | — | +2.8% (0/6/6) |
| KV | old | current | +76.4% (12/0/0) | -69.3% (12/0/0) | — | +12.1% (0/0/12) |
| 4a | old | locked | -6.6% (3/2/7) | +13.5% (2/2/8) | +23.8% (3/0/9) | +10.8% (0/0/12) |
| 4a | locked | current | +90.2% (12/0/0) | -64.8% (12/0/0) | -62.5% (12/0/0) | -4.0% (7/5/0) |
| 4a | old | current | +80.3% (12/0/0) | -58.4% (12/0/0) | -54.7% (12/0/0) | +7.5% (0/0/12) |
| 4b | old | locked | +9.1% (9/2/1) | -19.3% (9/1/2) | -1.8% (6/2/4) | +15.1% (0/0/12) |
| 4b | locked | current | +18.2% (10/1/1) | -15.5% (9/1/2) | -15.0% (9/1/2) | -8.2% (10/2/0) |
| 4b | old | current | +25.4% (11/1/0) | -32.2% (12/0/0) | -26.1% (10/0/2) | +6.5% (0/3/9) |

## Footprint

The measured executables are the regular release builds. Sizes use decimal KB and MB. Both beamc strip sizes come from the daily build record. The effective line count excludes blank lines and lines starting with `//` (Pion and Go) or `#` (Elixir). Both Fibers programs include the shared wire module in full.

| Implementation | KV built / stripped | Gateway built / stripped | KV physical / effective LOC | Gateway physical / effective LOC |
|---|---:|---:|---:|---:|
| Pion Fibers | 201.56 / 172.69 KB | 221.54 / 189.32 KB | 394 / 355 | 418 / 375 |
| Pion hand-written | 77.86 / 65.39 KB | 106.57 / 90.30 KB | 939 / 876 | 888 / 833 |
| Go | 3.31 / 2.18 MB | 3.85 / 2.54 MB | 401 / 374 | 357 / 340 |
| beamc AOT | 18.80 / 18.80 MB | 18.80 / 18.80 MB | 481 / 387 | 501 / 403 |

Relative to hand-written Pion, Fibers reduces effective LOC by 59.5% in KV and 55.0% in the gateway. Its stripped executables are 164.1% and 109.6% larger. Compared with Go, the Fibers programs have 5.1% fewer and 10.3% more effective lines, with stripped executables 92.1% and 92.6% smaller. Compared with beamc, both use fewer effective lines (8.3% and 6.9%) and smaller executables (99.1% and 99.0%). Counting shared files once across both programs gives 512 effective lines for Fibers, 1,709 for hand-written Pion, 714 for Go and 790 for beamc. These counts exclude runtime and dependency sources.

Using the same compiler, stripped KV grew from 111.05 KB in the old build to 172.69 KB in both new builds (+55.5%). The stripped gateway grew from 127.70 KB to 193.42 KB after the upgrade and fell to 189.32 KB when both send locks were removed (−2.1% versus locked, +48.2% versus old).

## CPU time and context switches

For each run, add user and system seconds across all four nodes, then take the median across runs. In KV, Fibers used 5.592 CPU seconds against 6.462 for hand-written Pion (−13.5%). In 4a the totals were 4.521 and 4.459 (+1.4%). In 4b the gap widened to 2.375 versus 2.003 (+18.6%) with checks off. At 65,536, Fibers used 2.203 seconds (+10.0%).

The [formal runs](raw/pion_aio_79ca3d0/results.md#absolute-results) also show more voluntary OS context switches in Fibers than in hand-written Pion. For example, the 4b medians were 11,149 with checks off and 8,612.5 at 65,536, against 5,200.5 for hand-written Pion. In the [separate diagnostic run](raw/pion_aio_79ca3d0/results.md#gateway-by-node), the gateway itself accounted for 4,968, 3,801 and 1,254 respectively. These counts include the RSS wrappers and exclude context switches that happen entirely in user space.

The [hand-written coordinator](../impl/pion/kv_cluster/src/main.pion#L565-L622) keeps links and output buffers local to an epoll worker. The [hand-written compute backend](../impl/pion/gateway_mesh/src/main.pion#L335-L365) separates its I/O loop from compute workers. Fibers shares the RPC pool, allocates a channel per call and creates tasks for parallel work. CPU totals alone cannot attribute the difference to one of these mechanisms.

## How much does background activity matter?

These are low-load windows on a shared VM. Before the 168 formal starts, two-second CPU busy readings ranged from 8.07% to 29.97% with a median of 13.17%. The measured phase lasted 0.50–7.28 seconds. After 24 runs the half-second reading reached at least 30%. We retained all runs. A quiet start cannot ensure isolation throughout a run.

To check sensitivity, take the median of same-round changes again using only pairs with **both** post-run CPU readings below 30%. The [CSV](raw/pion_aio_79ca3d0/pairs.csv) includes both readings and start times.

| Fibers vs reference | Quiet pairs / 12 | All req/s | Quiet req/s | All P99 | Quiet P99 |
|---|---:|---:|---:|---:|---:|
| KV vs hand Pion | 9 | +9.1% | +10.5% | -12.6% | -22.9% |
| 4a vs hand Pion | 10 | -7.1% | -9.2% | +6.8% | +8.5% |
| 4b off vs hand Pion | 10 | -14.0% | -14.7% | +81.3% | +88.3% |
| 4b off vs beamc | 7 | +13.3% | -0.9% | +49.3% | +71.7% |
| 4b 65,536 vs hand Pion | 10 | -5.6% | -7.9% | -4.7% | +1.0% |
| 4b 32,768 vs off | 10 | +11.6% | +11.6% | -44.6% | -45.6% |
| 4b 65,536 vs off | 11 | +12.6% | +9.7% | -45.9% | -43.4% |

The size of the 4b throughput advantage over beamc with checks off is particularly sensitive to the subset. At 65,536 the fast P99 difference against hand-written Pion also changes sign. The trade-off between fast and heavy requests persists. In the quiet pairs heavy P99 increases by 154.2% and 78.7% at 32,768 and 65,536.

Round 3 of 4b spanned 2,948 seconds between the first and last starts. We paused the series after beamc and waited for quiet windows on resumption. Hand-written Pion started at 20.0% busy and finished at 86.9%. Only three of the 204 pairs have start times more than ten minutes apart, all against beamc in that round. Dropping those pairs changes the throughput win / tie / loss count against beamc from 51/1/8 to 48/1/8. All 12 pairs of 65,536 versus checks off started within 17 seconds of each other.

## Limits of the hand-written Pion comparison

A separate, read-only comparison of [Pion #1559](https://github.com/AFK-surf/pion/pull/1559) against its first parent found **no stable change on this four-vCPU VM**. Across 12 alternating pairs per case, throughput and fast gateway P99 moved in both directions by more than 3%. The driver and servers shared the same CPUs. Median host CPU busy during the runs was 77.6–88.7% across cases and builds. The opportunities to hand work to an already waiting thread may differ on a larger host. We did not count those handoffs.

The 95% intervals were wide. For example, the paired median throughput change in 4a was +0.70% (−4.40% to +10.78%), and the fast P99 change was −3.12% (−20.13% to +17.96%). In 4b they were +1.35% (−2.92% to +12.12%) and −2.27% (−14.51% to +13.23%). These are percentile bootstrap intervals for the median of 12 same-round percentage changes, resampling pairs. They assume independent rounds and describe only this setup.

**An effect of this change on the 16-thread daily host remains possible. The cause of the three declines in the daily results is still unknown.** The four-implementation tables above use a fixed compiler for both Pion programs.

## Workload and validation

### Coverage

| Series | Runs | Timed requests | Errors | Clean exits | Fibers node starts | CPU busy before, median / max | Post-run CPU ≥30% |
|---|---:|---:|---:|---:|---:|---:|---:|
| Four implementations | 168 | 5,712,000 | 0 | 672 | 240 | 13.17% / 29.97% | 24 |
| Per-node diagnostics | 14 | 476,000 | 0 | 56 | 20 | 13.13% / 20.99% | 0 |
| Send controls | 108 | 4,176,000 | 0 | 432 | 432 | 12.15% / 28.92% | 14 |

All Fibers nodes reported the requested scheduler and had live io_uring descriptors. A separate 12-run smoke test covered 58,000 requests with zero errors and 48 clean exits.

| Workload | Four processes | Connections | Before timing | Timed requests per run |
|---|---|---:|---|---|
| KV | Coordinator + 3 shards | 256 | 1,000 keys, 8,000 warm-ups | 80,000, about 80% GET and 20% PUT |
| 4a | Gateway + Auth + 2 backends | 128 | 2,000 warm-ups | 28,518 fast + 1,482 heavy at 200,000 iterations |
| 4b | Same gateway | 128 | 500 warm-ups | 5,683 fast + 317 heavy at 2,000,000 iterations |

The shared test VM ran Debian 13 with Linux 6.18.71, four paravirtual CPUs and 7.8 GiB of RAM. See [host details](raw/pion_aio_79ca3d0/host.log) and the [batch record](raw/pion_aio_79ca3d0/batches.csv). The cluster and driver share the same four vCPUs, so the normal workload already competes for CPU time.

Loopback HTTP/1.1 uses keep-alive. The load generator uses four pthreads and epoll. The KV driver checks status and body length and records a response XOR and three shard digests. Writes to the same key can finish in different orders, so the formal checks require counts of 661/668/671 and validate the shape of each hash. The gateway driver checks every work digest against a precomputed value. [The percentile calculation](../harness/bench_common.h#L188-L194) selects the sample at zero-based index `floor((n − 1) × p)`. In a 4b run the heavy P99 is the fifth-slowest of 317 requests and the fast P99.9 is the seventh-slowest of 5,683.

[Independent checks](../impl/pion_aio/verify.py) run outside the timed series. See the [verification log](raw/pion_aio_79ca3d0/verify.log) and [smoke runs](raw/pion_aio_79ca3d0/smoke.log).

* A seeded, single-connection KV stream must match a reference model for all four implementations, including the 10,000-request response XOR `76a116e10aec1c55` and final shard digests. A separate 256-client case checks each byte for disjoint keys and the final digest.
* The coordinator also handles 64 outstanding GETs on four persistent links. The fake shard returns replies in reverse order on each link, and each HTTP client must receive the value for its key. A separate write test withholds the second acknowledgement. The Fibers coordinator must wait for it, succeed on a matching reply and fail on either a negative reply or EOF.
* The gateway check verifies counts, signatures and work digests on both backends. The Fibers test also pipelines 256 mixed jobs over **one** connection at each interval. It compares the entire set of reply frames with a reference and each frame's multiplicity, allows out-of-order completion and checks for trailing data at EOF.

### Scheduling and measurement

* The runner requests four workers per node. The hand-written Pion compute backend also runs an I/O loop, Go uses `GOMAXPROCS=4` and beamc uses `BEAMRT_SCHEDULERS=4`. Fibers requests four scheduler threads per node and uses the [default limit of 1,024 tasks](https://github.com/AFK-surf/pion-native/blob/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio/src/aio.pion#L246-L257). A failed task launch in the [accept loop](../impl/pion_aio/wire/src/wire.pion#L34-L55) ends the node. Recheck this limit before increasing concurrency. The runner verifies the Fibers backend and live io_uring descriptors for every aio process at startup. Descriptor counts do not measure kernel operations.
* `normal` leaves affinity unrestricted. In `oversub4c`, the four processes contend with four CPU burners on logical CPUs 0–3. The client runs on 4–7. That layout requires at least eight logical CPUs. The test VM exposes only CPUs 0–3, so the tables report the full `normal` workload only.
* [The schedule](../impl/pion_aio/bench.py) rotates the first workload and the order within each workload. Twelve rounds cover three rotations of the four KV and 4a entries and two rotations of the six 4b entries. A pair of runs shares a round, workload and regime. The samples run sequentially.
* Before each launch the host must average less than 30% CPU busy over two seconds and have no daily benchmark lock. The calculation excludes idle time and I/O wait and counts guest time once. Each batch verifies all existing rows before resuming. The CPU reading during a run includes the workload and startup. The half-second reading after it is a noise indicator. All completed runs enter the analysis.
* Each RSS value sums the four individual process peaks. They can occur at different times. RSS uses MiB (the sum of the Linux `wait4` KiB readings divided by 1,024). CPU time and OS context switches cover the whole process lifetime including startup, warm-up and shutdown. User-space task switches are invisible to that count. The separate node measurements reconcile per-process usage with the cluster total.

### Builds

The Fibers and hand-written implementations both use [Pion 0.2.0](https://github.com/AFK-surf/pion/commit/220f12b217128660ea0c2128ca68042cb0aba43b) with its own QBE and runtime. The daily compiler on 2026-12-27 rejects the function parameters in aio's C declarations. The new [closure ABI](https://github.com/AFK-surf/pion-native/blob/79ca3d019cd6c168ee1a296a2212ff538595224c/packages/aio/README.md#L915) requires Pion 0.2.0 or later. The Pion and Go binaries and C drivers were built on a separate x86-64 Debian host with GCC 14.2 and GNU ld 2.44. Both Pion builds use `--release`. The application dependencies on Pion std/net and std/json stay pinned. Go is 1.24.4. The two beamc AOT executables come from the [2026-12-27 daily build](raw/build_metrics_daily_2026-12-27.log) at [b2ad37cb](https://github.com/AFK-surf/beamc/commit/b2ad37cbde6744c770ef85a648456dae5a167141), Elixir 1.20.5 and OTP 29. The beamc executable and driver SHA-256s match the daily records. All performance measurements here use fresh runs on a four-vCPU Linux VM. The [build log](raw/pion_aio_79ca3d0/build.log) identifies the tools, application sources, drivers and binaries.

## Reproduction

### Build and run the four implementations

Use a quiet x86-64 Linux host with at least four logical CPUs, io_uring, Python 3.11+ and a file descriptor limit of at least 4,096. Install Go and the Pion distribution above, setting `PIONC`, `PION_QBE` and `PION_RT_LIB` to the matching files. For beamc, put `elixirc` and the matching OTP on `PATH` and set `OTP_LIB`, `ELIXIR_EBIN`, `BEAMC` and `BEAMRT` as in the [build script](../impl/elixir/build_beamc.sh). Use a clean checkout to avoid stale BEAM files. Run in Bash from the repository root. The first build may fetch pinned dependencies.

```bash
set -euo pipefail
timeout --foreground 120 make -C harness all
timeout --foreground 480 bash impl/go/build_go.sh
timeout --foreground 480 bash impl/pion/build_pion.sh
timeout --foreground 480 bash impl/pion_aio/build_pion_aio.sh
timeout --foreground 480 bash impl/elixir/build_beamc.sh
timeout --foreground 300 python3 impl/pion_aio/verify.py
for runtime in pion_aio pion beamc go; do
  for app in kv_cluster gateway_mesh gateway_mesh_hol; do
    every=0
    if [[ $runtime == pion_aio && $app == gateway_mesh_hol ]]; then every=32768; fi
    timeout --foreground 75 python3 scripts/run_one.py "$app" --runtime "$runtime" 4 \
      --quick --audit-nodes --aio-check-every "$every"
  done
done
out=$(mktemp -d)
```

Repeat each command with the same output path after its time budget expires or the load gate stops it. Keep the binaries and host fixed. The first two formal batches used start budgets of 315 and 360 seconds and per-run waits of 30 and 180 seconds, respectively. Batches 3 and 4 used 405 seconds with a 180-second wait. From batch 5 we allowed up to 350 seconds before each start within the same budget. This changes how long the script can wait for a quiet window. The CPU threshold is fixed. The main measurements set `bench.REGIMES = ["normal"]` in Python before calling `bench.collect`. The submitted script also lets the control builds share the collection loop. The `--normal-only` option generates the same ordered entries for 12 formal rounds and one diagnostic round.

```bash
timeout --foreground 535 python3 impl/pion_aio/bench.py "$out/formal.jsonl" --rounds 12 --seconds 405 --max-wait 350 --normal-only
timeout --foreground 535 python3 impl/pion_aio/bench.py "$out/nodes.jsonl" --rounds 1 --seconds 405 --max-wait 180 --normal-only --per-node
```

### Reproduce the send comparison

All three versions use the same Pion 0.2.0 release. The `old` build takes the original application and its original aio pin from [3a0e9033](https://github.com/AFK-surf/netbench/tree/3a0e90339f2f987295aff86b9291dfe151e58995/impl/pion_aio). The `locked` build changes only the manifests and lockfiles. The `current` build uses the two direct send paths. The [control build record](raw/pion_aio_79ca3d0/control-build.log) includes the old and locked application and executable hashes. The current binaries are identical to those used in the main comparison.

Use Bash, the same output directory as above and a Git checkout that includes the base commit. This creates two isolated source trees. The [send comparison](../impl/pion_aio/send_control.py) copies the unchanged runner and drivers alongside each pair of executables. It rotates through all six permutations of the three builds twice, with checks off. Repeat the last command with the same path until all 108 runs have completed. We allowed up to 180 seconds for a quiet window in batches 1–4. Batch 4 reached the limit without starting a run. For the last run in batch 5 we set `--max-wait 350` and kept the CPU threshold unchanged.

```bash
set -euo pipefail
for variant in old locked; do
  mkdir -p "$out/$variant"
  git archive 3a0e90339f2f987295aff86b9291dfe151e58995 impl/pion_aio | tar -xf - -C "$out/$variant"
done
for package in wire kv_cluster gateway_mesh; do
  dir="impl/pion_aio/$package"
  cp "$dir/pion.toml" "$dir/pion.lock" "$out/locked/$dir/"
done
for variant in old locked; do
  timeout --foreground 300 bash "$out/$variant/impl/pion_aio/build_pion_aio.sh"
done
timeout --foreground 535 python3 impl/pion_aio/send_control.py "$out/control.jsonl" \
  --old "$out/old/impl/pion_aio/bin" --locked "$out/locked/impl/pion_aio/bin" \
  --normal-only --rounds 12 --seconds 405 --max-wait 180
```

### Recompute without running the benchmarks

Rebuild the full results and paired CSV from the recorded data in a checkout with identical measured sources, including `send_control.py`. This needs only Python. The validator checks the order, CPU gate, node exits, workload counts, binary hashes, manifests, lockfiles and the fingerprint of the four implementations and `scripts/run_one.py`.

```bash
data=docs/raw/pion_aio_79ca3d0
out=$(mktemp -d)
python3 impl/pion_aio/summary.py "$data" --normal-only --pairs "$out/pairs.csv" > "$out/results.md"
diff -u "$data/results.md" "$out/results.md"
diff -u "$data/pairs.csv" "$out/pairs.csv"
```

The [previous study](https://github.com/AFK-surf/netbench/blob/3a0e90339f2f987295aff86b9291dfe151e58995/docs/PION_AIO.md) and [its raw results](raw/pion_aio_9ec636c/results.md) used a different toolchain, host and schedule. Use the linked revision to reproduce that report.
