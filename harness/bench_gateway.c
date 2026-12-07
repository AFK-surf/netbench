#include "bench_common.h"

/*
 * Scenario 4: 4-Node Microservice API Gateway under Mixed Fast/Heavy Load.
 * Usage: bench_gateway <gw_port> [conns=128] [reqs=30000] [warmup=2000] [heavy_pct=5] [heavy_iters=80000] [threads=4]
 *
 * Sends HTTP/1.1 Keep-Alive POST /api/v1/query with JSON body:
 *   {"user":"u042","token":"tok_042","kind":"F","seed":12345,"iters":64}
 * Gateway parses JSON, fans out in parallel to Auth service + Backend[seed%2],
 * and returns JSON:
 *   {"ok":true,"count":123,"sig":"<hex>","digest":<u64>}
 * Separately reports Fast-path (95%) and Heavy-path (5%) latency distributions
 * to expose Head-of-Line blocking & preemptive soft-real-time isolation!
 */

#define BUF_CAP 4096

typedef struct {
    int user_id;
    int is_heavy;
    uint64_t seed;
    uint64_t iters;
    uint64_t expected_digest;
} ReqSpec;

typedef struct {
    int fd;
    int active;
    int is_heavy;
    uint64_t seed;
    uint64_t iters;
    uint64_t expected_digest;
    uint64_t t_start_ns;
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
    int target_reqs;
    int warmup_reqs;
    int heavy_pct;
    uint64_t heavy_iters;
    uint32_t *fast_lat;
    size_t fast_cap;
    size_t fast_cnt;
    uint32_t *heavy_lat;
    size_t heavy_cap;
    size_t heavy_cnt;
    size_t errors;
} WorkerArg;

static pthread_barrier_t g_warmup_barrier;
static volatile uint64_t g_measure_start_ns = 0;

/* Precompute unique per-request seeds and reference digests BEFORE the timed event loop
 * so heavy-request digest calculation never stalls the client epoll loop or distorts latency. */
static ReqSpec *precompute_plan(int tid, int total_reqs, int heavy_pct, uint64_t heavy_iters) {
    ReqSpec *plan = calloc((size_t)(total_reqs > 0 ? total_reqs : 1), sizeof(ReqSpec));
    if (!plan) return NULL;
    uint64_t rng = 0xD1B54A32D192ED03ULL ^ ((uint64_t)tid * 999983ULL + 0x9E3779B97F4A7C15ULL);
    for (int i = 0; i < total_reqs; i++) {
        uint64_t r = xorshift64(&rng);
        int user_id = (int)(r % 256);
        int is_heavy = ((int)((r >> 16) % 100) < heavy_pct);
        uint64_t seed = (r >> 24) & 0x7FFFFFFFULL;
        uint64_t iters = is_heavy ? heavy_iters : 64ULL;
        plan[i].user_id = user_id;
        plan[i].is_heavy = is_heavy;
        plan[i].seed = seed;
        plan[i].iters = iters;
        plan[i].expected_digest = compute_work_digest(seed, iters);
    }
    return plan;
}

static void build_req(Conn *c, const ReqSpec *spec) {
    c->is_heavy = spec->is_heavy;
    c->seed = spec->seed;
    c->iters = spec->iters;
    c->expected_digest = spec->expected_digest;

    char body[256];
    int blen = snprintf(body, sizeof(body),
        "{\"user\":\"u%03d\",\"token\":\"tok_%03d\",\"kind\":\"%c\",\"seed\":%" PRIu64 ",\"iters\":%" PRIu64 "}",
        spec->user_id, spec->user_id, spec->is_heavy ? 'H' : 'F', spec->seed, spec->iters);
    c->wlen = (size_t)snprintf(c->wbuf, sizeof(c->wbuf),
        "POST /api/v1/query HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
        "Content-Length: %d\r\nConnection: keep-alive\r\n\r\n%s",
        blen, body);
    c->woff = 0;
    c->rlen = 0;
    c->t_start_ns = now_ns();
}

