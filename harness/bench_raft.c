#include "bench_common.h"

/*
 * Scenario 3: 3-Node Raft-Style Quorum Replicated Log load generator.
 * Usage: bench_raft <leader_port> [conns=64] [ops=50000] [warmup=5000] [threads=4]
 *
 * Runs `conns` persistent TCP connections to the Leader proposing 64-byte
 * state-machine commands (`PROP <req_id> <op_payload>\n`).
 * Leader assigns monotonic index, replicates AE to both Followers in parallel,
 * commits on 2/3 majority, and returns `COMMIT <req_id> <index> <crc32_hex>\n`.
 * Verifies every index is unique & contiguous, CRC32 matches IEEE CRC32 of
 * "<index>:<op_payload>", and queries `STAT\n` for final 3-node convergence.
 */

#define OP_LEN 64
#define BUF_CAP 2048

typedef struct {
    int fd;
    int active;
    uint64_t req_id;
    uint64_t t_start_ns;
    char op[OP_LEN + 1];
    char wbuf[BUF_CAP];
    size_t wlen;
    size_t woff;
    char rbuf[BUF_CAP];
    size_t rlen;
} Conn;

typedef struct {
    int tid;
    int port;
    int n_conns;
    int target_ops;
    int warmup_ops;
    uint32_t *lat_us;
    size_t lat_cap;
    size_t lat_cnt;
    size_t errors;
    uint64_t min_idx;
    uint64_t max_idx;
    uint64_t idx_sum;
} WorkerArg;

static pthread_barrier_t g_warmup_barrier;
static volatile uint64_t g_measure_start_ns = 0;

static void build_prop(Conn *c, uint64_t req_id) {
    c->req_id = req_id;
    int n = snprintf(c->op, sizeof(c->op), "cmd_%012" PRIu64 "_", req_id);
    for (int i = n; i < OP_LEN; i++) {
        c->op[i] = (char)('a' + ((req_id + (uint64_t)i) % 26));
    }
    c->op[OP_LEN] = '\0';
    c->wlen = (size_t)snprintf(c->wbuf, sizeof(c->wbuf), "PROP %" PRIu64 " %s\n", req_id, c->op);
    c->woff = 0;
    c->rlen = 0;
    c->t_start_ns = now_ns();
}

static void mod_epoll(int ep, Conn *c, uint32_t events) {
    struct epoll_event ev;
    ev.events = events;
    ev.data.ptr = c;
    epoll_ctl(ep, EPOLL_CTL_MOD, c->fd, &ev);
}

