import fs from "node:fs";

function fnv1a32(s) {
  let h = 2166136261 >>> 0;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i) & 0xff;
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

function computeWorkDigest(seed, iters) {
  let h = ((seed >>> 0) ^ 0x9e3779b9) >>> 0;
  for (let i = 0; i < iters; i++) {
    const t = (Math.imul(h, 1664525) + 1013904223) >>> 0;
    h = (t ^ (h >>> 13) ^ (i >>> 0)) >>> 0;
  }
  return h >>> 0;
}

if (!Bun.isMainThread) {
  self.onmessage = (ev) => {
    const job = ev.data;
    const digest = computeWorkDigest(job.seed, job.iters);
    self.postMessage({ id: job.id, digest });
  };
  self.postMessage({ ready: true });
} else {
  const writeReady = (path) => {
    if (path) fs.writeFileSync(path, "READY\n");
  };

  const safeWrite = (socket, data) => {
    const st = socket.data;
    if (st.closed) return;
    if (st.wbuf.length === 0) {
      const n = socket.write(data);
      if (n < data.length) st.wbuf = data.slice(n);
    } else {
      st.wbuf += data;
    }
  };

  const handleDrain = (socket) => {
    const st = socket.data;
    if (!st || st.closed) return;
    while (st.wbuf.length > 0) {
      const n = socket.write(st.wbuf);
      if (n === 0) return;
      if (n >= st.wbuf.length) st.wbuf = "";
      else {
        st.wbuf = st.wbuf.slice(n);
        return;
      }
    }
    if (st.endAfterDrain) {
      socket.end();
      if (st.exitAfterEnd) process.exit(0);
    }
  };

  const endWrite = (socket, data, exitAfter = false) => {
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
  };

  const runAuth = (port, readyFile) => {
    const counts = new Map();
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
              if (line.startsWith("AUTH ")) {
                const sp1 = line.indexOf(" ", 5);
                const sp2 = sp1 >= 0 ? line.indexOf(" ", sp1 + 1) : -1;
                if (sp2 >= 0) {
                  const rid = line.slice(5, sp1);
                  const user = line.slice(sp1 + 1, sp2);
                  const tok = line.slice(sp2 + 1);
                  const cnt = (counts.get(user) || 0) + 1;
                  counts.set(user, cnt);
                  const sig = fnv1a32(user + ":" + tok + ":secret").toString(16).padStart(8, "0");
                  safeWrite(socket, "AOK " + rid + " " + cnt + " " + sig + "\n");
                }
              } else if (line.startsWith("QUIT ")) {
                const rid = line.slice(5);
                endWrite(socket, "BYE " + rid + "\n", true);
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
  };

  // Blind workers-thread compute pool: NEVER peeks at kind or iters, exact architectural parity with Pion V9 & Node
  const runBackend = async (port, workers, readyFile) => {
    const pool = [];
    const idleWorkers = [];
    const queue = [];
    let qHead = 0;
    let nextJobId = 1;
    const inflight = new Map();

    const readyPromises = [];
    for (let i = 0; i < workers; i++) {
      const w = new Worker(import.meta.url);
      pool.push(w);
      readyPromises.push(
        new Promise((resolve, reject) => {
          w.onerror = reject;
          w.onmessage = (ev) => {
            const msg = ev.data;
            if (msg.ready) {
              idleWorkers.push(w);
              resolve();
              return;
            }
            const ctx = inflight.get(msg.id);
            if (ctx !== undefined) {
              inflight.delete(msg.id);
              if (!ctx.sock.data.closed) {
                safeWrite(ctx.sock, "WOK " + ctx.rid + " " + msg.digest + "\n");
              }
            }
            if (qHead < queue.length) {
              const next = queue[qHead++];
              if (qHead >= queue.length) {
                queue.length = 0;
                qHead = 0;
              } else if (qHead > 1024 && qHead * 2 >= queue.length) {
                queue.splice(0, qHead);
                qHead = 0;
              }
              w.postMessage(next);
            } else {
              idleWorkers.push(w);
            }
          };
        })
      );
    }

    await Promise.all(readyPromises);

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
              if (line.startsWith("WORK ")) {
                const sp1 = line.indexOf(" ", 5);
                const sp2 = sp1 >= 0 ? line.indexOf(" ", sp1 + 1) : -1;
                const sp3 = sp2 >= 0 ? line.indexOf(" ", sp2 + 1) : -1;
                if (sp3 >= 0) {
                  const rid = line.slice(5, sp1);
                  const seed = parseInt(line.slice(sp2 + 1, sp3), 10) >>> 0;
                  const iters = parseInt(line.slice(sp3 + 1), 10) >>> 0;
                  const id = nextJobId++;
                  inflight.set(id, { rid, sock: socket });
                  const job = { id, seed, iters };
                  if (idleWorkers.length > 0) {
                    idleWorkers.pop().postMessage(job);
                  } else {
                    queue.push(job);
                  }
                }
              } else if (line.startsWith("QUIT ")) {
                const rid = line.slice(5);
                for (const w of pool) w.terminate();
                endWrite(socket, "BYE " + rid + "\n", true);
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
  };

  const dialPool = async (port, n) => {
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
                if (end > start) {
                  const line = str.slice(start, end);
                  const sp1 = line.indexOf(" ");
                  if (sp1 >= 0) {
                    const sp2 = line.indexOf(" ", sp1 + 1);
                    const rid = Number(sp2 >= 0 ? line.slice(sp1 + 1, sp2) : line.slice(sp1 + 1));
                    const cb = st.pending.get(rid);
                    if (cb !== undefined) {
                      st.pending.delete(rid);
                      cb(line);
                    }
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
  };

  const runGateway = async (port, workers, readyFile, authPort, b0Port, b1Port) => {
    const [authPool, b0Pool, b1Pool] = await Promise.all([
      dialPool(authPort, workers),
      dialPool(b0Port, workers),
      dialPool(b1Port, workers),
    ]);
    const bPools = [b0Pool, b1Pool];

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

          if (method === "POST" && path === "/shutdown") {
            await Promise.all([
              authPool.call((rid) => "QUIT " + rid + "\n"),
              bPools[0].call((rid) => "QUIT " + rid + "\n"),
              bPools[1].call((rid) => "QUIT " + rid + "\n"),
            ]);
            endWrite(
              socket,
              "HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE",
              true
            );
            return;
          }
          if (method === "POST" && path === "/api/v1/query") {
            let q;
            try {
              q = JSON.parse(body);
            } catch {
              safeWrite(
                socket,
                "HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n"
              );
              continue;
            }
            const bp = bPools[q.seed & 1];
            const [authResp, workResp] = await Promise.all([
              authPool.call((rid) => "AUTH " + rid + " " + q.user + " " + q.token + "\n"),
              bp.call((rid) => "WORK " + rid + " " + q.kind + " " + q.seed + " " + q.iters + "\n"),
            ]);
            if (st.closed) return;
            const af = authResp.split(" ");
            const wf = workResp.split(" ");
            const cnt = af.length >= 4 ? af[2] : "0";
            const sig = af.length >= 4 ? af[3] : "0";
            const digest = wf.length >= 3 ? wf[2] : "0";
            const jbody =
              '{"ok":true,"count":' + cnt + ',"sig":"' + sig + '","digest":' + digest + "}";
            safeWrite(
              socket,
              "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
                jbody.length +
                "\r\nConnection: keep-alive\r\n\r\n" +
                jbody
            );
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
  };

  const args = process.argv.slice(2);
  if (args.length < 4) {
    process.stderr.write("usage: gateway_mesh.js auth|backend|gateway <port> <workers> <ready> [...]\n");
    process.exit(2);
  }
  const role = args[0];
  const port = parseInt(args[1], 10);
  const workers = parseInt(args[2], 10);
  const ready = args[3];
  if (role === "auth") {
    runAuth(port, ready);
  } else if (role === "backend") {
    runBackend(port, workers, ready).catch((err) => {
      process.stderr.write("backend error: " + err.message + "\n");
      process.exit(1);
    });
  } else if (role === "gateway") {
    runGateway(port, workers, ready, parseInt(args[4], 10), parseInt(args[5], 10), parseInt(args[6], 10)).catch(
      (err) => {
        process.stderr.write("gateway error: " + err.message + "\n");
        process.exit(1);
      }
    );
  }
}
