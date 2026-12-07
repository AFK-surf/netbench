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

function safeWrite(socket, data) {
  const st = socket.data;
  if (st.closed) return;
  if (st.wbuf.length === 0) {
    const n = socket.write(data);
    if (n < data.length) {
      st.wbuf = data.slice(n);
    }
  } else {
    st.wbuf += data;
  }
}

function handleDrain(socket) {
  const st = socket.data;
  if (!st || st.closed) return;
  while (st.wbuf.length > 0) {
    const n = socket.write(st.wbuf);
    if (n === 0) return;
    if (n >= st.wbuf.length) {
      st.wbuf = "";
    } else {
      st.wbuf = st.wbuf.slice(n);
      return;
    }
  }
  if (st.endAfterDrain) {
    socket.end();
    if (st.exitAfterEnd) process.exit(0);
  }
}

function endWrite(socket, data, exitAfter = false) {
  const st = socket.data;
  safeWrite(socket, data);
  if (st.wbuf.length === 0) {
    socket.flush();
    socket.end();
    if (exitAfter) setTimeout(() => process.exit(0), 5);
  } else {
    st.endAfterDrain = true;
    st.exitAfterEnd = exitAfter;
  }
}

function runShard(port, readyFile) {
  const store = new Map();
  const server = Bun.listen({
    hostname: "127.0.0.1",
    port,
    socket: {
      open(socket) {
        socket.data = { carry: "", wbuf: "", closed: false, endAfterDrain: false, exitAfterEnd: false };
      },
      data(socket, chunk) {
        const st = socket.data;
        const s = chunk.toString("latin1");
        const str = st.carry.length === 0 ? s : st.carry + s;
        let start = 0;
        while (true) {
          const nl = str.indexOf("\n", start);
          if (nl === -1) break;
          let end = nl;
          if (end > start && str.charCodeAt(end - 1) === 13) end--;
          if (end > start) {
            const line = str.slice(start, end);
            const op = line.charCodeAt(0);
            if (op === 71) {
              const sp1 = line.indexOf(" ", 2);
              if (sp1 >= 0) {
                const rid = line.slice(2, sp1);
                const key = line.slice(sp1 + 1);
                const val = store.get(key);
                if (val !== undefined) {
                  safeWrite(socket, "V " + rid + " " + val + "\n");
                } else {
                  safeWrite(socket, "N " + rid + "\n");
                }
              }
            } else if (op === 80) {
              const sp1 = line.indexOf(" ", 2);
              if (sp1 >= 0) {
                const sp2 = line.indexOf(" ", sp1 + 1);
                if (sp2 >= 0) {
                  const rid = line.slice(2, sp1);
                  const key = line.slice(sp1 + 1, sp2);
                  const val = line.slice(sp2 + 1);
                  store.set(key, val);
                  safeWrite(socket, "O " + rid + "\n");
                }
              }
            } else if (op === 68) {
              const rid = line.slice(2);
              let x = 0n;
              for (const [k, v] of store) {
                x ^= fnv1a64(k + "=" + v);
              }
              const hex = x.toString(16).padStart(14, "0");
              safeWrite(socket, "R " + rid + " " + store.size + " " + hex + "\n");
            } else if (op === 81) {
              const rid = line.slice(2);
              endWrite(socket, "B " + rid + "\n", true);
              return;
            }
          }
          start = nl + 1;
        }
        st.carry = start < str.length ? str.slice(start) : "";
      },
      drain: handleDrain,
      close(socket) {
        if (socket.data) socket.data.closed = true;
      },
      error(socket) {
        if (socket.data) socket.data.closed = true;
      },
    },
  });
  void server;
  writeReady(readyFile);
}

async function dialShardPool(port, n) {
  const conns = new Array(n);
  let rr = 0;
  let seq = 0;

  await Promise.all(
    Array.from({ length: n }, (_, i) =>
      Bun.connect({
        hostname: "127.0.0.1",
        port,
        socket: {
          open(socket) {
            socket.data = {
              carry: "",
              wbuf: "",
              closed: false,
              endAfterDrain: false,
              exitAfterEnd: false,
              pending: new Map(),
            };
          },
          data(socket, chunk) {
            const st = socket.data;
            const s = chunk.toString("latin1");
            const str = st.carry.length === 0 ? s : st.carry + s;
            let start = 0;
            while (true) {
              const nl = str.indexOf("\n", start);
              if (nl === -1) break;
              let end = nl;
              if (end > start && str.charCodeAt(end - 1) === 13) end--;
              if (end - start >= 3) {
                const line = str.slice(start, end);
                const sp = line.indexOf(" ", 2);
                const rid = Number(sp >= 0 ? line.slice(2, sp) : line.slice(2));
                const cb = st.pending.get(rid);
                if (cb !== undefined) {
                  st.pending.delete(rid);
                  cb(line);
                }
              }
              start = nl + 1;
            }
            st.carry = start < str.length ? str.slice(start) : "";
          },
          drain: handleDrain,
          close(socket) {
            if (socket.data) socket.data.closed = true;
          },
          error(socket) {
            if (socket.data) socket.data.closed = true;
          },
        },
      }).then((sock) => {
        conns[i] = sock;
      })
    )
  );

  return {
    call(build) {
      const rid = ++seq;
      const sock = conns[rr++ % n];
      return new Promise((resolve) => {
        sock.data.pending.set(rid, resolve);
        safeWrite(sock, build(rid));
      });
    },
  };
}