static void *worker_fn(void *arg) {
    WorkerArg *wa = (WorkerArg *)arg;
    wa->min_idx = UINT64_MAX;
    wa->max_idx = 0;
    int ep = epoll_create1(EPOLL_CLOEXEC);
    Conn *conns = calloc((size_t)wa->n_conns, sizeof(Conn));
    for (int i = 0; i < wa->n_conns; i++) {
        int fd = tcp_connect_blocking("127.0.0.1", wa->port, 10);
        if (fd < 0) { wa->errors++; continue; }
        int fl = fcntl(fd, F_GETFL, 0);
        fcntl(fd, F_SETFL, fl | O_NONBLOCK);
        conns[i].fd = fd;
        conns[i].active = 1;
        struct epoll_event ev;
        ev.events = EPOLLIN | EPOLLOUT;
        ev.data.ptr = &conns[i];
        epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);
    }

    uint64_t seq = (uint64_t)(wa->tid + 1) * 10000000ULL;
    for (int phase = 0; phase < 2; phase++) {
        int sent = 0, completed = 0;
        int target = (phase == 0) ? wa->warmup_ops : wa->target_ops;
        if (phase == 1) {
            pthread_barrier_wait(&g_warmup_barrier);
            if (wa->tid == 0) g_measure_start_ns = now_ns();
            pthread_barrier_wait(&g_warmup_barrier);
        }
        for (int i = 0; i < wa->n_conns && sent < target; i++) {
            if (!conns[i].active) continue;
            build_prop(&conns[i], seq++);
            sent++;
            mod_epoll(ep, &conns[i], EPOLLIN | EPOLLOUT);
        }
        struct epoll_event evs[128];
        while (completed < target) {
            int n = epoll_wait(ep, evs, 128, 15000);
            if (n <= 0) {
                wa->errors += (size_t)(target - completed);
                break;
            }
            for (int k = 0; k < n; k++) {
                Conn *c = (Conn *)evs[k].data.ptr;
                uint32_t e = evs[k].events;
                if (e & (EPOLLERR | EPOLLHUP)) {
                    wa->errors++;
                    c->active = 0;
                    epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, NULL);
                    close(c->fd);
                    completed++;
                    continue;
                }
                if ((e & EPOLLOUT) && c->woff < c->wlen) {
                    ssize_t wn = send(c->fd, c->wbuf + c->woff, c->wlen - c->woff, MSG_NOSIGNAL);
                    if (wn > 0) {
                        c->woff += (size_t)wn;
                        if (c->woff >= c->wlen) mod_epoll(ep, c, EPOLLIN);
                    } else if (wn < 0 && errno != EAGAIN && errno != EWOULDBLOCK) {
                        wa->errors++;
                        c->active = 0;
                        epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, NULL);
                        close(c->fd);
                        completed++;
                        continue;
                    }
                }
                if (e & EPOLLIN) {
                    for (;;) {
                        ssize_t rn = recv(c->fd, c->rbuf + c->rlen, sizeof(c->rbuf) - c->rlen - 1, 0);
                        if (rn > 0) {
                            c->rlen += (size_t)rn;
                            c->rbuf[c->rlen] = '\0';
                            char *nl = memchr(c->rbuf, '\n', c->rlen);
                            if (nl) {
                                *nl = '\0';
                                uint64_t dt_us = (now_ns() - c->t_start_ns) / 1000ULL;
                                uint64_t rid = 0, idx = 0;
                                unsigned int got_crc = 0;
                                if (sscanf(c->rbuf, "COMMIT %" SCNu64 " %" SCNu64 " %x", &rid, &idx, &got_crc) != 3 || rid != c->req_id) {
                                    wa->errors++;
                                } else {
                                    char check_buf[128];
                                    int cn = snprintf(check_buf, sizeof(check_buf), "%" PRIu64 ":%s", idx, c->op);
                                    uint32_t exp_crc = crc32_ieee(check_buf, (size_t)cn);
                                    if (exp_crc != got_crc) wa->errors++;
                                    if (phase == 1) {
                                        if (wa->lat_cnt < wa->lat_cap)
                                            wa->lat_us[wa->lat_cnt++] = (uint32_t)(dt_us > UINT32_MAX ? UINT32_MAX : dt_us);
                                        if (idx < wa->min_idx) wa->min_idx = idx;
                                        if (idx > wa->max_idx) wa->max_idx = idx;
                                        wa->idx_sum += idx;
                                    }
                                }
                                c->rlen = 0;
                                completed++;
                                if (sent < target) {
                                    build_prop(c, seq++);
                                    sent++;
                                    ssize_t wn = send(c->fd, c->wbuf, c->wlen, MSG_NOSIGNAL);
                                    if (wn > 0) c->woff = (size_t)wn;
                                    mod_epoll(ep, c, (c->woff < c->wlen) ? (EPOLLIN | EPOLLOUT) : EPOLLIN);
                                }
                                break;
                            }
                        } else if (rn == 0) {
                            wa->errors++;
                            c->active = 0;
                            epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, NULL);
                            close(c->fd);
                            completed++;
                            break;
                        } else {
                            if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                            wa->errors++;
                            c->active = 0;
                            epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, NULL);
                            close(c->fd);
                            completed++;
                            break;
                        }
                    }
                }
            }
        }
    }

    for (int i = 0; i < wa->n_conns; i++) if (conns[i].active) close(conns[i].fd);
    free(conns);
    close(ep);
    return NULL;
}

