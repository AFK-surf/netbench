#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/bin"
mkdir -p "$OUT"
cd "$HERE"

for pkg in kv_cluster pubsub_mesh raft_log gateway_mesh; do
  t0=$(python3 -c 'import time; print(int(time.time()*1000))')
  go build -o "$OUT/$pkg" "./cmd/$pkg"
  t1=$(python3 -c 'import time; print(int(time.time()*1000))')
  go build -ldflags="-s -w" -o "$OUT/${pkg}.stripped" "./cmd/$pkg"
  echo "go_build_${pkg}_ms=$((t1 - t0)) size=$(wc -c < "$OUT/$pkg") stripped=$(wc -c < "$OUT/${pkg}.stripped")"
done
