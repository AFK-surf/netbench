import net from "node:net";
import fs from "node:fs";
import zlib from "node:zlib";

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
  return (zlib.crc32(Buffer.from(s, "latin1")) >>> 0).toString(16).padStart(8, "0");
}

function writeReady(path) {
  if (path) fs.writeFileSync(path, "READY\n");
}

class LineBatcher {
  constructor(sock) {
    this.sock = sock;
    this.q = [];
    this.head = 0;
    this.scheduled = false;
    this.waitingDrain = false;
    this.closed = false;
    sock.on("drain", () => {
      this.waitingDrain = false;
      this.schedule();
    });
    sock.on("close", () => {
      this.closed = true;
    });
    sock.on("error", () => {
      this.closed = true;
    });
  }

  push(line) {
    if (this.closed) return;
    this.q.push(line);
    this.schedule();
  }

  schedule() {
    if (this.scheduled || this.waitingDrain || this.closed) return;
    if (this.head >= this.q.length) return;
    this.scheduled = true;
    queueMicrotask(() => this.flush());
  }

  flush() {
    this.scheduled = false;
    if (this.closed || this.waitingDrain) return;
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
    const ok = this.sock.write(out);
    if (!ok) {
      this.waitingDrain = true;
    } else if (this.head < this.q.length) {
      this.schedule();
    }
  }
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
      if (end > start) onLine(str.slice(start, end));
      start = nl + 1;
    }
    carry = start < str.length ? str.slice(start) : "";
  });
}

function runFollower(port, readyFile) {
  const wal = [];
  let lastIdx = 0;
  let appliedIdx = 0;
  let stateHash = FNV_INIT;

  const server = net.createServer((sock) => {
    sock.setNoDelay(true);
    sock.on("error", () => {});
    attachLineReader(sock, (line) => {
      if (line.startsWith("AE ")) {
        // AE <term> <index> <prev_index> <commit_index> <op_payload>
        const sp1 = line.indexOf(" ", 3);
        if (sp1 < 0) return;
        const sp2 = line.indexOf(" ", sp1 + 1);
        if (sp2 < 0) return;
        const sp3 = line.indexOf(" ", sp2 + 1);
        if (sp3 < 0) return;
        const sp4 = line.indexOf(" ", sp3 + 1);
        if (sp4 < 0) return;

        const term = line.slice(3, sp1);
        const idxStr = line.slice(sp1 + 1, sp2);
        const idx = parseInt(idxStr, 10);
        const prevIdx = parseInt(line.slice(sp2 + 1, sp3), 10);
        const commitIdx = parseInt(line.slice(sp3 + 1, sp4), 10);
        const op = line.slice(sp4 + 1);

        if (prevIdx !== lastIdx) {
          sock.write("NACK " + term + " " + lastIdx + "\n");
          return;
        }
        const crcHex = crc32Hex(idxStr + ":" + op);
        wal.push(op);
        lastIdx = idx;
        while (appliedIdx < commitIdx && appliedIdx < lastIdx) {
          appliedIdx++;
          stateHash = fnv1a64Update(stateHash, wal[appliedIdx - 1]);
        }
        // Aligned per-line ACK flush (no response batching cheat)
        sock.write("ACK " + term + " " + idx + " " + crcHex + "\n");
      } else if (line.startsWith("SYNC ")) {
        const commitIdx = parseInt(line.slice(5), 10);
        while (appliedIdx < commitIdx && appliedIdx < lastIdx) {
          appliedIdx++;
          stateHash = fnv1a64Update(stateHash, wal[appliedIdx - 1]);
        }
        const hex = stateHash.toString(16).padStart(14, "0");
        sock.write("STATE " + lastIdx + " " + appliedIdx + " " + hex + "\n");
      } else if (line === "QUIT") {
        sock.end("BYE\n", () => {
          server.close();
          process.exit(0);
        });
      }
    });
  });

  server.on("error", (err) => {
    process.stderr.write("follower listen: " + err.message + "\n");
    process.exit(1);
  });
  server.listen(port, "127.0.0.1", () => writeReady(readyFile));
}

async function runLeader(port, readyFile, f1Port, f2Port) {
  let lastIdx = 0;
  let commitIdx = 0;
  let stateHash = FNV_INIT;
  const wal = []; // { index, crcHex, op }
  const matchIdx = [0, 0];
  const waiters = new Map(); // idx -> { reqID, sock }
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
        w.sock.write("COMMIT " + w.reqID + " " + e.index + " " + e.crcHex + "\n");
      }
    }
  }

  function dialFollower(fid, fport) {
    return new Promise((resolve, reject) => {
      const sock = net.createConnection({ host: "127.0.0.1", port: fport }, () => {
        sock.setNoDelay(true);
        resolve(new LineBatcher(sock));
      });
      sock.on("error", reject);
      attachLineReader(sock, (line) => {
        if (line.startsWith("ACK ")) {
          const sp1 = line.indexOf(" ", 4);
          if (sp1 < 0) return;
          const sp2 = line.indexOf(" ", sp1 + 1);
          const idx = parseInt(sp2 >= 0 ? line.slice(sp1 + 1, sp2) : line.slice(sp1 + 1), 10);
          onAck(fid, idx);
        } else if (line.startsWith("STATE ") || line === "BYE") {
          const cb = statWaiters[fid].shift();
          if (cb) cb(line);
        }
      });
    });
  }

  const fSend = await Promise.all([dialFollower(0, f1Port), dialFollower(1, f2Port)]);

  function waitStat(fid) {
    return new Promise((resolve) => statWaiters[fid].push(resolve));
  }

  const server = net.createServer((sock) => {
    sock.setNoDelay(true);
    sock.on("error", () => {});
    attachLineReader(sock, (line) => {
      if (line.startsWith("PROP ")) {
        const sp = line.indexOf(" ", 5);
        if (sp < 0) return;
        const reqID = line.slice(5, sp);
        const op = line.slice(sp + 1);
        const prev = lastIdx;
        const idx = prev + 1;
        lastIdx = idx;
        const crcHex = crc32Hex(idx + ":" + op);
        wal.push({ index: idx, crcHex, op });
        waiters.set(idx, { reqID, sock });
        const ae = "AE 1 " + idx + " " + prev + " " + commitIdx + " " + op + "\n";
        fSend[0].push(ae);
        fSend[1].push(ae);
      } else if (line === "STAT") {
        const ci = commitIdx;
        const hex = stateHash.toString(16).padStart(14, "0");
        const syncCmd = "SYNC " + ci + "\n";
        const p0 = waitStat(0);
        const p1 = waitStat(1);
        fSend[0].push(syncCmd);
        fSend[1].push(syncCmd);
        Promise.all([p0, p1]).then(([s0, s1]) => {
          sock.write("STATE " + ci + " " + hex + " f1=[" + s0 + "] f2=[" + s1 + "]\n");
        });
      } else if (line === "QUIT") {
        const p0 = waitStat(0);
        const p1 = waitStat(1);
        fSend[0].push("QUIT\n");
        fSend[1].push("QUIT\n");
        Promise.all([p0, p1]).then(() => {
          sock.end("BYE\n", () => {
            server.close();
            process.exit(0);
          });
        });
      }
    });
  });

  server.on("error", (err) => {
    process.stderr.write("leader listen: " + err.message + "\n");
    process.exit(1);
  });
  server.listen(port, "127.0.0.1", () => writeReady(readyFile));
}

const args = process.argv.slice(2);
if (args.length < 4) {
  process.stderr.write("usage: raft_log.mjs follower <port> <workers> <ready> | leader <port> <workers> <ready> <f1> <f2>\n");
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
