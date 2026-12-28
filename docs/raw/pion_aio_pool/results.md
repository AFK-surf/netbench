TOTAL_ROWS=84
HOST=AMD Ryzen 7 7745HX with Radeon Graphics (16 logical CPUs) kernel=Linux-6.12.122+deb13-amd64-x86_64-with-glibc2.41
PIONC=pionc 0.2.1 (amd64_sysv, abi pionc-v0.52, self-hosted) git_rev=49b75114aec9155552b093c830811c117c3ef217 compiler_id=v1:ea81f7df0b122e7e23eb599bab646a16b6ae17d27dff4c4b6079690b4a52fe20:93e53e689eec65c4396f8a4eb31c41ecfb0eb93ab539bc435751db681facb98c qbe_src_id=f48af177fb2c42bde8400112d037528f88f174376f08c9937b6d56b682054964
GO=go version go1.24.4 linux/amd64
GCC=gcc (Debian 14.2.0-19) 14.2.0 | LD=GNU ld (GNU Binutils for Debian) 2.44
AUDIT: errors=0 bad_exit=0 before>=30%=0 after>=30%=2 quiet_both=82/84
GATE_BUSY range: 6.40%..19.90% (med 10.96%)
AFTER_BUSY range: 6.01%..44.20% (med 10.78%)
LOAD1 range: 6.78..13.12 (med 9.65)
AIO_AUDIT: uring_runs=52 epoll_runs=0 pool_runs=20 threads_checked=84/84 meta_sha_checked=True dupes=0 VALIDATED_OK
POOL_BANNER: role=backend backend=fibers io_cores=1 compute_workers=4 check_every=0 mode=pool reason=

=== KERNEL THREAD AUDIT (/proc/<child>/status Threads == /proc/<child>/task count) ===
  16c gateway_mesh     go                      (n=6): auth=6/6/6 backend0=6/6/6 backend1=6/6/6 gateway=5/6/6
  16c gateway_mesh     pion                    (n=6): auth=5/5/5 backend0=5/5/5 backend1=5/5/5 gateway=5/5/5
  16c gateway_mesh     pion_aio                (n=6): auth=4/4/4 backend0=6/6/6 backend1=6/6/6 gateway=5/5/5
  16c gateway_mesh     pion_aio_insched/0      (n=6): auth=3/4/4 backend0=4/4/4 backend1=4/4/4 gateway=5/5/5
  16c gateway_mesh     pion_aio_insched/262144 (n=6): auth=3/4/4 backend0=4/4/4 backend1=4/4/4 gateway=5/5/5
  16c gateway_mesh_hol go                      (n=6): auth=6/6/6 backend0=6/6/6 backend1=5/6/6 gateway=6/6/7
  16c gateway_mesh_hol pion                    (n=6): auth=5/5/5 backend0=5/5/5 backend1=5/5/5 gateway=5/5/5
  16c gateway_mesh_hol pion_aio                (n=6): auth=3/4/4 backend0=6/6/6 backend1=6/6/6 gateway=5/5/5
  16c gateway_mesh_hol pion_aio_insched/0      (n=6): auth=4/4/4 backend0=4/4/4 backend1=4/4/4 gateway=5/5/5
  16c gateway_mesh_hol pion_aio_insched/262144 (n=6): auth=4/4/4 backend0=4/4/4 backend1=4/4/4 gateway=5/5/5
  4c  gateway_mesh     pion                    (n=4): auth=5/5/5 backend0=5/5/5 backend1=5/5/5 gateway=5/5/5
  4c  gateway_mesh     pion_aio                (n=4): auth=4/4/4 backend0=6/6/6 backend1=6/6/6 gateway=5/5/5
  4c  gateway_mesh     pion_aio_insched/262144 (n=4): auth=4/4/4 backend0=4/4/4 backend1=4/4/4 gateway=5/5/5
  4c  gateway_mesh_hol pion                    (n=4): auth=5/5/5 backend0=5/5/5 backend1=5/5/5 gateway=5/5/5
  4c  gateway_mesh_hol pion_aio                (n=4): auth=4/4/4 backend0=6/6/6 backend1=6/6/6 gateway=5/5/5
  4c  gateway_mesh_hol pion_aio_insched/262144 (n=4): auth=4/4/4 backend0=4/4/4 backend1=4/4/4 gateway=5/5/5

