import net from "node:net";
import fs from "node:fs";
import { Worker, isMainThread, parentPort } from "node:worker_threads";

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

if (!isMainThread) {
  parentPort.on("message", (job) => {
    const digest = computeWorkDigest(job.seed, job.iters);
    parentPort.postMessage({ id: job.id, digest });
  });
  parentPort.postMessage({ ready: true });
} else {
  const writeReady = (path) => {
    if (path) fs.writeFileSync(path, "READY\n");
  };

  const attachLineReader = (sock, onLine) => {
    let carry = "";
    sock.on("data", (chunk) => {
      const str = carry.length === 0 ? chunk.toString("latin1") : carry + chunk.toString("latin1");
      let start = 0;
      while (true) {
        const nl = str.indexOf("\n", start);
        if (nl === -1) break;
        let end = nl;
        if (end > start && str.charCodeAt(end - 1) === 13) end--;
        if (end > start) onLine(str.slice(start, end));
        start = nl + 1;
      }
      carry = start < str.length ? str.slice(start) : "";
    });
  };

  const runAuth = (port, readyFile) => {
    const counts = new Map();
    const server = net.createServer((sock) => {
      sock.setNoDelay(true);
      sock.on("error", () => {});
      attachLineReader(sock, (line) => {
        if (line.startsWith("AUTH ")) {
          const sp1 = line.indexOf(" ", 5);
          if (sp1 < 0) return;
          const sp2 = line.indexOf(" ", sp1 + 1);
          if (sp2 < 0) return;
          const rid = line.slice(5, sp1);
          const user = line.slice(sp1 + 1, sp2);
          const tok = line.slice(sp2 + 1);
          const cnt = (counts.get(user) || 0) + 1;
          counts.set(user, cnt);
          const sig = fnv1a32(user + ":" + tok + ":secret").toString(16).padStart(8, "0");
          sock.write("AOK " + rid + " " + cnt + " " + sig + "\n");
        } else if (line.startsWith("QUIT ")) {
          const rid = line.slice(5);
          sock.end("BYE " + rid + "\n", () => {
            server.close();
            process.exit(0);
          });
        }
      });
    });
    server.on("error", (err) => {
      process.stderr.write("auth listen: " + err.message + "\n");
      process.exit(1);
    });
    server.listen(port, "127.0.0.1", () => writeReady(readyFile));
  };

  // Blind workers-thread compute pool: NEVER peeks at kind or iters, exact architectural parity with Pion V9
  const runBackend = async (port, workers, readyFile) => {
    const workerUrl = new URL(import.meta.url);
    const pool = [];
    const idleWorkers = [];
    const queue = [];
    let qHead = 0;
    let nextJobId = 1;
    const inflight = new Map(); // id -> { rid, sock }

    function dispatch(worker, job) {
      worker.postMessage(job);
    }

    const readyPromises = [];
    for (let i = 0; i < workers; i++) {
      const w = new Worker(workerUrl);
      pool.push(w);
      readyPromises.push(
        new Promise((resolve, reject) => {
          w.once("error", reject);
          w.on("message", (msg) => {
            if (msg.ready) {
              idleWorkers.push(w);
              resolve();
              return;
            }
            const ctx = inflight.get(msg.id);
            if (ctx !== undefined) {
              inflight.delete(msg.id);
              if (!ctx.sock.destroyed) {
                ctx.sock.write("WOK " + ctx.rid + " " + msg.digest + "\n");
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
              dispatch(w, next);
            } else {
              idleWorkers.push(w);
            }
          });
        })
      );
    }

    await Promise.all(readyPromises);

    const server = net.createServer((sock) => {
      sock.setNoDelay(true);
      sock.on("error", () => {});
      attachLineReader(sock, (line) => {
        if (line.startsWith("WORK ")) {
          // WORK <rid> <kind> <seed> <iters>
          const sp1 = line.indexOf(" ", 5);
          if (sp1 < 0) return;
          const sp2 = line.indexOf(" ", sp1 + 1);
          if (sp2 < 0) return;
          const sp3 = line.indexOf(" ", sp2 + 1);
          if (sp3 < 0) return;
          const rid = line.slice(5, sp1);
          const seed = parseInt(line.slice(sp2 + 1, sp3), 10) >>> 0;
          const iters = parseInt(line.slice(sp3 + 1), 10) >>> 0;
          const id = nextJobId++;
          inflight.set(id, { rid, sock });
          const job = { id, seed, iters };
          if (idleWorkers.length > 0) {
            dispatch(idleWorkers.pop(), job);
          } else {
            queue.push(job);
          }
        } else if (line.startsWith("QUIT ")) {
          const rid = line.slice(5);
          sock.end("BYE " + rid + "\n", () => {
            for (const w of pool) w.terminate();
            server.close();
            process.exit(0);
          });
        }
      });
    });

    server.on("error", (err) => {
      process.stderr.write("backend listen: " + err.message + "\n");
      process.exit(1);
    });
    server.listen(port, "127.0.0.1", () => writeReady(readyFile));
  };

  const dialPool = (port, n) => {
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
            const sp1 = line.indexOf(" ");
            if (sp1 < 0) return;
            const sp2 = line.indexOf(" ", sp1 + 1);
            const rid = Number(sp2 >= 0 ? line.slice(sp1 + 1, sp2) : line.slice(sp1 + 1));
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
  };

  const runGateway = async (port, workers, readyFile, authPort, b0Port, b1Port) => {
    const [authPool, b0Pool, b1Pool] = await Promise.all([
      dialPool(authPort, workers),
      dialPool(b0Port, workers),
      dialPool(b1Port, workers),
    ]);
    const bPools = [b0Pool, b1Pool];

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

            if (method === "POST" && path === "/shutdown") {
              await Promise.all([
                authPool.call((rid) => "QUIT " + rid + "\n"),
                bPools[0].call((rid) => "QUIT " + rid + "\n"),
                bPools[1].call((rid) => "QUIT " + rid + "\n"),
              ]);
              sock.end("HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE", () => {
                server.close();
                process.exit(0);
              });
              return;
            }
            if (method === "POST" && path === "/api/v1/query") {
              let q;
              try {
                q = JSON.parse(body);
              } catch {
                sock.write("HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n");
                continue;
              }
              const bp = bPools[q.seed & 1];
              const [authResp, workResp] = await Promise.all([
                authPool.call((rid) => "AUTH " + rid + " " + q.user + " " + q.token + "\n"),
                bp.call((rid) => "WORK " + rid + " " + q.kind + " " + q.seed + " " + q.iters + "\n"),
              ]);
              if (closed) return;
              const af = authResp.split(" ");
              const wf = workResp.split(" ");
              const cnt = af.length >= 4 ? af[2] : "0";
              const sig = af.length >= 4 ? af[3] : "0";
              const digest = wf.length >= 3 ? wf[2] : "0";
              const jbody =
                '{"ok":true,"count":' + cnt + ',"sig":"' + sig + '","digest":' + digest + "}";
              sock.write(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
                  jbody.length +
                  "\r\nConnection: keep-alive\r\n\r\n" +
                  jbody
              );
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
      process.stderr.write("gateway listen: " + err.message + "\n");
      process.exit(1);
    });
    server.listen(port, "127.0.0.1", () => writeReady(readyFile));
  };

  const args = process.argv.slice(2);
  if (args.length < 4) {
    process.stderr.write("usage: gateway_mesh.mjs auth|backend|gateway <port> <workers> <ready> [...]\n");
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
