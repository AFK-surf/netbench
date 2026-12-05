#include "bench_common.h"

/*
 * Scenario 2: 3-Node Full-Mesh Pub/Sub Fan-Out Broker load generator.
 * Usage: bench_pubsub <port0> <port1> <port2> [subs_per_node=200] [topics=20] [pubs_per_node=4] [msgs_per_pub=1000]
 *
 * Connects 3 * subs_per_node (default 600) persistent subscriber sockets evenly
 * across the 3 brokers, subscribes each to `t<idx % topics>` (so every topic
 * has 30 subscribers: 10 per broker), waits for all SUBOKs, then runs
 * 3 * pubs_per_node (default 12) concurrent publisher connections sending
 * 128-byte payload messages stamped with CLOCK_MONOTONIC microseconds.
 * Measures exact end-to-end delivery latency (local vs remote-hop) and verifies
 * 100% delivery count + XOR checksum across all 360,000 deliveries!
 */

#define PAYLOAD_LEN 128

typedef struct {
    int fd;
    int node_id;
    int topic_id;
    int sub_ok;
    char rbuf[8192];
    size_t rlen;
} SubConn;

typedef struct {
    int tid;
    int ports[3];
    int n_subs;
    int start_idx;
    int topics;
    size_t expected_msgs;
    size_t recv_msgs;
    size_t local_msgs;
    size_t remote_msgs;
    size_t errors;
    uint64_t xor_check;
    uint32_t *all_lat;
    size_t all_lat_cap;
    size_t all_lat_cnt;
    uint32_t *rem_lat;
    size_t rem_lat_cap;
    size_t rem_lat_cnt;
} SubWorker;

typedef struct {
    int pid;
    int node_id;
    int port;
    int topics;
    int msgs;
    size_t sent;
    size_t errors;
    uint64_t xor_check;
} PubWorker;

static pthread_barrier_t g_subs_ready;
static volatile int g_stop_subs = 0;

static void handle_sub_line(SubWorker *sw, SubConn *c, const char *line, size_t len) {
    if (len >= 5 && memcmp(line, "SUBOK", 5) == 0) {
        c->sub_ok = 1;
        return;
    }
    /* MSG <topic> <msg_id> <src_node> <ts_us> <payload> */
    if (len >= 4 && memcmp(line, "MSG ", 4) == 0) {
        uint64_t recv_us = now_us();
        const char *p = line + 4;
        const char *sp1 = memchr(p, ' ', len - 4);
        if (!sp1) { sw->errors++; return; }
        const char *p2 = sp1 + 1;
        const char *sp2 = memchr(p2, ' ', (size_t)(line + len - p2));
        if (!sp2) { sw->errors++; return; }
        uint64_t msg_id = strtoull(p2, NULL, 10);
        const char *p3 = sp2 + 1;
        const char *sp3 = memchr(p3, ' ', (size_t)(line + len - p3));
        if (!sp3) { sw->errors++; return; }
        int src_node = atoi(p3);
        const char *p4 = sp3 + 1;
        uint64_t send_us = strtoull(p4, NULL, 10);
        uint32_t dt = (recv_us >= send_us) ? (uint32_t)(recv_us - send_us) : 0;

        sw->recv_msgs++;
        sw->xor_check ^= (msg_id * 0x9E3779B97F4A7C15ULL) ^ (uint64_t)c->topic_id;
        if (sw->all_lat_cnt < sw->all_lat_cap) sw->all_lat[sw->all_lat_cnt++] = dt;
        if (src_node == c->node_id) {
            sw->local_msgs++;
        } else {
            sw->remote_msgs++;
            if (sw->rem_lat_cnt < sw->rem_lat_cap) sw->rem_lat[sw->rem_lat_cnt++] = dt;
        }
    }
}

