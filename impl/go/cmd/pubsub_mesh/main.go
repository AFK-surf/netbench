package main

import (
	"bufio"
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

type subscriber struct {
	ch chan string
}

type broker struct {
	nodeID int
	mu     sync.RWMutex
	topics map[string][]*subscriber
	peers  [2]chan string
}

func newBroker(id int) *broker {
	return &broker{
		nodeID: id,
		topics: make(map[string][]*subscriber, 64),
		peers:  [2]chan string{make(chan string, 16384), make(chan string, 16384)},
	}
}

func (b *broker) subscribe(topic string, s *subscriber) {
	b.mu.Lock()
	b.topics[topic] = append(b.topics[topic], s)
	b.mu.Unlock()
}

func (b *broker) deliverLocal(topic string, msgLine string) {
	b.mu.RLock()
	subs := b.topics[topic]
	for _, s := range subs {
		s.ch <- msgLine
	}
	b.mu.RUnlock()
}

func (b *broker) forwardPeers(fwdLine string) {
	b.peers[0] <- fwdLine
	b.peers[1] <- fwdLine
}

func startPeerSender(port int, ch chan string, readyWg *sync.WaitGroup) {
	var conn net.Conn
	var err error
	for i := 0; i < 200; i++ {
		conn, err = net.Dial("tcp", fmt.Sprintf("127.0.0.1:%d", port))
		if err == nil {
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "peer dial %d: %v\n", port, err)
		os.Exit(1)
	}
	if tc, ok := conn.(*net.TCPConn); ok {
		_ = tc.SetNoDelay(true)
	}
	readyWg.Done()

	var sb strings.Builder
	for line := range ch {
		sb.Reset()
		sb.WriteString(line)
		// Drain immediately available burst into one write syscall (aligned cap: 64 msgs)
		n := len(ch)
		if n > 63 {
			n = 63
		}
		for i := 0; i < n; i++ {
			sb.WriteString(<-ch)
		}
		if _, err := conn.Write([]byte(sb.String())); err != nil {
			return
		}
	}
}

func main() {
	if len(os.Args) < 8 {
		fmt.Fprintf(os.Stderr, "usage: pubsub_mesh <node_id> <client_port> <mesh_port> <workers> <ready_file> <peer1_mesh> <peer2_mesh>\n")
		os.Exit(2)
	}
	nodeID, _ := strconv.Atoi(os.Args[1])
	clientPort, _ := strconv.Atoi(os.Args[2])
	meshPort, _ := strconv.Atoi(os.Args[3])
	readyFile := os.Args[5]
	peer1, _ := strconv.Atoi(os.Args[6])
	peer2, _ := strconv.Atoi(os.Args[7])

	b := newBroker(nodeID)

	meshLn, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", meshPort))
	if err != nil {
		fmt.Fprintf(os.Stderr, "mesh listen: %v\n", err)
		os.Exit(1)
	}
	clientLn, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", clientPort))
	if err != nil {
		fmt.Fprintf(os.Stderr, "client listen: %v\n", err)
		os.Exit(1)
	}

	// Accept incoming mesh links
	go func() {
		for {
			c, err := meshLn.Accept()
			if err != nil {
				return
			}
			if tc, ok := c.(*net.TCPConn); ok {
				_ = tc.SetNoDelay(true)
			}
			go func(conn net.Conn) {
				defer conn.Close()
				rd := bufio.NewReaderSize(conn, 65536)
				for {
					line, err := rd.ReadString('\n')
					if err != nil {
						return
					}
					if strings.HasPrefix(line, "FWD ") {
						rest := line[4:]
						sp := strings.IndexByte(rest, ' ')
						if sp < 0 {
							continue
						}
						topic := rest[:sp]
						b.deliverLocal(topic, "MSG "+rest)
					}
				}
			}(c)
		}
	}()

	var wg sync.WaitGroup
	wg.Add(2)
	go startPeerSender(peer1, b.peers[0], &wg)
	go startPeerSender(peer2, b.peers[1], &wg)
	wg.Wait()

	if readyFile != "" {
		_ = os.WriteFile(readyFile, []byte("READY\n"), 0644)
	}

	for {
		c, err := clientLn.Accept()
		if err != nil {
			return
		}
		if tc, ok := c.(*net.TCPConn); ok {
			_ = tc.SetNoDelay(true)
		}
		go func(conn net.Conn) {
			defer conn.Close()
			rd := bufio.NewReaderSize(conn, 16384)
			var sub *subscriber
			for {
				line, err := rd.ReadString('\n')
				if err != nil {
					return
				}
				if strings.HasPrefix(line, "SUB ") {
					topic := strings.TrimSpace(line[4:])
					if sub == nil {
						sub = &subscriber{ch: make(chan string, 4096)}
						go func(s *subscriber, w net.Conn) {
							var sb strings.Builder
							for m := range s.ch {
								sb.Reset()
								sb.WriteString(m)
								n := len(s.ch)
								if n > 63 {
									n = 63
								}
								for i := 0; i < n; i++ {
									sb.WriteString(<-s.ch)
								}
								if _, err := w.Write([]byte(sb.String())); err != nil {
									return
								}
							}
						}(sub, conn)
					}
					b.subscribe(topic, sub)
					sub.ch <- "SUBOK " + topic + "\n"
				} else if strings.HasPrefix(line, "PUB ") {
					// PUB <topic> <msg_id> <src_node> <ts_us> <payload>\n
					rest := line[4:]
					sp1 := strings.IndexByte(rest, ' ')
					if sp1 < 0 {
						continue
					}
					topic := rest[:sp1]
					rest2 := rest[sp1+1:]
					sp2 := strings.IndexByte(rest2, ' ')
					if sp2 < 0 {
						continue
					}
					msgID := rest2[:sp2]
					b.deliverLocal(topic, "MSG "+rest)
					b.forwardPeers("FWD " + rest)
					if _, err := conn.Write([]byte("PUBOK " + msgID + "\n")); err != nil {
						return
					}
				} else if strings.HasPrefix(line, "QUIT") {
					_, _ = conn.Write([]byte("BYE\n"))
					os.Exit(0)
				}
			}
		}(c)
	}
}
