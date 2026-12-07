import net from "node:net";
import fs from "node:fs";

const MAX_BATCH = 64;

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
      // Preserve trailing \n so forwarding/delivery avoids extra concat
      onLine(str.slice(start, nl + 1));
      start = nl + 1;
    }
    carry = start < str.length ? str.slice(start) : "";
  });
}

function dialPeerWithRetry(port) {
  return new Promise((resolve, reject) => {
    let attempts = 0;
    function tryDial() {
      const sock = net.createConnection({ host: "127.0.0.1", port }, () => {
        sock.setNoDelay(true);
        resolve(new LineBatcher(sock));
      });
      sock.once("error", (err) => {
        sock.destroy();
        if (++attempts >= 200) {
          reject(err);
        } else {
          setTimeout(tryDial, 10);
        }
      });
    }
    tryDial();
  });
}

async function main() {
  const args = process.argv.slice(2);
  if (args.length < 7) {
    process.stderr.write("usage: pubsub_mesh.mjs <node_id> <client_port> <mesh_port> <workers> <ready_file> <peer1_mesh> <peer2_mesh>\n");
    process.exit(2);
  }
  const clientPort = parseInt(args[1], 10);
  const meshPort = parseInt(args[2], 10);
  const readyFile = args[4];
  const peer1Port = parseInt(args[5], 10);
  const peer2Port = parseInt(args[6], 10);

  const topics = new Map();
  let peers = [null, null];

  function subscribe(topic, sub) {
    let list = topics.get(topic);
    if (list === undefined) {
      list = [];
      topics.set(topic, list);
    }
    list.push(sub);
  }

  function deliverLocal(topic, msgLine) {
    const list = topics.get(topic);
    if (list === undefined) return;
    for (let i = 0; i < list.length; i++) {
      list[i].push(msgLine);
    }
  }

  function forwardPeers(fwdLine) {
    peers[0].push(fwdLine);
    peers[1].push(fwdLine);
  }

  const meshServer = net.createServer((sock) => {
    sock.setNoDelay(true);
    sock.on("error", () => {});
    attachLineReader(sock, (line) => {
      if (line.startsWith("FWD ")) {
        const rest = line.slice(4);
        const sp = rest.indexOf(" ");
        if (sp < 0) return;
        const topic = rest.slice(0, sp);
        deliverLocal(topic, "MSG " + rest);
      }
    });
  });

  const clientServer = net.createServer((sock) => {
    sock.setNoDelay(true);
    sock.on("error", () => {});
    let sub = null;
    attachLineReader(sock, (line) => {
      if (line.startsWith("SUB ")) {
        const topic = line.slice(4).trim();
        if (sub === null) {
          sub = new LineBatcher(sock);
        }
        subscribe(topic, sub);
        sub.push("SUBOK " + topic + "\n");
      } else if (line.startsWith("PUB ")) {
        const rest = line.slice(4);
        const sp1 = rest.indexOf(" ");
        if (sp1 < 0) return;
        const topic = rest.slice(0, sp1);
        const sp2 = rest.indexOf(" ", sp1 + 1);
        if (sp2 < 0) return;
        const msgID = rest.slice(sp1 + 1, sp2);
        deliverLocal(topic, "MSG " + rest);
        forwardPeers("FWD " + rest);
        sock.write("PUBOK " + msgID + "\n");
      } else if (line.startsWith("QUIT")) {
        sock.end("BYE\n", () => {
          clientServer.close();
          meshServer.close();
          process.exit(0);
        });
      }
    });
  });

  await Promise.all([
    new Promise((resolve, reject) => {
      meshServer.once("error", reject);
      meshServer.listen(meshPort, "127.0.0.1", resolve);
    }),
    new Promise((resolve, reject) => {
      clientServer.once("error", reject);
      clientServer.listen(clientPort, "127.0.0.1", resolve);
    }),
  ]);

  peers = await Promise.all([dialPeerWithRetry(peer1Port), dialPeerWithRetry(peer2Port)]);

  if (readyFile) fs.writeFileSync(readyFile, "READY\n");
}

main().catch((err) => {
  process.stderr.write("pubsub_mesh error: " + err.message + "\n");
  process.exit(1);
});
