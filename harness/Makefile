CC ?= cc
CFLAGS = -O2 -Wall -Wextra -pthread

TARGETS = bench_kv bench_pubsub bench_raft bench_gateway rss_wrap cpu_burner

all: $(TARGETS)

rss_wrap: rss_wrap.c
	$(CC) -O2 -Wall -Wextra -o $@ $<

cpu_burner: cpu_burner.c
	$(CC) -O2 -Wall -Wextra -o $@ $<

bench_kv: bench_kv.c bench_common.h
	$(CC) $(CFLAGS) -o $@ $<

bench_pubsub: bench_pubsub.c bench_common.h
	$(CC) $(CFLAGS) -o $@ $<

bench_raft: bench_raft.c bench_common.h
	$(CC) $(CFLAGS) -o $@ $<

bench_gateway: bench_gateway.c bench_common.h
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -f $(TARGETS)

.PHONY: all clean