static ssize_t parse_http_resp(const char *buf, size_t len, int *status_out, const char **body_out, size_t *blen_out) {
    const char *hdr_end = NULL;
    for (size_t i = 0; i + 3 < len; i++) {
        if (buf[i] == '\r' && buf[i + 1] == '\n' && buf[i + 2] == '\r' && buf[i + 3] == '\n') {
            hdr_end = buf + i;
            break;
        }
    }
    if (!hdr_end) return 0;
    size_t hdr_len = (size_t)(hdr_end - buf) + 4;
    if (len < 12 || memcmp(buf, "HTTP/1.", 7) != 0) return -1;
    int status = atoi(buf + 9);
    size_t clen = 0;
    const char *p = buf;
    while (p < hdr_end) {
        const char *nl = memchr(p, '\n', (size_t)(hdr_end - p));
        size_t l = nl ? (size_t)(nl - p) : (size_t)(hdr_end - p);
        if (l > 15 && strncasecmp(p, "Content-Length:", 15) == 0) {
            clen = (size_t)strtoul(p + 15, NULL, 10);
        }
        if (!nl) break;
        p = nl + 1;
    }
    if (len < hdr_len + clen) return 0;
    *status_out = status;
    *body_out = buf + hdr_len;
    *blen_out = clen;
    return (ssize_t)(hdr_len + clen);
}

static void mod_epoll(int ep, Conn *c, uint32_t events) {
    struct epoll_event ev;
    ev.events = events;
    ev.data.ptr = c;
    epoll_ctl(ep, EPOLL_CTL_MOD, c->fd, &ev);
}

