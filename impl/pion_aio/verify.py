#!/usr/bin/env python3
"""Independent correctness checks. No results from here enter the timing tables."""
import asyncio
import http.client
import json
import select
import socket
import subprocess
import sys
import tempfile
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
        for link in links:
            link.settimeout(5)
            with link.makefile("rb") as stream:
                calls = [stream.readline().split() for _ in range(16)]
            for op, rid, key in reversed(calls):
                check(op, b"G")
                seen.append(key.decode())
                link.sendall(b"V " + rid + b" " + key + b"\n")
        check(sorted(seen), sorted(clients))
        for key, client in clients.items():
            response = client.getresponse()
            check((response.status, response.read()), (200, key.encode()))
    print("pion_aio 64 multiplexed GETs, reversed replies on four links OK")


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
            for outcome in ("success", "wrong ACK", "EOF"):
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
                        if outcome == "EOF":
                            peers[(primary + 1) % 3].remove(b)
                            b.close()
                        else:
                            b.sendall(b"N " + bid + b"\n")
                        check(client.recv(1), b"")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("POST", "/shutdown", b"")
            for shard in range(3):
                link, rid = receive(shard, b"Q")
                link.sendall(b"B " + rid + b"\n")
            check(conn.getresponse().status, 200)
            conn.close()
            check(node[1].wait(timeout=5), 0)
            print("pion_aio W=2 parallel fan-out, delayed ACK, wrong ACK and EOF OK")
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


if __name__ == "__main__":
    expected = reference_kv()
    for runtime in ("go", "pion", "beamc", "pion_aio"):
        verify_kv(runtime, expected)
        asyncio.run(verify_parallel(runtime))
        verify_gateway(runtime, 0)
    for interval in (32768, 65536):
        verify_gateway("pion_aio", interval)
    verify_quorum()
