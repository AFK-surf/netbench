#include "bench_common.h"

/*
 * Scenario 1: Sharded Quorum KV Cluster load generator (HTTP/1.1 Keep-Alive).
 * Usage: bench_kv <coord_port> [conns=256] [reqs=100000] [warmup=10000] [threads=4]
 *
 * Preloads 1,000 keys (k0000..k0999) with 192-byte ASCII values, then runs
 * `conns` persistent keep-alive connections across `threads` epoll threads,
 * sending 80% GET / 20% PUT (hot/warm skewed distribution) with one in-flight
 * request per connection (closed-loop realistic RPC), then fetches GET /digest
 * and POST /shutdown.
 */

#define NUM_KEYS 1000
#define VAL_LEN 192
#define BUF_CAP 4096

typedef struct {
    int fd;
    int id;
    int active;
    int in_flight;
    int is_put;
    uint64_t t_start_ns;
    uint64_t rng;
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
    uint32_t *lat_us;
    size_t lat_cap;
    size_t lat_cnt;
    size_t get_cnt;
    size_t put_cnt;
    size_t errors;
    uint64_t resp_hash;
    int done_warmup;
} WorkerArg;

static pthread_barrier_t g_warmup_barrier;
static volatile uint64_t g_measure_start_ns = 0;

static void make_val(char *dst, int key_id, uint64_t seq) {
    /* Deterministic 192-byte ASCII value */
    int n = snprintf(dst, VAL_LEN + 1, "v_%04d_%012" PRIu64 "_", key_id, seq);
    for (int i = n; i < VAL_LEN; i++) {
        dst[i] = (char)('a' + ((key_id + i + (int)(seq & 31)) % 26));
    }
    dst[VAL_LEN] = '\0';
}

static void build_req(Conn *c, uint64_t seq) {
    uint64_t r = xorshift64(&c->rng);
    /* 80% hot keys (0..199), 20% warm keys (200..999) */
    int key_id = ((r % 100) < 80) ? (int)((r >> 8) % 200) : (200 + (int)((r >> 8) % (NUM_KEYS - 200)));
    int is_put = ((r >> 24) % 100) < 20;
    c->is_put = is_put;
    if (is_put) {
        char val[VAL_LEN + 1];
        make_val(val, key_id, seq);
        c->wlen = (size_t)snprintf(
            c->wbuf, sizeof(c->wbuf),
            "PUT /kv/k%04d HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n%s",
            key_id, VAL_LEN, val);
    } else {
        c->wlen = (size_t)snprintf(
            c->wbuf, sizeof(c->wbuf),
            "GET /kv/k%04d HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n",
            key_id);
    }
    c->woff = 0;
    c->rlen = 0;
    c->in_flight = 1;
    c->t_start_ns = now_ns();
}