static void *worker_fn(void *arg) {
    WorkerArg *wa = (WorkerArg *)arg;
    int total_plan = wa->warmup_reqs + wa->target_reqs;
    ReqSpec *plan = precompute_plan(wa->tid, total_plan, wa->heavy_pct, wa->heavy_iters);
    if (!plan) {
        wa->errors += (size_t)(wa->target_reqs > 0 ? wa->target_reqs : 1);
        pthread_barrier_wait(&g_warmup_barrier);
        pthread_barrier_wait(&g_warmup_barrier);
        pthread_barrier_wait(&g_warmup_barrier);
        return NULL;
    }
    /* Synchronize after parallel precomputation so all threads connect and warm up together. */
    pthread_barrier_wait(&g_warmup_barrier);

    int ep = epoll_create1(EPOLL_CLOEXEC);
    Conn *conns = calloc((size_t)wa->n_conns, sizeof(Conn));
    for (int i = 0; i < wa->n_conns; i++) {
        int fd = tcp_connect_blocking("127.0.0.1", wa->port, 15);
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

    for (int phase = 0; phase < 2; phase++) {
        int sent = 0, completed = 0;
        int base = (phase == 0) ? 0 : wa->warmup_reqs;
        int target = (phase == 0) ? wa->warmup_reqs : wa->target_reqs;
        if (phase == 1) {
            pthread_barrier_wait(&g_warmup_barrier);
            if (wa->tid == 0) g_measure_start_ns = now_ns();
            pthread_barrier_wait(&g_warmup_barrier);
        }
        for (int i = 0; i < wa->n_conns && sent < target; i++) {
            if (!conns[i].active) continue;
            build_req(&conns[i], &plan[base + sent]);
            sent++;
            mod_epoll(ep, &conns[i], EPOLLIN | EPOLLOUT);
        }
        struct epoll_event evs[128];
        while (completed < target) {
            int n = epoll_wait(ep, evs, 128, 30000);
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
                            int status = 0;
                            const char *body = NULL;
                            size_t blen = 0;
                            ssize_t consumed = parse_http_resp(c->rbuf, c->rlen, &status, &body, &blen);
                            if (consumed < 0) {
                                wa->errors++;
                                c->active = 0;
                                epoll_ctl(ep, EPOLL_CTL_DEL, c->fd, NULL);
                                close(c->fd);
                                completed++;
                                break;
                            }
                            if (consumed > 0) {
                                uint64_t dt_us = (now_ns() - c->t_start_ns) / 1000ULL;
                                /* Verify status == 200 and exact digest in JSON body */
                                const char *dp = strstr(body, "\"digest\":");
                                uint64_t got_digest = dp ? strtoull(dp + 9, NULL, 10) : UINT64_MAX;
                                if (status != 200 || got_digest != c->expected_digest) {
                                    wa->errors++;
                                }
                                if (phase == 1) {
                                    uint32_t v = (uint32_t)(dt_us > UINT32_MAX ? UINT32_MAX : dt_us);
                                    if (c->is_heavy) {
                                        if (wa->heavy_cnt < wa->heavy_cap) wa->heavy_lat[wa->heavy_cnt++] = v;
                                    } else {
                                        if (wa->fast_cnt < wa->fast_cap) wa->fast_lat[wa->fast_cnt++] = v;
                                    }
                                }
                                c->rlen = 0;
                                completed++;
                                if (sent < target) {
                                    build_req(c, &plan[base + sent]);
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
    free(plan);
    close(ep);
    return NULL;
}

static void send_shutdown(int port) {
    int fd = tcp_connect_blocking("127.0.0.1", port, 5);
    if (fd >= 0) {
        const char *req = "POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
        send_all(fd, req, strlen(req));
        char buf[256];
        (void)recv(fd, buf, sizeof(buf), 0);
        close(fd);
    }
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    if (argc < 2) {
        fprintf(stderr, "usage: %s <gw_port> [conns=128] [reqs=30000] [warmup=2000] [heavy_pct=5] [heavy_iters=80000] [threads=4]\n", argv[0]);
        return 2;
    }
    int port = atoi(argv[1]);
    int conns = argc > 2 ? atoi(argv[2]) : 128;
    int reqs = argc > 3 ? atoi(argv[3]) : 30000;
    int warmup = argc > 4 ? atoi(argv[4]) : 2000;
    int heavy_pct = argc > 5 ? atoi(argv[5]) : 5;
    uint64_t heavy_iters = argc > 6 ? strtoull(argv[6], NULL, 10) : 80000ULL;
    int threads = argc > 7 ? atoi(argv[7]) : 4;

    pthread_barrier_init(&g_warmup_barrier, NULL, (unsigned)threads);
    pthread_t *tids = calloc((size_t)threads, sizeof(pthread_t));
    WorkerArg *args = calloc((size_t)threads, sizeof(WorkerArg));

    for (int i = 0; i < threads; i++) {
        args[i].tid = i;
        args[i].port = port;
        args[i].n_conns = conns / threads + (i < (conns % threads) ? 1 : 0);
        args[i].target_reqs = reqs / threads + (i < (reqs % threads) ? 1 : 0);
        args[i].warmup_reqs = warmup / threads + (i < (warmup % threads) ? 1 : 0);
        args[i].heavy_pct = heavy_pct;
        args[i].heavy_iters = heavy_iters;
        args[i].fast_cap = (size_t)args[i].target_reqs + 16;
        args[i].fast_lat = calloc(args[i].fast_cap, sizeof(uint32_t));
        args[i].heavy_cap = (size_t)args[i].target_reqs + 16;
        args[i].heavy_lat = calloc(args[i].heavy_cap, sizeof(uint32_t));
        pthread_create(&tids[i], NULL, worker_fn, &args[i]);
    }
    for (int i = 0; i < threads; i++) pthread_join(tids[i], NULL);
    uint64_t end_ns = now_ns();
    double elapsed_s = (double)(end_ns - g_measure_start_ns) / 1e9;

    size_t fast_n = 0, heavy_n = 0, total_err = 0;
    for (int i = 0; i < threads; i++) {
        fast_n += args[i].fast_cnt;
        heavy_n += args[i].heavy_cnt;
        total_err += args[i].errors;
    }
    uint32_t *all_fast = malloc((fast_n + 1) * sizeof(uint32_t));
    uint32_t *all_heavy = malloc((heavy_n + 1) * sizeof(uint32_t));
    size_t fp = 0, hp = 0;
    for (int i = 0; i < threads; i++) {
        memcpy(all_fast + fp, args[i].fast_lat, args[i].fast_cnt * sizeof(uint32_t));
        fp += args[i].fast_cnt;
        memcpy(all_heavy + hp, args[i].heavy_lat, args[i].heavy_cnt * sizeof(uint32_t));
        hp += args[i].heavy_cnt;
        free(args[i].fast_lat);
        free(args[i].heavy_lat);
    }
    LatStats fst = compute_lat_stats(all_fast, fp);
    LatStats hst = compute_lat_stats(all_heavy, hp);
    free(all_fast);
    free(all_heavy);

    send_shutdown(port);

    size_t total = fast_n + heavy_n;
    double qps = elapsed_s > 0.0 ? (double)total / elapsed_s : 0.0;
    printf("{\"scenario\":\"gateway_mesh\",\"conns\":%d,\"reqs\":%zu,\"fast_reqs\":%zu,\"heavy_reqs\":%zu,"
           "\"errors\":%zu,\"elapsed_s\":%.4f,\"qps\":%.1f,"
           "\"fast_p50_us\":%.1f,\"fast_p95_us\":%.1f,\"fast_p99_us\":%.1f,\"fast_p999_us\":%.1f,\"fast_max_us\":%.1f,"
           "\"heavy_p50_us\":%.1f,\"heavy_p99_us\":%.1f,\"heavy_max_us\":%.1f}\n",
           conns, total, fast_n, heavy_n, total_err, elapsed_s, qps,
           fst.p50_us, fst.p95_us, fst.p99_us, fst.p999_us, fst.max_us,
           hst.p50_us, hst.p99_us, hst.max_us);

    free(tids);
    free(args);
    pthread_barrier_destroy(&g_warmup_barrier);
    return total_err == 0 ? 0 : 1;
}
