import fs from "node:fs";

const MAX_BATCH = 64;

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
      if (n >= this.wbuf.length) {
        this.wbuf = "";
      } else {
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

function directWrite(socket, data) {
  const st = socket.data;
  if (st.closed) return;
  if (st.dwbuf.length === 0) {
    const n = socket.write(data);
    if (n < data.length) st.dwbuf = data.slice(n);
  } else {
    st.dwbuf += data;
  }
}

async function dialPeerWithRetry(port) {
  for (let i = 0; i < 200; i++) {
    try {
      let batcher = null;
      const sock = await Bun.connect({
        hostname: "127.0.0.1",
        port,
        socket: {
          open(socket) {
            batcher = new BunLineBatcher(socket);
            socket.data = { batcher };
          },
          data() {},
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
    } catch {
      await Bun.sleep(10);
    }
  }
  throw new Error("failed to dial peer " + port);
}

async function main() {
  const args = process.argv.slice(2);
  if (args.length < 7) {
    process.stderr.write("usage: pubsub_mesh.js <node_id> <client_port> <mesh_port> <workers> <ready_file> <peer1_mesh> <peer2_mesh>\n");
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

  const meshServer = Bun.listen({
    hostname: "127.0.0.1",
    port: meshPort,
    socket: {
      open(socket) {
        socket.data = { carry: "" };
      },
      data(socket, chunk) {
        const st = socket.data;
        const s = chunk.toString("latin1");
        const str = st.carry.length === 0 ? s : st.carry + s;
        let start = 0;
        while (true) {
          const nl = str.indexOf("\n", start);
          if (nl === -1) break;
          const line = str.slice(start, nl + 1);
          if (line.startsWith("FWD ")) {
            const rest = line.slice(4);
            const sp = rest.indexOf(" ");
            if (sp >= 0) {
              deliverLocal(rest.slice(0, sp), "MSG " + rest);
            }
          }
          start = nl + 1;
        }
        st.carry = start < str.length ? str.slice(start) : "";
      },
      close() {},
      error() {},
    },
  });

  const clientServer = Bun.listen({
    hostname: "127.0.0.1",
    port: clientPort,
    socket: {
      open(socket) {
        socket.data = { carry: "", sub: null, dwbuf: "", closed: false };
      },
      data(socket, chunk) {
        const st = socket.data;
        const s = chunk.toString("latin1");
        const str = st.carry.length === 0 ? s : st.carry + s;
        let start = 0;
        while (true) {
          const nl = str.indexOf("\n", start);
          if (nl === -1) break;
          const line = str.slice(start, nl + 1);
          if (line.startsWith("SUB ")) {
            const topic = line.slice(4).trim();
            if (st.sub === null) {
              st.sub = new BunLineBatcher(socket);
            }
            subscribe(topic, st.sub);
            st.sub.push("SUBOK " + topic + "\n");
          } else if (line.startsWith("PUB ")) {
            const rest = line.slice(4);
            const sp1 = rest.indexOf(" ");
            if (sp1 >= 0) {
              const topic = rest.slice(0, sp1);
              const sp2 = rest.indexOf(" ", sp1 + 1);
              if (sp2 >= 0) {
                const msgID = rest.slice(sp1 + 1, sp2);
                deliverLocal(topic, "MSG " + rest);
                forwardPeers("FWD " + rest);
                directWrite(socket, "PUBOK " + msgID + "\n");
              }
            }
          } else if (line.startsWith("QUIT")) {
            socket.write("BYE\n");
            socket.flush();
            socket.end();
            setTimeout(() => process.exit(0), 5);
            return;
          }
          start = nl + 1;
        }
        st.carry = start < str.length ? str.slice(start) : "";
      },
      drain(socket) {
        const st = socket.data;
        if (!st || st.closed) return;
        if (st.sub !== null) {
          st.sub.onDrain();
        }
        while (st.dwbuf.length > 0) {
          const n = socket.write(st.dwbuf);
          if (n === 0) return;
          if (n >= st.dwbuf.length) st.dwbuf = "";
          else {
            st.dwbuf = st.dwbuf.slice(n);
            return;
          }
        }
      },
      close(socket) {
        if (socket.data) {
          socket.data.closed = true;
          if (socket.data.sub) socket.data.sub.closed = true;
        }
      },
      error(socket) {
        if (socket.data) {
          socket.data.closed = true;
          if (socket.data.sub) socket.data.sub.closed = true;
        }
      },
    },
  });

  void meshServer;
  void clientServer;

  peers = await Promise.all([dialPeerWithRetry(peer1Port), dialPeerWithRetry(peer2Port)]);
  if (readyFile) fs.writeFileSync(readyFile, "READY\n");
}

main().catch((err) => {
  process.stderr.write("pubsub_mesh error: " + err.message + "\n");
  process.exit(1);
});
