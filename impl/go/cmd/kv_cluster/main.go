package main

import (
	"bufio"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
)

const numBuckets = 32

type kvBucket struct {
	mu sync.RWMutex
	m  map[string]string
}

type kvStore struct {
	b [numBuckets]kvBucket
}

func newKVStore() *kvStore {
	s := &kvStore{}
	for i := range s.b {
		s.b[i].m = make(map[string]string, 64)
	}
	return s
}

func fnv1a32(s string) uint32 {
	var h uint32 = 2166136261
	for i := 0; i < len(s); i++ {
		h ^= uint32(s[i])
		h *= 16777619
	}
	return h
}

func fnv1a64(s string) uint64 {
	var h uint64 = 14695981039346656037
	for i := 0; i < len(s); i++ {
		h ^= uint64(s[i])
		h *= 1099511628211
	}
	return h & 0x00FFFFFFFFFFFFFF // 56-bit mask identical across Elixir/Go/Pion
}

func (s *kvStore) get(k string) (string, bool) {
	b := &s.b[fnv1a32(k)%numBuckets]
	b.mu.RLock()
	v, ok := b.m[k]
	b.mu.RUnlock()
	return v, ok
}

func (s *kvStore) put(k, v string) {
	b := &s.b[fnv1a32(k)%numBuckets]
	b.mu.Lock()
	b.m[k] = v
	b.mu.Unlock()
}

func (s *kvStore) digest() (int, uint64) {
	cnt := 0
	var x uint64 = 0
	for i := range s.b {
		b := &s.b[i]
		b.mu.RLock()
		for k, v := range b.m {
			cnt++
			x ^= fnv1a64(k + "=" + v)
		}
		b.mu.RUnlock()
	}
	return cnt, x
}

func writeReady(path string) {
	if path != "" {
		_ = os.WriteFile(path, []byte("READY\n"), 0644)
	}
}

func runShard(port int, readyFile string) {
	store := newKVStore()
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "shard listen: %v\n", err)
		os.Exit(1)
	}
	writeReady(readyFile)
	quitCh := make(chan struct{})
	go func() {
		<-quitCh
		_ = ln.Close()
		os.Exit(0)
	}()

	for {
		conn, err := ln.Accept()
		if err != nil {
			return
		}
		if tc, ok := conn.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		go func(c net.Conn) {
			defer c.Close()
			rd := bufio.NewReaderSize(c, 32768)
			var wmu sync.Mutex
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				line = strings.TrimRight(line, "\r\n")
				if len(line) == 0 {
					continue
				}
				op := line[0]
				var resp string
				switch op {
				case 'G':
					// G <req_id> <key>
					sp1 := strings.IndexByte(line[2:], ' ')
					if sp1 < 0 {
						continue
					}
					rid := line[2 : 2+sp1]
					key := line[2+sp1+1:]
					if val, ok := store.get(key); ok {
						resp = "V " + rid + " " + val + "\n"
					} else {
						resp = "N " + rid + "\n"
					}
				case 'P':
					// P <req_id> <key> <val>
					rest := line[2:]
					sp1 := strings.IndexByte(rest, ' ')
					if sp1 < 0 {
						continue
					}
					rid := rest[:sp1]
					rest2 := rest[sp1+1:]
					sp2 := strings.IndexByte(rest2, ' ')
					if sp2 < 0 {
						continue
					}
					key := rest2[:sp2]
					val := rest2[sp2+1:]
					store.put(key, val)
					resp = "O " + rid + "\n"
				case 'D':
					rid := line[2:]
					cnt, h := store.digest()
					resp = fmt.Sprintf("R %s %d %014x\n", rid, cnt, h)
				case 'Q':
					rid := line[2:]
					wmu.Lock()
					_, _ = c.Write([]byte("B " + rid + "\n"))
					wmu.Unlock()
					close(quitCh)
					return
				}
				wmu.Lock()
				_, werr := c.Write([]byte(resp))
				wmu.Unlock()
				if werr != nil {
					return
				}
			}
		}(conn)
	}
}

// Multiplexed persistent RPC client to one shard (pool of N connections)
type rpcConn struct {
	c       net.Conn
	wmu     sync.Mutex
	pmu     sync.Mutex
	pending map[uint64]chan string
}

type shardPool struct {
	conns []*rpcConn
	rr    atomic.Uint64
	seq   atomic.Uint64
}

func dialShardPool(port int, n int) *shardPool {
	p := &shardPool{conns: make([]*rpcConn, n)}
	for i := 0; i < n; i++ {
		c, err := net.Dial("tcp", fmt.Sprintf("127.0.0.1:%d", port))
		if err != nil {
			fmt.Fprintf(os.Stderr, "dial shard %d: %v\n", port, err)
			os.Exit(1)
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		rc := &rpcConn{c: c, pending: make(map[uint64]chan string, 128)}
		p.conns[i] = rc
		go func(rc *rpcConn) {
			rd := bufio.NewReaderSize(rc.c, 32768)
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				line = strings.TrimRight(line, "\r\n")
				if len(line) < 3 {
					continue
				}
				rest := line[2:]
				var ridStr string
				if sp := strings.IndexByte(rest, ' '); sp >= 0 {
					ridStr = rest[:sp]
				} else {
					ridStr = rest
				}
				rid, _ := strconv.ParseUint(ridStr, 10, 64)
				rc.pmu.Lock()
				ch, ok := rc.pending[rid]
				if ok {
					delete(rc.pending, rid)
				}
				rc.pmu.Unlock()
				if ok {
					ch <- line
				}
			}
		}(rc)
	}
	return p
}