=== BINARY SIZES (decimal KB / MB) ===
  go/gateway_mesh       : built=3,850,691 B (3850.69 KB) stripped=2,543,908 B (2543.91 KB)
  go/kv_cluster         : built=3,314,452 B (3314.45 KB) stripped=2,183,460 B (2183.46 KB)
  pion/gateway_mesh     : built=94,328 B (94.33 KB) stripped=78,920 B (78.92 KB)
  pion/kv_cluster       : built=71,248 B (71.25 KB) stripped=59,616 B (59.62 KB)
  pion_aio/gateway_mesh : built=257,744 B (257.74 KB) stripped=221,952 B (221.95 KB)
  pion_aio/kv_cluster   : built=222,576 B (222.58 KB) stripped=192,384 B (192.38 KB)

NOTE: beamc 16c rows for ['gateway_mesh', 'gateway_mesh_hol', 'kv_cluster'] reused from docs/raw/pion_aio_9728de5/final_bench.jsonl (same host CPU model, NOT part of TOTAL_ROWS=84).

================ TOPOLOGY 16c ================

--- 16c / gateway_mesh (ALL RUNS) ---
variant                  |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                     |  6 |  156960.1 [137823.0..190427.8] |   +0.0% |  +34.5% |   0.56 |   1.85 |   4.49 |   9.25 |   0.84 |   5.10 |  1.667 |   34724 |    6.99
pion_aio                 |  6 |  198152.3 [173220.0..211912.2] |  +26.2% |  +69.8% |   0.47 |   1.40 |   3.14 |   6.69 |   0.73 |   3.14 |  1.379 |   29449 |   12.04
pion_aio_insched/0       |  6 |  180240.6 [167429.8..199927.5] |  +14.8% |  +54.5% |   0.52 |   1.55 |   3.24 |   5.75 |   0.78 |   3.46 |  1.562 |   30535 |   14.00
pion_aio_insched/262144  |  6 |  186350.1 [165143.3..199414.4] |  +18.7% |  +59.7% |   0.50 |   1.44 |   3.58 |   8.10 |   0.77 |   3.78 |  1.501 |   29297 |   14.03
go                       |  6 |  116663.2 [101252.6..130699.1] |  -25.7% |   +0.0% |   0.86 |   2.34 |   4.22 |   7.22 |   1.12 |   4.41 |  2.279 |   32742 |   35.18
beamc*                   |  6 |  127553.5 [106937.4..135112.9] |  -18.7% |   +9.3% |   0.85 |   1.72 |   3.23 |   5.07 |   1.12 |   5.07 |  2.183 |   22514 |   61.63
  Paired same-round vs pion (median delta, exact 95% bootstrap CI, W/T/L at ±3%):
    pion_aio              : qps=+24.5% [+12.4,+39.0] (5/1/0) p99=-42.8% [-47.8,+24.8] hp99=-47.8% [-57.2,+11.0] cpu=-18.4% rss=+73.0%
    pion_aio_insched/0    : qps=+18.4% [+0.1,+31.6] (5/0/1) p99=-12.7% [-51.4,+35.2] hp99=-22.2% [-57.8,+8.3] cpu=-12.3% rss=+101.8%
    pion_aio_insched/262144: qps=+24.6% [-4.4,+36.7] (5/0/1) p99=-25.7% [-56.3,+86.6] hp99=-38.9% [-56.6,+60.1] cpu=-12.1% rss=+98.5%
    go                    : qps=-28.9% [-31.9,-15.8] (0/0/6) p99=+16.3% [-13.8,+47.3] hp99=+5.6% [-18.4,+11.9] cpu=+37.2% rss=+406.5%
  Paired same-round vs go (median delta, exact 95% bootstrap CI, W/T/L at ±3%):
    pion_aio              : qps=+70.7% [+50.8,+84.5] (6/0/0) p99=-36.5% [-57.1,-7.8] hp99=-38.3% [-58.7,+1.5] cpu=-40.4% rss=-65.8%
    pion_aio_insched/0    : qps=+54.0% [+40.2,+78.2] (6/0/0) p99=-18.5% [-57.2,+7.5] hp99=-15.5% [-56.2,-0.2] cpu=-31.6% rss=-59.8%
    pion_aio_insched/262144: qps=+62.3% [+34.5,+83.3] (6/0/0) p99=-31.6% [-63.0,+49.4] hp99=-32.7% [-60.0,+60.7] cpu=-33.3% rss=-61.1%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=6/6 qps=156960.1 p99=4.49ms hp99=5.10ms
    pion_aio              : n=6/6 qps=198152.3 p99=3.14ms hp99=3.14ms | pairs=6 vs_pion qps=+24.5% p99=-42.8% hp99=-47.8%
    pion_aio_insched/0    : n=6/6 qps=180240.6 p99=3.24ms hp99=3.46ms | pairs=6 vs_pion qps=+18.4% p99=-12.7% hp99=-22.2%
    pion_aio_insched/262144: n=6/6 qps=186350.1 p99=3.58ms hp99=3.78ms | pairs=6 vs_pion qps=+24.6% p99=-25.7% hp99=-38.9%
    go                    : n=6/6 qps=116663.2 p99=4.22ms hp99=4.41ms | pairs=6 vs_pion qps=-28.9% p99=+16.3% hp99=+5.6%

