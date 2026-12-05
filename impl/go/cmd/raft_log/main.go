package main

import (
	"bufio"
	"fmt"
	"hash/crc32"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
)

func fnv1a64Update(h uint64, s string) uint64 {
	for i := 0; i < len(s); i++ {
		h ^= uint64(s[i])
		h = (h * 16777619) & 0xFFFFFFFF
	}
	return h
}

const fnvInit uint64 = 2166136261

func writeReady(path string) {
	if path != "" {
		_ = os.WriteFile(path, []byte("READY\n"), 0644)
	}
}

type walEntry struct {
	index uint64
	crc   uint32
	op    string
}

func runFollower(port int, readyFile string) {
	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "follower listen: %v\n", err)
		os.Exit(1)
	}
	writeReady(readyFile)

	var wal []walEntry
	var lastIdx uint64 = 0
	var appliedIdx uint64 = 0
	var stateHash uint64 = fnvInit

	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		rd := bufio.NewReaderSize(c, 65536)
		for {
			line, err := rd.ReadString('\n')
			if err != nil {
				c.Close()
				break
			}
			line = strings.TrimRight(line, "\r\n")
			if strings.HasPrefix(line, "AE ") {
				// AE <term> <index> <prev_index> <commit_index> <op_payload>
				parts := strings.SplitN(line[3:], " ", 5)
				if len(parts) < 5 {
					continue
				}
				term := parts[0]
				idx, _ := strconv.ParseUint(parts[1], 10, 64)
				prevIdx, _ := strconv.ParseUint(parts[2], 10, 64)
				commitIdx, _ := strconv.ParseUint(parts[3], 10, 64)
				op := parts[4]
				if prevIdx != lastIdx {
					_, _ = c.Write([]byte(fmt.Sprintf("NACK %s %d\n", term, lastIdx)))
					continue
				}
				crc := crc32.ChecksumIEEE([]byte(parts[1] + ":" + op))
				wal = append(wal, walEntry{index: idx, crc: crc, op: op})
				lastIdx = idx
				for appliedIdx < commitIdx && appliedIdx < lastIdx {
					appliedIdx++
					stateHash = fnv1a64Update(stateHash, wal[appliedIdx-1].op)
				}
				_, _ = c.Write([]byte(fmt.Sprintf("ACK %s %d %08x\n", term, idx, crc)))
			} else if strings.HasPrefix(line, "SYNC ") {
				commitIdx, _ := strconv.ParseUint(line[5:], 10, 64)
				for appliedIdx < commitIdx && appliedIdx < lastIdx {
					appliedIdx++
					stateHash = fnv1a64Update(stateHash, wal[appliedIdx-1].op)
				}
				_, _ = c.Write([]byte(fmt.Sprintf("STATE %d %d %014x\n", lastIdx, appliedIdx, stateHash)))
			} else if line == "QUIT" {
				_, _ = c.Write([]byte("BYE\n"))
				c.Close()
				os.Exit(0)
			}
		}
	}
}

type waiter struct {
	reqID string
	ch    chan string
}

type leaderState struct {
	mu          sync.Mutex
	lastIdx     uint64
	commitIdx   uint64
	appliedIdx  uint64
	stateHash   uint64
	wal         []walEntry
	matchIdx    [2]uint64
	waiters     map[uint64]waiter
	fSend       [2]chan string
	fConn       [2]net.Conn
}

func (ls *leaderState) onAck(fid int, idx uint64) {
	ls.mu.Lock()
	if idx > ls.matchIdx[fid] {
		ls.matchIdx[fid] = idx
	}
	// 2-of-3 quorum: leader has up to lastIdx, so max(matchIdx[0], matchIdx[1]) is replicated to >= 2 nodes!
	quorum := ls.matchIdx[0]
	if ls.matchIdx[1] > quorum {
		quorum = ls.matchIdx[1]
	}
	if quorum > ls.lastIdx {
		quorum = ls.lastIdx
	}
	var toWake []struct {
		w   waiter
		msg string
	}
	for ls.commitIdx < quorum {
		ls.commitIdx++
		e := ls.wal[ls.commitIdx-1]
		ls.stateHash = fnv1a64Update(ls.stateHash, e.op)
		ls.appliedIdx = ls.commitIdx
		if w, ok := ls.waiters[ls.commitIdx]; ok {
			delete(ls.waiters, ls.commitIdx)
			toWake = append(toWake, struct {
				w   waiter
				msg string
			}{w: w, msg: fmt.Sprintf("COMMIT %s %d %08x\n", w.reqID, e.index, e.crc)})
		}
	}
	ls.mu.Unlock()
	for _, item := range toWake {
		item.w.ch <- item.msg
	}
}