static void *sub_worker_fn(void *arg) {
    SubWorker *sw = (SubWorker *)arg;
    int ep = epoll_create1(EPOLL_CLOEXEC);
    SubConn *conns = calloc((size_t)sw->n_subs, sizeof(SubConn));
    int ready_cnt = 0;

    for (int i = 0; i < sw->n_subs; i++) {
        int gidx = sw->start_idx + i;
        int node_id = gidx % 3;
        int topic_id = (gidx / 3) % sw->topics;
        int fd = tcp_connect_blocking("127.0.0.1", sw->ports[node_id], 10);
        if (fd < 0) { sw->errors++; continue; }
        char subcmd[64];
        int sn = snprintf(subcmd, sizeof(subcmd), "SUB t%d\n", topic_id);
        if (send_all(fd, subcmd, (size_t)sn) != 0) { close(fd); sw->errors++; continue; }
        int fl = fcntl(fd, F_GETFL, 0);
        fcntl(fd, F_SETFL, fl | O_NONBLOCK);
        conns[i].fd = fd;
        conns[i].node_id = node_id;
        conns[i].topic_id = topic_id;
        struct epoll_event ev;
        ev.events = EPOLLIN;
        ev.data.ptr = &conns[i];
        epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);
    }

    struct epoll_event evs[256];
    uint64_t deadline = now_ns() + 20000000000ULL;
    while (ready_cnt < sw->n_subs && now_ns() < deadline) {
        int n = epoll_wait(ep, evs, 256, 200);
        for (int k = 0; k < n; k++) {
            SubConn *c = (SubConn *)evs[k].data.ptr;
            for (;;) {
                ssize_t rn = recv(c->fd, c->rbuf + c->rlen, sizeof(c->rbuf) - c->rlen, 0);
                if (rn > 0) {
                    c->rlen += (size_t)rn;
                    size_t off = 0;
                    for (;;) {
                        char *nl = memchr(c->rbuf + off, '\n', c->rlen - off);
                        if (!nl) break;
                        size_t llen = (size_t)(nl - (c->rbuf + off));
                        int was_ok = c->sub_ok;
                        handle_sub_line(sw, c, c->rbuf + off, llen);
                        if (!was_ok && c->sub_ok) ready_cnt++;
                        off = (size_t)(nl - c->rbuf) + 1;
                    }
                    if (off > 0) {
                        memmove(c->rbuf, c->rbuf + off, c->rlen - off);
                        c->rlen -= off;
                    }
                } else break;
            }
        }
    }

    pthread_barrier_wait(&g_subs_ready);

    uint64_t idle_since = 0;
    while (sw->recv_msgs < sw->expected_msgs) {
        int n = epoll_wait(ep, evs, 256, 200);
        if (n == 0) {
            if (g_stop_subs) {
                if (idle_since == 0) idle_since = now_ns();
                else if (now_ns() - idle_since > 5000000000ULL) break;
            }
            continue;
        }
        idle_since = 0;
        for (int k = 0; k < n; k++) {
            SubConn *c = (SubConn *)evs[k].data.ptr;
            if (evs[k].events & (EPOLLERR | EPOLLHUP)) {
                sw->errors++;
                epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, NULL);
                continue;
            }
            for (;;) {
                ssize_t rn = recv(c->fd, c->rbuf + c->rlen, sizeof(c->rbuf) - c->rlen, 0);
                if (rn > 0) {
                    c->rlen += (size_t)rn;
                    size_t off = 0;
                    for (;;) {
                        char *nl = memchr(c->rbuf + off, '\n', c->rlen - off);
                        if (!nl) break;
                        size_t llen = (size_t)(nl - (c->rbuf + off));
                        handle_sub_line(sw, c, c->rbuf + off, llen);
                        off = (size_t)(nl - c->rbuf) + 1;
                    }
                    if (off > 0) {
                        memmove(c->rbuf, c->rbuf + off, c->rlen - off);
                        c->rlen -= off;
                    }
                } else break;
            }
        }
    }

    for (int i = 0; i < sw->n_subs; i++) {
        if (conns[i].fd > 0) close(conns[i].fd);
    }
    free(conns);
    close(ep);
    return NULL;
}