--- 16c / gateway_mesh_hol (ALL RUNS) ---
variant                  |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                     |  6 |   48671.0 [42313.9..52583.5] |   +0.0% |  +33.7% |   2.19 |   5.84 |   7.89 |   9.56 |   4.52 |  11.27 |  1.183 |    8322 |    6.95
pion_aio                 |  6 |   49008.1 [47526.8..54092.9] |   +0.7% |  +34.6% |   2.14 |   6.67 |   8.22 |  10.29 |   4.57 |  10.46 |  1.167 |    9222 |   12.09
pion_aio_insched/0       |  6 |   37236.8 [35795.7..40566.7] |  -23.5% |   +2.3% |   2.48 |   9.67 |  14.39 |  17.97 |   5.19 |  15.79 |  1.187 |    9764 |   13.65
pion_aio_insched/262144  |  6 |   46338.1 [42741.8..49023.8] |   -4.8% |  +27.3% |   1.87 |   5.63 |   8.66 |  11.10 |   7.87 |  24.10 |  1.221 |    9235 |   13.65
go                       |  6 |   36411.3 [30809.5..38269.8] |  -25.2% |   +0.0% |   2.08 |  10.42 |  15.95 |  21.92 |   5.44 |  19.36 |  1.625 |    7414 |   27.12
beamc*                   |  6 |   41200.3 [36731.9..42076.5] |  -15.3% |  +13.2% |   0.47 |   1.12 |   2.41 |   5.42 |  34.77 | 105.80 |  1.614 |    7240 |   59.83
  Paired same-round vs pion (median delta, exact 95% bootstrap CI, W/T/L at ±3%):
    pion_aio              : qps=+2.7% [-3.7,+9.4] (3/2/1) p99=+4.2% [-14.7,+17.5] hp99=-4.7% [-14.8,+15.5] cpu=-1.0% rss=+74.7%
    pion_aio_insched/0    : qps=-20.6% [-31.5,-15.0] (0/0/6) p99=+82.2% [+26.8,+127.6] hp99=+42.0% [+16.5,+79.9] cpu=+0.7% rss=+95.4%
    pion_aio_insched/262144: qps=-2.5% [-15.8,+6.1] (2/1/3) p99=+10.4% [-20.2,+48.0] hp99=+119.7% [+71.8,+166.6] cpu=+2.8% rss=+96.5%
    go                    : qps=-25.8% [-36.6,-15.6] (0/0/6) p99=+99.6% [+84.7,+135.1] hp99=+71.8% [+54.7,+109.0] cpu=+37.7% rss=+295.6%
  Paired same-round vs go (median delta, exact 95% bootstrap CI, W/T/L at ±3%):
    pion_aio              : qps=+39.6% [+27.0,+55.0] (6/0/0) p99=-47.8% [-57.8,-45.7] hp99=-45.9% [-54.0,-32.0] cpu=-27.5% rss=-55.3%
    pion_aio_insched/0    : qps=+1.4% [-1.5,+17.4] (2/3/1) p99=-8.0% [-34.0,-0.1] hp99=-14.3% [-30.3,-9.8] cpu=-26.0% rss=-49.7%
    pion_aio_insched/262144: qps=+29.8% [+24.2,+36.8] (6/0/0) p99=-48.3% [-59.3,-29.0] hp99=+23.9% [+7.7,+34.5] cpu=-24.8% rss=-49.1%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=6/6 qps=48671.0 p99=7.89ms hp99=11.27ms
    pion_aio              : n=6/6 qps=49008.1 p99=8.22ms hp99=10.46ms | pairs=6 vs_pion qps=+2.7% p99=+4.2% hp99=-4.7%
    pion_aio_insched/0    : n=6/6 qps=37236.8 p99=14.39ms hp99=15.79ms | pairs=6 vs_pion qps=-20.6% p99=+82.2% hp99=+42.0%
    pion_aio_insched/262144: n=6/6 qps=46338.1 p99=8.66ms hp99=24.10ms | pairs=6 vs_pion qps=-2.5% p99=+10.4% hp99=+119.7%
    go                    : n=6/6 qps=36411.3 p99=15.95ms hp99=19.36ms | pairs=6 vs_pion qps=-25.8% p99=+99.6% hp99=+71.8%

