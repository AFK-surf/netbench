#!/usr/bin/env python3
"""Independent correctness checks. No results from here enter the timing tables."""
import argparse
import asyncio
import http.client
import json
import os
import re
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import ExitStack, contextmanager
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import run_one


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f"got {actual!r}, expected {expected!r}")


@contextmanager
def cluster(scenario, runtime, interval=0):
    roles = ("shard", "shard", "shard", "coord") if scenario == "kv_cluster" else (
        "auth", "backend", "backend", "gateway")
    ports = run_one.alloc_ports(4)
    nodes = []
    with tempfile.TemporaryDirectory(prefix="nb_verify_") as tmp:
        try:
            for i, (role, port) in enumerate(zip(roles, ports)):
                name = f"{role}{i}"
                ready = Path(tmp) / f"{name}.ready"
                args = [role, str(port), "4", str(ready)]
                if i == 3:
                    args.extend(map(str, ports[:3]))
                elif role == "backend" and runtime == "pion_aio":
                    args.append(str(interval))
                nodes.append(run_one.spawn_node(name, runtime, scenario, args, 4, Path(tmp)))
                run_one.wait_file(ready, procs=[(n, p) for n, p, *_ in nodes])
            if runtime == "pion_aio":
                run_one.aio_info(nodes, 4, interval)
                if scenario == "gateway_mesh":
                    verify_pipeline(ports[1])
            yield ports[-1]
            run_one.wait_and_rss(nodes)
            check([p.returncode for _, p, *_ in nodes], [0] * 4)
        finally:
            if any(p.poll() is None for _, p, *_ in nodes):
                run_one.wait_and_rss(nodes, timeout=0)


def fnv(data, bits):
    h, prime = (2166136261, 16777619) if bits == 32 else (14695981039346656037, 1099511628211)
    mask = (1 << bits) - 1
    for byte in data:
        h = ((h ^ byte) * prime) & mask
    return h


def value(key, seq):
    prefix = f"v_{key:04}_{seq:012}_".encode()
    return prefix + bytes(97 + (key + i + (seq & 31)) % 26 for i in range(len(prefix), 192))


def shard_digest(values):
    counts = [0] * 3
    sums = [0] * 3
    for key, body in enumerate(values):
        name = f"k{key:04}".encode()
        primary = fnv(name, 32) % 3
        checksum = fnv(name + b"=" + body, 64) & ((1 << 56) - 1)
        for index in (primary, (primary + 1) % 3):
            counts[index] += 1
            sums[index] ^= checksum
    return ",".join(f"{n}:{x:014x}" for n, x in zip(counts, sums))


def reference_kv():
    """Reproduce bench_kv's one-connection stream, including preload and warmup."""
    values = [value(i, i) for i in range(1000)]
    rng = 0x9E3779B97F4A7C15 ^ 17
    mask = (1 << 64) - 1
    response_xor = puts = 0
    for i in range(11000):
        rng ^= (rng << 13) & mask
        rng ^= rng >> 7
        rng ^= (rng << 17) & mask
        key = (rng >> 8) % 200 if rng % 100 < 80 else 200 + (rng >> 8) % 800
        write = (rng >> 24) % 100 < 20
        if write:
            values[key] = value(key, 10000 + i)
        if i >= 1000:
            puts += write
            response_xor ^= fnv(b"OK" if write else values[key], 64)
    return dict(reqs=10000, errors=0, puts=puts, gets=10000 - puts,
                digest=shard_digest(values), resp_hash=f"{response_xor:016x}")


def verify_kv(runtime, expected):
    with cluster("kv_cluster", runtime) as port:
        result = json.loads(subprocess.check_output(
            [ROOT / "harness/bench_kv", str(port), "1", "10000", "1000", "1"], timeout=60))
        check({k: result[k] for k in expected}, expected)
        print(runtime, "C=1", expected)