func runLeader(port int, readyFile string, f1Port, f2Port int) {
	ls := &leaderState{
		stateHash: fnvInit,
		waiters:   make(map[uint64]waiter, 256),
		fSend:     [2]chan string{make(chan string, 4096), make(chan string, 4096)},
	}
	fPorts := [2]int{f1Port, f2Port}
	statCh := [2]chan string{make(chan string, 1), make(chan string, 1)}

	for i := 0; i < 2; i++ {
		c, err := net.Dial("tcp", fmt.Sprintf("127.0.0.1:%d", fPorts[i]))
		if err != nil {
			fmt.Fprintf(os.Stderr, "leader dial follower %d: %v\n", fPorts[i], err)
			os.Exit(1)
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		ls.fConn[i] = c
		// Writer goroutine (batches queued AE messages into one write syscall)
		go func(fid int, conn net.Conn, ch chan string) {
			var sb strings.Builder
			for m := range ch {
				sb.Reset()
				sb.WriteString(m)
				n := len(ch)
				if n > 64 {
					n = 64
				}
				for j := 0; j < n; j++ {
					sb.WriteString(<-ch)
				}
				if _, err := conn.Write([]byte(sb.String())); err != nil {
					return
				}
			}
		}(i, c, ls.fSend[i])
		// Reader goroutine
		go func(fid int, conn net.Conn) {
			rd := bufio.NewReaderSize(conn, 65536)
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				line = strings.TrimRight(line, "\r\n")
				if strings.HasPrefix(line, "ACK ") {
					parts := strings.SplitN(line[4:], " ", 3)
					if len(parts) >= 2 {
						idx, _ := strconv.ParseUint(parts[1], 10, 64)
						ls.onAck(fid, idx)
					}
				} else if strings.HasPrefix(line, "STATE ") || line == "BYE" {
					statCh[fid] <- line
				}
			}
		}(i, c)
	}

	ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", port))
	if err != nil {
		fmt.Fprintf(os.Stderr, "leader listen: %v\n", err)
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
			rd := bufio.NewReaderSize(conn, 16384)
			ch := make(chan string, 1)
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				line = strings.TrimRight(line, "\r\n")
				if strings.HasPrefix(line, "PROP ") {
					rest := line[5:]
					sp := strings.IndexByte(rest, ' ')
					if sp < 0 {
						continue
					}
					reqID := rest[:sp]
					op := rest[sp+1:]

					ls.mu.Lock()
					prev := ls.lastIdx
					idx := prev + 1
					ls.lastIdx = idx
					crc := crc32.ChecksumIEEE([]byte(strconv.FormatUint(idx, 10) + ":" + op))
					ls.wal = append(ls.wal, walEntry{index: idx, crc: crc, op: op})
					ls.waiters[idx] = waiter{reqID: reqID, ch: ch}
					ae := fmt.Sprintf("AE 1 %d %d %d %s\n", idx, prev, ls.commitIdx, op)
					ls.fSend[0] <- ae
					ls.fSend[1] <- ae
					ls.mu.Unlock()

					resp := <-ch
					if _, err := conn.Write([]byte(resp)); err != nil {
						return
					}
				} else if line == "STAT" {
					ls.mu.Lock()
					ci := ls.commitIdx
					sh := ls.stateHash
					ls.mu.Unlock()
					syncCmd := fmt.Sprintf("SYNC %d\n", ci)
					ls.fSend[0] <- syncCmd
					ls.fSend[1] <- syncCmd
					s0 := <-statCh[0]
					s1 := <-statCh[1]
					out := fmt.Sprintf("STATE %d %014x f1=[%s] f2=[%s]\n", ci, sh, s0, s1)
					_, _ = conn.Write([]byte(out))
				} else if line == "QUIT" {
					ls.fSend[0] <- "QUIT\n"
					ls.fSend[1] <- "QUIT\n"
					<-statCh[0]
					<-statCh[1]
					_, _ = conn.Write([]byte("BYE\n"))
					os.Exit(0)
				}
			}
		}(c)
	}
}

func main() {
	if len(os.Args) < 5 {
		fmt.Fprintf(os.Stderr, "usage: raft_log follower <port> <workers> <ready> | leader <port> <workers> <ready> <f1> <f2>\n")
		os.Exit(2)
	}
	role := os.Args[1]
	port, _ := strconv.Atoi(os.Args[2])
	ready := os.Args[4]
	if role == "follower" {
		runFollower(port, ready)
	} else if role == "leader" {
		f1, _ := strconv.Atoi(os.Args[5])
		f2, _ := strconv.Atoi(os.Args[6])
		runLeader(port, ready, f1, f2)
	}
}