================ TOPOLOGY 4c ================

--- 4c / gateway_mesh (ALL RUNS) ---
variant                  |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                     |  4 |   74656.8 [68833.3..90338.8] |   +0.0% |       — |   1.48 |   3.25 |   5.50 |   7.83 |   1.83 |   6.03 |  1.275 |   24192 |    7.65
pion_aio                 |  4 |   81186.8 [76001.6..85471.1] |   +8.7% |       — |   1.35 |   3.29 |   4.53 |   6.19 |   1.66 |   5.14 |  1.150 |   25738 |   12.81
pion_aio_insched/262144  |  4 |   84268.5 [74438.1..90827.0] |  +12.9% |       — |   1.26 |   3.15 |   5.13 |   8.48 |   1.60 |   5.80 |  1.248 |   27073 |   15.37
  Paired same-round vs pion (median delta, exact 95% bootstrap CI, W/T/L at ±3%):
    pion_aio              : qps=+8.2% [-13.8,+22.8] (3/0/1) p99=-6.0% [-56.7,+31.1] hp99=-6.9% [-48.6,+28.4] cpu=-10.4% rss=+66.8%
    pion_aio_insched/262144: qps=+9.4% [+0.5,+15.2] (3/1/0) p99=-2.6% [-24.9,+14.7] hp99=-6.0% [-21.1,+27.4] cpu=-5.5% rss=+100.2%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=4/4 qps=74656.8 p99=5.50ms hp99=6.03ms
    pion_aio              : n=4/4 qps=81186.8 p99=4.53ms hp99=5.14ms | pairs=4 vs_pion qps=+8.2% p99=-6.0% hp99=-6.9%
    pion_aio_insched/262144: n=4/4 qps=84268.5 p99=5.13ms hp99=5.80ms | pairs=4 vs_pion qps=+9.4% p99=-2.6% hp99=-6.0%

