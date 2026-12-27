TOTAL_ROWS=124
HOST=AMD Ryzen 7 7745HX with Radeon Graphics (16 logical CPUs) kernel=Linux-6.12.122+deb13-amd64-x86_64-with-glibc2.41
PIONC=pionc 0.2.1 (amd64_sysv, abi pionc-v0.52, self-hosted) git_rev=49b75114aec9155552b093c830811c117c3ef217 compiler_id=v1:ea81f7df0b122e7e23eb599bab646a16b6ae17d27dff4c4b6079690b4a52fe20:93e53e689eec65c4396f8a4eb31c41ecfb0eb93ab539bc435751db681facb98c qbe_src_id=f48af177fb2c42bde8400112d037528f88f174376f08c9937b6d56b682054964
GO=go version go1.24.4 linux/amd64
GCC=gcc (Debian 14.2.0-19) 14.2.0 | LD=GNU ld (GNU Binutils for Debian) 2.44
AUDIT: errors=0 bad_exit=0 before>=30%=0 after>=30%=1 quiet_both=123/124
GATE_BUSY range: 0.00%..25.00% (med 6.83%)
AFTER_BUSY range: 0.00%..82.51% (med 6.89%)
LOAD1 range: 5.12..13.60 (med 7.05)
AIO_AUDIT: uring_runs=52 epoll_runs=6 ALL_OK
EPOLL_BANNER: role=backend backend=fibers cores=4 check_every=262144 reason=epoll, since io_uring_setup: Function not implemented

=== BINARY SIZES (decimal KB / MB) ===
  beamc/gateway_mesh    : built=18,833,144 B (18833.14 KB) stripped=18,833,144 B (18833.14 KB)
  beamc/kv_cluster      : built=18,832,248 B (18832.25 KB) stripped=18,832,248 B (18832.25 KB)
  go/gateway_mesh       : built=3,850,683 B (3850.68 KB) stripped=2,543,908 B (2543.91 KB)
  go/kv_cluster         : built=3,310,364 B (3310.36 KB) stripped=2,179,364 B (2179.36 KB)
  pion/gateway_mesh     : built=94,200 B (94.20 KB) stripped=78,792 B (78.79 KB)
  pion/kv_cluster       : built=71,120 B (71.12 KB) stripped=59,488 B (59.49 KB)
  pion_aio/gateway_mesh : built=244,752 B (244.75 KB) stripped=210,872 B (210.87 KB)
  pion_aio/kv_cluster   : built=222,440 B (222.44 KB) stripped=192,256 B (192.26 KB)

================ TOPOLOGY 16c ================

--- 16c / kv_cluster (ALL RUNS) ---
variant                |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                   |  6 |  270164.0 [257865.9..300900.8] |   +0.0% |  +27.3% |   0.80 |   1.38 |   3.54 |   8.28 |   0.00 |   0.00 |  2.118 |   54871 |    8.34
pion_aio               |  6 |  399671.6 [331446.6..446849.3] |  +47.9% |  +88.3% |   0.52 |   1.25 |   1.69 |   3.61 |   0.00 |   0.00 |  1.337 |   34976 |   15.14
go                     |  6 |  212251.0 [206913.9..224244.6] |  -21.4% |   +0.0% |   1.04 |   2.66 |   3.89 |   6.16 |   0.00 |   0.00 |  2.920 |   76436 |   44.45
beamc                  |  6 |  192119.8 [175882.6..206104.6] |  -28.9% |   -9.5% |   1.14 |   2.42 |   5.30 |  13.37 |   0.00 |   0.00 |  2.734 |   21393 |   67.34
  Paired same-round vs pion (median delta, W/T/L at ±3%):
    pion_aio              : qps=+38.5% (6/0/0) p99=-36.2% cpu=-35.9% rss=+85.4%
    go                    : qps=-22.3% (0/0/6) p99=+19.8% cpu=+38.2% rss=+431.5%
    beamc                 : qps=-31.6% (0/0/6) p99=+65.3% cpu=+28.2% rss=+705.9%
  Paired same-round vs go (median delta, W/T/L at ±3%):
    pion_aio              : qps=+88.3% (6/0/0) p99=-54.3% rss=-65.9%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=6/6 qps=270164.0 p99=3.54ms hp99=0.00ms
    pion_aio              : n=6/6 pairs=6 qps=399671.6 p99=1.69ms hp99=0.00ms | vs_pion qps=+38.5% p99=-36.2%
    go                    : n=6/6 pairs=6 qps=212251.0 p99=3.89ms hp99=0.00ms | vs_pion qps=-22.3% p99=+19.8%
    beamc                 : n=6/6 pairs=6 qps=192119.8 p99=5.30ms hp99=0.00ms | vs_pion qps=-31.6% p99=+65.3%

