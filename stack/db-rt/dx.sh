#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# dx.sh: fast, lightweight developer loop for `stack/db-rt`.
#
#   ./stack/db-rt/dx.sh proof        # AnTT warm-cache check (~0.03 s)
#   ./stack/db-rt/dx.sh proof-clean  # AnTT full --no-cache check (~0.63 s)
#   ./stack/db-rt/dx.sh prove-2b     # Stage 2b rattle contracts+theorem+typing (~10.5 s)
#   ./stack/db-rt/dx.sh verdict      # Full Stage 2b rattle verdict -> verified ELF
#   ./stack/db-rt/dx.sh ablation     # Verify broken and_truth is rejected
#   ./stack/db-rt/dx.sh build        # Rattle dev build in Docker (~3 s)
#   ./stack/db-rt/dx.sh build-o3     # Rattle -O3 build in Docker (~5 s)
#   ./stack/db-rt/dx.sh test         # All 92 tests via real Rattle harness (~20 s)
#   ./stack/db-rt/dx.sh bench [100k|1m|all]  # -O3 SplitMix64 benchmark in Docker
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
ANTT=${ANTT:-"$ROOT/antt/target/release/antt"}
IMAGE=${RATTLE_IMAGE:-dmitriiz/rattle:latest}

cmd=${1:-proof}
shift || true

case "$cmd" in
  proof)
    exec "$ANTT" check "$HERE/proof-models/src"
    ;;
  proof-clean)
    exec "$ANTT" check --no-cache "$HERE/proof-models/src"
    ;;
  prove-2b)
    exec "$HERE/value-proved/prove.sh" check
    ;;
  verdict)
    exec "$HERE/value-proved/prove.sh" verdict
    ;;
  ablation)
    exec "$HERE/value-proved/prove.sh" ablation
    ;;
  build)
    exec docker run --rm --platform linux/amd64 \
      -v "$HERE:/src/db-rt:ro" \
      -e DB_RT_OPT="" \
      "$IMAGE" bash /src/db-rt/build.sh
    ;;
  build-o3)
    exec docker run --rm --platform linux/amd64 \
      -v "$HERE:/src/db-rt:ro" \
      -e DB_RT_OPT="-O3" \
      "$IMAGE" bash /src/db-rt/build.sh
    ;;
  test)
    exec docker run --rm --platform linux/amd64 \
      -v "$HERE:/src/db-rt:ro" \
      -v "$ROOT/rattle/bazel/harness:/harness:ro" \
      "$IMAGE" bash /src/db-rt/build.sh
    ;;
  bench)
    scale=${1:-all}
    exec docker run --rm --platform linux/amd64 \
      -v "$HERE:/src/db-rt:ro" \
      "$IMAGE" sh -c '
        set -e
        LIB=/opt/rattle/rattle/library
        LIBS=core,os,access,global,alloc,heap,std
        rattle build --unproved -O3 --crate-name bench_rt --output /tmp/bench_rt \
          --library-crates "$LIBS" \
          core="$LIB/core/src/lib.rt" \
          os="$LIB/os/src/lib.rt,core" \
          access="$LIB/access/src/lib.rt,core,os" \
          global="$LIB/global/src/lib.rt,core" \
          alloc="$LIB/alloc/src/lib.rt,core,global" \
          heap="$LIB/heap/src/lib.rt,core,access,os" \
          std="$LIB/std/src/lib.rt,core,access,alloc,global,heap,os" \
          db_rt=/src/db-rt/src/lib.rt,core,alloc,std \
          bench_rt=/src/db-rt/examples/bench_rt.rt,core,alloc,std,db_rt
        /tmp/bench_rt "$1"
      ' -- "$scale"
    ;;
  *)
    echo "usage: $0 {proof|proof-clean|prove-2b|verdict|ablation|build|build-o3|test|bench [100k|1m|all]}" >&2
    exit 2
    ;;
esac