--- 4c / gateway_mesh_hol (ALL RUNS) ---
variant                  |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                     |  4 |   21869.4 [21374.0..22541.4] |   +0.0% |       — |   4.92 |  12.51 |  16.09 |  19.56 |   8.84 |  22.87 |  1.095 |    9708 |    7.66
pion_aio                 |  4 |   21721.2 [18798.9..22704.1] |   -0.7% |       — |   4.96 |  12.22 |  15.63 |  18.68 |   8.93 |  22.40 |  1.085 |    8644 |   12.63
pion_aio_insched/262144  |  4 |   19769.9 [15850.7..21401.8] |   -9.6% |       — |   5.09 |  14.28 |  18.18 |  26.09 |  12.19 |  38.12 |  1.174 |    8762 |   15.02
  Paired same-round vs pion (median delta, exact 95% bootstrap CI, W/T/L at ±3%):
    pion_aio              : qps=-0.7% [-16.6,+6.2] (1/2/1) p99=+2.9% [-16.3,+28.0] hp99=-2.1% [-25.0,+27.4] cpu=-1.1% rss=+64.9%
    pion_aio_insched/262144: qps=-8.6% [-29.7,-1.9] (0/1/3) p99=+18.2% [+6.7,+93.7] hp99=+61.3% [+41.7,+112.1] cpu=+7.3% rss=+96.2%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=4/4 qps=21869.4 p99=16.09ms hp99=22.87ms
    pion_aio              : n=4/4 qps=21721.2 p99=15.63ms hp99=22.40ms | pairs=4 vs_pion qps=-0.7% p99=+2.9% hp99=-2.1%
    pion_aio_insched/262144: n=2/4 qps=19769.9 p99=18.18ms hp99=34.83ms | pairs=2 vs_pion qps=-8.6% p99=+18.2% hp99=+42.9%

=== 16c 4a paired fast P99 range ===
  med=-42.8% [min=-50.2%..max=+46.6%] ci95=[-47.8,+24.8]
  per-round: r1=-50.2%, r2=+3.0%, r3=-45.5%, r4=-40.5%, r5=+46.6%, r6=-45.0%

=== RSS RAW KiB -> MiB RANGES (pion_aio) ===
  16c gateway_mesh     pion_aio               : 12.04 MiB [11.86..12.73]
  16c gateway_mesh     pion_aio_insched/0     : 14.00 MiB [13.61..14.51]
  16c gateway_mesh     pion_aio_insched/262144: 14.03 MiB [13.16..14.39]
  16c gateway_mesh_hol pion_aio               : 12.09 MiB [11.86..12.74]
  16c gateway_mesh_hol pion_aio_insched/0     : 13.65 MiB [13.23..13.87]
  16c gateway_mesh_hol pion_aio_insched/262144: 13.65 MiB [13.48..13.95]
  4c  gateway_mesh     pion_aio               : 12.81 MiB [12.57..12.94]
  4c  gateway_mesh     pion_aio_insched/262144: 15.37 MiB [15.19..15.48]
  4c  gateway_mesh_hol pion_aio               : 12.63 MiB [12.47..12.71]
  4c  gateway_mesh_hol pion_aio_insched/262144: 15.02 MiB [14.88..15.17]
  all io_uring runs: 11.86..15.48 MiB | incl. epoll: 11.86..15.48 MiB

=== 16c 4b pool vs in-sched (paired median, exact 95% bootstrap CI) ===
  pool vs pion_aio_insched/0      : qps=+29.2% [+26.6,+43.1] (6/0/0) fp99=-42.1% [-48.9,-33.0] hp99=-30.8% [-42.8,-19.2] cpu=-2.2%
  pool vs pion_aio_insched/262144 : qps=+7.5% [-0.5,+16.4] (4/1/1) fp99=-11.0% [-28.3,+28.4] hp99=-56.8% [-65.3,-37.0] cpu=-3.8%
