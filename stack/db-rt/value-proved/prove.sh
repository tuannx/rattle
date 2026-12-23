#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# prove.sh: Zero-`core` Stage 2b proof & verdict runner using a persistent warm
# Docker container (`rattle-dx`) and step `.cache` directories.
#
# Zero `core`, zero `std`, zero `alloc`, zero axioms, zero `unproved`, zero holes
# from root `db_value` all the way through `db_value_check` -> `rattle verdict`.
#
# Modes:
#   ./stack/db-rt/value-proved/prove.sh check       # interface + contracts + theorem + typing
#   ./stack/db-rt/value-proved/prove.sh verdict     # full chain -> verified x86-64 ELF, run & assert 0
#   ./stack/db-rt/value-proved/prove.sh try <fn>    # fast --trial --only <fn> --no-callees
#   ./stack/db-rt/value-proved/prove.sh ablation    # verify 3 mutations (and_truth, fits_rows, schema_ok) are rejected
#   ./stack/db-rt/value-proved/prove.sh bench       # zero-core -O3 microbenchmark (10M mixed kernel ops)
#   ./stack/db-rt/value-proved/prove.sh fresh       # clear /tmp/db_value_zc caches and run verdict
#   ./stack/db-rt/value-proved/prove.sh stop        # stop & remove warm container `rattle-dx`
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=${RATTLE_IMAGE:-dmitriiz/rattle:latest}
VOLUME=${RATTLE_CACHE_VOLUME:-rattle-logic-cache}
CONTAINER=${RATTLE_DX_CONTAINER:-rattle-dx}
MODE=${1:-check}
ARG=${2:-}

if [ "$MODE" = "stop" ]; then
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  echo "Stopped warm container $CONTAINER"
  exit 0
fi

# Start persistent warm container lazily so subsequent calls use `docker exec`.
if ! docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -qx true; then
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  docker run -d --name "$CONTAINER" --platform linux/amd64 \
    -v "$VOLUME:/cache" \
    -v "$HERE:/work:ro" \
    "$IMAGE" sleep infinity >/dev/null
fi

exec docker exec -i -e MODE="$MODE" -e ARG="$ARG" "$CONTAINER" bash -s <<'EOF'
set -euo pipefail
R=/opt/rattle

