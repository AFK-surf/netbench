#!/usr/bin/env bash
set -euo pipefail
# Build all 4 runtimes + C harnesses and run alternating rounds of all 4 scenarios.
# Usage: bash scripts/run_all.sh [--quick] [rounds=3] [workers=4]
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"

QUICK=""
ROUNDS=3
WORKERS=4
for arg in "$@"; do
  case "$arg" in
    --quick) QUICK="--quick"; ROUNDS=1 ;;
    *) ;;
  esac
done
if [ -z "$QUICK" ] && [ "${1:-}" != "" ] && [[ "${1:-}" =~ ^[0-9]+$ ]]; then
  ROUNDS="$1"
fi
if [ -z "$QUICK" ] && [ "${2:-}" != "" ] && [[ "${2:-}" =~ ^[0-9]+$ ]]; then
  WORKERS="$2"
fi

ulimit -n 65536 2>/dev/null || true

echo "=== 1. Building C harnesses ==="
make -C "$ROOT/harness" all

echo "=== 2. Building Go binaries ==="
bash "$ROOT/impl/go/build_go.sh"

echo "=== 3. Building Pion binaries ==="
bash "$ROOT/impl/pion/build_pion.sh"

echo "=== 3b. Building Pion Fibers (aio) binaries ==="
bash "$ROOT/impl/pion_aio/build_pion_aio.sh"

echo "=== 4. Building Elixir .beam & beamc-AOT binaries ==="
bash "$ROOT/impl/elixir/build_beam.sh"
bash "$ROOT/impl/elixir/build_beamc.sh"

OUT_JSONL="${OUT_JSONL:-$ROOT/results_raw.jsonl}"
rm -f "$OUT_JSONL"

SCENARIOS=(kv_cluster pubsub_mesh raft_log gateway_mesh)
RUNTIMES=(beam beamc go pion pion_aio node bun)

echo "=== 5. Running benchmarks (rounds=$ROUNDS, workers=$WORKERS, quick=${QUICK:-no}) ==="
for sc in "${SCENARIOS[@]}"; do
  for r in $(seq 1 "$ROUNDS"); do
    # Rotate starting runtime each round to cancel thermal/load drift
    for idx in 0 1 2 3 4 5 6; do
      rt="${RUNTIMES[$(((idx + r - 1) % 7))]}"
      echo "--- [$sc] round $r/$ROUNDS runtime=$rt ---" >&2
      line=$(python3 "$ROOT/scripts/run_one.py" "$sc" "$rt" "$WORKERS" $QUICK)
      echo "$line"
      echo "$line" >> "$OUT_JSONL"
    done
  done
done
echo "=== DONE -> $OUT_JSONL ==="