static void *pub_worker_fn(void *arg) {
    PubWorker *pw = (PubWorker *)arg;
    int fd = tcp_connect_blocking("127.0.0.1", pw->port, 15);
    if (fd < 0) { pw->errors++; return NULL; }
    char payload[PAYLOAD_LEN + 1];
    for (int i = 0; i < PAYLOAD_LEN; i++) payload[i] = (char)('a' + ((pw->pid + i) % 26));
    payload[PAYLOAD_LEN] = '\0';

    char wbuf[512];
    char rbuf[512];
    size_t rlen = 0;
    for (int m = 0; m < pw->msgs; m++) {
        uint64_t msg_id = (uint64_t)(pw->pid + 1) * 1000000ULL + (uint64_t)m;
        int topic_id = (pw->pid + m) % pw->topics;
        uint64_t ts = now_us();
        int wn = snprintf(wbuf, sizeof(wbuf), "PUB t%d %" PRIu64 " %d %" PRIu64 " %s\n",
                          topic_id, msg_id, pw->node_id, ts, payload);
        if (send_all(fd, wbuf, (size_t)wn) != 0) { pw->errors++; break; }
        /* Wait for PUBOK <msg_id>\n */
        int got = 0;
        while (!got) {
            char *nl = memchr(rbuf, '\n', rlen);
            if (nl) {
                size_t llen = (size_t)(nl - rbuf);
                if (llen < 5 || memcmp(rbuf, "PUBOK", 5) != 0) pw->errors++;
                size_t consumed = llen + 1;
                memmove(rbuf, rbuf + consumed, rlen - consumed);
                rlen -= consumed;
                got = 1;
                break;
            }
            ssize_t rn = recv(fd, rbuf + rlen, sizeof(rbuf) - rlen, 0);
            if (rn <= 0) { pw->errors++; break; }
            rlen += (size_t)rn;
        }
        if (!got) break;
        pw->sent++;
        pw->xor_check ^= (msg_id * 0x9E3779B97F4A7C15ULL) ^ (uint64_t)topic_id;
    }
    close(fd);
    return NULL;
}

