#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# build.sh: compiles and tests the pure-.rt `db_rt` crate using the real
# self-hosted Rattle compiler (x86-64 Linux, e.g. `docker.io/dmitriiz/rattle:latest`).
#
# Usage (from host with Docker):
#   docker run --rm --platform linux/amd64 \
#     -v "$(pwd)/stack/db-rt:/src/db-rt:ro" \
#     -v "$(pwd)/rattle/bazel/harness:/harness:ro" \
#     dmitriiz/rattle:latest bash /src/db-rt/build.sh
#
# Or directly inside an environment that has `rattle` on PATH and RATTLE_LIB
# pointing at `rattle/library`.
#
# Note: this build uses `--unproved`; no AnTT theorem covers `db_rt` yet.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
RATTLE_LIB=${RATTLE_LIB:-/opt/rattle/rattle/library}
HARNESS=${HARNESS:-/harness}
OUT=${DB_RT_OUT:-/tmp/db-rt-out}
OPT=${DB_RT_OPT:-}
LIBS=core,os,access,global,alloc,heap,std

rm -rf "$OUT"
mkdir -p "$OUT/std" "$OUT/lib" "$OUT/tests" "$OUT/prog"

echo "== [1/4] Building Rattle db-rt CLI binary (--unproved ${OPT:-dev}) =="
rattle build --unproved ${OPT:+$OPT} --crate-name db_rt_bin --output "$OUT/db-rt" \
  --library-crates "$LIBS" \
  core="$RATTLE_LIB/core/src/lib.rt" \
  os="$RATTLE_LIB/os/src/lib.rt,core" \
  access="$RATTLE_LIB/access/src/lib.rt,core,os" \
  global="$RATTLE_LIB/global/src/lib.rt,core" \
  alloc="$RATTLE_LIB/alloc/src/lib.rt,core,global" \
  heap="$RATTLE_LIB/heap/src/lib.rt,core,access,os" \
  std="$RATTLE_LIB/std/src/lib.rt,core,access,alloc,global,heap,os" \
  db_rt="$HERE/src/lib.rt,core,alloc,std" \
  db_rt_bin="$HERE/src/main.rt,core,alloc,std,db_rt"
ls -lh "$OUT/db-rt"

echo "== [2/4] Smoke-testing db-rt binary =="
"$OUT/db-rt" "$OUT/smoke.db" "CREATE TABLE item (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price INTEGER)"
"$OUT/db-rt" "$OUT/smoke.db" "INSERT INTO item VALUES (1, 'tea', 3), (2, 'cake', -9223372036854775808), (3, 'bread', 2)"
"$OUT/db-rt" "$OUT/smoke.db" "SELECT id, name, price FROM item ORDER BY price"
"$OUT/db-rt" "$OUT/smoke.db" "SELECT COUNT(*), SUM(price) FROM item"

if [ ! -f "$HARNESS/plain.rt" ]; then
  echo "note: $HARNESS/plain.rt not found; skipping unit-test harness run"
  exit 0
fi

echo "== [3/4] Building stdlib interfaces and db_rt --tests =="
build_lib() {
  local name=$1 root=$2
  shift 2
  local opts="" exps="" d
  for d in "$@"; do
    opts="$opts --interface $OUT/std/$d.rti --codegen-interface $OUT/std/$d.rtc"
    exps="$exps $OUT/std/$d.rtg"
  done
  rattle interface --library-crates "$LIBS" --crate-name "$name" --output "$OUT/std/$name.rti" --codegen-output "$OUT/std/$name.rtc" $opts "$root"
  rattle bodies    --library-crates "$LIBS" --crate-name "$name" --output "$OUT/std/$name.rtb" --export-output "$OUT/std/$name.rtg" $opts "$root"
  rattle object    --library-crates "$LIBS" --crate-name "$name" --output "$OUT/std/$name.rto" "$OUT/std/$name.rtb" $exps
}