async def round_trip(port, key, body):
    """Every writer has a different key, so the final XOR is order independent."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        for method, data, expected in (("PUT", body, b"OK"), ("GET", b"", body)):
            header = (f"{method} /kv/k{key:04} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                      f"Content-Length: {len(data)}\r\nConnection: keep-alive\r\n\r\n")
            writer.write(header.encode() + data)
            await writer.drain()
            headers = await reader.readuntil(b"\r\n\r\n")
            check(headers.split()[1], b"200")
            check(await reader.readexactly(len(expected)), expected)
    finally:
        writer.close()
        await writer.wait_closed()


async def verify_parallel(runtime):
    values = [value(i, i + 50000) for i in range(256)]
    with cluster("kv_cluster", runtime) as port:
        writes = [round_trip(port, i, val) for i, val in enumerate(values)]
        await asyncio.wait_for(asyncio.gather(*writes), timeout=15)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/digest")
        digest = conn.getresponse().read().decode()
        check(digest, shard_digest(values))
        conn.request("POST", "/shutdown", b"")
        check(conn.getresponse().status, 200)
        conn.close()
        print(runtime, "256 disjoint keys", digest)


def verify_rpc(port, shard, links):
    """Keep 16 calls outstanding per link, then reverse the replies on each stream."""
    keys = [f"k{i:04}" for i in range(1000) if fnv(f"k{i:04}".encode(), 32) % 3 == shard]
    clients = {}
    with ExitStack() as stack:
        for key in keys[:16 * len(links)]:
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            stack.callback(client.close)
            client.request("GET", "/kv/" + key)
            clients[key] = client
        seen = []
        # Under share_port=true (SO_REUSEPORT), Linux hashes 64 client connections across lanes
        # non-uniformly (not guaranteed 16 per link). Collect all 64 calls across links, then
        # reverse replies on each link that received work.
        total_expected = 16 * len(links)
        bufs = {link: b"" for link in links}
        per_link = {link: [] for link in links}
        deadline = time.monotonic() + 5.0
        got = 0
        while got < total_expected:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise AssertionError(f"verify_rpc timed out waiting for calls: got {got}/{total_expected}")
            readable, _, _ = select.select(links, [], [], rem)
            for link in readable:
                chunk = link.recv(65536)
                if not chunk:
                    raise AssertionError("verify_rpc: shard link closed early")
                data = bufs[link] + chunk
                lines = data.split(b"\n")
                bufs[link] = lines.pop()
                for line in lines:
                    if line:
                        per_link[link].append(line.split())
                        got += 1
        active_links = 0
        for link in links:
            calls = per_link[link]
            if calls:
                active_links += 1
            for op, rid, key in reversed(calls):
                check(op, b"G")
                seen.append(key.decode())
                link.sendall(b"V " + rid + b" " + key + b"\n")
        check(sorted(seen), sorted(clients))
        for key, client in clients.items():
            response = client.getresponse()
            check((response.status, response.read()), (200, key.encode()))
    print(f"pion_aio 64 multiplexed GETs, reversed replies across {active_links}/{len(links)} active links OK (dist={[len(per_link[l]) for l in links]})")


def verify_quorum():
    """Withhold both ACKs until both shards have the PUT. Then fail one link."""
    with tempfile.TemporaryDirectory(prefix="nb_quorum_") as tmp, ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
        for listener in listeners:
            listener.settimeout(3)
        port, = run_one.alloc_ports(1)
        ready = Path(tmp) / "coord.ready"
        args = ["coord", str(port), "4", str(ready), *(str(s.getsockname()[1]) for s in listeners)]
        node = run_one.spawn_node("coord", "pion_aio", "kv_cluster", args, 4, Path(tmp))
        try:
            run_one.wait_file(ready, procs=[node[:2]])
            peers = [[stack.enter_context(s.accept()[0]) for _ in range(4)] for s in listeners]

            def receive(shard, op):
                readable, _, _ = select.select(peers[shard], [], [], 3)
                link, = readable
                link.settimeout(3)
                with link.makefile("rb") as stream:
                    parts = stream.readline().split()
                check(parts[0], op)
                if op == b"P":
                    check(parts[2:], [b"k0000", b"abc"])
                return link, parts[1]

            primary = fnv(b"k0000", 32) % 3
            verify_rpc(port, primary, peers[primary])
            for outcome in ("success", "wrong ACK"):
                with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                    client.sendall(b"PUT /kv/k0000 HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc")
                    a, aid = receive(primary, b"P")
                    b, bid = receive((primary + 1) % 3, b"P")
                    a.sendall(b"O " + aid + b"\n")
                    check(select.select([client], [], [], 0.1)[0], [])
                    if outcome == "success":
                        b.sendall(b"O " + bid + b"\n")
                        response = http.client.HTTPResponse(client)
                        response.begin()
                        check((response.status, response.read()), (200, b"OK"))
                    else:
                        b.sendall(b"N " + bid + b"\n")
                        check(client.recv(1), b"")
            t_sd = time.monotonic()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("POST", "/shutdown", b"")
            # Collect all 3 Q requests concurrently within a shared <1.0s deadline before replying B.
            deadline = t_sd + 1.0
            pending = {0, 1, 2}
            bufs = {}
            q_hits = {}
            while pending:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise AssertionError(f"timed out waiting for concurrent Q on shards {sorted(pending)}")
                sock_map = {s: sh for sh in pending for s in peers[sh]}
                readable, _, _ = select.select(list(sock_map), [], [], rem)
                if not readable:
                    raise AssertionError(f"no Q received within deadline for shards {sorted(pending)}")
                for s in readable:
                    sh = sock_map[s]
                    if sh not in pending:
                        continue
                    data = bufs.get(s, b"") + s.recv(256)
                    if not data:
                        raise AssertionError(f"unexpected EOF on shard {sh} waiting for Q")
                    bufs[s] = data
                    if b"\n" in data:
                        line = data.split(b"\n", 1)[0]
                        parts = line.split()
                        check(parts[0], b"Q")
                        q_hits[sh] = (s, parts[1])
                        pending.remove(sh)
            for sh in range(3):
                link, rid = q_hits[sh]
                link.sendall(b"B " + rid + b"\n")
            resp = conn.getresponse()
            body = resp.read()
            sd_elapsed = time.monotonic() - t_sd
            check(resp.status, 200)
            check(body, b"BYE")
            check(sd_elapsed < 1.0, True)
            conn.close()
            check(node[1].wait(timeout=5), 0)
            print(f"pion_aio W=2 parallel fan-out, delayed ACK, wrong ACK and concurrent /shutdown ({sd_elapsed:.3f}s) OK")
        finally:
            run_one.wait_and_rss([node], timeout=0.1)

    # Deterministic 1-lane (workers=1) partial /shutdown EOF test (100% hits closed shard link).
    with tempfile.TemporaryDirectory(prefix="nb_quorum_1l_sd_") as tmp, ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
        for listener in listeners:
            listener.settimeout(3)
        port, = run_one.alloc_ports(1)
        ready = Path(tmp) / "coord.ready"
        args = ["coord", str(port), "1", str(ready), *(str(s.getsockname()[1]) for s in listeners)]
        node = run_one.spawn_node("coord", "pion_aio", "kv_cluster", args, 1, Path(tmp))
        try:
            run_one.wait_file(ready, procs=[node[:2]])
            peers = [stack.enter_context(s.accept()[0]) for s in listeners]
            for p in peers:
                p.settimeout(3)
            def recv1(shard, op):
                with peers[shard].makefile("rb") as sf:
                    parts = sf.readline().split()
                check(parts[0], op)
                if op == b"P":
                    check(parts[2:], [b"k0000", b"abc"])
                return parts[1]

            primary = fnv(b"k0000", 32) % 3
            rep = (primary + 1) % 3
            with socket.create_connection(("127.0.0.1", port), timeout=5) as pcli:
                pcli.settimeout(5)
                pcli.sendall(b"PUT /kv/k0000 HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc")
                aid = recv1(primary, b"P")
                _bid = recv1(rep, b"P")
                peers[primary].sendall(b"O " + aid + b"\n")
                check(select.select([pcli], [], [], 0.1)[0], [])
                peers[rep].close()
                check(pcli.recv(1), b"")
            with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
                c.settimeout(5)
                c.sendall(b"POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n")
                for healthy in sorted({0, 1, 2} - {rep}):
                    rid = recv1(healthy, b"Q")
                    peers[healthy].sendall(b"B " + rid + b"\n")
                resp = http.client.HTTPResponse(c)
                resp.begin()
                body = resp.read()
                check(resp.status, 502)
                check(b"BYE" not in body, True)
            check(node[1].wait(timeout=5), 0)
            with socket.create_server(("127.0.0.1", port)):
                pass
            print("pion_aio kv_cluster 1-lane deterministic PUT-EOF & /shutdown (502, no BYE, rebindable) OK")
        finally:
            run_one.wait_and_rss([node], timeout=0.1)

    # Deterministic 1-lane (workers=1) silent-shard /shutdown bounded-timeout test (2000ms cap).
    with tempfile.TemporaryDirectory(prefix="nb_quorum_1l_silent_") as tmp, ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
        for listener in listeners:
            listener.settimeout(3)
        port, = run_one.alloc_ports(1)
        ready = Path(tmp) / "coord.ready"
        args = ["coord", str(port), "1", str(ready), *(str(s.getsockname()[1]) for s in listeners)]
        node = run_one.spawn_node("coord", "pion_aio", "kv_cluster", args, 1, Path(tmp))
        try:
            run_one.wait_file(ready, procs=[node[:2]])
            peers = [stack.enter_context(s.accept()[0]) for s in listeners]
            for p in peers:
                p.settimeout(3)
            silent_idx = 1
            with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
                c.settimeout(5)
                t0 = time.monotonic()
                c.sendall(b"POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n")
                # Collect all 3 Q requests concurrently within a shared <1.0s deadline before replying B to healthy shards.
                deadline = t0 + 1.0
                pending = {0, 1, 2}
                bufs = {i: b"" for i in range(3)}
                q_ids = {}
                while pending:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        raise AssertionError(f"timed out waiting for concurrent Q on shards {sorted(pending)}")
                    sock_map = {peers[i]: i for i in pending}
                    readable, _, _ = select.select(list(sock_map), [], [], rem)
                    if not readable:
                        raise AssertionError(f"no Q received within deadline for shards {sorted(pending)}")
                    for s in readable:
                        idx = sock_map[s]
                        chunk = s.recv(256)
                        if not chunk:
                            raise AssertionError(f"unexpected EOF on shard {idx} waiting for Q")
                        bufs[idx] += chunk
                        if b"\n" in bufs[idx]:
                            parts = bufs[idx].split(b"\n", 1)[0].split()
                            check(parts[0], b"Q")
                            q_ids[idx] = parts[1]
                            pending.remove(idx)
                for idx in range(3):
                    if idx != silent_idx:
                        peers[idx].sendall(b"B " + q_ids[idx] + b"\n")
                resp = http.client.HTTPResponse(c)
                resp.begin()
                body = resp.read()
                elapsed = time.monotonic() - t0
                check(resp.status, 502)
                check(b"BYE" not in body, True)
                check(1.8 <= elapsed < 3.0, True)
            check(node[1].wait(timeout=5), 0)
            with socket.create_server(("127.0.0.1", port)):
                pass
            print(f"pion_aio kv_cluster 1-lane silent-shard /shutdown bounded timeout OK ({elapsed:.2f}s, 502, no BYE, rebindable)")
        finally:
            run_one.wait_and_rss([node], timeout=0.1)


@cache
def work(seed, iters):
    h = seed ^ 0x9E3779B9
    for i in range(iters):
        h = ((h * 1664525 + 1013904223) ^ (h >> 13) ^ i) & 0xFFFFFFFF
    return h


def verify_pipeline(port):
    """Many tasks reply on this one link. Each frame must arrive exactly once, in any order."""
    frames, expected = [], []
    for rid in range(1, 257):
        kind, iters = ("H", 200000) if rid % 32 == 1 else ("F", 64)
        frames.append(f"WORK {rid} {kind} {rid} {iters}\n".encode())
        expected.append(f"WOK {rid} {work(rid, iters)}\n".encode())
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock, sock.makefile("rb") as stream:
        sock.sendall(b"".join(frames))
        received = [stream.readline() for _ in expected]
        check(sorted(received), sorted(expected))
        sock.shutdown(socket.SHUT_WR)
        check(stream.read(), b"")
    print("pion_aio 256 pipelined WORK replies on one backend link OK")


def verify_gateway(runtime, interval):
    # The timed harness checks the work digest. Verify the other branch too,
    # including increasing counts on one connection and both backends.
    with cluster("gateway_mesh", runtime, interval) as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        signature = fnv(b"u001:tok_001:secret", 32)
        for count, iters in enumerate((64, 200000, 2000000, 65536, 32769), 1):
            query = dict(user="u001", token="tok_001", kind="F" if iters == 64 else "H",
                         seed=count, iters=iters)
            conn.request("POST", "/api/v1/query", json.dumps(query, separators=(",", ":")),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            check(response.status, 200)
            check(json.loads(response.read()), dict(ok=True, count=count, sig=f"{signature:08x}",
                                                    digest=work(count, iters)))
        conn.request("POST", "/shutdown", b"")
        check(conn.getresponse().status, 200)
        conn.close()
        print(runtime, f"check_every={interval}", "gateway count, signature and digests OK")


def verify_abort_reclaim():
    """Deterministically verify both reply-before-abort and abort-before-late-reply reclaim slot 0."""
    with tempfile.TemporaryDirectory(prefix="nb_abort_") as tmp, ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
        for listener in listeners:
            listener.settimeout(3)
        port, = run_one.alloc_ports(1)
        ready = Path(tmp) / "gw.ready"
        args = ["gateway", str(port), "1", str(ready), *(str(s.getsockname()[1]) for s in listeners)]
        node = run_one.spawn_node("gateway", "pion_aio", "gateway_mesh", args, 1, Path(tmp))
        try:
            run_one.wait_file(ready, procs=[node[:2]])
            auth_s, b0_s, b1_s = [stack.enter_context(s.accept()[0]) for s in listeners]
            for s in (auth_s, b0_s, b1_s):
                s.settimeout(3)
            auth_f = stack.enter_context(auth_s.makefile("rb"))
            b0_f = stack.enter_context(b0_s.makefile("rb"))
            b1_f = stack.enter_context(b1_s.makefile("rb"))
            body = json.dumps(dict(user="u1", token="t1", kind="F", seed=0, iters=1), separators=(",", ":")).encode()
            req = b"POST /api/v1/query HTTP/1.1\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body

            def open_query():
                c = socket.create_connection(("127.0.0.1", port), timeout=3)
                c.sendall(req)
                ap = auth_f.readline().split()
                bp = b0_f.readline().split()
                check((ap[0], bp[0]), (b"AUTH", b"WORK"))
                bid = int(bp[1])
                return c, ap[1], bp[1], (bid & 65535, bid >> 16)

            def read_ok(c, digest):
                resp = http.client.HTTPResponse(c)
                resp.begin()
                check(resp.status, 200)
                check(json.loads(resp.read()), dict(ok=True, count=1, sig="deadbeef", digest=digest))

            seen_p1 = []
            # Path 1 (4x): reply arrives on b0 before auth fails. Completing a follow-up
            # query on the same FIFO b0 link proves dispatch already processed WOK bp1.
            for n in range(1, 5):
                with ExitStack() as es:
                    c1, ap1, bp1, slot1 = open_query()
                    es.callback(c1.close)
                    seen_p1.append(slot1)
                    c2, ap2, bp2, slot2 = open_query()
                    es.callback(c2.close)
                    check(slot2, (1, n))
                    b0_s.sendall(b"WOK " + bp1 + b" " + str(100 + n).encode() + b"\n")
                    b0_s.sendall(b"WOK " + bp2 + b" " + str(200 + n).encode() + b"\n")
                    auth_s.sendall(b"AOK " + ap2 + b" 1 deadbeef\n")
                    read_ok(c2, 200 + n)
                    auth_s.sendall(b"BAD " + ap1 + b" 1 deadbeef\n")
                    check(c1.recv(1), b"")
            check(seen_p1, [(0, 1), (0, 2), (0, 3), (0, 4)])

            # Path 2 (4x): auth fails first so abort sets discard=true before late WOK arrives.
            # Track per-slot generation monotonicity and ensure only slots 0..1 are ever allocated.
            max_idx = 1
            last_gen = {0: 4, 1: 4}
            for n in range(1, 5):
                with ExitStack() as es:
                    c, ap, bp, (idx, gen) = open_query()
                    es.callback(c.close)
                    check(idx <= 1, True)
                    check(gen, last_gen[idx] + 1)
                    last_gen[idx] = gen
                    max_idx = max(max_idx, idx)
                    auth_s.sendall(b"BAD " + ap + b" 1 deadbeef\n")
                    check(c.recv(1), b"")
                    b0_s.sendall(b"WOK " + bp + b" " + str(300 + n).encode() + b"\n")
                    # Deterministic barrier: a fresh query completing on the same FIFO b0 link
                    # proves dispatch already discarded the late WOK above (and returned no stale reply).
                    cs, aps, bps, (sidx, sgen) = open_query()
                    es.callback(cs.close)
                    check(sidx <= 1, True)
                    check(sgen, last_gen[sidx] + 1)
                    last_gen[sidx] = sgen
                    auth_s.sendall(b"AOK " + aps + b" 1 deadbeef\n")
                    b0_s.sendall(b"WOK " + bps + b" " + str(400 + n).encode() + b"\n")
                    read_ok(cs, 400 + n)
            check(max_idx, 1)

            # Final query verifies no leaked slots and clean response.
            with ExitStack() as es:
                cf, apf, bpf, (fidx, fgen) = open_query()
                es.callback(cf.close)
                check(fidx <= 1, True)
                check(fgen, last_gen[fidx] + 1)
                auth_s.sendall(b"AOK " + apf + b" 1 deadbeef\n")
                b0_s.sendall(b"WOK " + bpf + b" 999\n")
                read_ok(cf, 999)

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("POST", "/shutdown", b"")
            for s, f in ((auth_s, auth_f), (b0_s, b0_f), (b1_s, b1_f)):
                qp = f.readline().split()
                check(qp[0], b"QUIT")
                s.sendall(b"BYE " + qp[1] + b"\n")
            check(conn.getresponse().status, 200)
            conn.close()
            check(node[1].wait(timeout=5), 0)
            print("pion_aio deterministic abort drain (reply-first & abort-first) and slot reuse OK")
        finally:
            run_one.wait_and_rss([node], timeout=0.1)


def _sync_shard(port, sid):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as s, s.makefile("rb") as f:
        s.sendall(f"G {sid} __sync__\n".encode())
        check(f.readline(), f"N {sid}\n".encode())


def verify_fragmented_lines():
    """Cover P0 line_range_keep duplicate-keep subtraction across TCP splits and CRLF."""
    with tempfile.TemporaryDirectory(prefix="nb_frag_") as tmp:
        port, = run_one.alloc_ports(1)
        ready = Path(tmp) / "shard.ready"
        node = run_one.spawn_node("shard", "pion_aio", "kv_cluster", ["shard", str(port), "1", str(ready)], 1, Path(tmp))
        try:
            run_one.wait_file(ready, procs=[node[:2]])
            for label, head, tail, expected in (
                ("short-split", b"G 2 ", b"abc\n", b"N 2\n"),
                ("long-split", b"G 2 key", b"abc\n", b"N 2\n"),
                ("crlf-split", b"G 3 hel", b"lo\r", b"N 3\n"),
            ):
                with socket.create_connection(("127.0.0.1", port), timeout=3) as s, s.makefile("rb") as f:
                    s.sendall(b"G 1 a\n")
                    check(f.readline(), b"N 1\n")
                    s.sendall(head)
                    _sync_shard(port, 90)
                    if label == "crlf-split":
                        s.sendall(tail)
                        _sync_shard(port, 91)
                        s.sendall(b"\n")
                    else:
                        s.sendall(tail)
                    check(f.readline(), expected)
            # Multi-chunk byte-by-byte fragmented line with CRLF.
            with socket.create_connection(("127.0.0.1", port), timeout=3) as s, s.makefile("rb") as f:
                s.sendall(b"G 1 a\n")
                check(f.readline(), b"N 1\n")
                for ch in (b"G", b" ", b"4", b" ", b"xyz", b"\r", b"\n"):
                    s.sendall(ch)
                    _sync_shard(port, 92)
                check(f.readline(), b"N 4\n")
                # Flush-on-error (P1-4): first valid reply must be sent before closing on bad frame.
                s.sendall(b"G 5 a\nBAD 6 b\n")
                check(f.readline(), b"N 5\n")
                check(f.read(), b"")
            # Strict single-byte op & field count checks (P1-4).
            for bad in (b"GET 1 a\n", b"QUIT 1\n", b"D 1 extra\n", b"G 1 a extra\n"):
                with socket.create_connection(("127.0.0.1", port), timeout=3) as s, s.makefile("rb") as f:
                    s.sendall(bad)
                    check(f.read(), b"")
            with socket.create_connection(("127.0.0.1", port), timeout=3) as s, s.makefile("rb") as f:
                s.sendall(b"Q 99\n")
                check(f.readline(), b"B 99\n")
            check(node[1].wait(timeout=5), 0)
            print("pion_aio fragmented TCP lines (P0), shard flush-on-error & strict ops (P1-4) OK")
        finally:
            run_one.wait_and_rss([node], timeout=0.1)


def verify_protocol_guards():
    """Cover P1-1 integer overflow/wrap, strict ACK, RPC reply fragmentation, backend overflow/id echo, auth flush."""
    # 1. Coordinator: reject wrapped/overflowed ACK IDs, trailing ACK tokens, overflowing Content-Length, and handle fragmented RPC reply.
    with tempfile.TemporaryDirectory(prefix="nb_guard_") as tmp, ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
        for listener in listeners:
            listener.settimeout(3)
        port, = run_one.alloc_ports(1)
        ready = Path(tmp) / "coord.ready"
        args = ["coord", str(port), "4", str(ready), *(str(s.getsockname()[1]) for s in listeners)]
        node = run_one.spawn_node("coord", "pion_aio", "kv_cluster", args, 4, Path(tmp))
        try:
            run_one.wait_file(ready, procs=[node[:2]])
            peers = [[stack.enter_context(s.accept()[0]) for _ in range(4)] for s in listeners]

            def recv_cmd(shard, op):
                readable, _, _ = select.select(peers[shard], [], [], 3)
                link, = readable
                link.settimeout(3)
                with link.makefile("rb") as stream:
                    parts = stream.readline().split()
                check(parts[0], op)
                return link, parts[1]

            primary = fnv(b"k0000", 32) % 3
            # Fragmented RPC reply on GET (P0 reply direction).
            with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                client.sendall(b"GET /kv/k0000 HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
                link, rid = recv_cmd(primary, b"G")
                link.sendall(b"V " + rid + b" ")
                select.select([], [], [], 0.02)
                link.sendall(b"fragval\r\n")
                resp = http.client.HTTPResponse(client)
                resp.begin()
                check((resp.status, resp.read()), (200, b"fragval"))

            # Overflowing Content-Length must be rejected immediately.
            with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                client.sendall(b"PUT /kv/k0000 HTTP/1.1\r\nContent-Length: 4294967299\r\n\r\nabc")
                check(client.recv(1), b"")
            with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                client.sendall(b"PUT /kv/k0000 HTTP/1.1\r\nContent-Length: 18446744073709551619\r\n\r\nabc")
                check(client.recv(1), b"")
        finally:
            run_one.wait_and_rss([node], timeout=0.1)

    # Test each wrapped/overflowed/trailing ACK in its own coordinator so each closes a fresh link cleanly.
    for bad_ack in (b"O 4295032832\n", b"O 18446744073709617152\n", b"O {ID} wrong\n"):
        with tempfile.TemporaryDirectory(prefix="nb_ack_") as tmp, ExitStack() as stack:
            listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
            for listener in listeners:
                listener.settimeout(3)
            port, = run_one.alloc_ports(1)
            ready = Path(tmp) / "coord.ready"
            args = ["coord", str(port), "1", str(ready), *(str(s.getsockname()[1]) for s in listeners)]
            node = run_one.spawn_node("coord", "pion_aio", "kv_cluster", args, 1, Path(tmp))
            try:
                run_one.wait_file(ready, procs=[node[:2]])
                peers = [stack.enter_context(s.accept()[0]) for s in listeners]
                for p in peers:
                    p.settimeout(3)
                primary = fnv(b"k0000", 32) % 3
                with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
                    client.sendall(b"PUT /kv/k0000 HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc")
                    pa = peers[primary].makefile("rb").readline().split()
                    pb = peers[(primary + 1) % 3].makefile("rb").readline().split()
                    peers[primary].sendall(b"O " + pa[1] + b"\n")
                    peers[(primary + 1) % 3].sendall(bad_ack.replace(b"{ID}", pb[1]))
                    check(client.recv(1), b"")
            finally:
                run_one.wait_and_rss([node], timeout=0.1)

    # 2. Gateway backend WORK overflow & ID leading-zero echo; auth flush-on-error.
    with tempfile.TemporaryDirectory(prefix="nb_gwguard_") as tmp:
        bport, aport = run_one.alloc_ports(2)
        bready, aready = Path(tmp) / "b.ready", Path(tmp) / "a.ready"
        bnode = run_one.spawn_node("backend", "pion_aio", "gateway_mesh", ["backend", str(bport), "1", str(bready), "0"], 1, Path(tmp))
        anode = run_one.spawn_node("auth", "pion_aio", "gateway_mesh", ["auth", str(aport), "1", str(aready)], 1, Path(tmp))
        try:
            run_one.wait_file(bready, procs=[bnode[:2]])
            run_one.wait_file(aready, procs=[anode[:2]])
            with socket.create_connection(("127.0.0.1", bport), timeout=3) as s, s.makefile("rb") as f:
                s.sendall(b"WORK 0007 F 1 1\n")
                check(f.readline(), f"WOK 0007 {work(1, 1)}\n".encode())
            for bad_work in (
                b"WORK 0007 F 1 9223372036854775808\n",
                b"WORK 0007 F 1 18446744073709617152\n",
                b"WORK 0007 F 9223372036854775808 1\n",
            ):
                with socket.create_connection(("127.0.0.1", bport), timeout=3) as s, s.makefile("rb") as f:
                    s.sendall(bad_work)
                    check(f.read(), b"")
            with socket.create_connection(("127.0.0.1", aport), timeout=3) as s, s.makefile("rb") as f:
                s.sendall(b"AUTH 1 u1 t1\nBAD 2\n")
                sig = fnv(b"u1:t1:secret", 32)
                check(f.readline(), f"AOK 1 1 {sig:08x}\n".encode())
                check(f.read(), b"")
            # Clean shutdown.
            with socket.create_connection(("127.0.0.1", bport), timeout=3) as s, s.makefile("rb") as f:
                s.sendall(b"QUIT 1\n"); check(f.readline(), b"BYE 1\n")
            with socket.create_connection(("127.0.0.1", aport), timeout=3) as s, s.makefile("rb") as f:
                s.sendall(b"QUIT 1\n"); check(f.readline(), b"BYE 1\n")
            check([bnode[1].wait(timeout=5), anode[1].wait(timeout=5)], [0, 0])
        finally:
            run_one.wait_and_rss([bnode, anode], timeout=0.1)
    print("pion_aio overflow/wrap ACKs, fragmented RPC reply, backend WORK guards & auth flush-on-error OK")


def verify_large_puts_and_ci_headers():
    """Cover P1-3 (8170 B & 8192 B PUT bodies) and case-insensitive Content-Length."""
    with cluster("kv_cluster", "pion_aio") as port:
        for size in (8170, 8192):
            body = bytes(65 + (i % 26) for i in range(size))
            key = f"big{size}"
            with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                req = (f"PUT /kv/{key} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                       f"CoNtEnT-LeNgTh: {size}\r\n\r\n").encode() + body
                s.sendall(req)
                r = http.client.HTTPResponse(s); r.begin()
                check((r.status, r.read()), (200, b"OK"))
                s.sendall(f"GET /kv/{key} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n".encode())
                r2 = http.client.HTTPResponse(s); r2.begin()
                check((r2.status, r2.read()), (200, body))
        # Reject >8192 B body (closing with unread body bytes may yield FIN or RST).
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"PUT /kv/too_big HTTP/1.1\r\nContent-Length: 8193\r\n\r\n" + b"a" * 8193)
            try:
                check(s.recv(1), b"")
            except ConnectionResetError:
                pass
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/shutdown", b"")
        check(conn.getresponse().status, 200)
        conn.close()
    with cluster("gateway_mesh", "pion_aio", 0) as port:
        body = json.dumps(dict(user="u001", token="tok_001", kind="F", seed=1, iters=64), separators=(",", ":")).encode()
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b"POST /api/v1/query HTTP/1.1\r\nHost: 127.0.0.1\r\nCoNtEnT-LeNgTh: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            r = http.client.HTTPResponse(s); r.begin()
            check(r.status, 200)
            check(json.loads(r.read())["digest"], work(1, 64))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/shutdown", b"")
        check(conn.getresponse().status, 200)
        conn.close()
    print("pion_aio 8170 B & 8192 B PUT bodies and mixed-case Content-Length OK")


def proc_threads(wrapper_pid):
    child, = Path(f"/proc/{wrapper_pid}/task/{wrapper_pid}/children").read_text().split()
    status_threads = None
    for line in Path(f"/proc/{child}/status").read_text().splitlines():
        if line.startswith("Threads:"):
            status_threads = int(line.split(":", 1)[1].strip())
            break
    task_threads = len(list(Path(f"/proc/{child}/task").iterdir()))
    check(status_threads, task_threads)
    return status_threads


def verify_pool_backend():
    """Verify default pool backend: 1+4 threads, out-of-order mixed WORK, half-close, RST disconnect, guards, QUIT."""
    with tempfile.TemporaryDirectory(prefix="nb_pool_") as tmp:
        bport, = run_one.alloc_ports(1)
        bready = Path(tmp) / "b.ready"
        bnode = run_one.spawn_node("backend", "pion_aio", "gateway_mesh",
                                   ["backend", str(bport), "4", str(bready), "0"], 4, Path(tmp))
        pport, = run_one.alloc_ports(1)
        pready = Path(tmp) / "p.ready"
        pnode = run_one.spawn_node("pion_backend", "pion", "gateway_mesh",
                                   ["backend", str(pport), "4", str(pready)], 4, Path(tmp))
        try:
            run_one.wait_file(bready, procs=[bnode[:2]])
            run_one.wait_file(pready, procs=[pnode[:2]])
            aio_meta = run_one.aio_info([bnode], 4, 0)["backend"]
            check("io_cores=1 compute_workers=4 check_every=0 mode=pool " in aio_meta["io_info"], True)
            check(aio_meta["io_uring_fds"] >= 1, True)
            aio_threads = proc_threads(bnode[1].pid)
            pion_threads = proc_threads(pnode[1].pid)
            # Active business threads: 1 aio::Fibers I/O thread + 4 compute threads (equal to pion).
            # Startup snapshot reports 6 vs 5 total OS threads due to aio's process-level detached
            # stall_watch thread (pion-native 9728de52: pion_aio_fiber.h:2486-2493,1712-1727, pion_aio.c:1841-1849).
            check((aio_threads, pion_threads), (6, 5))

            # 1. 256 mixed fast/slow pipelined WORK with immediate SHUT_WR.
            frames, expected = [], []
            for rid in range(1, 257):
                if rid <= 8:
                    kind, iters = "H", 2000000
                elif rid % 16 == 0:
                    kind, iters = "H", 200000
                else:
                    kind, iters = "F", 64
                frames.append(f"WORK {rid} {kind} {rid} {iters}\n".encode())
                expected.append(f"WOK {rid} {work(rid, iters)}\n".encode())
            with socket.create_connection(("127.0.0.1", bport), timeout=10) as s, s.makefile("rb") as f:
                s.sendall(b"".join(frames))
                s.shutdown(socket.SHUT_WR)
                received = []
                while True:
                    line = f.readline()
                    if not line:
                        break
                    received.append(line)
                check(sorted(received), sorted(expected))
                out_of_order = received != expected
            aio_threads_after = proc_threads(bnode[1].pid)
            check(aio_threads_after, 6)

            # 2. Abrupt mid-stream RST disconnect with heavy 2M-iter jobs in flight.
            for _ in range(2):
                s = socket.create_connection(("127.0.0.1", bport), timeout=5)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                burst = b"".join(f"WORK {i} H {i} 2000000\n".encode() for i in range(1, 33))
                s.sendall(burst)
                s.close()
            time.sleep(0.05)

            # 3. Healthy follow-up WORK + raw ID echo (0007); 4 compute threads may finish out of order.
            with socket.create_connection(("127.0.0.1", bport), timeout=10) as s, s.makefile("rb") as f:
                s.sendall(b"WORK 0007 F 1 1\nWORK 42 F 9 64\n")
                got = [f.readline(), f.readline()]
                want = [f"WOK 0007 {work(1, 1)}\n".encode(), f"WOK 42 {work(9, 64)}\n".encode()]
                check(sorted(got), sorted(want))

            # 4. Flush-on-error: valid WORK followed by bad frame must deliver WOK before closing.
            with socket.create_connection(("127.0.0.1", bport), timeout=10) as s, s.makefile("rb") as f:
                s.sendall(b"WORK 7 F 3 16\nBAD 8\n")
                check(f.readline(), f"WOK 7 {work(3, 16)}\n".encode())
                check(f.read(), b"")

            # 5. Overflow / malformed WORK frames rejected cleanly.
            for bad_work in (
                b"BAD\n",
                b"WORK 1 F 1 1 extra\n",
                b"WORK 0007 F 1 9223372036854775808\n",
                b"WORK 0007 F 1 18446744073709617152\n",
                b"WORK 0007 F 9223372036854775808 1\n",
            ):
                with socket.create_connection(("127.0.0.1", bport), timeout=5) as s, s.makefile("rb") as f:
                    s.sendall(bad_work)
                    check(f.read(), b"")

            # 6. Clean QUIT after valid work (process must exit 0 with no orphan threads).
            with socket.create_connection(("127.0.0.1", bport), timeout=10) as s, s.makefile("rb") as f:
                s.sendall(b"WORK 11 F 5 128\n")
                check(f.readline(), f"WOK 11 {work(5, 128)}\n".encode())
                s.sendall(b"QUIT 99\n")
                check(f.readline(), b"BYE 99\n")
                check(f.read(), b"")
            with socket.create_connection(("127.0.0.1", pport), timeout=5) as s, s.makefile("rb") as f:
                s.sendall(b"QUIT 1\n")
                check(f.readline(), b"BYE 1\n")
            check([bnode[1].wait(timeout=10), pnode[1].wait(timeout=10)], [0, 0])
            print(f"pion_aio pool backend OK (threads aio={aio_threads}->{aio_threads_after} "
                  f"[1 io + 4 compute + 1 detached stall_watch] pion={pion_threads} [1 io + 4 compute], "
                  f"rings={aio_meta['io_uring_fds']}, ooo={out_of_order})")
        finally:
            run_one.wait_and_rss([bnode, pnode], timeout=0.1)



def verify_pool_work_ch_full(runtimes=("pion", "pion_aio")):
    """Send more WORK than gateway_mesh backend work_ch (cap 4096) holds: 8 heavy jobs, then 4,300 light ones."""
    import threading

    targets = [rt for rt in runtimes if rt in ("pion", "pion_aio")]
    if not targets:
        return
    heavy_n, light_n = 8, 4300
    total = heavy_n + light_n
    frames, expected = [], []
    for rid in range(1, total + 1):
        if rid <= heavy_n:
            kind, iters = "H", 2000000
        else:
            kind, iters = "F", 1
        frames.append(f"WORK {rid} {kind} {rid} {iters}\n".encode())
        expected.append(f"WOK {rid} {work(rid, iters)}\n".encode())
    payload = b"".join(frames)
    want_sorted = sorted(expected)

    for rt in targets:
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix=f"nb_pool_full_{rt}_") as tmp:
            port, = run_one.alloc_ports(1)
            ready = Path(tmp) / "b.ready"
            args = ["backend", str(port), "4", str(ready)]
            if rt == "pion_aio":
                args.append("0")
            node = run_one.spawn_node("backend", rt, "gateway_mesh", args, 4, Path(tmp))
            try:
                run_one.wait_file(ready, procs=[node[:2]])
                with socket.create_connection(("127.0.0.1", port), timeout=15) as s:
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    s.settimeout(20)
                    received = []
                    reader_err = []

                    def _reader():
                        try:
                            with s.makefile("rb") as rf:
                                for _ in range(total):
                                    line = rf.readline()
                                    if not line:
                                        raise AssertionError(f"{rt}: EOF after {len(received)}/{total} WOK replies")
                                    received.append(line)
                        except BaseException as exc:  # noqa: BLE001
                            reader_err.append(exc)

                    rt_thread = threading.Thread(target=_reader, daemon=True)
                    rt_thread.start()
                    s.sendall(payload)
                    rt_thread.join(timeout=25)
                    if rt_thread.is_alive():
                        raise AssertionError(f"{rt}: timed out waiting for {total} WOK replies ({len(received)} received)")
                    if reader_err:
                        raise reader_err[0]
                    check(len(received), total)
                    check(sorted(received), want_sorted)
                    s.sendall(b"QUIT 777\n")
                    with s.makefile("rb") as rf:
                        check(rf.readline(), b"BYE 777\n")
                        check(rf.read(), b"")
                check(node[1].wait(timeout=10), 0)
            finally:
                run_one.wait_and_rss([node], timeout=0.1)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        print(f"{rt} gateway_mesh pool work_ch overflow OK ({heavy_n} heavy + {light_n} light = {total} replies, "
              f"QUIT->BYE rc=0, {elapsed_ms:.0f} ms)")

def verify_insched_env():
    """Verify PION_AIO_IN_SCHED=1 restores the legacy cores=4 in-scheduler backend."""
    old = os.environ.get("PION_AIO_IN_SCHED")
    os.environ["PION_AIO_IN_SCHED"] = "1"
    try:
        verify_gateway("pion_aio", 0)
        with tempfile.TemporaryDirectory(prefix="nb_insched_") as tmp:
            bport, = run_one.alloc_ports(1)
            bready = Path(tmp) / "b.ready"
            bnode = run_one.spawn_node("backend", "pion_aio", "gateway_mesh",
                                       ["backend", str(bport), "4", str(bready), "0"], 4, Path(tmp))
            try:
                run_one.wait_file(bready, procs=[bnode[:2]])
                meta = run_one.aio_info([bnode], 4, 0)["backend"]
                check(" backend=fibers cores=4 check_every=0 " in meta["io_info"], True)
                ithreads = proc_threads(bnode[1].pid)
                with socket.create_connection(("127.0.0.1", bport), timeout=5) as s, s.makefile("rb") as f:
                    s.sendall(b"WORK 0007 F 1 1\n")
                    check(f.readline(), f"WOK 0007 {work(1, 1)}\n".encode())
                    s.sendall(b"QUIT 1\n")
                    check(f.readline(), b"BYE 1\n")
                check(bnode[1].wait(timeout=5), 0)
                print(f"pion_aio PION_AIO_IN_SCHED=1 OK (idle_threads={ithreads}, {proc_threads_note(meta)})")
            finally:
                run_one.wait_and_rss([bnode], timeout=0.1)
    finally:
        if old is None:
            os.environ.pop("PION_AIO_IN_SCHED", None)
        else:
            os.environ["PION_AIO_IN_SCHED"] = old


def proc_threads_note(meta):
    return f"rings={meta['io_uring_fds']} info={meta['io_info']!r}"


@contextmanager
def pubsub_cluster(runtime):
    """Start all 3 brokers simultaneously to verify zero peer-dial deadlock."""
    c0, c1, c2, m0, m1, m2 = run_one.alloc_ports(6)
    cports = [c0, c1, c2]
    mports = [m0, m1, m2]
    nodes = []
    with tempfile.TemporaryDirectory(prefix="nb_ps_") as tmp:
        try:
            for idx in range(3):
                rf = Path(tmp) / f"broker{idx}.ready"
                peers = [mports[(idx + 1) % 3], mports[(idx + 2) % 3]]
                args = [str(idx), str(cports[idx]), str(mports[idx]), "4", str(rf), str(peers[0]), str(peers[1])]
                nodes.append(run_one.spawn_node(f"broker{idx}", runtime, "pubsub_mesh", args, 4, Path(tmp)))
            for idx in range(3):
                run_one.wait_file(Path(tmp) / f"broker{idx}.ready", procs=[(n, p) for n, p, *_ in nodes])
            if runtime == "pion_aio":
                run_one.aio_info(nodes, 4, 0)
            yield cports
            run_one.wait_and_rss(nodes)
            check([p.returncode for _, p, *_ in nodes], [0] * 3)
        finally:
            if any(p.poll() is None for _, p, *_ in nodes):
                run_one.wait_and_rss(nodes, timeout=0)


def verify_pubsub(runtime):
    with pubsub_cluster(runtime) as cports:
        result = json.loads(subprocess.check_output(
            [ROOT / "harness/bench_pubsub", str(cports[0]), str(cports[1]), str(cports[2]),
             "20", "10", "2", "100"], timeout=60))
        check(result["errors"], 0)
        check(result["delivered"], result["expected"])
        check(result["xor_ok"], True)
        print(runtime, f"pubsub_mesh {result['delivered']}/{result['expected']} xor_ok=True OK")


def verify_pubsub_adversarial():
    """Verify real RST sub disconnect, slow-sub full-queue QUIT exit, dead-peer no-PUBOK, frag/CRLF & QUIT."""
    with pubsub_cluster("pion_aio") as cports:
        with ExitStack() as stack:
            sub_dead = socket.create_connection(("127.0.0.1", cports[0]), timeout=5)
            sub_dead.settimeout(5)
            f_dead = sub_dead.makefile("rb")
            sub_live = stack.enter_context(socket.create_connection(("127.0.0.1", cports[0]), timeout=5))
            sub_rem = stack.enter_context(socket.create_connection(("127.0.0.1", cports[1]), timeout=5))
            sub_frag = stack.enter_context(socket.create_connection(("127.0.0.1", cports[2]), timeout=5))
            for s in (sub_live, sub_rem, sub_frag):
                s.settimeout(5)
            f_live = stack.enter_context(sub_live.makefile("rb"))
            f_rem = stack.enter_context(sub_rem.makefile("rb"))
            f_frag = stack.enter_context(sub_frag.makefile("rb"))
            sub_dead.sendall(b"SUB t0\n")
            sub_live.sendall(b"SUB t0\n")
            sub_rem.sendall(b"SUB t0\n")
            check(f_dead.readline(), b"SUBOK t0\n")
            check(f_live.readline(), b"SUBOK t0\n")
            check(f_rem.readline(), b"SUBOK t0\n")

            # Disconnect sub_dead abruptly via REAL RST: close makefile wrapper first so the FD truly closes!
            f_dead.close()
            sub_dead.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            sub_dead.close()
            check(sub_dead.fileno(), -1)
            time.sleep(0.05)

            # Publish on broker 0; live local sub and remote sub must both receive it.
            pub = stack.enter_context(socket.create_connection(("127.0.0.1", cports[0]), timeout=5))
            pub.settimeout(5)
            f_pub = stack.enter_context(pub.makefile("rb"))
            pub.sendall(b"PUB t0 1 0 1000 hello\n")
            check(f_pub.readline(), b"PUBOK 1\n")
            check(f_live.readline(), b"MSG t0 1 0 1000 hello\n")
            check(f_rem.readline(), b"MSG t0 1 0 1000 hello\n")

            # TCP fragmentation and CRLF lines for SUB and PUB.
            for ch in (b"SU", b"B ", b"t5", b"\r", b"\n"):
                sub_frag.sendall(ch)
                time.sleep(0.005)
            check(f_frag.readline(), b"SUBOK t5\n")
            for ch in (b"PU", b"B t5 ", b"99 0 ", b"2000 ", b"fragbody", b"\r", b"\n"):
                pub.sendall(ch)
                time.sleep(0.005)
            check(f_pub.readline(), b"PUBOK 99\n")
            check(f_frag.readline(), b"MSG t5 99 0 2000 fragbody\n")

            # Clean shutdown across all 3 brokers.
            for p in cports:
                with socket.create_connection(("127.0.0.1", p), timeout=5) as qc, qc.makefile("rb") as qf:
                    qc.sendall(b"QUIT\n")
                    check(qf.readline(), b"BYE\n")

    # P1-4: real backpressure slow-sub tests + subscriber self-QUIT (full queue & TCP-blocked non-full queue).
    def launch_ps_cluster(tmp_dir, workers=2):
        ports = run_one.alloc_ports(6)
        cps, mps = ports[:3], ports[3:]
        ns = []
        for idx in range(3):
            rf = Path(tmp_dir) / f"broker{idx}.ready"
            peers = [mps[(idx + 1) % 3], mps[(idx + 2) % 3]]
            args = [str(idx), str(cps[idx]), str(mps[idx]), str(workers), str(rf), str(peers[0]), str(peers[1])]
            ns.append(run_one.spawn_node(f"broker{idx}", "pion_aio", "pubsub_mesh", args, workers, Path(tmp_dir)))
        for idx in range(3):
            run_one.wait_file(Path(tmp_dir) / f"broker{idx}.ready", procs=[(n, p) for n, p, *_ in ns])
        return cps, ns

    def fill_slow_sub_until_backpressured(pub_port):
        slow = socket.create_connection(("127.0.0.1", pub_port), timeout=5)
        slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        slow.settimeout(5)
        f_slow = slow.makefile("rb")
        slow.sendall(b"SUB slowt\n")
        check(f_slow.readline(), b"SUBOK slowt\n")
        f_slow.close()  # keep `slow` socket open without ever reading again!

        pub = socket.create_connection(("127.0.0.1", pub_port), timeout=5)
        pub.settimeout(0.35)
        f_pub = pub.makefile("rb")
        payload = "X" * 512
        backpressured = False
        sent_n = 0
        # Send in small bursts and wait for PUBOK; the moment slow's Channel(4096) fills
        # and writer_loop blocks in io.send, broker0's client_conn blocks in io.put and stops sending PUBOK.
        for i in range(1, 20000):
            try:
                pub.sendall(f"PUB slowt {i} 0 1000 {payload}\n".encode())
                line = f_pub.readline()
                if line != f"PUBOK {i}\n".encode():
                    raise AssertionError(f"unexpected pub reply: {line!r}")
                sent_n = i
            except (TimeoutError, socket.timeout, BlockingIOError):
                backpressured = True
                break
        f_pub.close()
        check(backpressured, True)
        check(sent_n >= 1, True)
        # Verify another publisher on an unrelated topic still receives PUBOK immediately.
        with socket.create_connection(("127.0.0.1", pub_port), timeout=3) as fp, fp.makefile("rb") as fpf:
            fp.settimeout(3)
            fp.sendall(b"PUB fastt 77 0 2000 ok\n")
            check(fpf.readline(), b"PUBOK 77\n")
        return slow, pub, sent_n

    # (a) Control conn QUIT while slow sub queue is truly backpressured & pub/mesh are online.
    with tempfile.TemporaryDirectory(prefix="nb_ps_slow_a_") as tmp:
        cps, ns = launch_ps_cluster(tmp)
        try:
            with ExitStack() as stack:
                slow, pub, _ = fill_slow_sub_until_backpressured(cps[0])
                stack.callback(slow.close)
                stack.callback(pub.close)
                t_q = time.monotonic()
                for p in cps:
                    with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                        qc.sendall(b"QUIT\n")
                        check(qf.readline(), b"BYE\n")
                for _, proc, *_ in ns:
                    check(proc.wait(timeout=3.0), 0)
                check(time.monotonic() - t_q < 3.0, True)
        finally:
            if any(p.poll() is None for _, p, *_ in ns):
                run_one.wait_and_rss(ns, timeout=0)

    # (b) Full-queue slow subscriber itself sends QUIT -> must exit <= 3s rc=0 (never blocks waiting for drain).
    with tempfile.TemporaryDirectory(prefix="nb_ps_slow_b_") as tmp:
        cps, ns = launch_ps_cluster(tmp)
        try:
            with ExitStack() as stack:
                slow, pub, _ = fill_slow_sub_until_backpressured(cps[0])
                stack.callback(slow.close)
                stack.callback(pub.close)
                t_q = time.monotonic()
                slow.settimeout(3.0)
                slow.sendall(b"QUIT\n")
                check(ns[0][1].wait(timeout=3.0), 0)
                for p in (cps[1], cps[2]):
                    with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                        qc.sendall(b"QUIT\n")
                        check(qf.readline(), b"BYE\n")
                check([ns[1][1].wait(timeout=3.0), ns[2][1].wait(timeout=3.0)], [0, 0])
                check(time.monotonic() - t_q < 3.0, True)
        finally:
            if any(p.poll() is None for _, p, *_ in ns):
                run_one.wait_and_rss(ns, timeout=0)

    # (c) Non-full queue but TCP-recv-buffer-filled subscriber sends QUIT -> must exit <= 3s rc=0 (500ms cap).
    with tempfile.TemporaryDirectory(prefix="nb_ps_slow_c_") as tmp:
        cps, ns = launch_ps_cluster(tmp)
        try:
            with ExitStack() as stack:
                tcp_sub = socket.create_connection(("127.0.0.1", cps[0]), timeout=5)
                tcp_sub.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                tcp_sub.settimeout(5)
                f_ts = tcp_sub.makefile("rb")
                tcp_sub.sendall(b"SUB tcpt\n")
                check(f_ts.readline(), b"SUBOK tcpt\n")
                f_ts.close()
                stack.callback(tcp_sub.close)
                # Send a burst (1200 msgs << 4096 channel cap) with 4 KB payload (~4.8 MB) to fill kernel TCP buffers.
                with socket.create_connection(("127.0.0.1", cps[0]), timeout=5) as fp, fp.makefile("rb") as fpf:
                    fp.settimeout(5)
                    big = "Z" * 4096
                    for i in range(1, 1201):
                        fp.sendall(f"PUB tcpt {i} 0 1000 {big}\n".encode())
                        check(fpf.readline(), f"PUBOK {i}\n".encode())
                time.sleep(0.05)
                t_q = time.monotonic()
                tcp_sub.sendall(b"QUIT\n")
                check(ns[0][1].wait(timeout=3.0), 0)
                for p in (cps[1], cps[2]):
                    with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                        qc.sendall(b"QUIT\n")
                        check(qf.readline(), b"BYE\n")
                check([ns[1][1].wait(timeout=3.0), ns[2][1].wait(timeout=3.0)], [0, 0])
                check(time.monotonic() - t_q < 3.0, True)
        finally:
            if any(p.poll() is None for _, p, *_ in ns):
                run_one.wait_and_rss(ns, timeout=0)

    # P1-5: dead outbound peer must NOT allow subsequent PUB to return PUBOK.
    c0, c1, c2, m0, m1, m2 = run_one.alloc_ports(6)
    cports = [c0, c1, c2]
    mports = [m0, m1, m2]
    nodes = []
    with tempfile.TemporaryDirectory(prefix="nb_ps_peer_") as tmp:
        try:
            for idx in range(3):
                rf = Path(tmp) / f"broker{idx}.ready"
                peers = [mports[(idx + 1) % 3], mports[(idx + 2) % 3]]
                args = [str(idx), str(cports[idx]), str(mports[idx]), "2", str(rf), str(peers[0]), str(peers[1])]
                nodes.append(run_one.spawn_node(f"broker{idx}", "pion_aio", "pubsub_mesh", args, 2, Path(tmp)))
            for idx in range(3):
                run_one.wait_file(Path(tmp) / f"broker{idx}.ready", procs=[(n, p) for n, p, *_ in nodes])
            with socket.create_connection(("127.0.0.1", c0), timeout=5) as pub, pub.makefile("rb") as pf:
                pub.settimeout(3)
                pub.sendall(b"PUB p0 1 0 1000 ok\n")
                check(pf.readline(), b"PUBOK 1\n")
                # Terminate broker1 so broker0's outbound peer link dies.
                with socket.create_connection(("127.0.0.1", c1), timeout=3) as qc, qc.makefile("rb") as qf:
                    qc.sendall(b"QUIT\n")
                    check(qf.readline(), b"BYE\n")
                check(nodes[1][1].wait(timeout=3), 0)
                time.sleep(0.05)
                # Keep publishing until broker0 detects broken peer0 write and stops ACKing PUBOK (must fail cleanly).
                saw_fail = False
                for i in range(2, 200):
                    try:
                        pub.sendall(f"PUB p0 {i} 0 1000 after\n".encode())
                        line = pf.readline()
                    except (BrokenPipeError, ConnectionResetError):
                        saw_fail = True
                        break
                    if line == b"":
                        saw_fail = True
                        break
                    check(line, f"PUBOK {i}\n".encode())
                check(saw_fail, True)
            for p in (c0, c2):
                with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                    qc.sendall(b"QUIT\n")
                    check(qf.readline(), b"BYE\n")
            check([nodes[0][1].wait(timeout=3), nodes[2][1].wait(timeout=3)], [0, 0])
        finally:
            if any(p.poll() is None for _, p, *_ in nodes):
                run_one.wait_and_rss(nodes, timeout=0)

    # P1 regression: single sendall of 127/128/129 distinct SUBs + QUIT must deliver all SUBOKs + exactly 1 trailing BYE\n.
    for wcnt, n_subs in ((1, 127), (1, 128), (1, 129), (4, 128)):
        with tempfile.TemporaryDirectory(prefix=f"nb_ps_subq_{wcnt}_{n_subs}_") as tmp:
            cps, ns = launch_ps_cluster(tmp, workers=wcnt)
            try:
                payload = "".join(f"SUB sq{i}\n" for i in range(n_subs)).encode() + b"QUIT\n"
                with socket.create_connection(("127.0.0.1", cps[0]), timeout=5) as sc:
                    sc.settimeout(5)
                    sc.sendall(payload)
                    chunks = []
                    while True:
                        buf = sc.recv(65536)
                        if not buf:
                            break
                        chunks.append(buf)
                got_lines = b"".join(chunks).splitlines(True)
                exp_lines = [f"SUBOK sq{i}\n".encode() for i in range(n_subs)] + [b"BYE\n"]
                check(got_lines, exp_lines)
                check(ns[0][1].wait(timeout=3.0), 0)
                for p in (cps[1], cps[2]):
                    with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                        qc.sendall(b"QUIT\n")
                        check(qf.readline(), b"BYE\n")
                check([ns[1][1].wait(timeout=3.0), ns[2][1].wait(timeout=3.0)], [0, 0])
            finally:
                if any(p.poll() is None for _, p, *_ in ns):
                    run_one.wait_and_rss(ns, timeout=0)

    # P1/P2 regression: concurrent publisher during subscriber QUIT -> exact 1 trailing BYE\n, only MSG before BYE\n, verified PUBOKs.
    import threading
    for _ in range(3):
        with tempfile.TemporaryDirectory(prefix="nb_ps_pubq_") as tmp:
            cps, ns = launch_ps_cluster(tmp, workers=4)
            stop = threading.Event()
            quit_sent = threading.Event()
            first_pubok = threading.Event()
            pub_errs = []
            pub_ok_count = [0]
            def pub_loop(port):
                seq = 1
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=3) as ps, ps.makefile("rb") as pf:
                        ps.settimeout(2.0)
                        while not stop.is_set():
                            ps.sendall(f"PUB race {seq} 0 1000 hi\n".encode())
                            ln = pf.readline()
                            if ln == b"":
                                if not stop.is_set() and not quit_sent.is_set():
                                    pub_errs.append(f"unexpected EOF at seq={seq}")
                                break
                            exp = f"PUBOK {seq}\n".encode()
                            if ln != exp:
                                pub_errs.append(f"PUBOK mismatch at seq={seq}: got {ln!r}, expected {exp!r}")
                                break
                            pub_ok_count[0] += 1
                            first_pubok.set()
                            seq += 1
                except (BrokenPipeError, ConnectionResetError) as e:
                    if not stop.is_set() and not quit_sent.is_set():
                        pub_errs.append(f"pub socket error at seq={seq}: {e!r}")
                except OSError as e:
                    if not stop.is_set():
                        pub_errs.append(f"pub unexpected OSError at seq={seq}: {e!r}")
            try:
                with socket.create_connection(("127.0.0.1", cps[0]), timeout=5) as sc:
                    sc.settimeout(5)
                    sc.sendall(b"SUB race\n")
                    subok = b""
                    while not subok.endswith(b"\n"):
                        b = sc.recv(1)
                        if not b:
                            raise AssertionError("EOF waiting for SUBOK race")
                        subok += b
                    check(subok, b"SUBOK race\n")
                    t = threading.Thread(target=pub_loop, args=(cps[0],), daemon=True)
                    t.start()
                    # Wait until at least one real MSG line arrives before sending QUIT (no blind sleep).
                    pre = b""
                    saw_msg = False
                    while not saw_msg:
                        b = sc.recv(1)
                        if not b:
                            raise AssertionError(f"EOF waiting for first MSG race (got {pre!r}, pub_errs={pub_errs})")
                        pre += b
                        if pre.endswith(b"\n"):
                            for pl in pre.splitlines(True):
                                if not pl.startswith(b"MSG race "):
                                    raise AssertionError(f"unexpected line before first MSG race: {pl!r}")
                            saw_msg = True
                    if not first_pubok.wait(timeout=3.0):
                        raise AssertionError(f"timed out waiting for first PUBOK before QUIT (pub_errs={pub_errs})")
                    quit_sent.set()
                    sc.sendall(b"QUIT\n")
                    chunks = [pre]
                    while True:
                        buf = sc.recv(65536)
                        if not buf:
                            break
                        chunks.append(buf)
                    stop.set()
                    t.join(timeout=2.0)
                check(t.is_alive(), False)
                check(pub_errs, [])
                check(pub_ok_count[0] >= 1, True)
                lines = b"".join(chunks).splitlines(True)
                check(lines.count(b"BYE\n"), 1)
                check(lines[-1], b"BYE\n")
                check(len(lines) >= 2, True)
                check(all(ln.startswith(b"MSG race ") for ln in lines[:-1]), True)
                check(ns[0][1].wait(timeout=3.0), 0)
                for p in (cps[1], cps[2]):
                    with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                        qc.sendall(b"QUIT\n")
                        check(qf.readline(), b"BYE\n")
                check([ns[1][1].wait(timeout=3.0), ns[2][1].wait(timeout=3.0)], [0, 0])
            finally:
                stop.set()
                if any(p.poll() is None for _, p, *_ in ns):
                    run_one.wait_and_rss(ns, timeout=0)

    # Standalone stopped-reader QUIT bounded timeout test (<= 2.5s clean exit rc=0).
    with tempfile.TemporaryDirectory(prefix="nb_ps_stall_q_") as tmp:
        cps, ns = launch_ps_cluster(tmp, workers=4)
        try:
            with ExitStack() as stack:
                slow, pub, _ = fill_slow_sub_until_backpressured(cps[0])
                stack.callback(slow.close)
                stack.callback(pub.close)
                t_q = time.monotonic()
                slow.settimeout(2.5)
                slow.sendall(b"QUIT\n")
                check(ns[0][1].wait(timeout=2.5), 0)
                elapsed_q = time.monotonic() - t_q
                check(elapsed_q <= 2.5, True)
                for p in (cps[1], cps[2]):
                    with socket.create_connection(("127.0.0.1", p), timeout=2.5) as qc, qc.makefile("rb") as qf:
                        qc.sendall(b"QUIT\n")
                        check(qf.readline(), b"BYE\n")
                check([ns[1][1].wait(timeout=2.5), ns[2][1].wait(timeout=2.5)], [0, 0])
        finally:
            if any(p.poll() is None for _, p, *_ in ns):
                run_one.wait_and_rss(ns, timeout=0)

    # P2-1 regression: 8193-byte and 16384-byte (incl. \n) PUB lines must return PUBOK.
    with tempfile.TemporaryDirectory(prefix="nb_ps_bigpub_") as tmp:
        cps, ns = launch_ps_cluster(tmp, workers=2)
        try:
            with socket.create_connection(("127.0.0.1", cps[0]), timeout=5) as pub, pub.makefile("rb") as pf:
                pub.settimeout(5)
                for mid, total in ((1, 8193), (2, 16384)):
                    prefix = f"PUB bigt {mid} 0 1000 ".encode()
                    line = prefix + b"A" * (total - len(prefix) - 1) + b"\n"
                    check(len(line), total)
                    pub.sendall(line)
                    check(pf.readline(), f"PUBOK {mid}\n".encode())
            for p in cps:
                with socket.create_connection(("127.0.0.1", p), timeout=3) as qc, qc.makefile("rb") as qf:
                    qc.sendall(b"QUIT\n")
                    check(qf.readline(), b"BYE\n")
            check([p.wait(timeout=3.0) for _, p, *_ in ns], [0, 0, 0])
        finally:
            if any(p.poll() is None for _, p, *_ in ns):
                run_one.wait_and_rss(ns, timeout=0)

    print("pion_aio pubsub_mesh real-RST, slow-sub QUIT, dead-peer no-PUBOK, sub-127/128/129+QUIT, pub+QUIT race, 8193/16384B PUB, frag/CRLF & QUIT OK")


@contextmanager
def raft_cluster(runtime):
    p_lead, p_f1, p_f2 = run_one.alloc_ports(3)
    nodes = []
    with tempfile.TemporaryDirectory(prefix="nb_rf_") as tmp:
        try:
            for idx, fp in enumerate([p_f1, p_f2]):
                rf = Path(tmp) / f"follower{idx+1}.ready"
                nodes.append(run_one.spawn_node(f"follower{idx+1}", runtime, "raft_log",
                                                ["follower", str(fp), "4", str(rf)], 4, Path(tmp)))
            for idx in range(2):
                run_one.wait_file(Path(tmp) / f"follower{idx+1}.ready", procs=[(n, p) for n, p, *_ in nodes])
            lrf = Path(tmp) / "leader.ready"
            nodes.append(run_one.spawn_node("leader", runtime, "raft_log",
                                            ["leader", str(p_lead), "4", str(lrf), str(p_f1), str(p_f2)], 4, Path(tmp)))
            run_one.wait_file(lrf, procs=[(n, p) for n, p, *_ in nodes])
            if runtime == "pion_aio":
                run_one.aio_info(nodes, 4, 0)
            yield p_lead
            run_one.wait_and_rss(nodes)
            check([p.returncode for _, p, *_ in nodes], [0] * 3)
        finally:
            if any(p.poll() is None for _, p, *_ in nodes):
                run_one.wait_and_rss(nodes, timeout=0)


def parse_raft_stat(stat_line, expected_idx=None):
    if expected_idx is not None:
        return run_one.validate_raft_stat(stat_line, expected_idx)
    m = run_one.RAFT_STAT_RE.fullmatch(str(stat_line).strip())
    if not m:
        raise AssertionError(f"invalid Raft STAT format: {stat_line!r}")
    ci, sh, li1, ai1, sh1, li2, ai2, sh2 = (
        int(m.group(1)), m.group(2),
        int(m.group(3)), int(m.group(4)), m.group(5),
        int(m.group(6)), int(m.group(7)), m.group(8),
    )
    return (ci, sh), (li1, ai1, sh1), (li2, ai2, sh2)


def verify_raft(runtime):
    with raft_cluster(runtime) as p_lead:
        result = json.loads(subprocess.check_output(
            [ROOT / "harness/bench_raft", str(p_lead), "16", "2000", "200", "2"], timeout=60))
        check(result["errors"], 0)
        check(result["ops"], 2000)
        check(result["idx_contiguous"], True)
        (ci, sh), (li1, ai1, sh1), (li2, ai2, sh2) = parse_raft_stat(result["stat"], 2200)
        check((ci, li1, ai1, li2, ai2), (2200, 2200, 2200, 2200, 2200))
        check((sh1, sh2), (sh, sh))
        print(runtime, f"raft_log 2000 ops idx_contiguous=True state_hash={sh} OK")
        return sh


def verify_raft_determinism(runtimes):
    """P2-6: 50 sequential Raft ops must match Python CRC32/FNV-1a identically across runtimes."""
    ops = [f"k{i}=v{i * 7}" for i in range(1, 51)]
    exp_crcs = [zlib.crc32(f"{i}:{op}".encode()) & 0xFFFFFFFF for i, op in enumerate(ops, 1)]
    sh = 2166136261
    for op in ops:
        for b in op.encode():
            sh = ((sh ^ b) * 16777619) & 0xFFFFFFFF
    exp_sh = f"{sh:014x}"
    for runtime in runtimes:
        with raft_cluster(runtime) as p_lead:
            with socket.create_connection(("127.0.0.1", p_lead), timeout=5) as s, s.makefile("rb") as f:
                s.settimeout(5)
                for i, op in enumerate(ops, 1):
                    s.sendall(f"PROP {i} {op}\n".encode())
                    check(f.readline(), f"COMMIT {i} {i} {exp_crcs[i - 1]:08x}\n".encode())
                s.sendall(b"STAT\n")
                stat = f.readline().decode().strip()
                (ci, got_sh), (li1, ai1, sh1), (li2, ai2, sh2) = parse_raft_stat(stat)
                check((ci, li1, ai1, li2, ai2), (50, 50, 50, 50, 50))
                check((got_sh, sh1, sh2), (exp_sh, exp_sh, exp_sh))
                s.sendall(b"QUIT\n")
                check(f.readline(), b"BYE\n")
    print(f"raft_log deterministic 50-op CRC32/FNV-1a match ({exp_sh}) across {runtimes} OK")


def _expect_raft_quit(f1, f2):
    """Consume expected Raft AE/QUIT lines with bounded reads (fail fast on EOF)."""
    check(f1.readline(), b"QUIT\n")
    for exp in (b"1", b"2", b"3", b"4"):
        line = f2.readline()
        check(bool(line), True)
        p = line.split()
        check(len(p) >= 3 and (p[0], p[2]) == (b"AE", exp), True)
    check(f2.readline(), b"QUIT\n")


def verify_raft_adversarial():
    """Verify P1-1 (jump/dup NACK), P2-4 (flush before bad line), P2-3 (reconnect state), P1-2 (dead followers), P1-3 (concurrent STAT)."""
    # 1. Follower: P1-1 jump & dup, P2-4 flush-before-continue, P2-3 reconnect persistence, frag/CRLF, QUIT.
    with tempfile.TemporaryDirectory(prefix="nb_rf_adv_") as tmp:
        fport, = run_one.alloc_ports(1)
        fready = Path(tmp) / "f.ready"
        fnode = run_one.spawn_node("follower", "pion_aio", "raft_log", ["follower", str(fport), "1", str(fready)], 1, Path(tmp))
        try:
            run_one.wait_file(fready, procs=[fnode[:2]])
            crc1 = zlib.crc32(b"1:op_one") & 0xFFFFFFFF
            crc2 = zlib.crc32(b"2:op two") & 0xFFFFFFFF
            sh = 2166136261
            for b in b"op_one":
                sh = ((sh ^ b) * 16777619) & 0xFFFFFFFF
            for b in b"op two":
                sh = ((sh ^ b) * 16777619) & 0xFFFFFFFF
            with socket.create_connection(("127.0.0.1", fport), timeout=5) as s, s.makefile("rb") as f:
                s.settimeout(5)
                # P1-1: jump index with matching prev_index must NACK (not panic!).
                s.sendall(b"AE 1 2 0 0 op_jump\n")
                check(f.readline(), b"NACK 1 0\n")
                # P2-4: valid AE followed immediately by malformed AE in same TCP packet must still flush ACK!
                s.sendall(b"AE 1 1 0 0 op_one\nAE 1 2\n")
                check(f.readline(), f"ACK 1 1 {crc1:08x}\n".encode())
                # Wrong prev_index must yield NACK with current last_idx=1.
                s.sendall(b"AE 1 3 5 0 op_bad\n")
                check(f.readline(), b"NACK 1 1\n")
                # P1-1: duplicate/out-of-order idx=2 prev=2 must NACK and not corrupt state.
                s.sendall(b"AE 1 2 2 2 op_dup\n")
                check(f.readline(), b"NACK 1 1\n")
                # Fragmented CRLF AE with space in op payload.
                for ch in (b"AE 1 2 ", b"1 2 op", b" two\r", b"\n"):
                    s.sendall(ch)
                    time.sleep(0.005)
                check(f.readline(), f"ACK 1 2 {crc2:08x}\n".encode())
                # Fragmented CRLF SYNC.
                for ch in (b"SY", b"NC ", b"2\r", b"\n"):
                    s.sendall(ch)
                    time.sleep(0.005)
                check(f.readline(), f"STATE 2 2 {sh:014x}\n".encode())
            # P2-3: reconnect on a fresh TCP conn — WAL/last_idx/state_hash must persist!
            with socket.create_connection(("127.0.0.1", fport), timeout=5) as s, s.makefile("rb") as f:
                s.settimeout(5)
                s.sendall(b"SYNC 2\n")
                check(f.readline(), f"STATE 2 2 {sh:014x}\n".encode())
                s.sendall(b"QUIT\r\n")
                check(f.readline(), b"BYE\n")
            check(fnode[1].wait(timeout=5), 0)
        finally:
            run_one.wait_and_rss([fnode], timeout=0.1)

    # 1b. Follower non-canonical AE indices (leading zeros and tab-padded) must use canonical CRC32 & ACK.
    with tempfile.TemporaryDirectory(prefix="nb_rf_canon_") as tmp:
        fport, = run_one.alloc_ports(1)
        fready = Path(tmp) / "f.ready"
        fnode = run_one.spawn_node("follower1", "pion_aio", "raft_log", ["follower", str(fport), "4", str(fready)], 4, Path(tmp))
        try:
            run_one.wait_file(fready, procs=[fnode[:2]])
            with socket.create_connection(("127.0.0.1", fport), timeout=5) as s, s.makefile("rb") as f:
                s.settimeout(5)
                s.sendall(b"AE 1 001 0 0 lztest\n")
                c1 = zlib.crc32(b"1:lztest") & 0xFFFFFFFF
                check(f.readline(), f"ACK 1 1 {c1:08x}\n".encode())
                s.sendall(b"AE 1 \t2 1 0 tabtest\n")
                c2 = zlib.crc32(b"2:tabtest") & 0xFFFFFFFF
                check(f.readline(), f"ACK 1 2 {c2:08x}\n".encode())
                s.sendall(b"AE 1 3\t 2 0 tailtab\n")
                c3 = zlib.crc32(b"3:tailtab") & 0xFFFFFFFF
                check(f.readline(), f"ACK 1 3 {c3:08x}\n".encode())
                s.sendall(b"QUIT\n")
                check(f.readline(), b"BYE\n")
            check(fnode[1].wait(timeout=5), 0)
        finally:
            run_one.wait_and_rss([fnode], timeout=0.1)

    # 2. Leader P1-2: both followers EOF -> new PROP returns immediate EOF (must NOT hang).
    with tempfile.TemporaryDirectory(prefix="nb_rf_dead_") as tmp, ExitStack() as stack:
        l1 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l2 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l1.settimeout(3); l2.settimeout(3)
        lport, = run_one.alloc_ports(1)
        lready = Path(tmp) / "l.ready"
        lnode = run_one.spawn_node("leader", "pion_aio", "raft_log",
                                   ["leader", str(lport), "2", str(lready), str(l1.getsockname()[1]), str(l2.getsockname()[1])], 2, Path(tmp))
        try:
            run_one.wait_file(lready, procs=[lnode[:2]])
            c1, _ = l1.accept()
            c2, _ = l2.accept()
            c1.close(); c2.close()
            time.sleep(0.05)
            with socket.create_connection(("127.0.0.1", lport), timeout=3) as s:
                s.settimeout(3)
                s.sendall(b"PROP 1 after_dead\n")
                check(s.recv(1), b"")
            with socket.create_connection(("127.0.0.1", lport), timeout=3) as qs, qs.makefile("rb") as qf:
                qs.sendall(b"QUIT\n")
                check(qf.readline(), b"BYE\n")
            check(lnode[1].wait(timeout=3), 0)
        finally:
            run_one.wait_and_rss([lnode], timeout=0.1)

    # 3. Leader P1-3: 2 concurrent STATs with f2 replying twice BEFORE f1 replies twice.
    with tempfile.TemporaryDirectory(prefix="nb_rf_stat_") as tmp, ExitStack() as stack:
        l1 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l2 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l1.settimeout(3); l2.settimeout(3)
        lport, = run_one.alloc_ports(1)
        lready = Path(tmp) / "l.ready"
        lnode = run_one.spawn_node("leader", "pion_aio", "raft_log",
                                   ["leader", str(lport), "2", str(lready), str(l1.getsockname()[1]), str(l2.getsockname()[1])], 2, Path(tmp))
        try:
            run_one.wait_file(lready, procs=[lnode[:2]])
            c1 = stack.enter_context(l1.accept()[0])
            c2 = stack.enter_context(l2.accept()[0])
            c1.settimeout(3); c2.settimeout(3)
            f1 = stack.enter_context(c1.makefile("rb"))
            f2 = stack.enter_context(c2.makefile("rb"))
            s1 = stack.enter_context(socket.create_connection(("127.0.0.1", lport), timeout=3))
            s2 = stack.enter_context(socket.create_connection(("127.0.0.1", lport), timeout=3))
            s1.settimeout(3); s2.settimeout(3)
            f1_r = stack.enter_context(s1.makefile("rb"))
            f2_r = stack.enter_context(s2.makefile("rb"))
            s1.sendall(b"STAT\n")
            s2.sendall(b"STAT\n")
            check(f2.readline(), b"SYNC 0\n")
            check(f2.readline(), b"SYNC 0\n")
            # f2 replies twice BEFORE f1 replies at all!
            c2.sendall(b"STATE 0 0 000000811c9dc5\nSTATE 0 0 000000811c9dc5\n")
            time.sleep(0.05)
            check(f1.readline(), b"SYNC 0\n")
            check(f1.readline(), b"SYNC 0\n")
            c1.sendall(b"STATE 0 0 000000811c9dc5\nSTATE 0 0 000000811c9dc5\n")
            r1 = f1_r.readline().decode().strip()
            r2 = f2_r.readline().decode().strip()
            for r in (r1, r2):
                check(parse_raft_stat(r), ((0, "000000811c9dc5"), (0, 0, "000000811c9dc5"), (0, 0, "000000811c9dc5")))
            # QUIT waits for both BYEs cleanly.
            with socket.create_connection(("127.0.0.1", lport), timeout=3) as qs, qs.makefile("rb") as qf:
                qs.sendall(b"QUIT\n")
                check(f1.readline(), b"QUIT\n")
                check(f2.readline(), b"QUIT\n")
                c1.sendall(b"BYE\n")
                c2.sendall(b"BYE\n")
                check(qf.readline(), b"BYE\n")
            check(lnode[1].wait(timeout=3), 0)
        finally:
            run_one.wait_and_rss([lnode], timeout=0.1)

    # 4. Leader P1-1 (round 2): 8 concurrent STATs overlapping QUIT while all 8 clients remain open -> rc=0 <= 3s.
    with tempfile.TemporaryDirectory(prefix="nb_rf_sq_") as tmp, ExitStack() as stack:
        l1 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l2 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l1.settimeout(3); l2.settimeout(3)
        lport, = run_one.alloc_ports(1)
        lready = Path(tmp) / "l.ready"
        lnode = run_one.spawn_node("leader", "pion_aio", "raft_log",
                                   ["leader", str(lport), "2", str(lready), str(l1.getsockname()[1]), str(l2.getsockname()[1])], 2, Path(tmp))
        try:
            run_one.wait_file(lready, procs=[lnode[:2]])
            c1 = stack.enter_context(l1.accept()[0])
            c2 = stack.enter_context(l2.accept()[0])
            c1.settimeout(3); c2.settimeout(3)
            f1 = stack.enter_context(c1.makefile("rb"))
            f2 = stack.enter_context(c2.makefile("rb"))
            stat_clients = [stack.enter_context(socket.create_connection(("127.0.0.1", lport), timeout=3)) for _ in range(8)]
            for sc in stat_clients:
                sc.sendall(b"STAT\n")
            for _ in range(8):
                check(f1.readline(), b"SYNC 0\n")
                check(f2.readline(), b"SYNC 0\n")
            qs = stack.enter_context(socket.create_connection(("127.0.0.1", lport), timeout=3))
            qf = stack.enter_context(qs.makefile("rb"))
            qs.sendall(b"QUIT\n")
            check(f1.readline(), b"QUIT\n")
            check(f2.readline(), b"QUIT\n")
            burst = b"STATE 0 0 000000811c9dc5\n" * 8 + b"BYE\n"
            c1.sendall(burst)
            c2.sendall(burst)
            check(qf.readline(), b"BYE\n")
            # Keep all 8 STAT clients open until leader exits rc=0!
            check(lnode[1].wait(timeout=3.0), 0)
        finally:
            run_one.wait_and_rss([lnode], timeout=0.1)

    # 4b. Leader P1-1 (V9 immediate per-ACK): single-write 2 ACKs AND split-packet 2 ACKs.
    with tempfile.TemporaryDirectory(prefix="nb_rf_2ack_") as tmp, ExitStack() as stack:
        l1 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l2 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l1.settimeout(3); l2.settimeout(3)
        lport, = run_one.alloc_ports(1)
        lready = Path(tmp) / "l.ready"
        lnode = run_one.spawn_node("leader", "pion_aio", "raft_log",
                                   ["leader", str(lport), "2", str(lready), str(l1.getsockname()[1]), str(l2.getsockname()[1])], 2, Path(tmp))
        try:
            run_one.wait_file(lready, procs=[lnode[:2]])
            c1 = stack.enter_context(l1.accept()[0])
            c2 = stack.enter_context(l2.accept()[0])
            c1.settimeout(3); c2.settimeout(3)
            f1 = stack.enter_context(c1.makefile("rb"))
            f2 = stack.enter_context(c2.makefile("rb"))
            p1 = stack.enter_context(socket.create_connection(("127.0.0.1", lport), timeout=3))
            p2 = stack.enter_context(socket.create_connection(("127.0.0.1", lport), timeout=3))
            p1.settimeout(3); p2.settimeout(3)
            p1f = stack.enter_context(p1.makefile("rb"))
            p2f = stack.enter_context(p2.makefile("rb"))
            crcs = {i: zlib.crc32(f"{i}:op{i}".encode()) & 0xFFFFFFFF for i in range(1, 5)}
            # Single-write 2 ACKs (protocol commit check; per-ACK invocation enforced by source & static guard).
            p1.sendall(b"PROP 1 op1\n")
            ae1 = f1.readline().split()
            p2.sendall(b"PROP 2 op2\n")
            ae2 = f1.readline().split()
            check((ae1[0], ae1[2], ae2[0], ae2[2]), (b"AE", b"1", b"AE", b"2"))
            c1.sendall(f"ACK 1 1 {crcs[1]:08x}\nACK 1 2 {crcs[2]:08x}\n".encode())
            check(p1f.readline(), f"COMMIT 1 1 {crcs[1]:08x}\n".encode())
            check(p2f.readline(), f"COMMIT 2 2 {crcs[2]:08x}\n".encode())
            # Split-packet 2 ACKs (first must commit before second ACK is sent).
            p1.sendall(b"PROP 3 op3\n")
            ae3 = f1.readline().split()
            p2.sendall(b"PROP 4 op4\n")
            ae4 = f1.readline().split()
            check((ae3[0], ae3[2], ae4[0], ae4[2]), (b"AE", b"3", b"AE", b"4"))
            c1.sendall(f"ACK 1 3 {crcs[3]:08x}\n".encode())
            check(p1f.readline(), f"COMMIT 3 3 {crcs[3]:08x}\n".encode())
            c1.sendall(f"ACK 1 4 {crcs[4]:08x}\n".encode())
            check(p2f.readline(), f"COMMIT 4 4 {crcs[4]:08x}\n".encode())
            # Clean QUIT with bounded AE/QUIT assertions (never loops on EOF).
            with socket.create_connection(("127.0.0.1", lport), timeout=3) as qs, qs.makefile("rb") as qf:
                qs.sendall(b"QUIT\n")
                _expect_raft_quit(f1, f2)
                c1.sendall(b"BYE\n")
                c2.sendall(b"BYE\n")
                check(qf.readline(), b"BYE\n")
            check(lnode[1].wait(timeout=3.0), 0)
        finally:
            run_one.wait_and_rss([lnode], timeout=0.1)

    # 4c. Ensure _expect_raft_quit fails immediately on early EOF at every read position.
    f2_lines = [b"AE 1 1 x\n", b"AE 1 2 x\n", b"AE 1 3 x\n", b"AE 1 4 x\n", b"QUIT\n"]
    for stop_at in range(6):
        with ExitStack() as stack:
            r1, w1 = socket.socketpair()
            r2, w2 = socket.socketpair()
            for s in (r1, w1, r2, w2):
                stack.enter_context(s)
                s.settimeout(1)
            if stop_at > 0:
                w1.sendall(b"QUIT\n")
                w2.sendall(b"".join(f2_lines[:stop_at - 1]))
            w1.close()
            w2.close()
            rf1 = stack.enter_context(r1.makefile("rb"))
            rf2 = stack.enter_context(r2.makefile("rb"))
            try:
                _expect_raft_quit(rf1, rf2)
            except AssertionError:
                pass
            else:
                raise AssertionError(f"_expect_raft_quit accepted early EOF at step {stop_at}")

    # 5. Unit tests for run_one.validate_raft_stat.
    good = "STATE 10 000000811c9dc5 f1=[STATE 10 10 000000811c9dc5] f2=[STATE 10 10 000000811c9dc5]"
    run_one.validate_raft_stat(good, 10)
    for bad in (
        "STATE 10 000000811c9dc5 f1=[STATE 10 10 000000811c9dc5] f2=[]",
        "STATE 10 000000811c9dc5 f1=[STATE 9 9 000000811c9dc5] f2=[STATE 10 10 000000811c9dc5]",
        "STATE 10 000000811c9dc5 f1=[STATE 10 10 000000811c9dc5] f2=[STATE 10 10 00000000000000]",
    ):
        try:
            run_one.validate_raft_stat(bad, 10)
            raise AssertionError(f"expected ValueError for {bad!r}")
        except ValueError:
            pass
    # 4d. Leader 129-frame backlog with paused follower1 (verifies ordered, lossless delivery under slow receiver;
    # exact 64/64/1 FrameChunk dequeue & 16-chunk compaction are verified by raft_log's Pion unit tests).
    with tempfile.TemporaryDirectory(prefix="nb_rf_129_") as tmp, ExitStack() as stack:
        import threading
        l1 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l2 = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        l1.settimeout(5); l2.settimeout(5)
        lport, = run_one.alloc_ports(1)
        lready = Path(tmp) / "l.ready"
        lnode = run_one.spawn_node("leader", "pion_aio", "raft_log",
                                   ["leader", str(lport), "4", str(lready), str(l1.getsockname()[1]), str(l2.getsockname()[1])], 4, Path(tmp))
        try:
            run_one.wait_file(lready, procs=[lnode[:2]])
            c1 = stack.enter_context(l1.accept()[0])
            c2 = stack.enter_context(l2.accept()[0])
            try:
                c1.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            except OSError:
                pass
            c1.settimeout(10); c2.settimeout(10)

            f2_errs = []
            f2_seen = []
            f2_got_quit = False
            def f2_loop():
                nonlocal f2_got_quit
                try:
                    with c2.makefile("rb") as f2r:
                        while True:
                            line = f2r.readline()
                            if not line:
                                raise AssertionError("f2 EOF before QUIT")
                            if line == b"QUIT\n":
                                f2_got_quit = True
                                c2.sendall(b"BYE\n")
                                break
                            parts = line.rstrip(b"\r\n").split(b" ", 5)
                            if parts[0] != b"AE" or len(parts) != 6:
                                raise AssertionError(f"f2 bad frame: {line!r}")
                            term_b, idx_b, prev_b, commit_b, op_b = parts[1], parts[2], parts[3], parts[4], parts[5]
                            idx_i = int(idx_b)
                            crc = zlib.crc32(idx_b + b":" + op_b) & 0xFFFFFFFF
                            f2_seen.append((term_b, idx_b, prev_b, commit_b, op_b))
                            c2.sendall(f"ACK 1 {idx_i} {crc:08x}\n".encode())
                except Exception as exc:
                    f2_errs.append(exc)

            t2 = threading.Thread(target=f2_loop, daemon=True)
            t2.start()

            n_frames = 129
            # Include exact 9000-byte payloads (>8192 B) at frames 1 and 65 to verify untruncated E2E AE delivery.
            payloads = [
                f"p{i:03d}_" + ("x" * ((9000 - 5) if i in (1, 65) else 1024))
                for i in range(1, n_frames + 1)
            ]
            check(len(payloads[0]), 9000)
            check(len(payloads[64]), 9000)
            # Pause reading on c1 until ALL 129 PROPs have committed via leader + follower2.
            with socket.create_connection(("127.0.0.1", lport), timeout=10) as pcli, pcli.makefile("rb") as pf:
                pcli.settimeout(10)
                for i, op in enumerate(payloads, 1):
                    pcli.sendall(f"PROP {i} {op}\n".encode())
                    exp_crc = zlib.crc32(f"{i}:{op}".encode()) & 0xFFFFFFFF
                    check(pf.readline(), f"COMMIT {i} {i} {exp_crc:08x}\n".encode())

            # Now release follower1 and verify all 129 AE frames arrive intact, ordered, and lossless.
            with c1.makefile("rb") as f1r:
                for i, op in enumerate(payloads, 1):
                    line = f1r.readline()
                    if not line:
                        raise AssertionError(f"f1 EOF early at frame {i}/{n_frames}")
                    parts = line.rstrip(b"\r\n").split(b" ", 5)
                    check(parts[0], b"AE")
                    check(len(parts), 6)
                    check(parts[1], b"1")
                    check(parts[2], str(i).encode())
                    check(parts[3], str(i - 1).encode())
                    check(parts[4], str(i - 1).encode())
                    check(parts[5], op.encode())
                with socket.create_connection(("127.0.0.1", lport), timeout=5) as qs, qs.makefile("rb") as qf:
                    qs.settimeout(5)
                    qs.sendall(b"QUIT\n")
                    check(f1r.readline(), b"QUIT\n")
                    c1.sendall(b"BYE\n")
                    check(qf.readline(), b"BYE\n")
            t2.join(timeout=5)
            check(t2.is_alive(), False)
            check(f2_got_quit, True)
            check(f2_errs, [])
            check(len(f2_seen), n_frames)
            check(
                f2_seen,
                [(b"1", str(i).encode(), str(i - 1).encode(), str(i - 1).encode(), op.encode())
                 for i, op in enumerate(payloads, 1)],
            )
            check(lnode[1].wait(timeout=5.0), 0)
        finally:
            run_one.wait_and_rss([lnode], timeout=0.1)

    print("pion_aio raft_log P1-1/P1-2/P1-3/P2-3/P2-4, 129-frame backlog, STAT+QUIT overlap & validate_raft_stat OK")


def verify_daily_charts_validation():
    """Verify scripts/gen_daily_charts.py validation rules across 6->6, 6->7, 7->7 and error cases."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("gen_daily_charts", ROOT / "scripts/gen_daily_charts.py")
    gdc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gdc)

    def make_ds(runtimes, rounds=3, val=100.0, errs=0):
        a, b, ha, hb = {}, {}, {}, {}
        for sc, tk, pk, *_ in gdc.OVERVIEW_SCENARIOS:
            for rt in runtimes:
                a[(sc, rt)] = {tk: val, pk: 1000.0, "total_rss_mb": 10.0, "cluster_boot_ms": 20.0, "round_n": rounds}
                b[(sc, rt)] = {tk: val, pk: 1000.0, "total_rss_mb": 10.0, "cluster_boot_ms": 20.0, "round_n": rounds}
        for rt in runtimes:
            ha[rt] = {"qps": val, "fast_p50_us": 500.0, "fast_p99_us": 1000.0, "fast_p999_us": 2000.0, "heavy_p99_us": 3000.0, "total_rss_mb": 10.0, "cluster_boot_ms": 20.0, "round_n": rounds}
            hb[rt] = dict(ha[rt])
        return a, b, ha, hb

    rts6 = [r for r in gdc.ALL_RUNTIMES if r != "pion_aio"]
    rts7 = list(gdc.ALL_RUNTIMES)
    c6 = make_ds(rts6)
    c7 = make_ds(rts7)
    # 6->6
    res = gdc.validate_datasets(*c6, *c6)
    check((len(res["runtimes"]), res["cur_has_pa"], res["pa_has_prev"]), (6, False, False))
    # 6->7 Day-1 baseline
    res = gdc.validate_datasets(*c7, *c6)
    check((len(res["runtimes"]), res["cur_has_pa"], res["pa_has_prev"]), (7, True, False))
    # 7->7
    res = gdc.validate_datasets(*c7, *c7)
    check((len(res["runtimes"]), res["cur_has_pa"], res["pa_has_prev"]), (7, True, True))
    # Missing 1 cell in cur7 must raise ValueError (never silently drop back to 6rt!).
    bad_c7 = make_ds(rts7)
    del bad_c7[0][("raft_log", "pion_aio")]
    try:
        gdc.validate_datasets(*bad_c7, *c7)
        raise AssertionError("expected ValueError for missing cur cell")
    except ValueError:
        pass
    # Partial prev pion_aio (9/10) must raise ValueError.
    bad_p7 = make_ds(rts7)
    del bad_p7[2]["pion_aio"]
    try:
        gdc.validate_datasets(*c7, *bad_p7)
        raise AssertionError("expected ValueError for partial prev pion_aio")
    except ValueError:
        pass
    # Zero denominator in prev Go must raise ValueError.
    bad_zero = make_ds(rts6)
    bad_zero[0][("kv_cluster", "go")]["qps"] = 0.0
    try:
        gdc.validate_datasets(*c7, *bad_zero)
        raise AssertionError("expected ValueError for zero Go denominator")
    except ValueError:
        pass
    # Uneven rounds must report min_n != max_n.
    uneven = make_ds(rts7, rounds=3)
    uneven[0][("kv_cluster", "pion_aio")]["round_n"] = 2
    res = gdc.validate_datasets(*uneven, *c6)
    check((res["min_n"], res["max_n"]), (2, 3))
    # 7->6 regression (prev has pion_aio, cur missing) and explicit --aio-sha with 6rt cur must raise ValueError.
    try:
        gdc.validate_datasets(*c6, *c7)
        raise AssertionError("expected ValueError for 7->6 drop")
    except ValueError:
        pass
    try:
        gdc.validate_datasets(*c6, *c6, aio_sha="9728de52")
        raise AssertionError("expected ValueError for --aio-sha on 6rt cur")
    except ValueError:
        pass

    # End-to-end JSONL file validation via gen_daily_charts.main() (mocking render so no browser needed).
    def write_jsonl(path, runtimes, regime, is_hol=False, rounds=3, drop_field=None, drop_one_round=None):
        lines = []
        scs = ("gateway_mesh_hol",) if is_hol else tuple(s for s, *_ in gdc.OVERVIEW_SCENARIOS)
        dropped_once = False
        for sc in scs:
            for rt in runtimes:
                nr = rounds - 1 if drop_one_round == (sc, rt) else rounds
                for _ in range(nr):
                    row = {"scenario": sc, "runtime": rt, "regime": regime, "errors": 0, "total_rss_mb": 10.0, "cluster_boot_ms": 20.0}
                    if is_hol:
                        row.update({"qps": 100.0, "fast_p50_us": 500.0, "fast_p99_us": 1000.0, "fast_p999_us": 2000.0, "heavy_p99_us": 3000.0})
                    else:
                        tk = dict((s, t) for s, t, *_ in gdc.OVERVIEW_SCENARIOS)[sc]
                        pk = dict((s, p) for s, _, p, *_ in gdc.OVERVIEW_SCENARIOS)[sc]
                        row.update({tk: 100.0, pk: 1000.0})
                    if drop_field and not dropped_once and (sc, rt) == drop_field[0]:
                        row.pop(drop_field[1], None)
                        dropped_once = True
                    lines.append(json.dumps(row))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    rendered_html = {}
    orig_render = gdc.render
    gdc.render = lambda html, out_png, w, h: rendered_html.__setitem__(Path(out_png).name, html)
    try:
        with tempfile.TemporaryDirectory(prefix="nb_gdc_") as td:
            td = Path(td)
            hlog = td / "host.log"
            hlog.write_text("GATE [r1] cpu_busy=10%\n", encoding="utf-8")
            def run_main(cn, ch, co, coh, pn, ph, po, poh, extra=()):
                old_argv = sys.argv
                sys.argv = [
                    "gen_daily_charts.py", "--date", "2026-12-28", "--prev-label", "2026-12-27",
                    "--host", "test", "--beamc-sha", "aaaa", "--pion-sha", "bbbb",
                    "--prev-beamc-sha", "cccc", "--prev-pion-sha", "dddd",
                    "--cur-norm", str(cn), "--cur-norm-hol", str(ch), "--cur-over", str(co), "--cur-over-hol", str(coh),
                    "--prev-norm", str(pn), "--prev-norm-hol", str(ph), "--prev-over", str(po), "--prev-over-hol", str(poh),
                    "--host-log", str(hlog), "--out-overview", str(td / "ov.png"), "--out-delta", str(td / "dl.png"),
                    *extra,
                ]
                try:
                    gdc.main()
                finally:
                    sys.argv = old_argv

            cn, ch, co, coh = td / "cn.jsonl", td / "ch.jsonl", td / "co.jsonl", td / "coh.jsonl"
            pn, ph, po, poh = td / "pn.jsonl", td / "ph.jsonl", td / "po.jsonl", td / "poh.jsonl"
            write_jsonl(cn, rts7, "normal", False)
            write_jsonl(ch, rts7, "normal", True)
            write_jsonl(co, rts7, "oversub4c", False)
            write_jsonl(coh, rts7, "oversub4c", True)
            write_jsonl(pn, rts6, "normal", False)
            write_jsonl(ph, rts6, "normal", True)
            write_jsonl(po, rts6, "oversub4c", False)
            write_jsonl(poh, rts6, "oversub4c", True)

            # Wrong regime in cur_norm.
            bad_reg = td / "bad_reg.jsonl"
            write_jsonl(bad_reg, rts7, "oversub4c", False)
            try:
                run_main(bad_reg, ch, co, coh, pn, ph, po, poh)
                raise AssertionError("expected ValueError for wrong regime")
            except ValueError:
                pass
            # 4a masquerading as 4b HoL.
            try:
                run_main(cn, cn, co, coh, pn, ph, po, poh)
                raise AssertionError("expected ValueError for 4a in HoL slot")
            except ValueError:
                pass
            # Single row missing throughput.
            bad_fld = td / "bad_fld.jsonl"
            write_jsonl(bad_fld, rts7, "normal", False, drop_field=(("kv_cluster", "pion_aio"), "qps"))
            try:
                run_main(bad_fld, ch, co, coh, pn, ph, po, poh)
                raise AssertionError("expected ValueError for missing raw qps")
            except ValueError:
                pass
            # Single normal row missing errors.
            bad_err = td / "bad_err.jsonl"
            write_jsonl(bad_err, rts7, "normal", False, drop_field=(("kv_cluster", "pion_aio"), "errors"))
            try:
                run_main(bad_err, ch, co, coh, pn, ph, po, poh)
                raise AssertionError("expected ValueError for missing normal errors")
            except ValueError:
                pass
            # Single HoL row missing errors.
            bad_herr = td / "bad_herr.jsonl"
            write_jsonl(bad_herr, rts7, "normal", True, drop_field=(("gateway_mesh_hol", "pion_aio"), "errors"))
            try:
                run_main(cn, bad_herr, co, coh, pn, ph, po, poh)
                raise AssertionError("expected ValueError for missing HoL errors")
            except ValueError:
                pass
            # Missing 1 round must show 209/210 in overview title.
            one_short = td / "one_short.jsonl"
            write_jsonl(one_short, rts7, "normal", False, drop_one_round=("kv_cluster", "pion_aio"))
            rendered_html.clear()
            run_main(one_short, ch, co, coh, pn, ph, po, poh, extra=("--aio-sha", "9728de52"))
            check("209/210 轮" in rendered_html["ov.png"], True)
            check("轮次不齐（2–3 轮）" in rendered_html["ov.png"], True)
    finally:
        gdc.render = orig_render
    print("gen_daily_charts.py validation rules & E2E JSONL checks OK")


