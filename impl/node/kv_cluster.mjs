import net from "node:net";
import fs from "node:fs";

const FNV64_INIT = 14695981039346656037n;
const FNV64_PRIME = 1099511628211n;
const MASK64 = 0xffffffffffffffffn;
const MASK56 = 0x00ffffffffffffffn;

function fnv1a32(s) {
  let h = 2166136261 >>> 0;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i) & 0xff;
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

function fnv1a64(s) {
  let h = FNV64_INIT;
  for (let i = 0; i < s.length; i++) {
    h = ((h ^ BigInt(s.charCodeAt(i) & 0xff)) * FNV64_PRIME) & MASK64;
  }
  return h & MASK56;
}

function writeReady(path) {
  if (path) fs.writeFileSync(path, "READY\n");
}

function attachLineReader(sock, onLine) {
  let carry = "";
  sock.on("data", (chunk) => {
    const str = carry.length === 0 ? chunk.toString("latin1") : carry + chunk.toString("latin1");
    let start = 0;
    while (true) {
      const nl = str.indexOf("\n", start);
      if (nl === -1) break;
      let end = nl;
      if (end > start && str.charCodeAt(end - 1) === 13) end--;
      if (end > start) {
        onLine(str.slice(start, end));
      }
      start = nl + 1;
    }
    carry = start < str.length ? str.slice(start) : "";
  });
}

function runShard(port, readyFile) {
  const store = new Map();
  const server = net.createServer((sock) => {
    sock.setNoDelay(true);
    sock.on("error", () => {});
    attachLineReader(sock, (line) => {
      const op = line.charCodeAt(0);
      if (op === 71) {
        // G <rid> <key>
        const sp1 = line.indexOf(" ", 2);
        if (sp1 < 0) return;
        const rid = line.slice(2, sp1);
        const key = line.slice(sp1 + 1);
        const val = store.get(key);
        if (val !== undefined) {
          sock.write("V " + rid + " " + val + "\n");
        } else {
          sock.write("N " + rid + "\n");
        }
      } else if (op === 80) {
        // P <rid> <key> <val>
        const sp1 = line.indexOf(" ", 2);
        if (sp1 < 0) return;
        const sp2 = line.indexOf(" ", sp1 + 1);
        if (sp2 < 0) return;
        const rid = line.slice(2, sp1);
        const key = line.slice(sp1 + 1, sp2);
        const val = line.slice(sp2 + 1);
        store.set(key, val);
        sock.write("O " + rid + "\n");
      } else if (op === 68) {
        // D <rid>
        const rid = line.slice(2);
        let x = 0n;
        for (const [k, v] of store) {
          x ^= fnv1a64(k + "=" + v);
        }
        const hex = x.toString(16).padStart(14, "0");
        sock.write("R " + rid + " " + store.size + " " + hex + "\n");
      } else if (op === 81) {
        // Q <rid>
        const rid = line.slice(2);
        sock.end("B " + rid + "\n", () => {
          server.close();
          process.exit(0);
        });
      }
    });
  });
  server.on("error", (err) => {
    process.stderr.write("shard listen: " + err.message + "\n");
    process.exit(1);
  });
  server.listen(port, "127.0.0.1", () => writeReady(readyFile));
}

function dialShardPool(port, n) {
  const conns = new Array(n);
  let rr = 0;
  let seq = 0;
  const promises = [];

  for (let i = 0; i < n; i++) {
    promises.push(
      new Promise((resolve, reject) => {
        const sock = net.createConnection({ host: "127.0.0.1", port }, () => {
          sock.setNoDelay(true);
          resolve();
        });
        sock.on("error", reject);
        const pending = new Map();
        attachLineReader(sock, (line) => {
          if (line.length < 3) return;
          const sp = line.indexOf(" ", 2);
          const rid = sp >= 0 ? Number(line.slice(2, sp)) : Number(line.slice(2));
          const cb = pending.get(rid);
          if (cb !== undefined) {
            pending.delete(rid);
            cb(line);
          }
        });
        conns[i] = { sock, pending };
      })
    );
  }

  return Promise.all(promises).then(() => ({
    call(build) {
      const rid = ++seq;
      const rc = conns[rr++ % n];
      return new Promise((resolve) => {
        rc.pending.set(rid, resolve);
        rc.sock.write(build(rid));
      });
    },
  }));
}

