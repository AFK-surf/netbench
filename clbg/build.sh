#!/usr/bin/env bash
# Builds the CLBG programs into clbg/bin/{beamc,go,pion}.
# Env: CLBG_FIXTURES (beamc's crates/beamc-driver/tests/clbg_fixtures), BEAMC, BEAMRT, PIONC, PION_RT_LIB, PION_QBE.
# A program that does not build is reported (CLBG_BUILD_FAILED) and left out; the rest still build.
# pion/deps/{regex,bigint} = those two packages of AFK-surf/pion-packages (README.md).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; F="${CLBG_FIXTURES:?}"; O="$HERE/bin"
rm -rf "$O"; mkdir -p "$O"/{beamc,go,pion}
export PION_RT_LIB PION_QBE
for t in binarytrees fannkuchredux fasta knucleotide mandelbrot nbody pidigits regexredux revcomp spectralnorm; do
  w=("$F/$t.beam"); m="lists io_lib io_lib_format io_real"
  case $t in fannkuchredux|regexredux) m="$m io_lib_pretty epp";; revcomp) m="$m file_real";; esac
  for x in $m; do w+=("$F/otp29/$x.beam"); done
  [ $t != binarytrees ] || w+=("$F/shim/rpc.beam")
  "${BEAMC:?}" --emit exe --entry "$t:main/1" --runtime "${BEAMRT:?}" -o "$O/beamc/$t" "${w[@]}" || echo "CLBG_BUILD_FAILED beamc $t"
  GO111MODULE=off go build -o "$O/go/$t" "$F/go/$t/main.go" || echo "CLBG_BUILD_FAILED go $t"
  "${PIONC:?}" build --release -o "$O/pion/$t" "$HERE/pion/$t" || echo "CLBG_BUILD_FAILED pion $t"
  for r in beamc go pion; do [ -f "$O/$r/$t" ] || continue; s="$(mktemp)"; strip -o "$s" "$O/$r/$t"; echo "clbg_size $r $t $(wc -c < "$s")"; rm -f "$s"; done
done
exit 0