def verify_banner_and_gateway_guards():
    """Cover run_one.validate_aio_banner counterexamples plus gateway_mesh P3-3 and P2-5."""
    v = run_one.validate_aio_banner
    ok_cases = [
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("shard0", "role=shard backend=fibers cores=4 lanes=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("coord3", "role=coord backend=fibers cores=4 lanes=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("shard", "role=shard backend=fibers cores=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("coord3", "role=coord backend=fibers cores=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("broker0", "role=broker backend=fibers cores=4 check_every=0 reason=", 4, 0, "pubsub_mesh"),
        ("follower1", "role=follower backend=fibers cores=1 check_every=0 reason=", 4, 0, "raft_log"),
        ("follower2", "role=follower backend=fibers cores=4 check_every=0 reason=", 4, 0, "raft_log"),
        ("follower1", "role=follower backend=fibers cores=1 check_every=0 reason=", 4, 0, None),
        ("leader", "role=leader backend=fibers cores=3 check_every=0 reason=", 4, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=4 check_every=0 reason=", 4, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=1 check_every=0 reason=", 1, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=2 check_every=0 reason=", 2, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=3 check_every=0 reason=", 3, 0, "raft_log"),
        ("auth", "role=auth backend=fibers cores=4 check_every=0 reason=", 4, 0, "gateway_mesh"),
        ("auth", "role=auth backend=fibers cores=4 lanes=4 check_every=0 reason=", 4, 0, "gateway_mesh"),
        ("gateway", "role=gateway backend=fibers cores=4 check_every=0 reason=", 4, 0, "gateway_mesh"),
        ("gateway", "role=gateway backend=fibers cores=4 lanes=4 check_every=0 reason=", 4, 0, "gateway_mesh_hol"),
        ("backend0", "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=", 4, 0, "gateway_mesh"),
        ("backend1", "role=backend backend=fibers cores=4 check_every=32768 reason=", 4, 32768, "gateway_mesh"),
    ]
    bad_cases = [
        # P2-1: nonzero check_every must never accept mode=pool.
        ("backend0", "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=", 4, 32768, "gateway_mesh"),
        # P2-2: trailing fields in reason, duplicate reason, multiline, unknown key, digit role, cross-scenario/unknown role.
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 reason= cores=1", 4, 0, "kv_cluster"),
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 reason=ok reason=", 4, 0, "kv_cluster"),
        ("follower1", "role=follower backend=fibers cores=1 check_every=0 reason= lanes=4", 4, 0, "raft_log"),
        ("backend0", "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason= extra=1", 4, 0, "gateway_mesh"),
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 reason=\nextra", 4, 0, "kv_cluster"),
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 reason=\rextra", 4, 0, "kv_cluster"),
        ("shard0", "role=shard0 backend=fibers cores=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("broker0", "role=broker0 backend=fibers cores=4 check_every=0 reason=", 4, 0, "pubsub_mesh"),
        ("leader", "role=leader backend=fibers cores=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 reason=", 4, 0, "gateway_mesh"),
        ("fake0", "role=fake backend=fibers cores=4 check_every=0 reason=", 4, 0, None),
        ("shard0", "role=shard backend=fibers cores=4 check_every=0 foo=bar reason=", 4, 0, "kv_cluster"),
        ("shard0", "role=shard backend=fibers cores=4 cores=4 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("broker0", "role=broker backend=fibers cores=4 lanes=4 check_every=0 reason=", 4, 0, "pubsub_mesh"),
        ("backend0", "role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool lanes=4 reason=", 4, 0, "gateway_mesh"),
        ("gateway", "role=gateway backend=fibers cores=4 lanes=2 check_every=0 reason=", 4, 0, "gateway_mesh"),
        ("shard0", "role=shard backend=fibers cores=4 lanes=2 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("coord", "role=coord backend=fibers cores=4 lanes=2 check_every=0 reason=", 4, 0, "kv_cluster"),
        ("leader", "role=leader backend=fibers cores=2 check_every=0 reason=", 4, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=3 lanes=3 check_every=0 reason=", 4, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=3 check_every=0 reason=", 2, 0, "raft_log"),
        ("leader", "role=leader backend=fibers cores=2 check_every=0 reason=", 3, 0, "raft_log"),
        ("gateway", "role=gateway backend=fibers cores=4 lanes=4 check_every=0 reason=epoll, since ...", 4, 0, "gateway_mesh"),
        ("gateway", "role=gateway backend=uring cores=4 lanes=4 check_every=0 reason=", 4, 0, "gateway_mesh"),
    ]
    for args in ok_cases:
        check(v(*args), True)
    for args in bad_cases:
        check(v(*args), False)

    # P3-3: auth must reject extra upstream port arguments (rc=2).
    with tempfile.TemporaryDirectory(prefix="nb_gw_auth_args_") as tmp:
        aport, = run_one.alloc_ports(1)
        rc = subprocess.run(
            [str(run_one.sut_binary_path("pion_aio", "gateway_mesh")),
             "auth", str(aport), "4", str(Path(tmp) / "a.ready"), "1", "2", "3"],
            capture_output=True, text=True, timeout=10,
        ).returncode
        check(rc, 2)

    # P3-2: aio_info must enforce io_uring_fds == lanes when banner declares lanes=<N>.
    with tempfile.TemporaryDirectory(prefix="nb_aio_lanes_") as td:
        err_path = Path(td) / "auth.err"
        err_path.write_text("role=auth backend=fibers cores=4 lanes=4 check_every=0 reason=\n")
        class _FakeWrap:
            pid = 99999
        class _FakeErr:
            name = str(err_path)
        proc_dir = Path(td) / "proc" / "99999" / "task" / "99999"
        proc_dir.mkdir(parents=True)
        (proc_dir / "children").write_text("88888\n")
        fd_dir = Path(td) / "proc" / "88888" / "fd"
        fd_dir.mkdir(parents=True)
        os.symlink("anon_inode:[io_uring]", fd_dir / "0")
        orig_path = run_one.Path
        def _fake_path(p):
            s = str(p)
            return orig_path(str(Path(td) / s.lstrip("/"))) if s.startswith("/proc/") else orig_path(p)
        run_one.Path = _fake_path
        try:
            try:
                run_one.aio_info([("auth", _FakeWrap(), None, _FakeErr(), None)], 4, 0, scenario="gateway_mesh")
                raise AssertionError("aio_info accepted 1 ring for lanes=4")
            except RuntimeError:
                pass
            for i in range(1, 4):
                os.symlink("anon_inode:[io_uring]", fd_dir / str(i))
            res = run_one.aio_info([("auth", _FakeWrap(), None, _FakeErr(), None)], 4, 0, scenario="gateway_mesh")
            check(res["auth"]["io_uring_fds"], 4)
        finally:
            run_one.Path = orig_path

    # P2-5: partial /shutdown failure (auth BYEs, b0 closes) must NOT reply BYE and MUST close all listeners.
    with tempfile.TemporaryDirectory(prefix="nb_gw_sd_") as tmp, ExitStack() as stack:
        listeners = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(3)]
        for ls in listeners:
            ls.settimeout(3)
        gport, = run_one.alloc_ports(1)
        gready = Path(tmp) / "gw.ready"
        gnode = run_one.spawn_node(
            "gateway", "pion_aio", "gateway_mesh",
            ["gateway", str(gport), "4", str(gready), *(str(s.getsockname()[1]) for s in listeners)],
            4, Path(tmp),
        )
        try:
            run_one.wait_file(gready, procs=[gnode[:2]])
            peers = []
            for ls in listeners:
                row = []
                for _ in range(4):
                    ps = stack.enter_context(ls.accept()[0])
                    ps.settimeout(3)
                    row.append(ps)
                peers.append(row)
            with socket.create_connection(("127.0.0.1", gport), timeout=5) as c:
                c.sendall(b"POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n")
                r_auth, _, _ = select.select(peers[0], [], [], 3)
                check(bool(r_auth), True)
                ap = r_auth[0].makefile("rb").readline().split()
                check(ap[0], b"QUIT")
                r_auth[0].sendall(b"BYE " + ap[1] + b"\n")
                r_b0, _, _ = select.select(peers[1], [], [], 3)
                check(bool(r_b0), True)
                bp = r_b0[0].makefile("rb").readline().split()
                check(bp[0], b"QUIT")
                r_b0[0].close()
                r_b1, _, _ = select.select(peers[2], [], [], 3)
                check(bool(r_b1), True)
                b1p = r_b1[0].makefile("rb").readline().split()
                check(b1p[0], b"QUIT")
                r_b1[0].sendall(b"BYE " + b1p[1] + b"\n")
                resp = http.client.HTTPResponse(c)
                resp.begin()
                body = resp.read()
                check(resp.status, 502)
                check(b"BYE" not in body, True)
            check(gnode[1].wait(timeout=5), 0)
            # Port must be immediately rebindable after partial shutdown.
            with socket.create_server(("127.0.0.1", gport)):
                pass
        finally:
            run_one.wait_and_rss([gnode], timeout=0.1)
    print(f"banner validator ({len(ok_cases)} ok / {len(bad_cases)} bad), aio_info lanes guard, auth args guard & partial /shutdown OK")


def verify_no_reply_coalescing():
    """Static guard preventing accidental reintroduction of V9-disallowed reply/ACK coalescing."""
    forbidden = ("(!r.has_line(", "flush_if_tail", "max_ack", "done_ch.try_drain")
    pkgs = ("kv_cluster", "gateway_mesh", "raft_log", "pubsub_mesh")
    hits = []
    for pkg in pkgs:
        src_path = ROOT / "impl/pion_aio" / pkg / "src/main.pion"
        text = src_path.read_text(encoding="utf-8")
        for pat in forbidden:
            if pat in text:
                hits.append(f"{pkg}: {pat}")
    raft_text = (ROOT / "impl/pion_aio/raft_log/src/main.pion").read_text(encoding="utf-8")
    for pat in ("has_line", "pending_ack", "max_ack"):
        if pat in raft_text:
            hits.append(f"raft_log: {pat}")
    start_fr = raft_text.find("fn follower_reader(")
    end_fr = raft_text.find("\nfn ", start_fr + 1)
    fr_body = raft_text[start_fr:end_fr] if start_fr >= 0 and end_fr > start_fr else ""
    ack_start = fr_body.find('wire::eq_str(r.buf, r.lo, s1, "ACK")')
    ack_end = fr_body.find("} else if", ack_start)
    ack_branch = fr_body[ack_start:ack_end] if ack_start >= 0 and ack_end > ack_start else ""
    if "on_ack(ld, fid, idx, wakes)" not in ack_branch:
        hits.append("raft_log: ACK branch missing direct on_ack(ld, fid, idx, wakes) call")
    start_df = raft_text.find("fn drain_frame_batch(")
    end_df = raft_text.find("\nfn ", start_df + 1)
    df_body = raft_text[start_df:end_df] if start_df >= 0 and end_df > start_df else ""
    df_nc = re.sub(r"//[^\n]*", "", df_body)
    if not df_nc:
        hits.append("raft_log: missing drain_frame_batch function")
    else:
        if not re.search(r"\bwhile\s+taken\s*<\s*64\b", df_nc):
            hits.append("raft_log: drain_frame_batch missing exact `while taken < 64` cap")
        if not re.search(r"\btaken\s*=\s*taken\s*\+\s*1\b", df_nc):
            hits.append("raft_log: drain_frame_batch missing `taken = taken + 1` increment")
        if re.search(r"\.min\s*\(\s*8192\s*\)", df_nc):
            hits.append("raft_log: drain_frame_batch contains forbidden 8192-byte truncation")
    start_fw = raft_text.find("fn follower_writer(")
    end_fw = raft_text.find("\nfn ", start_fw + 1)
    fw_body = raft_text[start_fw:end_fw] if start_fw >= 0 and end_fw > start_fw else ""
    fw_nc = re.sub(r"//[^\n]*", "", fw_body)
    if not fw_nc:
        hits.append("raft_log: missing follower_writer function")
    else:
        if fw_nc.count("drain_frame_batch(") != 1 or "drain_frame_batch(c, fid," not in fw_nc:
            hits.append("raft_log: follower_writer must call drain_frame_batch(c, fid, ...) exactly once")
        if re.search(r"\.min\s*\(\s*8192\s*\)", fw_nc):
            hits.append("raft_log: follower_writer contains forbidden 8192-byte truncation")
        m_loop = re.search(r"\bwhile\s+true\s*\{(.*?)\n    \}", fw_nc, re.S)
        if not m_loop or fw_nc.count("while true") != 1:
            hits.append("raft_log: follower_writer missing single `while true { ... }` flush loop")
        else:
            loop_body = m_loop.group(1)
            seq = (
                "o.reset()",
                "drain_frame_batch(",
                "if o.len == 0 { break }",
                "if !o.flush_try(io, conn)",
            )
            idxs = [loop_body.find(tok) for tok in seq]
            if any(i < 0 for i in idxs) or idxs != sorted(idxs):
                hits.append(
                    "raft_log: follower_writer flush loop must order "
                    "o.reset() -> drain_frame_batch( -> if o.len == 0 { break } -> if !o.flush_try(io, conn)"
                )
            elif re.search(r"\b(?:while|for)\b", loop_body[idxs[0]:idxs[-1]]):
                hits.append("raft_log: follower_writer must not nest a loop around drain_frame_batch")
            elif not re.match(r"\s*o\.reset\(\)", loop_body) or not re.search(
                r"if o\.len == 0 \{ break \}\s*if !o\.flush_try\(io, conn\)", loop_body
            ):
                hits.append("raft_log: follower_writer must reset unconditionally and flush right after each drained batch")
    if hits:
        raise AssertionError(f"disallowed reply/ACK coalescing or batching patterns found: {', '.join(hits)}")
    print("pion_aio static V9 fairness guard OK (4 packages clean, raft ACK direct on_ack, raft writer 64-frame cap)")


def verify_bench_slice8_backend_mode_guard():
    """Negative self-tests for historical backend mode consistency & validation of all 4 archived JSONLs."""
    import contextlib
    import importlib.util
    import io
    spec = importlib.util.spec_from_file_location("bench_slice8", ROOT / "impl/pion_aio/bench_slice8.py")
    bs8 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bs8)

    archives = [
        (ROOT / "docs/raw/pion_aio_slice8_balanced/ab_8r_balanced.jsonl", 30.0),
        (ROOT / "docs/raw/pion_aio_slice8_balanced/pubsub_ablation_5299ae32.jsonl", 30.0),
        (ROOT / "docs/raw/pion_aio_slice8_wave2/ab_8r_balanced.jsonl", 30.0),
        (ROOT / "docs/raw/pion_aio_slice8_wave3/ab_8r_balanced.jsonl", 10.0),
    ]
    for path, max_cb in archives:
        with contextlib.redirect_stdout(io.StringIO()):
            bs8.summarize_and_validate(path, max_cpu_before=max_cb)

    base_path = ROOT / "docs/raw/pion_aio_slice8_balanced/ab_8r_balanced.jsonl"
    base_rows = [json.loads(ln) for ln in base_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    with tempfile.TemporaryDirectory(prefix="nb_bs8_neg_") as tmp:
        # Case 1: line 193 (0-indexed 192) mixed backend0=cores=4 with backend1=mode=pool in same row -> MUST reject.
        tampered_same_row = json.loads(json.dumps(base_rows))
        trow = tampered_same_row[192]
        check((trow["scenario"], trow["variant"], trow["aio_rev"][:8]), ("gateway_mesh", "pion_aio_base", "9728de52"))
        trow["aio_nodes"]["backend0"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4}
        p1 = Path(tmp) / "same_row.jsonl"
        p1.write_text("\n".join(json.dumps(r) for r in tampered_same_row) + "\n", encoding="utf-8")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                bs8.summarize_and_validate(p1, max_cpu_before=30.0)
            raise AssertionError("bench_slice8 accepted mixed backend modes within same row (line 193)")
        except ValueError as exc:
            check("mixed backend modes" in str(exc), True)

        # Case 2: line 193 both backends switched to cores=4 while other rounds of same (var, sc) stay mode=pool -> MUST reject.
        tampered_cross_row = json.loads(json.dumps(base_rows))
        trow2 = tampered_cross_row[192]
        trow2["aio_nodes"]["backend0"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4}
        trow2["aio_nodes"]["backend1"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4}
        trow2["io_uring_fds"] = min(nd["io_uring_fds"] for nd in trow2["aio_nodes"].values())
        p2 = Path(tmp) / "cross_row.jsonl"
        p2.write_text("\n".join(json.dumps(r) for r in tampered_cross_row) + "\n", encoding="utf-8")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                bs8.summarize_and_validate(p2, max_cpu_before=30.0)
            raise AssertionError("bench_slice8 accepted cross-round backend mode switch (line 193)")
        except ValueError as exc:
            check("inconsistent historical backend modes" in str(exc), True)

        # Cases 3 & 4: switch ALL 16 gateway_mesh_hol rows of 9728de52 (pion_aio_base) and 5299ae32 (pion_aio_new)
        # to cores=4 while gateway_mesh stays mode=pool -> MUST reject as cross-scenario same-binary mismatch.
        for label, var_name, rev_prefix in (
            ("9728de52", "pion_aio_base", "9728de52"),
            ("5299ae32", "pion_aio_new", "5299ae32"),
        ):
            tampered_group = json.loads(json.dumps(base_rows))
            changed = 0
            for r in tampered_group:
                if (
                    r.get("scenario") == "gateway_mesh_hol"
                    and r.get("variant") == var_name
                    and (r.get("aio_rev") or "").startswith(rev_prefix)
                ):
                    r["aio_nodes"]["backend0"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4}
                    r["aio_nodes"]["backend1"] = {"io_info": "role=backend backend=fibers cores=4 check_every=0 reason=", "io_uring_fds": 4}
                    r["io_uring_fds"] = min(nd["io_uring_fds"] for nd in r["aio_nodes"].values())
                    changed += 1
            check(changed, 16)
            pg = Path(tmp) / f"cross_sc_{label}.jsonl"
            pg.write_text("\n".join(json.dumps(r) for r in tampered_group) + "\n", encoding="utf-8")
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    bs8.summarize_and_validate(pg, max_cpu_before=30.0)
                raise AssertionError(f"bench_slice8 accepted cross-scenario backend mode switch for {label}")
            except ValueError as exc:
                check("inconsistent historical backend modes" in str(exc), True)
    print("bench_slice8 historical backend mode guard (4 negative cases + 4 archives) OK")


def _resolve_pionc() -> str:
    import os
    import shutil
    env_p = os.environ.get("PIONC", "").strip()
    if env_p:
        p = Path(env_p)
        resolved = p.resolve() if p.is_absolute() or p.exists() else None
        if resolved is None:
            found = shutil.which(env_p)
            resolved = Path(found).resolve() if found else None
        if resolved is None or not resolved.is_file():
            raise RuntimeError(f"PIONC={env_p!r} does not resolve to an executable file")
        return str(resolved)
    found = shutil.which("pionc")
    if not found:
        raise RuntimeError("pionc not found (set PIONC or add pionc to PATH)")
    return str(Path(found).resolve())


def verify_pion_unit_tests():
    """Run real Pion unit tests for raft_log and kv_cluster via --json and verify all expected test names ran & passed."""
    pionc = _resolve_pionc()
    suites = [
        (
            "raft_log",
            ROOT / "impl/pion_aio/raft_log",
            [
                "FrameChunk 129x9000B dequeues 64/64/1 with 19-chunk compaction",
                "FrameChunk empty reuse and oversized chunk release to 16 KiB",
            ],
        ),
        (
            "kv_cluster",
            ROOT / "impl/pion_aio/kv_cluster",
            [
                "shutdown_shards_bounded runs under low tasks and stays timer-bounded",
                "shutdown_shards_bounded sends Q to all shards before waiting under low tasks",
                "shutdown_shards_bounded returns false immediately when timer start fails",
            ],
        ),
    ]
    for pkg, cwd, expected_names in suites:
        res = subprocess.run(
            [pionc, "test", "--locked", "--only-pkg", "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if res.returncode != 0:
            raise AssertionError(f"pionc test --json failed in {pkg} (rc={res.returncode}):\n{res.stdout}\n{res.stderr}")
        try:
            payload = json.loads(res.stdout)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"invalid JSON from pionc test in {pkg}: {exc}\n{res.stdout}") from exc
        if payload.get("ok") is not True or payload.get("failed") != 0:
            raise AssertionError(f"pionc test reported failure in {pkg}: {payload}")
        tests = payload.get("tests")
        if not isinstance(tests, list) or not tests:
            raise AssertionError(f"pionc test returned empty tests list in {pkg}: {payload}")
        by_name = {t.get("name"): t for t in tests if isinstance(t, dict)}
        for name in expected_names:
            entry = by_name.get(name)
            if entry is None or entry.get("ok") is not True:
                raise AssertionError(f"missing or failed test {name!r} in {pkg}: {payload}")
    print("pion_aio Pion unit tests OK (raft_log + kv_cluster, --json verified)")


if __name__ == "__main__":
    verify_no_reply_coalescing()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runtimes", default="go,pion,beamc,pion_aio",
                    help="Comma-separated runtimes for KV/pubsub/raft/gateway matrix (default: go,pion,beamc,pion_aio)")
    args = ap.parse_args()
    runtimes = [r.strip() for r in args.runtimes.split(",") if r.strip()]
    expected = reference_kv()
    for runtime in runtimes:
        verify_kv(runtime, expected)
        asyncio.run(verify_parallel(runtime))
        verify_pubsub(runtime)
        verify_raft(runtime)
        verify_gateway(runtime, 0)
    verify_banner_and_gateway_guards()
    verify_raft_determinism(runtimes)
    verify_pubsub_adversarial()
    verify_raft_adversarial()
    verify_pion_unit_tests()
    verify_daily_charts_validation()
    verify_bench_slice8_backend_mode_guard()
    verify_pool_backend()
    verify_pool_work_ch_full(runtimes)
    verify_insched_env()
    for interval in (32768, 65536, 262144, 524288):
        verify_gateway("pion_aio", interval)
    verify_quorum()
    verify_abort_reclaim()
    verify_fragmented_lines()
    verify_protocol_guards()
    verify_large_puts_and_ci_headers()
