#!/usr/bin/env bash
set -euo pipefail
# Build standalone native executables from the EXACT SAME .beam files using beamc!
# Requires: BEAMC, BEAMRT, OTP_LIB, ELIXIR_EBIN (auto-detected if unset).
HERE="$(cd "$(dirname "$0")" && pwd)"
EBIN="$HERE/ebin"
OUT="$HERE/bin_aot"
CACHE="${BEAMC_CACHE_DIR:-$HERE/.beamc-cache}"
mkdir -p "$OUT" "$CACHE"

OTP_LIB="${OTP_LIB:-$HOME/.cache/shelf/otp-29.1.2/erlang/lib}"
ELIXIR_EBIN="${ELIXIR_EBIN:-/usr/lib/elixir/lib/elixir/ebin}"
BEAMC="${BEAMC:?Set BEAMC=/path/to/beamc}"
BEAMRT="${BEAMRT:?Set BEAMRT=/path/to/libbeamrt.a}"

# Build .beam files if needed
if [ ! -f "$EBIN/Elixir.KvCluster.beam" ]; then
  bash "$HERE/build_beam.sh"
fi

# Collect OTP + Elixir stdlib beams (excluding zstd.beam which requires external zstd.so NIF)
BEAMS=()
for f in "$OTP_LIB"/erts-*/ebin/*.beam "$OTP_LIB"/kernel-*/ebin/*.beam "$OTP_LIB"/stdlib-*/ebin/*.beam "$ELIXIR_EBIN"/*.beam; do
  case "$(basename "$f")" in
    zstd.beam) continue ;;
  esac
  BEAMS+=("$f")
done

KEEP="inet_tcp,inet_config,inet_db,inet_parse,prim_inet,inet,gen_tcp,prim_file,json"

build_one() {
  local name="$1"
  local mod="$2"
  local t0 t1
  t0=$(python3 -c 'import time; print(int(time.time()*1000))')
  "$BEAMC" --emit exe --entry "${mod}:main/1" --tree-shake \
    --keep-module "$KEEP" \
    --runtime "$BEAMRT" --cache-dir "$CACHE" \
    -o "$OUT/$name" \
    "$EBIN/${mod}.beam" "${BEAMS[@]}"
  t1=$(python3 -c 'import time; print(int(time.time()*1000))')
  strip -o "$OUT/${name}.stripped" "$OUT/$name" 2>/dev/null || cp "$OUT/$name" "$OUT/${name}.stripped"
  echo "beamc_build_${name}_ms=$((t1 - t0)) size=$(wc -c < "$OUT/$name") stripped=$(wc -c < "$OUT/${name}.stripped")"
}

build_one kv_cluster Elixir.KvCluster
build_one pubsub_mesh Elixir.PubsubMesh
build_one raft_log Elixir.RaftLog
build_one gateway_mesh Elixir.GatewayMesh