init_call_table() {
  perl -e '
use strict; use warnings;
use File::Path qw(make_path remove_tree);
use File::Basename qw(dirname);
use Digest::SHA qw(sha256_hex);

my $R = "/opt/rattle";
my $MODEL = "$R/x86-model";
my $LOCK = "$R/rattle/logic/linux/table/model.lock";
my $OUT = "/cache/RattleCallTable/src";

remove_tree("/cache/RattleCallTable") if -d "/cache/RattleCallTable";
make_path($OUT);

sub without_license {
    my ($text) = @_;
    if ($text =~ /^-- Copyright /) {
        my @lines = split(/\n/, $text, -1);
        for (my $at = 0; $at < @lines; $at++) {
            if ($lines[$at] =~ /^-- (SPDX-License-Identifier|Modified by): / || $lines[$at] =~ /^-- Modified by /) {
                return join("\n", @lines[$at+1 .. $#lines]);
            }
            last unless $lines[$at] =~ /^--/;
        }
    }
    return $text;
}

sub renamed {
    my ($text) = @_;
    for my $theirs ("X86", "X86User") {
        my @parts = split(/\Q$theirs.\E/, $text, -1);
        my @out = ($parts[0]);
        for (my $i = 0; $i < $#parts; $i++) {
            my ($before, $after) = ($parts[$i], $parts[$i+1]);
            my $is_path = ($after =~ /^[A-Z]/) && ($before !~ /[A-Za-z0-9_]$/);
            push @out, ($is_path ? "RattleCallTable" : $theirs) . "." . $after;
        }
        $text = join("", @out);
    }
    return $text;
}

my (%children, %order);
open my $lf, "<", $LOCK or die $!;
while (my $raw = <$lf>) {
    $raw =~ s/\r?\n$//;
    next unless $raw;
    my ($expected, $path) = split(/  /, $raw, 2);
    open my $sf, "<:raw", "$MODEL/$path" or die "$MODEL/$path: $!";
    local $/;
    my $content = <$sf>;
    close $sf;
    my $stripped = without_license($content);
    my $actual = sha256_hex($stripped);
    die "sha256 mismatch for $path: $actual != $expected\n" unless $actual eq $expected;

    my @segs = split(/\//, $path, 4);
    my $module = $segs[3];
    my $dest = "$OUT/$module";
    make_path(dirname($dest));
    open my $df, ">:raw", $dest or die "$dest: $!";
    print $df renamed($stripped);
    close $df;

    my $parent = "src";
    (my $mod_no_ext = $module) =~ s/\.antt$//;
    for my $part (split(/\//, $mod_no_ext)) {
        my $line = "pub mod $part\n";
        if (!$children{$parent}{$line}++) {
            push @{$order{$parent}}, $line;
        }
        $parent .= "/$part";
    }
}
close $lf;

for my $parent (keys %order) {
    my $p_antt = "/cache/RattleCallTable/$parent.antt";
    next if -e $p_antt;
    my $lib = "/cache/RattleCallTable/$parent/Lib.antt";
    make_path(dirname($lib));
    open my $of, ">:raw", $lib or die "$lib: $!";
    print $of join("", @{$order{$parent}});
    close $of;
}
'
}

LIBS=(
  "std=$R/antt/lib/src"
  "native=$R/antt/lib/native/src"
  "collections=$R/antt/port/collections/src"
  "seplogic=$R/antt/port/seplogic/src"
  "RattleIntegers=$R/rattle/logic/semantics/integers/src"
  "RattleTrees=$R/rattle/logic/semantics/trees/src"
  "RattleIeee=$R/rattle/logic/semantics/ieee/src"
  "RattleLanguage=$R/rattle/logic/semantics/language/src"
  "RattleTypeCheck=$R/rattle/logic/guarantees/typecheck/src"
  "RattleMemory=$R/rattle/logic/semantics/memory/src"
  "RattleDenotation=$R/rattle/logic/semantics/denotation/src"
  "RattleMachine=$R/rattle/logic/semantics/machine/src"
  "RattleGuarantees=$R/rattle/logic/guarantees/src"
  "RattleLinuxInputs=$R/rattle/logic/linux/inputs/src"
  "RattleAssembly=$R/rattle/logic/assembly/src"
  "RattleRoutines=$R/rattle/logic/routines/src"
  "RattleCallTable=/cache/RattleCallTable/src"
  "RattleLinux=$R/rattle/logic/linux/calls/src"
  "RattleAssertions=$R/rattle/logic/assertions/src"
  "RattleTriples=$R/rattle/logic/triples/src"
  "RattleOwnership=$R/rattle/logic/ownership/src"
  "RattleSpecs=$R/rattle/logic/specs/src"
  "RattleLinuxSignatures=$R/rattle/logic/linux/signatures/src"
  "RattleDescriptions=$R/rattle/logic/descriptions/src"
  "RattleGenerated=$R/rattle/logic/generated/src"
  "RattleSep=$R/rattle/logic/sep/src"
  "RattleTypes=$R/rattle/logic/types/src"
  "RattleContracts=$R/rattle/logic/contracts/src"
  "RattleStatements=$R/rattle/logic/statements/src"
  "RattleCoroutines=$R/rattle/logic/coroutines/src"
  "RattleTyping=$R/rattle/logic/typing/src"
  "RattleFutures=$R/rattle/logic/futures/src"
  "RattleGlue=$R/rattle/logic/glue/src"
  "reals=$R/antt/lib/reals/src"
  "RattleFloats=$R/rattle/logic/floats/src"
  "RattleForeign=$R/rattle/logic/foreign/src"
  "RattleSwapping=$R/rattle/logic/swapping/src"
  "text=$R/antt/lib/native-text/src"
  "RattleChecker=$R/rattle/logic/checker/src"
  "RattleLinuxDescriptors=$R/rattle/logic/linux/descriptors/src"
  "RattleReordering=$R/rattle/logic/reordering/src"
  "RattleLinuxHost=$R/rattle/logic/linux/host/src"
)

if [ ! -d /cache/RattleCallTable/src ]; then
  echo "=== [cold] generating RattleCallTable from x86-model ==="
  init_call_table
fi

LOGIC_ARGS=()
if [ ! -f /cache/logic.hashes ]; then
  rm -f /cache/logic.hashes
  for entry in "${LIBS[@]}"; do
    name="${entry%%=*}"
    dir="${entry#*=}"
    mapfile -t files < <(cd "$dir" && find . -name "*.antt" | sed "s|^\./||" | LC_ALL=C sort)
    bash "$R/rattle/bazel/hash_library.sh" "$name" "$dir" "${files[@]}" >> /cache/logic.hashes
  done
fi
for entry in "${LIBS[@]}"; do
  LOGIC_ARGS+=(--logic "$entry")
done

if [ ! -d /cache/logic.checked ]; then
  echo "=== [cold] checking 42 logic libraries into /cache/logic.checked ==="
  time rattle logic --crate-name linux_logic --output /cache/logic.checked --threads 8 --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}"
fi

OUT=/tmp/db_value_zc
if [ "$MODE" = "fresh" ]; then
  rm -rf "$OUT"
  MODE=verdict
fi
mkdir -p "$OUT"
SRC=/work/src/lib.rt

if [ "$MODE" = "ablation" ]; then
  run_mutation() {
    local label="$1" perl_expr="$2"
    local ABL="/tmp/db_value_abl_${label}"
    rm -rf "$ABL" && mkdir -p "$ABL/src"
    cp /work/src/lib.rt "$ABL/src/lib.rt"
    perl -0777 -i -pe "$perl_expr" "$ABL/src/lib.rt"
    if cmp -s /work/src/lib.rt "$ABL/src/lib.rt"; then
      echo "ERROR: mutation '$label' did not apply!" >&2
      exit 1
    fi
    echo "=== ablation [$label]: interface + contracts + theorem (MUST FAIL) ==="
    rattle interface --crate-name db_value --output "$ABL/db_value.rti" --codegen-output "$ABL/db_value.rtc" --untracked "$ABL/src/lib.rt"
    rattle contracts --crate-name db_value --output "$ABL/db_value.contracts" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/specs/Lib.antt" --untracked "$ABL/src/lib.rt"
    set +e
    local msg
    msg=$(rattle theorem --crate-name db_value --contracts "$ABL/db_value.contracts" --output "$ABL/db_value.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/proofs/Lib.antt" --untracked "$ABL/src/lib.rt" 2>&1)
    local rc=$?
    set -e
    if [ "$rc" -eq 0 ]; then
      echo "ERROR: mutation '$label' unexpectedly proved!" >&2
      exit 1
    fi
    echo "$msg" | grep -E "error:|goal |-- at " | head -n 6
    echo "ABLATION CAUGHT [$label] (exit $rc)"
  }
  run_mutation and_truth 's/(Truth::False => match b \{\s+Truth::Unknown => )Truth::False/$1Truth::Unknown/'
  run_mutation fits_rows 's/n <= left \/ each/n < left \/ each/'
  run_mutation schema_ok 's/!primary_key \|\| not_null/true/'
  echo "ALL 3/3 ABLATION MUTATIONS CAUGHT!"
  exit 0
fi

if [ "$MODE" = "bench" ]; then
  echo "=== zero-core -O3 microbenchmark (10,000,000 mixed kernel iters) ==="
  time rattle build --unproved -O3 --crate-name db_value_bench --output "$OUT/db_value_bench" \
    db_value=/work/src/lib.rt \
    db_value_bench=/work/bench/src/main.rt,db_value
  t0=$(date +%s%N)
  "$OUT/db_value_bench"
  t1=$(date +%s%N)
  ns=$((t1 - t0))
  ms=$(awk "BEGIN { printf \"%.2f\", $ns / 1000000 }")
  ns_iter=$(awk "BEGIN { printf \"%.2f\", $ns / 10000000 }")
  mops=$(awk "BEGIN { printf \"%.1f\", 10000000 / ($ns / 1000000000) / 1000000 }")
  echo "10M iters (8 kernel calls/iter = 80M calls): ${ms} ms (${ns_iter} ns/iter, ${mops} M iters/s)"
  ls -lh "$OUT/db_value_bench"
  exit 0
fi

# Fast inner-loop single-function check: keeps step .cache warm & skips writing .theorem.
if [ "$MODE" = "try" ]; then
  if [ -z "$ARG" ]; then
    echo "usage: prove.sh try <fn-prefix>" >&2
    exit 2
  fi
  if [ ! -f "$OUT/db_value.contracts" ] || [ /work/src/lib.rt -nt "$OUT/db_value.contracts" ] || [ /work/specs/Lib.antt -nt "$OUT/db_value.contracts" ]; then
    echo "=== [refresh] db_value contracts ==="
    time rattle contracts --crate-name db_value --output "$OUT/db_value.contracts" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/specs/Lib.antt" --untracked "$SRC"
  fi
  echo "=== trial: --only $ARG --no-callees ==="
  time rattle theorem --crate-name db_value --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.trial" --trial --only "$ARG" --no-callees --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/proofs/Lib.antt" --untracked "$SRC"
  echo "TRIAL OK: $ARG"
  exit 0
fi

echo "=== 1. db_value interface (zero-core) ==="
time rattle interface --crate-name db_value --output "$OUT/db_value.rti" --codegen-output "$OUT/db_value.rtc" --untracked "$SRC"

echo "=== 2. db_value contracts (zero-core) ==="
time rattle contracts --crate-name db_value --output "$OUT/db_value.contracts" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/specs/Lib.antt" --untracked "$SRC"

echo "=== 3. db_value theorem (zero-core) ==="
time rattle theorem --crate-name db_value --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/proofs/Lib.antt" --untracked "$SRC"

echo "=== 4. db_value typing (zero-core) ==="
time rattle typing --crate-name db_value --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.typing" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" "$OUT/db_value.theorem"

if [ "$MODE" = "verdict" ]; then
  echo "=== 5. db_value_check interface + theorem (zero-core) ==="
  time rattle interface --crate-name db_value_check --interface "$OUT/db_value.rti" --codegen-interface "$OUT/db_value.rtc" --output "$OUT/db_value_check.rti" --codegen-output "$OUT/db_value_check.rtc" --untracked /work/check/src/main.rt
  time rattle theorem --crate-name db_value_check --interface "$OUT/db_value.rti" --codegen-interface "$OUT/db_value.rtc" --contracts "$OUT/db_value.contracts" --output "$OUT/db_value_check.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/check/proofs/Lib.antt" --untracked /work/check/src/main.rt

  echo "=== 6. bodies (zero-core) ==="
  time rattle bodies --crate-name db_value --output "$OUT/db_value.bodies" --export-output "$OUT/db_value.rtg" --untracked "$SRC"
  time rattle bodies --crate-name db_value_check --interface "$OUT/db_value.rti" --codegen-interface "$OUT/db_value.rtc" --output "$OUT/db_value_check.bodies" --untracked /work/check/src/main.rt

  echo "=== 7. rattle verdict (zero-core) ==="
  time rattle verdict --crate-name db_value_check --output "$OUT/db_value_check" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --bodies "$OUT/db_value.bodies" --bodies "$OUT/db_value_check.bodies" "$OUT/db_value.typing" "$OUT/db_value_check.theorem"

  echo "=== 8. execute verified zero-core ELF ==="
  "$OUT/db_value_check"
  echo "ZERO-CORE VERIFIED EXIT STATUS: 0"
  ls -lh "$OUT/db_value_check" "$OUT/db_value.contracts" "$OUT/db_value.theorem" "$OUT/db_value.typing"
  exit 0
fi

echo "OK: zero-core db_value contracts + theorem + typing passed (0 deps, 0 axioms, 0 unproved, 0 holes)."
EOF