build_lib core   "$RATTLE_LIB/core/src/lib.rt"
build_lib os     "$RATTLE_LIB/os/src/lib.rt" core
build_lib access "$RATTLE_LIB/access/src/lib.rt" core os
build_lib global "$RATTLE_LIB/global/src/lib.rt" core
build_lib alloc  "$RATTLE_LIB/alloc/src/lib.rt" core global
build_lib heap   "$RATTLE_LIB/heap/src/lib.rt" core access os
build_lib std    "$RATTLE_LIB/std/src/lib.rt" core access alloc global heap os

STD_OPTS="--interface $OUT/std/core.rti --codegen-interface $OUT/std/core.rtc --interface $OUT/std/alloc.rti --codegen-interface $OUT/std/alloc.rtc --interface $OUT/std/std.rti --codegen-interface $OUT/std/std.rtc"
STD_EXPS="$OUT/std/core.rtg $OUT/std/os.rtg $OUT/std/access.rtg $OUT/std/global.rtg $OUT/std/alloc.rtg $OUT/std/heap.rtg $OUT/std/std.rtg"
STD_OBJS="$OUT/std/core.rto $OUT/std/os.rto $OUT/std/access.rto $OUT/std/global.rto $OUT/std/alloc.rto $OUT/std/heap.rto $OUT/std/std.rto"

rattle interface --library-crates "$LIBS" --crate-name db_rt --tests --output "$OUT/tests/db_rt.rti" --codegen-output "$OUT/tests/db_rt.rtc" $STD_OPTS "$HERE/src/lib.rt"
rattle bodies    --library-crates "$LIBS" --crate-name db_rt --tests --output "$OUT/tests/db_rt.rtb" --export-output "$OUT/tests/db_rt.rtg" $STD_OPTS "$HERE/src/lib.rt"
rattle object    --library-crates "$LIBS" --crate-name db_rt --tests --output "$OUT/tests/db_rt.rto" "$OUT/tests/db_rt.rtb" $STD_EXPS
rattle test-list --library-crates "$LIBS" --crate-name db_rt --tests --output "$OUT/tests/list.txt" $STD_OPTS "$HERE/src/lib.rt"

H_OPTS="$STD_OPTS --interface $OUT/tests/db_rt.rti --codegen-interface $OUT/tests/db_rt.rtc"
H_EXPS="$STD_EXPS $OUT/tests/db_rt.rtg"
H_OBJS="$STD_OBJS $OUT/tests/db_rt.rto"
rattle interface --library-crates "$LIBS" --crate-name harness --output "$OUT/prog/h.rti" --codegen-output "$OUT/prog/h.rtc" $H_OPTS "$HARNESS/plain.rt"
rattle bodies    --library-crates "$LIBS" --crate-name harness --output "$OUT/prog/h.rtb" --export-output "$OUT/prog/h.rtg" $H_OPTS "$HARNESS/plain.rt"
rattle object    --library-crates "$LIBS" --crate-name harness --output "$OUT/prog/h.rto" "$OUT/prog/h.rtb" $H_EXPS
rattle link --unproved --library-crates "$LIBS" --crate-name harness --output "$OUT/prog/harness" $H_OBJS "$OUT/prog/h.rto"

echo "== [4/4] Running all db_rt tests (expecting exit 50 = protocol::PASSED) =="
pass=0; fail=0; skip=0
while IFS= read -r line; do
  set -- $line
  id=$1; name=$2; how=${3:-ok}
  if [ "$how" = "ignore" ] || [ "$how" = "ignored" ]; then
    skip=$((skip + 1))
    continue
  fi
  rc=0
  timeout 30 "$OUT/prog/harness" "$id" >/dev/null 2>&1 || rc=$?
  if [ "$rc" -eq 50 ]; then
    pass=$((pass + 1))
  else
    echo "FAIL (exit $rc): $name"
    fail=$((fail + 1))
  fi
done < "$OUT/tests/list.txt"
echo "db_rt: $pass passed; $fail failed; $skip ignored"
[ "$fail" -eq 0 ]
