#ifndef BENCH_COMMON_H
#define BENCH_COMMON_H

#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

static inline uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static inline uint64_t now_us(void) {
    return now_ns() / 1000ULL;
}

static inline uint64_t fnv1a_64_init(void) {
    return 14695981039346656037ULL;
}

static inline uint64_t fnv1a_64_update(uint64_t h, const void *data, size_t len) {
    const uint8_t *p = (const uint8_t *)data;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint64_t)p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

static inline uint64_t fnv1a_64(const void *data, size_t len) {
    return fnv1a_64_update(fnv1a_64_init(), data, len);
}

static inline uint32_t fnv1a_32(const void *data, size_t len) {
    uint32_t h = 2166136261U;
    const uint8_t *p = (const uint8_t *)data;
    for (size_t i = 0; i < len; i++) {
        h ^= (uint32_t)p[i];
        h *= 16777619U;
    }
    return h;
}

static uint32_t g_crc32_tab[256];
static int g_crc32_ready = 0;

static void crc32_init_table(void) {
    if (g_crc32_ready) return;
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int j = 0; j < 8; j++) {
            c = (c & 1) ? (0xEDB88320U ^ (c >> 1)) : (c >> 1);
        }
        g_crc32_tab[i] = c;
    }
    g_crc32_ready = 1;
}

static inline uint32_t crc32_ieee(const void *data, size_t len) {
    const uint8_t *p = (const uint8_t *)data;
    uint32_t c = 0xFFFFFFFFU;
    for (size_t i = 0; i < len; i++) {
        c = g_crc32_tab[(c ^ p[i]) & 0xFFU] ^ (c >> 8);
    }
    return c ^ 0xFFFFFFFFU;
}

static inline uint64_t xorshift64(uint64_t *s) {
    uint64_t x = *s;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *s = x;
    return x;
}

/* Deterministic work hash identical across Elixir / Go / Pion / C (32-bit state, intermediate < 2^53 so BEAM/beamc stays unboxed small-int) */
static inline uint64_t compute_work_digest(uint64_t seed, uint64_t iters) {
    uint64_t h = (seed ^ 0x9E3779B9ULL) & 0xFFFFFFFFULL;
    for (uint64_t i = 0; i < iters; i++) {
        uint64_t t = (h * 1664525ULL + 1013904223ULL) & 0xFFFFFFFFULL;
        h = (t ^ (h >> 13) ^ (i & 0xFFFFFFFFULL)) & 0xFFFFFFFFULL;
    }
    return h;
}

static int tcp_connect_blocking(const char *host, int port, int timeout_sec) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    int yes = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes));
    if (timeout_sec > 0) {
        struct timeval tv;
        tv.tv_sec = timeout_sec;
        tv.tv_usec = 0;
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
    }
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
        close(fd);
        return -1;
    }
    while (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        if (errno == EINTR) continue;
        close(fd);
        return -1;
    }
    return fd;
}

static int tcp_connect_nb(const char *host, int port) {
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    int yes = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
        close(fd);
        return -1;
    }
    int rc = connect(fd, (struct sockaddr *)&addr, sizeof(addr));
    if (rc < 0 && errno != EINPROGRESS) {
        close(fd);
        return -1;
    }
    return fd;
}

static int send_all(int fd, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(fd, p + sent, len - sent, MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        sent += (size_t)n;
    }
    return 0;
}

static int cmp_u32(const void *a, const void *b) {
    uint32_t va = *(const uint32_t *)a;
    uint32_t vb = *(const uint32_t *)b;
    return (va > vb) - (va < vb);
}

typedef struct {
    double p50_us;
    double p95_us;
    double p99_us;
    double p999_us;
    double max_us;
    double avg_us;
} LatStats;

static LatStats compute_lat_stats(uint32_t *arr, size_t n) {
    LatStats s;
    memset(&s, 0, sizeof(s));
    if (n == 0) return s;
    qsort(arr, n, sizeof(uint32_t), cmp_u32);
    uint64_t sum = 0;
    for (size_t i = 0; i < n; i++) sum += arr[i];
    s.avg_us = (double)sum / (double)n;
    s.p50_us = (double)arr[(size_t)((n - 1) * 0.50)];
    s.p95_us = (double)arr[(size_t)((n - 1) * 0.95)];
    s.p99_us = (double)arr[(size_t)((n - 1) * 0.99)];
    s.p999_us = (double)arr[(size_t)((n - 1) * 0.999)];
    s.max_us = (double)arr[n - 1];
    return s;
}

#endif
