#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# dx.sh: fast, lightweight developer loop for `stack/db-rt`.
#
#   ./stack/db-rt/dx.sh proof            # AnTT warm-cache check (~0.03 s)
#   ./stack/db-rt/dx.sh proof-clean      # AnTT full --no-cache check (~0.63 s)
#   ./stack/db-rt/dx.sh try <fn>         # Zero-core --trial --only <fn> --no-callees (warm sidecar)
#   ./stack/db-rt/dx.sh prove-2b         # Zero-core Stage 2b contracts+theorem+typing (warm sidecar)
#   ./stack/db-rt/dx.sh verdict          # Zero-core full rattle verdict -> verified ELF (warm sidecar)
#   ./stack/db-rt/dx.sh verdict-fresh    # Same with empty /tmp/db_value_zc caches
#   ./stack/db-rt/dx.sh ablation         # Confirm 3 mutations (and_truth/fits_rows/schema_ok) are rejected
#   ./stack/db-rt/dx.sh bench-2b         # Zero-core -O3 kernel microbenchmark (10M iters)
#   ./stack/db-rt/dx.sh stop             # Stop & remove warm container `rattle-dx`
#   ./stack/db-rt/dx.sh build            # Rattle dev build in Docker (~3 s)
#   ./stack/db-rt/dx.sh build-o3         # Rattle -O3 build in Docker (~5 s)
#   ./stack/db-rt/dx.sh inc              # Interactive `rattle build --incremental` session
#   ./stack/db-rt/dx.sh test             # All 92 tests via real Rattle harness (~20 s)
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
  try)
    exec "$HERE/value-proved/prove.sh" try "${1:-}"
    ;;
  prove-2b)
    exec "$HERE/value-proved/prove.sh" check
    ;;
  verdict)
    exec "$HERE/value-proved/prove.sh" verdict
    ;;
  verdict-fresh)
    exec "$HERE/value-proved/prove.sh" fresh
    ;;
  ablation)
    exec "$HERE/value-proved/prove.sh" ablation
    ;;
  bench-2b)
    exec "$HERE/value-proved/prove.sh" bench
    ;;
  stop)
    exec "$HERE/value-proved/prove.sh" stop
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
  inc)
    # Feed a newline on stdin to trigger an incremental rebuild (prints `ok` or `failed`).
    exec docker run --rm -i --platform linux/amd64 \
      -v "$HERE:/src/db-rt:ro" \
      "$IMAGE" sh -c '
        LIB=/opt/rattle/rattle/library
        LIBS=core,os,access,global,alloc,heap,std
        exec rattle build --unproved --incremental --crate-name db_rt_cli --output /tmp/db_rt \
          --library-crates "$LIBS" \
          core="$LIB/core/src/lib.rt" \
          os="$LIB/os/src/lib.rt,core" \
          access="$LIB/access/src/lib.rt,core,os" \
          global="$LIB/global/src/lib.rt,core" \
          alloc="$LIB/alloc/src/lib.rt,core,global" \
          heap="$LIB/heap/src/lib.rt,core,access,os" \
          std="$LIB/std/src/lib.rt,core,access,alloc,global,heap,os" \
          db_rt=/src/db-rt/src/lib.rt,core,alloc,std \
          db_rt_cli=/src/db-rt/src/main.rt,core,alloc,std,db_rt
      '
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
    echo "usage: $0 {proof|proof-clean|try <fn>|prove-2b|verdict|verdict-fresh|ablation|bench-2b|stop|build|build-o3|inc|test|bench [100k|1m|all]}" >&2
    exit 2
    ;;
esac