--- 16c / gateway_mesh (ALL RUNS) ---
variant                |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                   |  6 |  174655.2 [147748.4..193214.4] |   +0.0% |  +32.5% |   0.54 |   1.69 |   3.15 |   5.11 |   0.81 |   3.77 |  1.598 |   33718 |    7.01
pion_aio               |  6 |  185392.0 [159380.6..222974.3] |   +6.1% |  +40.6% |   0.51 |   1.38 |   2.34 |   7.68 |   0.77 |   3.40 |  1.415 |   28602 |   14.05
go                     |  6 |   131865.0 [99330.5..136185.1] |  -24.5% |   +0.0% |   0.82 |   1.94 |   3.18 |   7.24 |   1.06 |   3.43 |  2.152 |   33246 |   43.15
beamc                  |  6 |  127553.5 [106937.4..135112.9] |  -27.0% |   -3.3% |   0.85 |   1.72 |   3.23 |   5.07 |   1.12 |   5.07 |  2.183 |   22514 |   61.63
  Paired same-round vs pion (median delta, W/T/L at ±3%):
    pion_aio              : qps=+8.0% (4/1/1) p99=-29.8% hp99=+6.5% cpu=-10.2% rss=+101.6%
    go                    : qps=-28.3% (0/0/6) p99=+25.3% hp99=+4.4% cpu=+37.8% rss=+516.4%
    beamc                 : qps=-28.9% (0/0/6) p99=+7.2% hp99=+55.2% cpu=+38.3% rss=+796.3%
  Paired same-round vs go (median delta, W/T/L at ±3%):
    pion_aio              : qps=+52.5% (6/0/0) p99=-25.8% rss=-67.5%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=6/6 qps=174655.2 p99=3.15ms hp99=3.77ms
    pion_aio              : n=6/6 pairs=6 qps=185392.0 p99=2.34ms hp99=3.40ms | vs_pion qps=+8.0% p99=-29.8% hp99_vs_pion=+6.5%
    go                    : n=5/6 pairs=5 qps=132931.6 p99=3.11ms hp99=3.37ms | vs_pion qps=-27.2% p99=+23.5% hp99_vs_pion=-5.5%
    beamc                 : n=6/6 pairs=6 qps=127553.5 p99=3.23ms hp99=5.07ms | vs_pion qps=-28.9% p99=+7.2% hp99_vs_pion=+55.2%

