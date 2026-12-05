package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
)

func fnv1a32(s string) uint32 {
	var h uint32 = 2166136261
	for i := 0; i < len(s); i++ {
		h ^= uint32(s[i])
		h *= 16777619
	}
	return h
}

func computeWorkDigest(seed, iters uint64) uint64 {
	h := (seed ^ 0x9E3779B9) & 0xFFFFFFFF
	for i := uint64(0); i < iters; i++ {
		t := (h*1664525 + 1013904223) & 0xFFFFFFFF
		h = (t ^ (h >> 13) ^ (i & 0xFFFFFFFF)) & 0xFFFFFFFF
	}
	return h
}

func writeReady(path string) {
	if path != "" {
		_ = os.WriteFile(path, []byte("READY\n"), 0644)
	}
}

func runAuth(port int, readyFile string) {
	type bucket struct {
		mu sync.Mutex
		m  map[string]uint64
	}
	var buckets [32]bucket
	for i := range buckets {
		buckets[i].m = make(map[string]uint64, 32)
	}
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "auth listen: %v\n", err)
		os.Exit(1)
	}
	writeReady(readyFile)
	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		go func(conn net.Conn) {
			defer conn.Close()
			rd := bufio.NewReaderSize(conn, 32768)
			var wmu sync.Mutex
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				line = strings.TrimRight(line, "\r\n")
				if strings.HasPrefix(line, "AUTH ") {
					parts := strings.SplitN(line[5:], " ", 3)
					if len(parts) < 3 {
						continue
					}
					rid, user, tok := parts[0], parts[1], parts[2]
					b := &buckets[fnv1a32(user)%32]
					b.mu.Lock()
					cnt := b.m[user] + 1
					b.m[user] = cnt
					b.mu.Unlock()
					sig := fnv1a32(user + ":" + tok + ":secret")
					resp := fmt.Sprintf("AOK %s %d %08x\n", rid, cnt, sig)
					wmu.Lock()
					_, werr := conn.Write([]byte(resp))
					wmu.Unlock()
					if werr != nil {
						return
					}
				} else if strings.HasPrefix(line, "QUIT ") {
					rid := line[5:]
					wmu.Lock()
					_, _ = conn.Write([]byte("BYE " + rid + "\n"))
					wmu.Unlock()
					os.Exit(0)
				}
			}
		}(c)
	}
}

func runBackend(port int, readyFile string) {
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "backend listen: %v\n", err)
		os.Exit(1)
	}
	writeReady(readyFile)
	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		go func(conn net.Conn) {
			defer conn.Close()
			rd := bufio.NewReaderSize(conn, 32768)
			var wmu sync.Mutex
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				line = strings.TrimRight(line, "\r\n")
				if strings.HasPrefix(line, "WORK ") {
					// WORK <rid> <kind> <seed> <iters>
					parts := strings.SplitN(line[5:], " ", 4)
					if len(parts) < 4 {
						continue
					}
					rid := parts[0]
					seed, _ := strconv.ParseUint(parts[2], 10, 64)
					iters, _ := strconv.ParseUint(parts[3], 10, 64)
					// Spawn per-request goroutine so heavy requests do not HoL-block fast ones on the same multiplexed TCP conn!
					go func(rid string, seed, iters uint64) {
						d := computeWorkDigest(seed, iters)
						resp := fmt.Sprintf("WOK %s %d\n", rid, d)
						wmu.Lock()
						_, _ = conn.Write([]byte(resp))
						wmu.Unlock()
					}(rid, seed, iters)
				} else if strings.HasPrefix(line, "QUIT ") {
					rid := line[5:]
					wmu.Lock()
					_, _ = conn.Write([]byte("BYE " + rid + "\n"))
					wmu.Unlock()
					os.Exit(0)
				}
			}
		}(c)
	}
}

type rpcConn struct {
	c       net.Conn
	wmu     sync.Mutex
	pmu     sync.Mutex
	pending map[uint64]chan string
}

type rpcPool struct {
	conns []*rpcConn
	rr    atomic.Uint64
	seq   atomic.Uint64
}

