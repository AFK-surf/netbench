import fs from "node:fs";

const MAX_BATCH = 64;
const FNV_INIT = 2166136261 >>> 0;

function fnv1a64Update(h, s) {
  h = h >>> 0;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i) & 0xff;
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

function crc32Hex(s) {
  return (Bun.hash.crc32(s) >>> 0).toString(16).padStart(8, "0");
}

function writeReady(path) {
  if (path) fs.writeFileSync(path, "READY\n");
}

function safeWrite(socket, data) {
  const st = socket.data;
  if (st.closed) return;
  if (st.wbuf.length === 0) {
    const n = socket.write(data);
    if (n < data.length) st.wbuf = data.slice(n);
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
    if (n >= st.wbuf.length) st.wbuf = "";
    else {
      st.wbuf = st.wbuf.slice(n);
      return;
    }
  }
}

class BunLineBatcher {
  constructor(socket) {
    this.socket = socket;
    this.q = [];
    this.head = 0;
    this.wbuf = "";
    this.scheduled = false;
    this.closed = false;
  }

  push(line) {
    if (this.closed) return;
    this.q.push(line);
    this.schedule();
  }

  schedule() {
    if (this.scheduled || this.closed || this.wbuf.length > 0) return;
    if (this.head >= this.q.length) return;
    this.scheduled = true;
    queueMicrotask(() => this.flush());
  }

  onDrain() {
    if (this.closed) return;
    while (this.wbuf.length > 0) {
      const n = this.socket.write(this.wbuf);
      if (n === 0) return;
      if (n >= this.wbuf.length) this.wbuf = "";
      else {
        this.wbuf = this.wbuf.slice(n);
        return;
      }
    }
    this.flush();
  }

  flush() {
    this.scheduled = false;
    if (this.closed || this.wbuf.length > 0) return;
    const avail = this.q.length - this.head;
    if (avail <= 0) return;
    const n = avail > MAX_BATCH ? MAX_BATCH : avail;
    let out = "";
    for (let i = 0; i < n; i++) {
      out += this.q[this.head++];
    }
    if (this.head >= this.q.length) {
      this.q.length = 0;
      this.head = 0;
    } else if (this.head > 1024 && this.head * 2 >= this.q.length) {
      this.q = this.q.slice(this.head);
      this.head = 0;
    }
    const written = this.socket.write(out);
    if (written < out.length) {
      this.wbuf = out.slice(written);
    } else if (this.head < this.q.length) {
      this.schedule();
    }
  }
}