async function runCoord(port, workers, readyFile, shardPorts) {
  const pools = await Promise.all([
    dialShardPool(shardPorts[0], workers),
    dialShardPool(shardPorts[1], workers),
    dialShardPool(shardPorts[2], workers),
  ]);

  const RESP_404 = "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n";
  const RESP_PUT_OK = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nOK";

  async function drainHttp(socket) {
    const st = socket.data;
    if (st.busy || st.closed) return;
    st.busy = true;
    try {
      while (!st.closed) {
        const hdrEnd = st.buf.indexOf("\r\n\r\n");
        if (hdrEnd === -1) break;
        const hdrStr = st.buf.slice(0, hdrEnd);
        const firstNl = hdrStr.indexOf("\r\n");
        const reqLine = firstNl === -1 ? hdrStr : hdrStr.slice(0, firstNl);
        const sp1 = reqLine.indexOf(" ");
        if (sp1 === -1) {
          socket.end();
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
            if (eol - pos > 15 && hdrStr.slice(pos, pos + 15).toLowerCase() === "content-length:") {
              clen = parseInt(hdrStr.slice(pos + 15, eol).trim(), 10) || 0;
            }
            pos = eol + 2;
          }
        }

        const totalLen = hdrEnd + 4 + clen;
        if (st.buf.length < totalLen) break;
        const body = clen > 0 ? st.buf.slice(hdrEnd + 4, totalLen) : "";
        st.buf = totalLen === st.buf.length ? "" : st.buf.slice(totalLen);

        if (method === "GET" && path.startsWith("/kv/")) {
          const key = path.slice(4);
          const sh = fnv1a32(key) % 3;
          const resp = await pools[sh].call((rid) => "G " + rid + " " + key + "\n");
          if (st.closed) return;
          if (resp.length > 0 && resp.charCodeAt(0) === 86) {
            const sp = resp.indexOf(" ", 2);
            const val = resp.slice(sp + 1);
            safeWrite(
              socket,
              "HTTP/1.1 200 OK\r\nContent-Length: " +
                val.length +
                "\r\nConnection: keep-alive\r\n\r\n" +
                val
            );
          } else {
            safeWrite(socket, RESP_404);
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
          if (st.closed) return;
          safeWrite(socket, RESP_PUT_OK);
        } else if (method === "GET" && path === "/digest") {
          const ds = new Array(3);
          for (let i = 0; i < 3; i++) {
            const r = await pools[i].call((rid) => "D " + rid + "\n");
            const f = r.split(" ");
            ds[i] = f.length >= 4 ? f[2] + ":" + f[3] : "";
          }
          const dbody = ds[0] + "," + ds[1] + "," + ds[2];
          endWrite(
            socket,
            "HTTP/1.1 200 OK\r\nContent-Length: " +
              dbody.length +
              "\r\nConnection: close\r\n\r\n" +
              dbody,
            false
          );
          return;
        } else if (method === "POST" && path === "/shutdown") {
          await Promise.all([
            pools[0].call((rid) => "Q " + rid + "\n"),
            pools[1].call((rid) => "Q " + rid + "\n"),
            pools[2].call((rid) => "Q " + rid + "\n"),
          ]);
          endWrite(
            socket,
            "HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE",
            true
          );
          return;
        } else {
          safeWrite(socket, RESP_404);
        }
      }
    } finally {
      st.busy = false;
    }
  }

  const server = Bun.listen({
    hostname: "127.0.0.1",
    port,
    socket: {
      open(socket) {
        socket.data = {
          buf: "",
          wbuf: "",
          busy: false,
          closed: false,
          endAfterDrain: false,
          exitAfterEnd: false,
        };
      },
      data(socket, chunk) {
        const st = socket.data;
        const s = chunk.toString("latin1");
        st.buf = st.buf.length === 0 ? s : st.buf + s;
        drainHttp(socket);
      },
      drain: handleDrain,
      close(socket) {
        if (socket.data) socket.data.closed = true;
      },
      error(socket) {
        if (socket.data) socket.data.closed = true;
      },
    },
  });
  void server;
  writeReady(readyFile);
}

const args = process.argv.slice(2);
if (args.length < 4) {
  process.stderr.write("usage: kv_cluster.js shard <port> <workers> <ready> | coord <port> <workers> <ready> <s0> <s1> <s2>\n");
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