func (p *shardPool) call(build func(rid uint64) string) string {
	rid := p.seq.Add(1)
	rc := p.conns[p.rr.Add(1)%uint64(len(p.conns))]
	ch := make(chan string, 1)
	rc.pmu.Lock()
	rc.pending[rid] = ch
	rc.pmu.Unlock()
	msg := build(rid)
	rc.wmu.Lock()
	_, _ = rc.c.Write([]byte(msg))
	rc.wmu.Unlock()
	return <-ch
}

func runCoord(port int, workers int, readyFile string, shardPorts [3]int) {
	pools := [3]*shardPool{
		dialShardPool(shardPorts[0], workers),
		dialShardPool(shardPorts[1], workers),
		dialShardPool(shardPorts[2], workers),
	}
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "coord listen: %v\n", err)
		os.Exit(1)
	}
	writeReady(readyFile)

	for {
		conn, err := ln.Accept()
		if err != nil {
			return
		}
		if tc, ok := conn.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		go handleClient(conn, pools, ln)
	}
}

func handleClient(c net.Conn, pools [3]*shardPool, ln net.Listener) {
	defer c.Close()
	rd := bufio.NewReaderSize(c, 8192)
	for {
		reqLine, err := rd.ReadString('\n')
		if err != nil {
			return
		}
		reqLine = strings.TrimRight(reqLine, "\r\n")
		parts := strings.SplitN(reqLine, " ", 3)
		if len(parts) < 2 {
			return
		}
		method, path := parts[0], parts[1]
		clen := 0
		for {
			hline, err := rd.ReadString('\n')
			if err != nil {
				return
			}
			if hline == "\r\n" || hline == "\n" {
				break
			}
			if len(hline) > 15 && strings.EqualFold(hline[:15], "Content-Length:") {
				clen, _ = strconv.Atoi(strings.TrimSpace(hline[15:]))
			}
		}
		var body string
		if clen > 0 {
			buf := make([]byte, clen)
			if _, err := io.ReadFull(rd, buf); err != nil {
				return
			}
			body = string(buf)
		}

		if method == "GET" && strings.HasPrefix(path, "/kv/") {
			key := path[4:]
			sh := fnv1a32(key) % 3
			resp := pools[sh].call(func(rid uint64) string {
				return "G " + strconv.FormatUint(rid, 10) + " " + key + "\n"
			})
			if len(resp) > 0 && resp[0] == 'V' {
				// V <rid> <val>
				sp1 := strings.IndexByte(resp[2:], ' ')
				val := resp[2+sp1+1:]
				out := "HTTP/1.1 200 OK\r\nContent-Length: " + strconv.Itoa(len(val)) + "\r\nConnection: keep-alive\r\n\r\n" + val
				if _, err := c.Write([]byte(out)); err != nil {
					return
				}
			} else {
				if _, err := c.Write([]byte("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n")); err != nil {
					return
				}
			}
		} else if method == "PUT" && strings.HasPrefix(path, "/kv/") {
			key := path[4:]
			h := fnv1a32(key)
			p0 := h % 3
			p1 := (p0 + 1) % 3
			ch := make(chan string, 1)
			go func() {
				ch <- pools[p1].call(func(rid uint64) string {
					return "P " + strconv.FormatUint(rid, 10) + " " + key + " " + body + "\n"
				})
			}()
			_ = pools[p0].call(func(rid uint64) string {
				return "P " + strconv.FormatUint(rid, 10) + " " + key + " " + body + "\n"
			})
			<-ch
			if _, err := c.Write([]byte("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nOK")); err != nil {
				return
			}
		} else if method == "GET" && path == "/digest" {
			var ds [3]string
			for i := 0; i < 3; i++ {
				r := pools[i].call(func(rid uint64) string {
					return "D " + strconv.FormatUint(rid, 10) + "\n"
				})
				// R <rid> <cnt> <hex>
				f := strings.Fields(r)
				if len(f) >= 4 {
					ds[i] = f[2] + ":" + f[3]
				}
			}
			dbody := ds[0] + "," + ds[1] + "," + ds[2]
			out := "HTTP/1.1 200 OK\r\nContent-Length: " + strconv.Itoa(len(dbody)) + "\r\nConnection: close\r\n\r\n" + dbody
			_, _ = c.Write([]byte(out))
			return
		} else if method == "POST" && path == "/shutdown" {
			for i := 0; i < 3; i++ {
				_ = pools[i].call(func(rid uint64) string {
					return "Q " + strconv.FormatUint(rid, 10) + "\n"
				})
			}
			_, _ = c.Write([]byte("HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE"))
			_ = ln.Close()
			os.Exit(0)
		} else {
			_, _ = c.Write([]byte("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n"))
		}
	}
}

func main() {
	if len(os.Args) < 5 {
		fmt.Fprintf(os.Stderr, "usage: kv_cluster shard <port> <workers> <ready> | coord <port> <workers> <ready> <s0> <s1> <s2>\n")
		os.Exit(2)
	}
	role := os.Args[1]
	port, _ := strconv.Atoi(os.Args[2])
	workers, _ := strconv.Atoi(os.Args[3])
	ready := os.Args[4]
	if role == "shard" {
		runShard(port, ready)
	} else if role == "coord" {
		s0, _ := strconv.Atoi(os.Args[5])
		s1, _ := strconv.Atoi(os.Args[6])
		s2, _ := strconv.Atoi(os.Args[7])
		runCoord(port, workers, ready, [3]int{s0, s1, s2})
	}
}
