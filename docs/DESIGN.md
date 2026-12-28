# Distributed Network Benchmark Suite — Design & Methodology

This benchmark suite (`AFK-surf/netbench`) evaluates seven distinct systems/runtimes in the daily suite (the four core systems below plus **Pion+aio** [Linux Fibers + `io_uring`, see [`PION_AIO.md`](PION_AIO.md)], **Node.js v24**, and **Bun 1.4**) on **realistic multi-node distributed network workloads** over real TCP sockets (`127.0.0.1`, `TCP_NODELAY`):

1. **Elixir-on-BEAM**: Elixir 1.18.3 running on Erlang/OTP 29.1.2 (`erts-17.1.1`, BeamAsm JIT).
2. **Elixir-on-beamc-AOT**: The **exact same Elixir source code and compiled `.beam` modules**, ahead-of-time compiled to standalone ELF64 native executables via `AFK-surf/beamc` (`--emit exe --tree-shake`, zero runtime interpreter/JIT, soft real-time `beamrt`).
3. **Go**: Idiomatic Go 1.24 (`net`, goroutine-per-connection, sharded `sync.RWMutex`, channels, `encoding/json`).
4. **Pion**: Pure Pion (`AFK-surf/pion`, self-hosted QBE native backend, `<64 KB` `libpionrt.a`) using `SO_REUSEPORT` multi-worker `epoll` reactors (`std/net::Poller`), `std/json`, and `Mutex[Map]`.

---

## Fairness & Experimental Controls

| Control Axis | Policy |
|---|---|
| **Identical Elixir bytecode** | Elixir-on-BEAM and Elixir-on-beamc-AOT run the exact same `.ex` source and `.beam` files — zero beamc-specific rewrites. |
| **Neutral load generator** | All 4 runtimes are driven by the exact same standalone C (`-O2`, `epoll` + `pthread`, `CLOCK_MONOTONIC`) harnesses in `harness/`. |
| **Equal core budget per node** | Every node process is capped to `W = 4` OS schedulers/workers (`+S 4:4` on BEAM, `BEAMRT_SCHEDULERS=4` on beamc, `GOMAXPROCS=4` on Go, `workers=4` on Pion) so 3-node and 4-node clusters fit cleanly on a 16-thread host without asymmetric thread oversubscription. |
| **Interleaved alternating rounds** | Each scenario executes 3 full rounds with rotated runtime ordering (`[beam, beamc, go, pion]`, `[beamc, go, pion, beam]`, `[go, pion, beam, beamc]`) to cancel background load or thermal drift. All raw runs and medians are reported. |
| **Exact correctness verification** | Every run asserts zero errors and verifies deterministic state digests, exact delivery counts & XOR checksums, monotonic contiguous Raft commit indexes & IEEE CRC32s, or exact compute digests. |
| **Kernel Peak RSS** | Measured per OS process via `os.wait4()` `ru_maxrss` on clean shutdown and summed across all nodes in the cluster. |

---

## Scenarios & Wire Protocols

### Scenario 1: Sharded Quorum KV Cluster (`kv_cluster`) — 4 OS Processes
- **Real-world analog**: Dynamo / Redis Cluster / Memcached + stateless routing proxy.
- **Topology**: `1 Coordinator` + `3 Storage Shards` (4 OS processes).
- **External protocol**: HTTP/1.1 Keep-Alive (`C = 256` concurrent client connections across 4 C epoll threads, `1,000` preloaded 192-byte keys, `8,000` warmup + `80,000` measured requests, `80% GET / 20% PUT` skewed 80/20 hot-key distribution).
- **Intra-cluster protocol**: Persistent multiplexed line-framed TCP RPC (`G <rid> <key>`, `P <rid> <key> <val>`, `D <rid>`, `Q <rid>`).
  - `GET /kv/<key>` routes via `fnv1a_32(key) % 3` to the primary shard.
  - `PUT /kv/<key>` fans out **in parallel** to `primary = h % 3` and `replica = (primary + 1) % 3` (`N=3, W=2` quorum write), replying `200 OK` once both shard ACKs arrive.