static void send_quit(int port) {
    int fd = tcp_connect_blocking("127.0.0.1", port, 5);
    if (fd >= 0) {
        send_all(fd, "QUIT\n", 5);
        char b[64];
        (void)recv(fd, b, sizeof(b), 0);
        close(fd);
    }
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    if (argc < 4) {
        fprintf(stderr, "usage: %s <p0> <p1> <p2> [subs_per_node=200] [topics=20] [pubs_per_node=4] [msgs_per_pub=1000]\n", argv[0]);
        return 2;
    }
    int ports[3] = { atoi(argv[1]), atoi(argv[2]), atoi(argv[3]) };
    int subs_per_node = argc > 4 ? atoi(argv[4]) : 200;
    int topics = argc > 5 ? atoi(argv[5]) : 20;
    int pubs_per_node = argc > 6 ? atoi(argv[6]) : 4;
    int msgs_per_pub = argc > 7 ? atoi(argv[7]) : 1000;

    int total_subs = subs_per_node * 3;
    int total_pubs = pubs_per_node * 3;
    int total_published = total_pubs * msgs_per_pub;
    int subs_per_topic = total_subs / topics;
    size_t expected_deliveries = (size_t)total_published * (size_t)subs_per_topic;

    int sub_threads = 3;
    pthread_barrier_init(&g_subs_ready, NULL, (unsigned)(sub_threads + 1));

    SubWorker sw[3];
    pthread_t stids[3];
    /* Pre-calculate exact expected messages per subscriber worker */
    size_t topic_pub_cnt[256] = {0};
    for (int p = 0; p < total_pubs; p++) {
        for (int m = 0; m < msgs_per_pub; m++) {
            topic_pub_cnt[(p + m) % topics]++;
        }
    }
    int base = 0;
    for (int t = 0; t < sub_threads; t++) {
        memset(&sw[t], 0, sizeof(sw[t]));
        sw[t].tid = t;
        for (int j = 0; j < 3; j++) sw[t].ports[j] = ports[j];
        sw[t].n_subs = total_subs / sub_threads + (t < (total_subs % sub_threads) ? 1 : 0);
        sw[t].start_idx = base;
        sw[t].topics = topics;
        size_t exp = 0;
        for (int i = 0; i < sw[t].n_subs; i++) {
            int topic_id = ((base + i) / 3) % topics;
            exp += topic_pub_cnt[topic_id];
        }
        sw[t].expected_msgs = exp;
        sw[t].all_lat_cap = exp + 16;
        sw[t].all_lat = calloc(sw[t].all_lat_cap, sizeof(uint32_t));
        sw[t].rem_lat_cap = exp + 16;
        sw[t].rem_lat = calloc(sw[t].rem_lat_cap, sizeof(uint32_t));
        base += sw[t].n_subs;
        pthread_create(&stids[t], NULL, sub_worker_fn, &sw[t]);
    }

    pthread_barrier_wait(&g_subs_ready);
    uint64_t t0 = now_ns();

    PubWorker *pw = calloc((size_t)total_pubs, sizeof(PubWorker));
    pthread_t *ptids = calloc((size_t)total_pubs, sizeof(pthread_t));
    for (int p = 0; p < total_pubs; p++) {
        pw[p].pid = p;
        pw[p].node_id = p % 3;
        pw[p].port = ports[p % 3];
        pw[p].topics = topics;
        pw[p].msgs = msgs_per_pub;
        pthread_create(&ptids[p], NULL, pub_worker_fn, &pw[p]);
    }
    for (int p = 0; p < total_pubs; p++) pthread_join(ptids[p], NULL);
    g_stop_subs = 1;
    for (int t = 0; t < sub_threads; t++) pthread_join(stids[t], NULL);
    uint64_t t1 = now_ns();
    double elapsed_s = (double)(t1 - t0) / 1e9;

    size_t total_recv = 0, total_local = 0, total_remote = 0, total_err = 0, total_sent = 0;
    uint64_t sub_xor = 0, pub_xor = 0;
    for (int p = 0; p < total_pubs; p++) {
        total_sent += pw[p].sent;
        total_err += pw[p].errors;
        pub_xor ^= pw[p].xor_check;
    }
    for (int t = 0; t < sub_threads; t++) {
        total_recv += sw[t].recv_msgs;
        total_local += sw[t].local_msgs;
        total_remote += sw[t].remote_msgs;
        total_err += sw[t].errors;
        sub_xor ^= sw[t].xor_check;
    }
    /* If subs_per_topic is even, sub_xor == 0; if odd, sub_xor == pub_xor! */
    uint64_t expected_xor = (subs_per_topic % 2 == 0) ? 0ULL : pub_xor;
    if (total_recv != expected_deliveries || sub_xor != expected_xor) total_err++;

    uint32_t *all_lat = malloc(total_recv * sizeof(uint32_t));
    uint32_t *rem_lat = malloc((total_remote + 1) * sizeof(uint32_t));
    size_t ap = 0, rp = 0;
    for (int t = 0; t < sub_threads; t++) {
        memcpy(all_lat + ap, sw[t].all_lat, sw[t].all_lat_cnt * sizeof(uint32_t));
        ap += sw[t].all_lat_cnt;
        memcpy(rem_lat + rp, sw[t].rem_lat, sw[t].rem_lat_cnt * sizeof(uint32_t));
        rp += sw[t].rem_lat_cnt;
        free(sw[t].all_lat);
        free(sw[t].rem_lat);
    }
    LatStats all_st = compute_lat_stats(all_lat, ap);
    LatStats rem_st = compute_lat_stats(rem_lat, rp);
    free(all_lat);
    free(rem_lat);

    for (int i = 0; i < 3; i++) send_quit(ports[i]);

    double deliv_s = elapsed_s > 0.0 ? (double)total_recv / elapsed_s : 0.0;
    double pub_s = elapsed_s > 0.0 ? (double)total_sent / elapsed_s : 0.0;
    printf("{\"scenario\":\"pubsub_mesh\",\"subs\":%d,\"published\":%zu,\"delivered\":%zu,\"expected\":%zu,"
           "\"local\":%zu,\"remote\":%zu,\"errors\":%zu,\"elapsed_s\":%.4f,"
           "\"pub_per_s\":%.1f,\"deliveries_per_s\":%.1f,"
           "\"p50_us\":%.1f,\"p95_us\":%.1f,\"p99_us\":%.1f,\"p999_us\":%.1f,\"max_us\":%.1f,"
           "\"remote_p50_us\":%.1f,\"remote_p99_us\":%.1f,\"xor_ok\":%s}\n",
           total_subs, total_sent, total_recv, expected_deliveries,
           total_local, total_remote, total_err, elapsed_s,
           pub_s, deliv_s,
           all_st.p50_us, all_st.p95_us, all_st.p99_us, all_st.p999_us, all_st.max_us,
           rem_st.p50_us, rem_st.p99_us, (sub_xor == expected_xor ? "true" : "false"));

    free(pw);
    free(ptids);
    pthread_barrier_destroy(&g_subs_ready);
    return total_err == 0 ? 0 : 1;
}