--- 16c / gateway_mesh_hol (ALL RUNS) ---
variant                |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                   |  6 |     52637.5 [48576.6..54511.4] |   +0.0% |  +36.7% |   2.04 |   5.46 |   7.72 |   9.10 |   4.33 |  10.01 |  1.145 |    8740 |    6.82
pion_aio/0             |  6 |     38579.8 [37199.2..39402.7] |  -26.7% |   +0.2% |   2.53 |   9.32 |  13.65 |  17.21 |   5.08 |  15.46 |  1.143 |    9974 |   13.42
pion_aio/65536         |  6 |     51901.2 [46257.4..55086.5] |   -1.4% |  +34.8% |   1.17 |   3.15 |   5.29 |   7.54 |  14.29 |  34.62 |  1.183 |   11056 |   13.52
pion_aio/262144        |  6 |     49991.6 [44486.4..52310.5] |   -5.0% |  +29.9% |   1.81 |   4.66 |   7.64 |  10.77 |   7.63 |  20.06 |  1.164 |    9459 |   13.75
pion_aio/524288        |  6 |     46725.5 [45339.0..49283.3] |  -11.2% |  +21.4% |   2.00 |   5.58 |   8.50 |  10.50 |   5.80 |  15.88 |  1.151 |    9044 |   13.49
pion_aio_epoll/262144  |  6 |     48384.9 [43396.0..51406.7] |   -8.1% |  +25.7% |   1.80 |   5.49 |   7.96 |  10.82 |   7.63 |  24.57 |  1.227 |   11358 |   11.82
go                     |  6 |     38492.1 [36504.7..39926.7] |  -26.9% |   +0.0% |   1.84 |   9.99 |  15.88 |  22.02 |   5.10 |  18.96 |  1.573 |    7880 |   36.29
beamc                  |  6 |     41200.3 [36731.9..42076.5] |  -21.7% |   +7.0% |   0.47 |   1.12 |   2.41 |   5.42 |  34.77 | 105.80 |  1.614 |    7240 |   59.83
  Paired same-round vs pion (median delta, W/T/L at ±3%):
    pion_aio/0            : qps=-27.4% (0/0/6) p99=+74.4% hp99=+57.3% cpu=+0.1% rss=+95.7%
    pion_aio/65536        : qps=-3.8% (1/1/4) p99=-36.0% hp99=+239.8% cpu=+4.0% rss=+101.2%
    pion_aio/262144       : qps=-4.7% (0/2/4) p99=+2.0% hp99=+102.5% cpu=+2.8% rss=+104.8%
    pion_aio/524288       : qps=-9.6% (0/0/6) p99=+9.9% hp99=+47.3% cpu=+1.4% rss=+96.9%
    pion_aio_epoll/262144 : qps=-6.4% (0/2/4) p99=-6.6% hp99=+134.2% cpu=+7.6% rss=+75.7%
    go                    : qps=-26.7% (0/0/6) p99=+101.1% hp99=+76.2% cpu=+37.6% rss=+431.6%
    beamc                 : qps=-21.4% (0/0/6) p99=-74.8% hp99=+819.2% cpu=+40.5% rss=+777.6%
  Paired same-round vs go (median delta, W/T/L at ±3%):
    pion_aio/0            : qps=+0.9% (1/4/1) p99=-15.1% rss=-62.9%
    pion_aio/65536        : qps=+31.8% (6/0/0) p99=-63.1% rss=-61.3%
    pion_aio/262144       : qps=+28.3% (6/0/0) p99=-49.4% rss=-60.9%
    pion_aio/524288       : qps=+23.6% (6/0/0) p99=-45.1% rss=-62.1%
    pion_aio_epoll/262144 : qps=+24.0% (6/0/0) p99=-46.8% rss=-66.2%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=6/6 qps=52637.5 p99=7.72ms hp99=10.01ms
    pion_aio/0            : n=6/6 pairs=6 qps=38579.8 p99=13.65ms hp99=15.46ms | vs_pion qps=-27.4% p99=+74.4% hp99_vs_pion=+57.3%
    pion_aio/65536        : n=6/6 pairs=6 qps=51901.2 p99=5.29ms hp99=34.62ms | vs_pion qps=-3.8% p99=-36.0% hp99_vs_pion=+239.8%
    pion_aio/262144       : n=6/6 pairs=6 qps=49991.6 p99=7.64ms hp99=20.06ms | vs_pion qps=-4.7% p99=+2.0% hp99_vs_pion=+102.5%
    pion_aio/524288       : n=6/6 pairs=6 qps=46725.5 p99=8.50ms hp99=15.88ms | vs_pion qps=-9.6% p99=+9.9% hp99_vs_pion=+47.3%
    pion_aio_epoll/262144 : n=6/6 pairs=6 qps=48384.9 p99=7.96ms hp99=24.57ms | vs_pion qps=-6.4% p99=-6.6% hp99_vs_pion=+134.2%
    go                    : n=6/6 pairs=6 qps=38492.1 p99=15.88ms hp99=18.96ms | vs_pion qps=-26.7% p99=+101.1% hp99_vs_pion=+76.2%
    beamc                 : n=6/6 pairs=6 qps=41200.3 p99=2.41ms hp99=105.80ms | vs_pion qps=-21.4% p99=-74.8% hp99_vs_pion=+819.2%

================ TOPOLOGY 4c ================

--- 4c / kv_cluster (ALL RUNS) ---
variant                |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                   |  4 |  192855.8 [180874.9..195407.3] |   +0.0% |       — |   1.17 |   2.83 |   4.63 |   7.63 |   0.00 |   0.00 |  1.413 |   42772 |    9.31
pion_aio               |  4 |  226832.2 [195052.3..240660.2] |  +17.6% |       — |   0.96 |   2.52 |   3.73 |   5.59 |   0.00 |   0.00 |  1.127 |   37727 |   15.87
  Paired same-round vs pion (median delta, W/T/L at ±3%):
    pion_aio              : qps=+21.4% (3/1/0) p99=-12.5% cpu=-22.0% rss=+72.5%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=4/4 qps=192855.8 p99=4.63ms hp99=0.00ms
    pion_aio              : n=4/4 pairs=4 qps=226832.2 p99=3.73ms hp99=0.00ms | vs_pion qps=+21.4% p99=-12.5%

--- 4c / gateway_mesh (ALL RUNS) ---
variant                |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                   |  4 |     90256.2 [88502.2..95613.9] |   +0.0% |       — |   1.28 |   2.50 |   3.38 |   4.77 |   1.57 |   3.79 |  1.167 |   22700 |    7.50
pion_aio               |  4 |    97273.6 [91125.5..100890.7] |   +7.8% |       — |   1.17 |   2.64 |   3.56 |   4.93 |   1.47 |   3.97 |  1.088 |   24677 |   15.62
  Paired same-round vs pion (median delta, W/T/L at ±3%):
    pion_aio              : qps=+5.9% (3/1/0) p99=+6.7% hp99=+0.1% cpu=-6.8% rss=+107.3%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=4/4 qps=90256.2 p99=3.38ms hp99=3.79ms
    pion_aio              : n=4/4 pairs=4 qps=97273.6 p99=3.56ms hp99=3.97ms | vs_pion qps=+5.9% p99=+6.7% hp99_vs_pion=+0.1%