/* Returns >0 = total HTTP response bytes if complete, 0 = incomplete, -1 = error */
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
    int status = 0;
    if (len >= 12 && memcmp(buf, "HTTP/1.", 7) == 0) {
        status = atoi(buf + 9);
    } else {
        return -1;
    }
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
    int ep = epoll_create1(EPOLL_CLOEXEC);
    Conn *conns = calloc((size_t)wa->n_conns, sizeof(Conn));
    for (int i = 0; i < wa->n_conns; i++) {
        int fd = tcp_connect_blocking("127.0.0.1", wa->port, 10);
        if (fd < 0) {
            wa->errors++;
            continue;
        }
        int fl = fcntl(fd, F_GETFL, 0);
        fcntl(fd, F_SETFL, fl | O_NONBLOCK);
        conns[i].fd = fd;
        conns[i].id = wa->tid * 10000 + i;
        conns[i].active = 1;
        conns[i].rng = 0x9E3779B97F4A7C15ULL ^ (uint64_t)(wa->tid * 1315423911ULL + (uint64_t)i * 2654435761ULL + 17ULL);
        struct epoll_event ev;
        ev.events = EPOLLIN | EPOLLOUT;
        ev.data.ptr = &conns[i];
        epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);
    }

    int phase = 0; /* 0 = warmup, 1 = measure */
    int sent = 0;
    int completed = 0;
    int target = wa->warmup_reqs;
    uint64_t seq = (uint64_t)wa->tid * 10000000ULL + 10000ULL;

    for (int phase_idx = 0; phase_idx < 2; phase_idx++) {
        phase = phase_idx;
        sent = 0;
        completed = 0;
        target = (phase == 0) ? wa->warmup_reqs : wa->target_reqs;
        if (phase == 1) {
            pthread_barrier_wait(&g_warmup_barrier);
            if (wa->tid == 0) g_measure_start_ns = now_ns();
            pthread_barrier_wait(&g_warmup_barrier);
        }
        for (int i = 0; i < wa->n_conns && sent < target; i++) {
            if (!conns[i].active) continue;
            build_req(&conns[i], seq++);
            sent++;
            mod_epoll(ep, &conns[i], EPOLLIN | EPOLLOUT);
        }
        struct epoll_event evs[256];
        while (completed < target) {
            int n = epoll_wait(ep, evs, 256, 15000);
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
                        if (c->woff >= c->wlen) {
                            mod_epoll(ep, c, EPOLLIN);
                        }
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
                        ssize_t rn = recv(c->fd, c->rbuf + c->rlen, sizeof(c->rbuf) - c->rlen, 0);
                        if (rn > 0) {
                            c->rlen += (size_t)rn;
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
                                if (status != 200 || (c->is_put && blen != 2) || (!c->is_put && blen != VAL_LEN)) {
                                    wa->errors++;
                                }
                                if (phase == 1) {
                                    if (wa->lat_cnt < wa->lat_cap) {
                                        wa->lat_us[wa->lat_cnt++] = (uint32_t)(dt_us > UINT32_MAX ? UINT32_MAX : dt_us);
                                    }
                                    if (c->is_put) wa->put_cnt++; else wa->get_cnt++;
                                    wa->resp_hash ^= fnv1a_64(body, blen);
                                }
                                c->rlen = 0;
                                c->in_flight = 0;
                                completed++;
                                if (sent < target) {
                                    build_req(c, seq++);
                                    sent++;
                                    /* Try immediate send to avoid extra epoll round-trip */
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

    for (int i = 0; i < wa->n_conns; i++) {
        if (conns[i].active) close(conns[i].fd);
    }
    free(conns);
    close(ep);
    return NULL;
}

static int http_simple(int port, const char *req, char *body_out, size_t body_cap) {
    int fd = tcp_connect_blocking("127.0.0.1", port, 15);
    if (fd < 0) return -1;
    if (send_all(fd, req, strlen(req)) != 0) { close(fd); return -1; }
    char buf[8192];
    size_t rlen = 0;
    int status = -1;
    while (rlen < sizeof(buf)) {
        ssize_t n = recv(fd, buf + rlen, sizeof(buf) - rlen, 0);
        if (n <= 0) break;
        rlen += (size_t)n;
        const char *b = NULL;
        size_t bl = 0;
        ssize_t c = parse_http_resp(buf, rlen, &status, &b, &bl);
        if (c > 0) {
            if (body_out && body_cap > 0) {
                size_t cp = bl < body_cap - 1 ? bl : body_cap - 1;
                memcpy(body_out, b, cp);
                body_out[cp] = '\0';
            }
            close(fd);
            return status;
        }
    }
    close(fd);
    return -1;
}

static int preload_keys(int port) {
    int fd = tcp_connect_blocking("127.0.0.1", port, 15);
    if (fd < 0) return -1;
    char req[BUF_CAP];
    char rbuf[BUF_CAP];
    char val[VAL_LEN + 1];
    for (int k = 0; k < NUM_KEYS; k++) {
        make_val(val, k, (uint64_t)k);
        int n = snprintf(req, sizeof(req),
            "PUT /kv/k%04d HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n%s",
            k, VAL_LEN, val);
        if (send_all(fd, req, (size_t)n) != 0) { close(fd); return -1; }
        size_t rlen = 0;
        for (;;) {
            ssize_t rn = recv(fd, rbuf + rlen, sizeof(rbuf) - rlen, 0);
            if (rn <= 0) { close(fd); return -1; }
            rlen += (size_t)rn;
            int status = 0;
            const char *b = NULL;
            size_t bl = 0;
            ssize_t c = parse_http_resp(rbuf, rlen, &status, &b, &bl);
            if (c < 0 || (c > 0 && status != 200)) { close(fd); return -1; }
            if (c > 0) break;
        }
    }
    close(fd);
    return 0;
}

int main(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    if (argc < 2) {
        fprintf(stderr, "usage: %s <port> [conns=256] [reqs=100000] [warmup=10000] [threads=4]\n", argv[0]);
        return 2;
    }
    int port = atoi(argv[1]);
    int conns = argc > 2 ? atoi(argv[2]) : 256;
    int reqs = argc > 3 ? atoi(argv[3]) : 100000;
    int warmup = argc > 4 ? atoi(argv[4]) : 10000;
    int threads = argc > 5 ? atoi(argv[5]) : 4;

    if (preload_keys(port) != 0) {
        fprintf(stderr, "preload failed\n");
        return 1;
    }

    pthread_barrier_init(&g_warmup_barrier, NULL, (unsigned)threads);
    pthread_t *tids = calloc((size_t)threads, sizeof(pthread_t));
    WorkerArg *args = calloc((size_t)threads, sizeof(WorkerArg));

    for (int i = 0; i < threads; i++) {
        args[i].tid = i;
        args[i].port = port;
        args[i].n_conns = conns / threads + (i < (conns % threads) ? 1 : 0);
        args[i].target_reqs = reqs / threads + (i < (reqs % threads) ? 1 : 0);
        args[i].warmup_reqs = warmup / threads + (i < (warmup % threads) ? 1 : 0);
        args[i].lat_cap = (size_t)args[i].target_reqs + 16;
        args[i].lat_us = calloc(args[i].lat_cap, sizeof(uint32_t));
        pthread_create(&tids[i], NULL, worker_fn, &args[i]);
    }
    for (int i = 0; i < threads; i++) pthread_join(tids[i], NULL);
    uint64_t end_ns = now_ns();
    double elapsed_s = (double)(end_ns - g_measure_start_ns) / 1e9;

    size_t total_lat = 0, total_err = 0, total_get = 0, total_put = 0;
    uint64_t resp_hash = 0;
    for (int i = 0; i < threads; i++) {
        total_lat += args[i].lat_cnt;
        total_err += args[i].errors;
        total_get += args[i].get_cnt;
        total_put += args[i].put_cnt;
        resp_hash ^= args[i].resp_hash;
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

    char digest[512] = "";
    int dstatus = http_simple(port, "GET /digest HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n", digest, sizeof(digest));
    if (dstatus != 200) total_err++;
    http_simple(port, "POST /shutdown HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", NULL, 0);

    double qps = elapsed_s > 0.0 ? (double)total_lat / elapsed_s : 0.0;
    printf("{\"scenario\":\"kv_cluster\",\"conns\":%d,\"reqs\":%zu,\"gets\":%zu,\"puts\":%zu,\"errors\":%zu,"
           "\"elapsed_s\":%.4f,\"qps\":%.1f,\"p50_us\":%.1f,\"p95_us\":%.1f,\"p99_us\":%.1f,"
           "\"p999_us\":%.1f,\"max_us\":%.1f,\"avg_us\":%.1f,\"digest\":\"%s\",\"resp_hash\":\"%016" PRIx64 "\"}\n",
           conns, total_lat, total_get, total_put, total_err, elapsed_s, qps,
           st.p50_us, st.p95_us, st.p99_us, st.p999_us, st.max_us, st.avg_us, digest, resp_hash);

    free(tids);
    free(args);
    pthread_barrier_destroy(&g_warmup_barrier);
    return total_err == 0 ? 0 : 1;
}