function runFollower(port, readyFile) {
  const wal = [];
  let lastIdx = 0;
  let appliedIdx = 0;
  let stateHash = FNV_INIT;

  const server = Bun.listen({
    hostname: "127.0.0.1",
    port,
    socket: {
      open(socket) {
        socket.data = { carry: "", wbuf: "", closed: false };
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
            if (line.startsWith("AE ")) {
              const sp1 = line.indexOf(" ", 3);
              if (sp1 >= 0) {
                const sp2 = line.indexOf(" ", sp1 + 1);
                const sp3 = sp2 >= 0 ? line.indexOf(" ", sp2 + 1) : -1;
                const sp4 = sp3 >= 0 ? line.indexOf(" ", sp3 + 1) : -1;
                if (sp4 >= 0) {
                  const term = line.slice(3, sp1);
                  const idxStr = line.slice(sp1 + 1, sp2);
                  const idx = parseInt(idxStr, 10);
                  const prevIdx = parseInt(line.slice(sp2 + 1, sp3), 10);
                  const commitIdx = parseInt(line.slice(sp3 + 1, sp4), 10);
                  const op = line.slice(sp4 + 1);
                  if (prevIdx !== lastIdx) {
                    safeWrite(socket, "NACK " + term + " " + lastIdx + "\n");
                  } else {
                    const crcHex = crc32Hex(idxStr + ":" + op);
                    wal.push(op);
                    lastIdx = idx;
                    while (appliedIdx < commitIdx && appliedIdx < lastIdx) {
                      appliedIdx++;
                      stateHash = fnv1a64Update(stateHash, wal[appliedIdx - 1]);
                    }
                    // Aligned per-line ACK flush
                    safeWrite(socket, "ACK " + term + " " + idx + " " + crcHex + "\n");
                  }
                }
              }
            } else if (line.startsWith("SYNC ")) {
              const commitIdx = parseInt(line.slice(5), 10);
              while (appliedIdx < commitIdx && appliedIdx < lastIdx) {
                appliedIdx++;
                stateHash = fnv1a64Update(stateHash, wal[appliedIdx - 1]);
              }
              const hex = stateHash.toString(16).padStart(14, "0");
              safeWrite(socket, "STATE " + lastIdx + " " + appliedIdx + " " + hex + "\n");
            } else if (line === "QUIT") {
              safeWrite(socket, "BYE\n");
              socket.flush();
              socket.end();
              setTimeout(() => process.exit(0), 5);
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

async function runLeader(port, readyFile, f1Port, f2Port) {
  let lastIdx = 0;
  let commitIdx = 0;
  let stateHash = FNV_INIT;
  const wal = [];
  const matchIdx = [0, 0];
  const waiters = new Map();
  const statWaiters = [[], []];

  function onAck(fid, idx) {
    if (idx > matchIdx[fid]) matchIdx[fid] = idx;
    let quorum = matchIdx[0] > matchIdx[1] ? matchIdx[0] : matchIdx[1];
    if (quorum > lastIdx) quorum = lastIdx;
    while (commitIdx < quorum) {
      commitIdx++;
      const e = wal[commitIdx - 1];
      stateHash = fnv1a64Update(stateHash, e.op);
      const w = waiters.get(commitIdx);
      if (w !== undefined) {
        waiters.delete(commitIdx);
        safeWrite(w.sock, "COMMIT " + w.reqID + " " + e.index + " " + e.crcHex + "\n");
      }
    }
  }

  async function dialFollower(fid, fport) {
    const sock = await Bun.connect({
      hostname: "127.0.0.1",
      port: fport,
      socket: {
        open(socket) {
          socket.data = { carry: "", batcher: new BunLineBatcher(socket) };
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
              if (line.startsWith("ACK ")) {
                const sp1 = line.indexOf(" ", 4);
                if (sp1 >= 0) {
                  const sp2 = line.indexOf(" ", sp1 + 1);
                  const idx = parseInt(sp2 >= 0 ? line.slice(sp1 + 1, sp2) : line.slice(sp1 + 1), 10);
                  onAck(fid, idx);
                }
              } else if (line.startsWith("STATE ") || line === "BYE") {
                const cb = statWaiters[fid].shift();
                if (cb) cb(line);
              }
            }
            start = nl + 1;
          }
          st.carry = start < str.length ? str.slice(start) : "";
        },
        drain(socket) {
          if (socket.data && socket.data.batcher) socket.data.batcher.onDrain();
        },
        close(socket) {
          if (socket.data && socket.data.batcher) socket.data.batcher.closed = true;
        },
        error(socket) {
          if (socket.data && socket.data.batcher) socket.data.batcher.closed = true;
        },
      },
    });
    return sock.data.batcher;
  }

  const fSend = await Promise.all([dialFollower(0, f1Port), dialFollower(1, f2Port)]);

  function waitStat(fid) {
    return new Promise((resolve) => statWaiters[fid].push(resolve));
  }

  const server = Bun.listen({
    hostname: "127.0.0.1",
    port,
    socket: {
      open(socket) {
        socket.data = { carry: "", wbuf: "", closed: false };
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
            if (line.startsWith("PROP ")) {
              const sp = line.indexOf(" ", 5);
              if (sp >= 0) {
                const reqID = line.slice(5, sp);
                const op = line.slice(sp + 1);
                const prev = lastIdx;
                const idx = prev + 1;
                lastIdx = idx;
                const crcHex = crc32Hex(idx + ":" + op);
                wal.push({ index: idx, crcHex, op });
                waiters.set(idx, { reqID, sock: socket });
                const ae = "AE 1 " + idx + " " + prev + " " + commitIdx + " " + op + "\n";
                fSend[0].push(ae);
                fSend[1].push(ae);
              }
            } else if (line === "STAT") {
              const ci = commitIdx;
              const hex = stateHash.toString(16).padStart(14, "0");
              const syncCmd = "SYNC " + ci + "\n";
              const p0 = waitStat(0);
              const p1 = waitStat(1);
              fSend[0].push(syncCmd);
              fSend[1].push(syncCmd);
              Promise.all([p0, p1]).then(([s0, s1]) => {
                safeWrite(socket, "STATE " + ci + " " + hex + " f1=[" + s0 + "] f2=[" + s1 + "]\n");
              });
            } else if (line === "QUIT") {
              const p0 = waitStat(0);
              const p1 = waitStat(1);
              fSend[0].push("QUIT\n");
              fSend[1].push("QUIT\n");
              Promise.all([p0, p1]).then(() => {
                safeWrite(socket, "BYE\n");
                socket.flush();
                socket.end();
                setTimeout(() => process.exit(0), 5);
              });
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

const args = process.argv.slice(2);
if (args.length < 4) {
  process.stderr.write("usage: raft_log.js follower <port> <workers> <ready> | leader <port> <workers> <ready> <f1> <f2>\n");
  process.exit(2);
}
const role = args[0];
const port = parseInt(args[1], 10);
const ready = args[3];
if (role === "follower") {
  runFollower(port, ready);
} else if (role === "leader") {
  runLeader(port, ready, parseInt(args[4], 10), parseInt(args[5], 10)).catch((err) => {
    process.stderr.write("leader error: " + err.message + "\n");
    process.exit(1);
  });
}
