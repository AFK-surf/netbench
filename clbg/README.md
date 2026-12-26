# CLBG in the daily run

The ten [Computer Language Benchmarks Game](https://benchmarksgame-team.pages.debian.net/benchmarksgame/) programs on the same six runtimes as netbench.

- **BEAM, beamc**: the unmodified official Erlang programs, same `.beam` files, from beamc's `crates/beamc-driver/tests/clbg_fixtures` at the tested commit (beamc uses its `rpc:pmap/3` shim for binarytrees).
- **Go**: the official programs from the same fixtures.
- **Node, Bun** (`js/`): unmodified official programs, upstream commit `40296663`, `<task>.node-<id>`: binarytrees 6, fannkuchredux 5, fasta 5, knucleotide 2, mandelbrot 3, nbody 6, pidigits 2, regexredux 3, revcomp 2, spectralnorm 6 (the choice of beamc's `DESIGN.md`). License: `LICENSE-CLBG`.
- **Pion** (`pion/`): ports of the Go programs with the same algorithm and the same split across threads. Differences: a fixed set of worker threads where Go starts a goroutine per piece of work (fannkuchredux, fasta), `regex` and `bigint` from `AFK-surf/pion-packages` where Go uses its standard library.

Each run is one fresh process. Wall time includes start-up and I/O; stdout goes to a file in memory. CPU time and peak RSS come from `wait4` (RSS through `harness/rss_wrap`, as in netbench).
`erl` needs `libsctp.so.1`: without it OTP 29 prints a warning to stdout and the output check fails.
The input sizes are larger than those in beamc's `DESIGN.md`, so the times cannot be compared with that table.

```sh
git -C <pion-packages> archive <sha> packages/regex | tar -x --strip-components=1 -C clbg/pion/deps   # same for bigint
bash clbg/build.sh               # env: CLBG_FIXTURES BEAMC BEAMRT PIONC PION_RT_LIB PION_QBE
python3 clbg/run.py check        # official test sizes against the official output, 60 runs
python3 clbg/run.py bench clbg.jsonl 5
```