--- 4c / gateway_mesh_hol (ALL RUNS) ---
variant                |  n |           req/s med [min..max] | vs pion |   vs go |    P50 |    P95 |    P99 |  P99.9 |   HP50 |   HP99 |  CPU s |    nvsw | RSS MiB
pion                   |  4 |     22870.6 [21173.9..23024.6] |   +0.0% |       — |   4.82 |  12.73 |  16.13 |  21.85 |   8.60 |  22.92 |  1.037 |    9158 |    7.46
pion_aio/65536         |  4 |     23237.4 [23143.8..23381.0] |   +1.6% |       — |   3.78 |  12.21 |  16.73 |  24.44 |  14.76 |  48.20 |  1.039 |    8288 |   14.64
pion_aio/262144        |  4 |     22801.9 [21988.7..23429.6] |   -0.3% |       — |   4.28 |  13.25 |  18.64 |  25.29 |  10.92 |  33.35 |  1.040 |    8468 |   14.86
  Paired same-round vs pion (median delta, W/T/L at ±3%):
    pion_aio/65536        : qps=+1.8% (1/3/0) p99=+4.7% hp99=+101.5% cpu=+0.4% rss=+94.9%
    pion_aio/262144       : qps=-0.3% (1/2/1) p99=+17.0% hp99=+45.5% cpu=+1.3% rss=+101.0%
  Sensitivity subset (both cpu_before<30% AND cpu_after<30%):
    pion                  : n=4/4 qps=22870.6 p99=16.13ms hp99=22.92ms
    pion_aio/65536        : n=4/4 pairs=4 qps=23237.4 p99=16.73ms hp99=48.20ms | vs_pion qps=+1.8% p99=+4.7% hp99_vs_pion=+101.5%
    pion_aio/262144       : n=4/4 pairs=4 qps=22801.9 p99=18.64ms hp99=33.35ms | vs_pion qps=-0.3% p99=+17.0% hp99_vs_pion=+45.5%

=== 16c 4a paired P99 range ===
  med=-29.8% [min=-43.3%..max=+148.1%]

=== RSS RAW KiB -> MiB RANGES ===
  io_uring medians range (by cell):
    16c gateway_mesh     pion_aio              : 14.05 MiB [13.63..15.59]
    16c gateway_mesh_hol pion_aio/0            : 13.42 MiB [13.25..13.66]
    16c gateway_mesh_hol pion_aio/262144       : 13.75 MiB [13.44..17.77]
    16c gateway_mesh_hol pion_aio/524288       : 13.49 MiB [13.30..13.77]
    16c gateway_mesh_hol pion_aio/65536        : 13.52 MiB [13.26..14.91]
    16c gateway_mesh_hol pion_aio_epoll/262144 : 11.82 MiB [11.64..12.55]
    16c kv_cluster       pion_aio              : 15.14 MiB [15.02..16.97]
    4c  gateway_mesh     pion_aio              : 15.62 MiB [15.37..15.74]
    4c  gateway_mesh_hol pion_aio/262144       : 14.86 MiB [14.68..15.09]
    4c  gateway_mesh_hol pion_aio/65536        : 14.64 MiB [14.23..14.91]
    4c  kv_cluster       pion_aio              : 15.87 MiB [15.65..16.29]
  all io_uring runs: 13.25..17.77 MiB | incl. epoll: 11.64..17.77 MiB

=== 16c 4b io_uring vs forced-epoll (ce=262144) ===
  epoll vs io_uring (paired): qps=-3.7% fp99=-7.1% hp99=+21.9% cpu=+5.8% nvsw=+22.9%
  per-round qps: r1=-17.0%, r2=-5.2%, r3=+11.1%, r4=-2.2%, r5=-8.5%, r6=+8.9%

=== 16c 4b check_every sweep vs ce=0 (paired median) ===
  pion_aio/65536        : qps=+33.3% fp50=-54.1% fp99=-59.5% hp50=+182.9% hp99=+130.6%
  pion_aio/262144       : qps=+29.5% fp50=-28.0% fp99=-43.1% hp50=+52.8% hp99=+36.8%
  pion_aio/524288       : qps=+21.9% fp50=-20.4% fp99=-40.2% hp50=+14.2% hp99=-0.9%
  pion_aio_epoll/262144 : qps=+23.9% fp50=-29.7% fp99=-41.0% hp50=+52.2% hp99=+59.2%