async function runCoord(port, workers, readyFile, shardPorts) {
  const pools = await Promise.all([
    dialShardPool(shardPorts[0], workers),
    dialShardPool(shardPorts[1], workers),
    dialShardPool(shardPorts[2], workers),
  ]);

  const RESP_404 = "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n";
  const RESP_PUT_OK = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nOK";

  const server = net.createServer((sock) => {
    sock.setNoDelay(true);
    sock.on("error", () => {});

    let buf = Buffer.alloc(0);
    let busy = false;
    let closed = false;
    sock.on("close", () => {
      closed = true;
    });

    async function drain() {
      if (busy) return;
      busy = true;
      try {
        while (!closed) {
          const hdrEnd = buf.indexOf("\r\n\r\n");
          if (hdrEnd === -1) break;
          const hdrStr = buf.subarray(0, hdrEnd).toString("latin1");
          const firstNl = hdrStr.indexOf("\r\n");
          const reqLine = firstNl === -1 ? hdrStr : hdrStr.slice(0, firstNl);
          const sp1 = reqLine.indexOf(" ");
          if (sp1 === -1) {
            sock.destroy();
            return;
          }
          const sp2 = reqLine.indexOf(" ", sp1 + 1);
          const method = reqLine.slice(0, sp1);
          const path = sp2 === -1 ? reqLine.slice(sp1 + 1) : reqLine.slice(sp1 + 1, sp2);

          let clen = 0;
          if (firstNl !== -1) {
            let pos = firstNl + 2;
            while (pos < hdrStr.length) {
              let eol = hdrStr.indexOf("\r\n", pos);
              if (eol === -1) eol = hdrStr.length;
              if (eol - pos > 15) {
                const prefix = hdrStr.slice(pos, pos + 15).toLowerCase();
                if (prefix === "content-length:") {
                  clen = parseInt(hdrStr.slice(pos + 15, eol).trim(), 10) || 0;
                }
              }
              pos = eol + 2;
            }
          }

          const totalLen = hdrEnd + 4 + clen;
          if (buf.length < totalLen) break;
          const body = clen > 0 ? buf.subarray(hdrEnd + 4, totalLen).toString("latin1") : "";
          buf = totalLen === buf.length ? Buffer.alloc(0) : buf.subarray(totalLen);

          if (method === "GET" && path.startsWith("/kv/")) {
            const key = path.slice(4);
            const sh = fnv1a32(key) % 3;
            const resp = await pools[sh].call((rid) => "G " + rid + " " + key + "\n");
            if (closed) return;
            if (resp.length > 0 && resp.charCodeAt(0) === 86) {
              const sp = resp.indexOf(" ", 2);
              const val = resp.slice(sp + 1);
              sock.write(
                "HTTP/1.1 200 OK\r\nContent-Length: " +
                  val.length +
                  "\r\nConnection: keep-alive\r\n\r\n" +
                  val
              );
            } else {
              sock.write(RESP_404);
            }
          } else if (method === "PUT" && path.startsWith("/kv/")) {
            const key = path.slice(4);
            const h = fnv1a32(key);
            const p0 = h % 3;
            const p1 = (p0 + 1) % 3;
            await Promise.all([
              pools[p0].call((rid) => "P " + rid + " " + key + " " + body + "\n"),
              pools[p1].call((rid) => "P " + rid + " " + key + " " + body + "\n"),
            ]);
            if (closed) return;
            sock.write(RESP_PUT_OK);
          } else if (method === "GET" && path === "/digest") {
            const ds = new Array(3);
            for (let i = 0; i < 3; i++) {
              const r = await pools[i].call((rid) => "D " + rid + "\n");
              const f = r.split(" ");
              ds[i] = f.length >= 4 ? f[2] + ":" + f[3] : "";
            }
            const dbody = ds[0] + "," + ds[1] + "," + ds[2];
            sock.end(
              "HTTP/1.1 200 OK\r\nContent-Length: " +
                dbody.length +
                "\r\nConnection: close\r\n\r\n" +
                dbody
            );
            return;
          } else if (method === "POST" && path === "/shutdown") {
            await Promise.all([
              pools[0].call((rid) => "Q " + rid + "\n"),
              pools[1].call((rid) => "Q " + rid + "\n"),
              pools[2].call((rid) => "Q " + rid + "\n"),
            ]);
            sock.end("HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE", () => {
              server.close();
              process.exit(0);
            });
            return;
          } else {
            sock.write(RESP_404);
          }
        }
      } finally {
        busy = false;
      }
    }

    sock.on("data", (chunk) => {
      buf = buf.length === 0 ? chunk : Buffer.concat([buf, chunk]);
      drain();
    });
  });

  server.on("error", (err) => {
    process.stderr.write("coord listen: " + err.message + "\n");
    process.exit(1);
  });
  server.listen(port, "127.0.0.1", () => writeReady(readyFile));
}

const args = process.argv.slice(2);
if (args.length < 4) {
  process.stderr.write("usage: kv_cluster.mjs shard <port> <workers> <ready> | coord <port> <workers> <ready> <s0> <s1> <s2>\n");
  process.exit(2);
}
const role = args[0];
const port = parseInt(args[1], 10);
const workers = parseInt(args[2], 10);
const ready = args[3];
if (role === "shard") {
  runShard(port, ready);
} else if (role === "coord") {
  runCoord(port, workers, ready, [
    parseInt(args[4], 10),
    parseInt(args[5], 10),
    parseInt(args[6], 10),
  ]).catch((err) => {
    process.stderr.write("coord error: " + err.message + "\n");
    process.exit(1);
  });
}