func dialPool(port int, n int) *rpcPool {
	p := &rpcPool{conns: make([]*rpcConn, n)}
	for i := 0; i < n; i++ {
		c, err := net.Dial("tcp", fmt.Sprintf("127.0.0.1:%d", port))
		if err != nil {
			fmt.Fprintf(os.Stderr, "dial %d: %v\n", port, err)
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
				sp1 := strings.IndexByte(line, ' ')
				if sp1 < 0 {
					continue
				}
				rest := line[sp1+1:]
				var ridStr string
				if sp2 := strings.IndexByte(rest, ' '); sp2 >= 0 {
					ridStr = rest[:sp2]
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

func (p *rpcPool) call(build func(rid uint64) string) string {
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

type queryReq struct {
	User  string `json:"user"`
	Token string `json:"token"`
	Kind  string `json:"kind"`
	Seed  uint64 `json:"seed"`
	Iters uint64 `json:"iters"`
}

func runGateway(port int, workers int, readyFile string, authPort, b0Port, b1Port int) {
	authPool := dialPool(authPort, workers)
	bPools := [2]*rpcPool{dialPool(b0Port, workers), dialPool(b1Port, workers)}

	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "gateway listen: %v\n", err)
		os.Exit(1)
	}
	writeReady(readyFile)

	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		go func(conn net.Conn) {
			defer conn.Close()
			rd := bufio.NewReaderSize(conn, 8192)
			for {
				reqLine, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				parts := strings.SplitN(strings.TrimRight(reqLine, "\r\n"), " ", 3)
				if len(parts) < 2 {
					return
				}
				method, path := parts[0], parts[1]
				clen := 0
				for {
					hl, err := rd.ReadString('\n')
					if err != nil {
						return
					}
					if hl == "\r\n" || hl == "\n" {
						break
					}
					if len(hl) > 15 && strings.EqualFold(hl[:15], "Content-Length:") {
						clen, _ = strconv.Atoi(strings.TrimSpace(hl[15:]))
					}
				}
				var body []byte
				if clen > 0 {
					body = make([]byte, clen)
					if _, err := io.ReadFull(rd, body); err != nil {
						return
					}
				}
				if method == "POST" && path == "/shutdown" {
					_ = authPool.call(func(rid uint64) string { return fmt.Sprintf("QUIT %d\n", rid) })
					_ = bPools[0].call(func(rid uint64) string { return fmt.Sprintf("QUIT %d\n", rid) })
					_ = bPools[1].call(func(rid uint64) string { return fmt.Sprintf("QUIT %d\n", rid) })
					_, _ = conn.Write([]byte("HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\nBYE"))
					os.Exit(0)
				}
				if method == "POST" && path == "/api/v1/query" {
					var q queryReq
					if err := json.Unmarshal(body, &q); err != nil {
						_, _ = conn.Write([]byte("HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n"))
						continue
					}
					authCh := make(chan string, 1)
					go func() {
						authCh <- authPool.call(func(rid uint64) string {
							return fmt.Sprintf("AUTH %d %s %s\n", rid, q.User, q.Token)
						})
					}()
					bp := bPools[q.Seed%2]
					workResp := bp.call(func(rid uint64) string {
						return fmt.Sprintf("WORK %d %s %d %d\n", rid, q.Kind, q.Seed, q.Iters)
					})
					authResp := <-authCh
					af := strings.Fields(authResp)
					wf := strings.Fields(workResp)
					cnt, sig, digest := "0", "0", "0"
					if len(af) >= 4 {
						cnt, sig = af[2], af[3]
					}
					if len(wf) >= 3 {
						digest = wf[2]
					}
					jbody := fmt.Sprintf("{\"ok\":true,\"count\":%s,\"sig\":\"%s\",\"digest\":%s}", cnt, sig, digest)
					out := fmt.Sprintf("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n%s", len(jbody), jbody)
					if _, err := conn.Write([]byte(out)); err != nil {
						return
					}
				}
			}
		}(c)
	}
}

func main() {
	if len(os.Args) < 5 {
		fmt.Fprintf(os.Stderr, "usage: gateway_mesh auth|backend|gateway <port> <workers> <ready> [...]\n")
		os.Exit(2)
	}
	role := os.Args[1]
	port, _ := strconv.Atoi(os.Args[2])
	workers, _ := strconv.Atoi(os.Args[3])
	ready := os.Args[4]
	switch role {
	case "auth":
		runAuth(port, ready)
	case "backend":
		runBackend(port, ready)
	case "gateway":
		ap, _ := strconv.Atoi(os.Args[5])
		b0, _ := strconv.Atoi(os.Args[6])
		b1, _ := strconv.Atoi(os.Args[7])
		runGateway(port, workers, ready, ap, b0, b1)
	}
}
