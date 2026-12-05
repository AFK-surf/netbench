#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/ebin"
mkdir -p "$OUT"
rm -f "$OUT"/*.beam
T0=$(python3 -c 'import time; print(int(time.time()*1000))')
elixirc -o "$OUT" "$HERE"/lib/*.ex
T1=$(python3 -c 'import time; print(int(time.time()*1000))')
echo "elixir_compile_ms=$((T1 - T0))"
ls -la "$OUT"