static int send_cmd_line(int port, const char *cmd, char *resp, size_t cap) {
    int fd = tcp_connect_blocking("127.0.0.1", port, 10);
    if (fd < 0) return -1;
    if (send_all(fd, cmd, strlen(cmd)) != 0) { close(fd); return -1; }
    size_t rlen = 0;
    while (rlen + 1 < cap) {
        ssize_t n = recv(fd, resp + rlen, cap - 1 - rlen, 0);
        if (n <= 0) break;
        rlen += (size_t)n;
        resp[rlen] = '\0';
        char *nl = strchr(resp, '\n');
        if (nl) { *nl = '\0'; close(fd); return 0; }
    }
    close(fd);
    return -1;
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    crc32_init_table();
    if (argc < 2) {
        fprintf(stderr, "usage: %s <leader_port> [conns=64] [ops=50000] [warmup=5000] [threads=4]\n", argv[0]);
        return 2;
    }
    int port = atoi(argv[1]);
    int conns = argc > 2 ? atoi(argv[2]) : 64;
    int ops = argc > 3 ? atoi(argv[3]) : 50000;
    int warmup = argc > 4 ? atoi(argv[4]) : 5000;
    int threads = argc > 5 ? atoi(argv[5]) : 4;

    pthread_barrier_init(&g_warmup_barrier, NULL, (unsigned)threads);
    pthread_t *tids = calloc((size_t)threads, sizeof(pthread_t));
    WorkerArg *args = calloc((size_t)threads, sizeof(WorkerArg));

    for (int i = 0; i < threads; i++) {
        args[i].tid = i;
        args[i].port = port;
        args[i].n_conns = conns / threads + (i < (conns % threads) ? 1 : 0);
        args[i].target_ops = ops / threads + (i < (ops % threads) ? 1 : 0);
        args[i].warmup_ops = warmup / threads + (i < (warmup % threads) ? 1 : 0);
        args[i].lat_cap = (size_t)args[i].target_ops + 16;
        args[i].lat_us = calloc(args[i].lat_cap, sizeof(uint32_t));
        pthread_create(&tids[i], NULL, worker_fn, &args[i]);
    }
    for (int i = 0; i < threads; i++) pthread_join(tids[i], NULL);
    uint64_t end_ns = now_ns();
    double elapsed_s = (double)(end_ns - g_measure_start_ns) / 1e9;

    size_t total_lat = 0, total_err = 0;
    uint64_t min_idx = UINT64_MAX, max_idx = 0, idx_sum = 0;
    for (int i = 0; i < threads; i++) {
        total_lat += args[i].lat_cnt;
        total_err += args[i].errors;
        if (args[i].min_idx < min_idx) min_idx = args[i].min_idx;
        if (args[i].max_idx > max_idx) max_idx = args[i].max_idx;
        idx_sum += args[i].idx_sum;
    }
    uint32_t *all_lat = malloc(total_lat * sizeof(uint32_t));
    size_t pos = 0;
    for (int i = 0; i < threads; i++) {
        memcpy(all_lat + pos, args[i].lat_us, args[i].lat_cnt * sizeof(uint32_t));
        pos += args[i].lat_cnt;
        free(args[i].lat_us);
    }
    LatStats st = compute_lat_stats(all_lat, total_lat);
    free(all_lat);

    /* Verify exact arithmetic progression of committed indexes */
    uint64_t expected_sum = (uint64_t)ops * (min_idx + max_idx) / 2ULL;
    int idx_ok = (total_lat == (size_t)ops && max_idx - min_idx + 1 == (uint64_t)ops && idx_sum == expected_sum);
    if (!idx_ok) total_err++;

    char stat_line[256] = "";
    if (send_cmd_line(port, "STAT\n", stat_line, sizeof(stat_line)) != 0) total_err++;
    char bye[64] = "";
    send_cmd_line(port, "QUIT\n", bye, sizeof(bye));

    double ops_s = elapsed_s > 0.0 ? (double)total_lat / elapsed_s : 0.0;
    printf("{\"scenario\":\"raft_log\",\"conns\":%d,\"ops\":%zu,\"errors\":%zu,\"elapsed_s\":%.4f,"
           "\"ops_per_s\":%.1f,\"p50_us\":%.1f,\"p95_us\":%.1f,\"p99_us\":%.1f,\"p999_us\":%.1f,"
           "\"max_us\":%.1f,\"avg_us\":%.1f,\"min_idx\":%" PRIu64 ",\"max_idx\":%" PRIu64 ","
           "\"idx_contiguous\":%s,\"stat\":\"%s\"}\n",
           conns, total_lat, total_err, elapsed_s, ops_s,
           st.p50_us, st.p95_us, st.p99_us, st.p999_us, st.max_us, st.avg_us,
           min_idx, max_idx, idx_ok ? "true" : "false", stat_line);

    free(tids);
    free(args);
    pthread_barrier_destroy(&g_warmup_barrier);
    return total_err == 0 ? 0 : 1;
}