- **Verification**: `GET /digest` queries all 3 shards for `(key_count, XOR(fnv1a_64_56(k + "=" + v)))`; final cluster digest must match across all runtimes (under same deterministic seed, exact counts and per-shard checksums verified).

### Scenario 2: 3-Node Full-Mesh Pub/Sub Fan-Out Broker (`pubsub_mesh`) — 3 OS Processes
- **Real-world analog**: Phoenix PubSub / NATS / IM presence & live fan-out gateway.
- **Topology**: `3 Broker` OS processes (`B0 <-> B1 <-> B2`), full TCP mesh.
- **Workload**: `600` persistent subscriber TCP connections (`200` per broker) across `20` topics (`30` subscribers/topic: `10` local + `20` across the two remote brokers). `12` concurrent publisher connections (`4` per broker) publish `12,000` messages (128-byte payload, stamped with `CLOCK_MONOTONIC` µs), generating **`360,000` total deliveries** (`120,000` local + `240,000` cross-node).
- **Metrics**: Delivery throughput (`deliveries/s`), publish rate (`pub/s`), overall & cross-node end-to-end latency (`P50/P95/P99/P99.9`), exact delivery count & XOR checksum, and total 3-node Peak RSS with 600 active TCP sockets.

### Scenario 3: 3-Node Raft-Style Quorum Replicated Log (`raft_log`) — 3 OS Processes
- **Real-world analog**: etcd / Consul / RabbitMQ `ra` metadata consensus.
- **Topology**: `1 Leader` + `2 Followers` (3 OS processes, persistent TCP replication channels).
- **Workload**: `64` concurrent persistent TCP clients propose `50,000` state-machine commands (after `5,000` warmup, 64-byte payload).
  - Leader serializes monotonic `index`, computes IEEE CRC32(`"<index>:<op>"`), appends to WAL, and pipelines `AE 1 <index> <prev> <commit> <op>` concurrently to both Followers.
  - Followers validate `prev_index == last_index`, compute IEEE CRC32, append to WAL, apply committed entries (32-bit FNV-1a formatted as 14-digit zero-padded lowercase hex; matches Go/Pion/Pion+aio), and reply `ACK`.
  - Leader commits as soon as majority (`2/3`, i.e. Leader + faster Follower) acknowledges, advances `commit_index`, applies in strict index order, and returns `COMMIT <rid> <index> <crc32>`.
- **Verification**: All `50,000` measured commits form a contiguous arithmetic progression (`max - min + 1 == 50000`, exact index sum), every CRC32 matches C IEEE CRC32, and `STAT` confirms all 3 nodes hold identical `commit_index` and `state_hash`.

### Scenario 4: 4-Node Microservice API Gateway under Mixed Fast/Heavy Load (`gateway_mesh`) — 4 OS Processes
- **Real-world analog**: Edge API Gateway (`Gateway -> Auth/RateLimit + 2 Compute Backends`) under heterogeneous production traffic.
- **Topology**: `1 HTTP/1.1+JSON Gateway` + `1 Auth/RateLimit RPC Service` + `2 Backend Compute Services` (4 OS processes).
- **Workload**: `128` concurrent keep-alive HTTP/1.1 JSON connections sending `30,000` requests (after `2,000` warmup):
  - **95% Fast requests** (`iters = 64` deterministic 32-bit LCG/xorshift mix),
  - **5% Heavy CPU requests** (`iters = 80,000`, ~0.5–2 ms CPU work each) arriving concurrently on the same cluster.
  - Gateway parses JSON (OTP 29 `:json`, Go `encoding/json`, Pion `std/json`), fans out parallel `AUTH` + `WORK` RPCs, and returns JSON.
- **Key Architectural Question**: How well does each runtime isolate **95% fast-path P99 / P99.9 tail latency** from **5% CPU-heavy interference**?
  - BEAM & `beamc-AOT` run per-request processes with hardware/reduction-counter preemption (every 4,000 reductions) and isolated per-process heaps.
  - Go runs per-request goroutines with M:N preemptive scheduling (10 ms sysmon signal preemption + cooperative check points).
  - Pion runs a pure multi-worker `SO_REUSEPORT` `epoll` reactor without per-request green threads, directly exposing whether inline heavy compute induces event-loop Head-of-Line (HoL) blocking.
