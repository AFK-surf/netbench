# Linux Pion Fibers on KV and gateway

**pion-native `9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b`** · 2026-12-26 · opt-in.
This compares the new `pion_aio` code with freshly built `pion` and `go` on the same host.
Both Pion builds use `pionc` [`d30f82ae197dc7b76c1d717b56c260d84635e8c0`](https://github.com/AFK-surf/pion/commit/d30f82ae197dc7b76c1d717b56c260d84635e8c0).
The six-runtime daily suite has its own builds and results.

[Full tables](raw/pion_aio_9ec636c/results.md) · [Formal JSONL](raw/pion_aio_9ec636c/formal.jsonl) · [Every matched comparison](raw/pion_aio_9ec636c/pairs.csv) · [Per-node diagnostics](raw/pion_aio_9ec636c/nodes.jsonl) · [Build records](raw/pion_aio_9ec636c/build.log)

## Findings for pion-native `9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b`

**Keep the hand-written implementation as the performance reference.** These results describe a Go-style Fibers port configured for up to four scheduler threads per process and one frame per send. Other thread counts and write strategies can change the comparison.
Fibers used fewer lines than hand-written Pion in both applications and less memory than Go.
In all 70 same-round throughput comparisons with each baseline, Fibers served fewer requests per second. Its P99 and P99.9 medians were higher in all ten configurations.
Cooperative checks helped short requests in some workloads, with a cost for long requests and large reversals between rounds.

The seven rounds contain 154 completed runs, 5,040,000 timed requests, zero driver errors and 616 clean node exits.
All 280 Fibers node starts reported Fibers and had live io_uring descriptors.
The [separate diagnostic round](raw/pion_aio_9ec636c/nodes.jsonl) adds 22 runs and 720,000 requests, also with zero errors.

### Throughput, tails and memory

Each row shows seven-run medians for Fibers. The two percentage columns compare its throughput with the median of each reference.
Gateway latency columns cover fast requests. The [full tables](raw/pion_aio_9ec636c/results.md) give all three implementations, every percentage change, paired outcomes, CPU, switches and code size.

| Regime | Case | Check interval | req/s | vs hand Pion | vs Go | P99 ms | P99.9 ms | RSS MiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| normal | KV | off | 116,815.4 | −54.7% | −33.6% | 13.255 | 20.836 | 14.391 |
| normal | 4a | off | 50,613.5 | −61.6% | −50.5% | 10.954 | 16.107 | 13.629 |
| normal | 4b | off | 20,088.3 | −55.0% | −40.7% | 35.308 | 46.641 | 13.461 |
| normal | 4b | 32,768 | 22,665.6 | −49.2% | −33.0% | 27.901 | 33.624 | 13.410 |
| normal | 4b | 65,536 | 20,328.2 | −54.5% | −39.9% | 28.288 | 42.041 | 13.531 |
| oversub4c | KV | off | 33,970.3 | −66.0% | −39.0% | 42.737 | 63.104 | 16.000 |
| oversub4c | 4a | off | 13,356.3 | −68.5% | −50.3% | 36.073 | 47.242 | 14.953 |
| oversub4c | 4b | off | 7,084.9 | −46.1% | −22.9% | 73.393 | 88.768 | 15.324 |
| oversub4c | 4b | 32,768 | 7,948.9 | −39.6% | −13.5% | 56.442 | 69.730 | 15.418 |
| oversub4c | 4b | 65,536 | 6,990.1 | −46.9% | −23.9% | 70.566 | 89.625 | 15.305 |

Individual rounds include exceptions. Using a descriptive ±3% tie band, Fibers recorded **1 win, 1 tie and 68 losses** on P99 against Go, and **1 win, 0 ties and 69 losses** against hand Pion. P99.9 had 7/1/62 against Go and 3/0/67 against hand Pion. Comparisons that share a reference run are correlated.
RSS was lower in all 70 pairs with Go (median reductions of 45.4–65.2% across configurations) and higher in all 70 pairs with hand Pion (+68.6–102.5%).

The stripped Fibers binaries were 100.07 KiB for KV and 118.23 KiB for gateway, 72.1% and 51.4% larger than hand Pion and 95.3% and 95.2% smaller than Go.
Including the shared protocol code in each program gives **394 / 422 physical lines** and **356 / 380 effective lines**. Effective LOC fell by 59.4% / 54.4% against hand Pion. Relative to Go, KV was 4.8% shorter and gateway was 11.8% longer. Counting shared code once gives 517 effective lines overall (−69.7% against hand Pion, −27.6% against Go).

### Does `io.check()` relieve head-of-line blocking in 4b?

For this question, compare each checked run with checks off **in the same round**. These are the medians of the seven paired percentage changes. The [round table](raw/pion_aio_9ec636c/results.md#4b-by-round) and [CSV](raw/pion_aio_9ec636c/pairs.csv) retain each observation.

| Regime | Interval | req/s | Fast P99 | Fast P99.9 | Heavy P50 | Heavy P99 | Fast P99 improved |
|---|---:|---:|---:|---:|---:|---:|---:|
| normal | 32,768 | +11.3% | −13.0% | −17.4% | +30.8% | −0.7% | 5/7 |
| normal | 65,536 | +18.2% | −19.9% | −18.8% | +6.7% | +2.9% | 5/7 |
| oversub4c | 32,768 | −0.2% | −12.6% | −19.7% | +11.0% | +10.9% | 5/7 |
| oversub4c | 65,536 | −4.6% | +12.5% | +11.6% | +18.1% | +43.5% | 2/7 |

Five improvements in seven rounds are weak evidence on their own. Under independent, equally likely directions of change, the exact two-sided sign test gives `p = 0.453125` for a 5–2 split. Shared-host runs can also be correlated.

* **32,768 is worth testing further when the priority is fast requests.** P99 fell in five rounds in each regime. In normal round 1 it went from 38.827 to 137.262 ms (+253.5%), and round 2 also regressed (+86.2%). Heavy P50 rose in all seven normal pairs. Under contention, throughput wins/ties/losses were 3/1/3. Dividing 7,948.9 by 7,084.9 gives a 12.2% improvement between medians, yet the typical same-round change was −0.2%.
* **65,536 was inconsistent under contention.** The separate P99 medians imply a 3.9% reduction, but five of seven pairs regressed. In normal round 1, P99 rose to 62.940 ms (+62.1%). In round 6 it rose from 31.516 to 86.463 ms (+174.3%).
* The [native check](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/native/pion_aio.c#L2893-L2901) checks for cancellation and calls [`fiber_turn`](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/native/pion_aio_fiber.h#L474-L480). That function can return immediately or requeue the running fiber and let another task run. The next task can be another heavy computation. The scheduler has no knowledge of this benchmark's fast/heavy labels. More opportunities to run a short job can also stretch long jobs, add scheduling work and change which jobs queue together. These runs do not count actual fiber yields.

### Where the extra work appears

The first numbers below are cluster medians from the seven rounds. The role breakdown comes from a single additional run per configuration, with user time, system time and both OS switch counts reconciled against each cluster total.

* **KV.** In normal runs Fibers had 110,510 voluntary switches per cluster against 47,122 for hand Pion (+134.5%) and 66,837 for Go (+65.3%). System CPU was 2.969 s against 1.919 s and 2.448 s. Under contention the counts reached 141,840 against 39,887 (+255.6%) and 28,433 (+398.9%). In the four-core diagnostic the Fibers coordinator alone accounted for 62,948 voluntary switches and 1.877 s of system CPU (65.2% of the cluster's system time). Hand Pion recorded 3,932 and 0.887 s there, Go 6,354 and 0.989 s. The three Fibers shards also contributed 84,625 voluntary switches.
* **Gateway 4a.** Four-core cluster medians were 127,253 voluntary switches for Fibers, 29,551 for hand Pion and 13,105 for Go. The diagnostic gateway process accounted for 57,938 voluntary switches and 1.219 s of system CPU, compared with 4,256 and 0.535 s for hand Pion and 3,899 and 0.649 s for Go. Both Fibers compute backends together added 52,979 voluntary switches. The gap is already large at 200k iterations with all explicit checks off.
* **Gateway 4b.** Four-core Fibers with checks off spent less user CPU than Go (1.063 vs 1.352 s, −21.3%) while spending more system CPU (0.341 vs 0.212 s, +60.4%). Its throughput was still 22.9% lower. The diagnostic attributes 50.7% of its system CPU to the gateway. Optimizing only the arithmetic loop would leave the RPC path untouched.

The [hand-written coordinator](../impl/pion/kv_cluster/src/main.pion#L565-L622) keeps links, pending request IDs and output buffers local to an epoll worker. The [Fibers RPC client](../impl/pion_aio/wire/src/rpc.pion) shares a pool, allocates a channel per call, protects the pending map and holds an [aio lock](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/src/aio.pion#L496-L519) across the send. One reader per link routes the response to its waiter. Each parallel pair starts a task and joins it. The [Go client](../impl/go/cmd/kv_cluster/main.go#L180-L253) also uses per-call channels and shared links. Its socket write can complete immediately when the socket is writable.

In the pinned Linux runtime, [sending a frame](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/native/pion_aio_fiber_uring.h#L76-L121) submits a ring operation and parks the fiber until completion. Both the [RPC writer](../impl/pion_aio/wire/src/rpc.pion#L79-L83) and the [reply writer](../impl/pion_aio/gateway_mesh/src/main.pion#L55-L60) hold the link lock until the sender resumes. Other writers on that link queue behind the suspended task. A channel handoff across scheduler threads can [signal a wake descriptor](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/native/pion_aio_chan.h#L253-L293).

The [Fibers gateway backend](../impl/pion_aio/gateway_mesh/src/main.pion#L62-L89) starts a task per WORK and serializes each reply on its link. The [hand-written backend](../impl/pion/gateway_mesh/src/main.pion#L335-L365) has dedicated compute threads. Its I/O loop drains queued replies and receives a wake only when the queue transitions from empty.

These differences are consistent with the extra system time and switches. The experiment changes the application structure and the runtime together. It cannot isolate the cost of io_uring, a lock, or a specific scheduler decision. A useful next experiment would keep the protocol and binaries of the references fixed, count cross-thread wakes and ring completions per request, then test worker-local RPC dispatch and batched replies separately.

## What ran

The [two programs](../impl/pion_aio/) open `aio::Backend::Fibers` explicitly with `cores=workers` per process.
We set `workers=4` across implementations. The [aio guidance](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/README.md#L297-L300) suggests multiple cores for thousands of connections or roughly 10–20 µs or more of computation per task. Here 128 or 256 clients drive many short tasks. We did not measure computation time per task or tune thread counts. Both programs use the [default limit of 1,024 concurrent tasks](https://github.com/AFK-surf/pion-native/blob/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio/src/aio.pion#L243-L246) per process. A failed task launch in the accept loop ends the node. Check this limit before increasing concurrency.
[The runner](../scripts/run_one.py) requires the startup report from `io.info()` and live `anon_inode:[io_uring]` descriptors in **every** Fibers node, including Auth and both compute backends.
The descriptor count is a startup snapshot. It does not count operations submitted to the kernel.
The [pinned aio package](https://github.com/AFK-surf/pion-native/tree/9ec636c3c3bdd34d5fc96a1eb14a449f2a91808b/packages/aio) declares 0.11.0.
This is the main-branch revision including #344, #360 and #361.

| Case | Processes | Concurrent clients | Before timing | Timed requests per run |
|---|---|---:|---|---:|
| KV | 1 coordinator, 3 shards | 256 | 1,000 keys, 8,000 warm-up requests | 80,000, roughly 80% GET and 20% PUT |
| 4a | 1 gateway, 1 Auth, 2 compute backends | 128 | 2,000 warm-up requests | 28,518 fast + 1,482 heavy at 200,000 iterations |
| 4b | Same gateway cluster | 128 | 500 warm-up requests | 5,683 fast + 317 heavy at 2,000,000 iterations |

Driver SHA-256s match the [same-day normal](raw/results_full_daily_2026-12-26_norm_pvg2.jsonl) and [oversubscribed](raw/results_full_daily_2026-12-26_oversub_pvg2.jsonl) runs.
All three implementations use HTTP/1.1 keep-alive over loopback TCP, persistent multiplexed RPCs and the original C [KV](../harness/bench_kv.c) and [gateway](../harness/bench_gateway.c) drivers (four pthreads, epoll, `-O2`).
The new [reader](../impl/pion_aio/wire/src/wire.pion) handles the benchmark's short ASCII frames and fixed Content-Length bodies.
It retains partial frames and any subsequent request in the buffer.
[RPC pools](../impl/pion_aio/wire/src/rpc.pion) use four links per peer. A reader on each link delivers responses by request ID.
A send lock covers one complete frame. A failed link closes pending channels and fails the operation.

* [KV](../impl/pion_aio/kv_cluster/src/main.pion) reads the primary, sends each PUT to the primary and the next shard in parallel, and waits for both acknowledgements. The shard digest XORs FNV-1a over `key=value` and retains 56 bits.
* [Gateway](../impl/pion_aio/gateway_mesh/src/main.pion) parses JSON, overlaps Auth with WORK on `seed & 1`, and returns the user count, signature and digest. Each WORK has its own task. Replies can complete out of order.
* The only 4b switch is the iteration interval passed to both compute processes in the same binary.
  `compute_work` uses the same arithmetic loop inside chunks. There are zero, 61 or 30 calls to `io.check()` per heavy job with intervals 0, 32,768 or 65,536 respectively.
  That gives 0, 19,337 or 9,510 check opportunities in the timed phase. A 64-iteration fast job never calls it.

## Checks and interpretation

[Smoke runs](raw/pion_aio_9ec636c/smoke.log) cover all five Fibers configurations.
[Independent verification](../impl/pion_aio/verify.py) and its [output](raw/pion_aio_9ec636c/verify.log) cover properties outside the timed driver's checks.

* In KV, the driver checks HTTP status and body length, fetches `/digest` and emits the response XOR. The formal runner requires zero errors, 80,000 operations, shard counts 661/668/671, three 14-digit hex digests and a 16-digit response XOR. Per-connection random streams advance as requests finish. The 42 KV runs had 15,865–15,972 PUTs each. Concurrent writes to one key can finish in different orders. These checks alone cannot establish an identical final map across runs.
* A second implementation of the seeded stream with one connection, including preload and warm-up, predicts all three implementations' 10,000-request XOR `76a116e10aec1c55` and digest `661:e85153a868fecf,668:83fb1712ec7e0d,671:6baa44ba8480c2`. A separate 256-client run writes disjoint keys, checks every read byte and requires `167:15b25bdc8981bb,175:dbe722c44b0fea,170:ce557918c28e51`.
* A separate coordinator test withholds both acknowledgements until two shards have received the PUT. The client stays blocked after the first ACK. A valid second ACK completes the request. A negative reply or EOF closes the request without reporting success.
* The gateway driver computes reference digests before timing and checks HTTP status and digest for each reply. Separate requests check both backends, counters, signatures, boundary iteration counts and full JSON responses.

### Which runs enter the comparison

An earlier prototype used pion-native `ed7c98fddc0c2b2636f9f7f9af09eb5c667e71f7` and allowed launches on a busy host. It produced an 11-run probe, a 154-run series and two normal-only follow-ups of 77 and 37 runs. The prototype used different binaries and a different CPU policy, so we kept it separate. In its full series, median throughput trailed both references in every configuration. In normal 4b, switching from checks off to one check every 32,768 iterations raised the median fast P99 from 46.816 to 52.065 ms (+11.2%). In the 77-run follow-up it fell from 34.403 to 26.273 ms (−23.6%). These are comparisons of separate medians.

For the pinned build, the initial plan allowed nine rounds. After the first batch stopped at 12 of 22 runs in round one, the target was relaxed to seven complete rounds if CPU waits persisted. That decision preceded run 13. We completed seven and kept all 154 results.

### Noise in the measured window

Pre-run host CPU usage ranged from 6.89% to 29.96% (median 18.36%). The post-run reading was at least 30% in 32 of 154 runs. All 154 enter the medians. The timed windows were short, 0.1185–3.9489 s, with a median of 0.61475 s.
In the 47 matched comparisons with hand Pion and 43 with Go where both post-run readings also stayed below 30%, Fibers still lost every throughput comparison. A post-run reading cannot establish how busy the host was throughout the run.

In round 5 under four-core contention, the 65,536-iteration variant started at 24.13% host busy, averaged 86.84% over the run and saw 97.58% immediately after exit. It returned 3,696.2 req/s with a fast P99 of 181.858 ms. The unchecked run in the same round ended with just 10.57% host busy and returned 7,126.4 req/s at 78.139 ms.
That pair stays in both tables. Its difference cannot be assigned exclusively to the check interval. Background load and timing order are visible in the raw records.

The [batch log](raw/pion_aio_9ec636c/batches.csv) records 17 formal batches and one independent diagnostic batch. A batch can stop at the gate or on a station restart. Each new batch validates the complete prefix and resumes at the next cell. Batch 15 logged a start for row 117 and stopped before a result was recorded. Batch 16 resumed at 117. The first two batches logged completions only. No completed result was replaced.

### Environment and scheduling

* Linux 6.12.122+deb13-amd64, x86-64, AMD Ryzen 7 PRO 8845HS, 16 logical CPUs, 21 GiB, `io_uring_disabled=0`. GCC 14.2.0, Go 1.24.4, Pion 0.1.0 ABI v0.50 with matching QBE and runtime, Debian LLD 19.1.7. [Build metadata](raw/pion_aio_9ec636c/build.log) includes compiler, runtime, driver and application SHA-256s.
* `normal` allows CPUs 0–15. `oversub4c` pins the cluster and four CPU burners to 0–3 and the client to 4–7. The runner verifies affinity and live burners. All programs receive four workers per node. Actual OS thread counts differ. The hand-written Pion backends have four compute threads **plus** an I/O loop. Go uses `GOMAXPROCS=4`.
* [Schedule](../impl/pion_aio/bench.py) alternates the first regime and rotates the first case and runtime each round. The 4b rotation has five entries including both checked variants. A pair shares a round, regime and case. Its two samples run sequentially, possibly with different background load.
* Each formal or diagnostic launch needs a two-second host CPU busy reading below 30% and no daily benchmark lock. Busy excludes idle and I/O wait and counts guest time once. `cpu_during_pct` includes the benchmark, burners, driver and startup. `cpu_after_pct` covers 0.5 s after exit. The formal and diagnostic series retain all completed runs in their respective schedules. This shared host can become busy again at any time.
* Medians summarize runs, including each run's own percentile. Only fast latencies enter the gateway tail columns. On 4b, P99.9 is determined by roughly six of 5,683 fast requests. Read the per-round variation before interpreting a small change.
* RSS sums the four per-process `wait4` peaks in KiB divided by 1,024. These peaks can occur at different times. CPU and context switches are Linux `RUSAGE_CHILDREN` differences across reaping the four `rss_wrap` processes, including their nodes, warm-up and shutdown. The driver has already exited and the burners are still live. These are OS switches. Fiber switches within one thread are invisible here.
* A separate diagnostic run reaps each wrapper individually and reconciles user time, system time and both switch counts with the cluster totals. Diagnostic timings are excluded from the main tables.
* Code size includes all shared `wire` code in **each** executable. Effective LOC omits blanks and whole-line `//` comments. Across both apps with shared files counted once, the counts are 517 for Fibers, 714 for Go and 1,709 for hand-written Pion. Pion size uses `strip -o`, Go uses `-ldflags="-s -w"`. The timed binaries are the regular release builds.

## Reproduce

Use a Linux host with functioning io_uring, taskset, CPUs 0–7 available, Python 3.11+, Go and a matching `PIONC`, `PION_QBE` and `PION_RT_LIB`. The first build fetches pinned dependencies.

```sh
make -C harness all
bash impl/go/build_go.sh
bash impl/pion/build_pion.sh
bash impl/pion_aio/build_pion_aio.sh
python3 impl/pion_aio/verify.py
python3 scripts/run_one.py kv_cluster --runtime pion_aio 4 --quick
python3 scripts/run_one.py gateway_mesh_hol --runtime pion_aio 4 --aio-check-every 32768 --quick
```

For a fresh series, start with empty output paths. Each invocation verifies any existing prefix and starts new samples for up to the specified number of seconds. Repeat the same command after a time-budget stop until all rounds are present. On a busy host, add `--max-wait 14` to stop the batch if any one CPU gate takes 14 seconds. Keep the same schedule or increase the round count between invocations. Keep each host and build separate.

```sh
out=$(mktemp -d)
python3 impl/pion_aio/bench.py "$out/formal.jsonl" --rounds 7 --seconds 160
python3 impl/pion_aio/bench.py "$out/nodes.jsonl" --rounds 1 --seconds 160 --per-node
```

To reconstruct the published tables offline, use the [measurement revision](https://github.com/AFK-surf/netbench/tree/fc180a8b7ff0ec82125260f91fd6e51fbb3cb785) or a checkout with identical measured sources. The source fingerprint includes `scripts/run_one.py` and the Fibers application sources. Even a later comment change in the runner will fail validation. No compiler or built binaries are needed. The script checks the schedule, manifests and locks, source fingerprint, recorded binary hashes, node status, gate and payload counts before aggregating.

```sh
data=docs/raw/pion_aio_9ec636c
out=$(mktemp -d)
python3 impl/pion_aio/summary.py "$data" --pairs "$out/pairs.csv" > "$out/results.md"
diff -u "$data/results.md" "$out/results.md"
diff -u "$data/pairs.csv" "$out/pairs.csv"
```
