#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/bin"
mkdir -p "$OUT"

PIONC="${PIONC:?Set PIONC=/path/to/pionc}"
export PION_RT_LIB="${PION_RT_LIB:?Set PION_RT_LIB=/path/to/libpionrt.a}"
export PION_QBE="${PION_QBE:?Set PION_QBE=/path/to/qbe}"

for pkg in kv_cluster pubsub_mesh raft_log gateway_mesh; do
  t0=$(python3 -c 'import time; print(int(time.time()*1000))')
  "$PIONC" build --release -o "$OUT/$pkg" "$HERE/$pkg"
  t1=$(python3 -c 'import time; print(int(time.time()*1000))')
  strip -o "$OUT/${pkg}.stripped" "$OUT/$pkg" 2>/dev/null || cp "$OUT/$pkg" "$OUT/${pkg}.stripped"
  echo "pion_build_${pkg}_ms=$((t1 - t0)) size=$(wc -c < "$OUT/$pkg") stripped=$(wc -c < "$OUT/${pkg}.stripped")"
done
