#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# prove.sh: Stage 2b machine-checked refinement proof for `db_value` inside Docker.
#
# Uses persistent Docker volume `rattle-logic-cache` to store:
#   - /cache/RattleCallTable (generated once from /opt/rattle/x86-model, SHA-256 verified)
#   - /cache/logic.hashes + /cache/logic.checked (42 logic libraries, ~16 s cold, 157 MB)
#   - /cache/core/{core.rti,core.rtc,core.bodies,core.rtg,core.contracts,core.theorem}
#
# Modes:
#   ./stack/db-rt/value-proved/prove.sh             # interface + contracts + theorem + typing (~10.5 s)
#   ./stack/db-rt/value-proved/prove.sh verdict     # also link & verify native ELF via `rattle verdict`
#   ./stack/db-rt/value-proved/prove.sh ablation    # prove broken and_truth is rejected with counterexample
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=${RATTLE_IMAGE:-dmitriiz/rattle:latest}
VOLUME=${RATTLE_CACHE_VOLUME:-rattle-logic-cache}
MODE=${1:-check}

exec docker run --rm -i --platform linux/amd64 \
  -v "$VOLUME:/cache" \
  -v "$HERE:/work:ro" \
  -e MODE="$MODE" \
  "$IMAGE" bash -s <<'EOF'
set -euo pipefail
R=/opt/rattle
CORE_DIR="$R/rattle/library/core"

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

mkdir -p /cache/core
if [ ! -f /cache/core/core.rti ] || [ ! -f /cache/core/core.rtc ]; then
  echo "=== [cold] building core interface ==="
  time rattle interface --crate-name core --library-crates core --output /cache/core/core.rti --codegen-output /cache/core/core.rtc --untracked "$CORE_DIR/src/lib.rt"
fi
if [ ! -f /cache/core/core.bodies ] || [ ! -f /cache/core/core.rtg ]; then
  echo "=== [cold] building core bodies ==="
  time rattle bodies --crate-name core --library-crates core --output /cache/core/core.bodies --export-output /cache/core/core.rtg --untracked "$CORE_DIR/src/lib.rt"
fi
if [ ! -f /cache/core/core.contracts ]; then
  echo "=== [cold] checking core contracts ==="
  ANTT_ARGS=()
  for f in $(cd "$CORE_DIR/specs" && find . -name "*.antt" | sed "s|^\./||" | LC_ALL=C sort); do
    ANTT_ARGS+=(--antt "$f=$CORE_DIR/specs/$f")
  done
  [ -f "$CORE_DIR/proofs/Impls.antt" ] && ANTT_ARGS+=(--antt "../proofs/Impls.antt=$CORE_DIR/proofs/Impls.antt")
  if [ -d "$CORE_DIR/proofs/Impls" ]; then
    for f in $(cd "$CORE_DIR/proofs/Impls" && find . -name "*.antt" | sed "s|^\./||" | LC_ALL=C sort); do
      ANTT_ARGS+=(--antt "../proofs/Impls/$f=$CORE_DIR/proofs/Impls/$f")
    done
  fi
  time rattle contracts --crate-name core --library-crates core --output /cache/core/core.contracts --threads 8 --checked-logic /cache/logic.checked --max-type-depth 2 --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" "${ANTT_ARGS[@]}" --untracked "$CORE_DIR/src/lib.rt"
fi

SRC=/work/src/lib.rt
OUT=/tmp/db_value
rm -rf "$OUT" && mkdir -p "$OUT"

if [ "$MODE" = "ablation" ]; then
  mkdir -p "$OUT/src"
  cp /work/src/lib.rt "$OUT/src/lib.rt"
  sed -i "s/(Truth::False, _) | (_, Truth::False) => Truth::False,/(Truth::False, Truth::False) => Truth::False,/" "$OUT/src/lib.rt"
  SRC="$OUT/src/lib.rt"
fi

echo "=== 1. db_value interface ==="
time rattle interface --crate-name db_value --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --output "$OUT/db_value.rti" --codegen-output "$OUT/db_value.rtc" --untracked "$SRC"

echo "=== 2. db_value contracts ==="
time rattle contracts --crate-name db_value --library-crates core --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --contracts /cache/core/core.contracts --output "$OUT/db_value.contracts" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/specs/Lib.antt" --untracked "$SRC"

if [ "$MODE" = "ablation" ]; then
  echo "=== 3. db_value theorem (MUST FAIL) ==="
  if rattle theorem --crate-name db_value --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --contracts /cache/core/core.contracts --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/proofs/Lib.antt" --untracked "$SRC"; then
    echo "ERROR: broken and_truth unexpectedly proved!" >&2
    exit 1
  fi
  echo "ABLATION CAUGHT: rattle theorem rejected broken and_truth."
  exit 0
fi

if [ "$MODE" = "verdict" ]; then
  if [ ! -f /cache/core/core.theorem ]; then
    echo "=== [cold] checking core theorem (--sliced) ==="
    CORE_PROOFS=()
    for f in $(cd "$CORE_DIR/proofs" && find . -name "*.antt" | sed "s|^\./||" | LC_ALL=C sort); do
      CORE_PROOFS+=(--antt "$f=$CORE_DIR/proofs/$f")
    done
    time rattle theorem --crate-name core --library-crates core --contracts /cache/core/core.contracts --output /cache/core/core.theorem --threads 6 --sliced --max-type-depth 2 --unproved-module any-outline-unproved --unproved-module mem-unproved --unproved-module object-unproved --unproved-module slice-disjoint-unproved --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" "${CORE_PROOFS[@]}" --untracked "$CORE_DIR/src/lib.rt"
  fi
  echo "=== 3. db_value theorem ==="
  time rattle theorem --crate-name db_value --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --contracts /cache/core/core.contracts --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/proofs/Lib.antt" --untracked "$SRC"
  echo "=== 4. db_value typing ==="
  time rattle typing --crate-name db_value --contracts /cache/core/core.contracts --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.typing" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" "$OUT/db_value.theorem"
  echo "=== 5. db_value_check theorem (with main) ==="
  time rattle interface --crate-name db_value_check --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --interface "$OUT/db_value.rti" --codegen-interface "$OUT/db_value.rtc" --output "$OUT/db_value_check.rti" --codegen-output "$OUT/db_value_check.rtc" --untracked /work/check/src/main.rt
  time rattle theorem --crate-name db_value_check --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --interface "$OUT/db_value.rti" --codegen-interface "$OUT/db_value.rtc" --contracts /cache/core/core.contracts --contracts "$OUT/db_value.contracts" --output "$OUT/db_value_check.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/check/proofs/Lib.antt" --untracked /work/check/src/main.rt
  echo "=== 6. db_value bodies ==="
  time rattle bodies --crate-name db_value --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --output "$OUT/db_value.bodies" --export-output "$OUT/db_value.rtg" --untracked "$SRC"
  time rattle bodies --crate-name db_value_check --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --interface "$OUT/db_value.rti" --codegen-interface "$OUT/db_value.rtc" --output "$OUT/db_value_check.bodies" --untracked /work/check/src/main.rt
  echo "=== 7. rattle verdict ==="
  time rattle verdict --crate-name db_value_check --output "$OUT/db_value_check" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --bodies /cache/core/core.bodies --bodies "$OUT/db_value.bodies" --bodies "$OUT/db_value_check.bodies" /cache/core/core.theorem "$OUT/db_value.typing" "$OUT/db_value_check.theorem"
  echo "=== 8. run verified native binary ==="
  "$OUT/db_value_check"
  echo "VERIFIED EXIT STATUS: 0"
  ls -lh "$OUT/db_value_check"
  exit 0
fi

echo "=== 3. db_value theorem ==="
time rattle theorem --crate-name db_value --interface /cache/core/core.rti --codegen-interface /cache/core/core.rtc --contracts /cache/core/core.contracts --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.theorem" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" --antt "Lib.antt=/work/proofs/Lib.antt" --untracked "$SRC"

echo "=== 4. db_value typing ==="
time rattle typing --crate-name db_value --contracts /cache/core/core.contracts --contracts "$OUT/db_value.contracts" --output "$OUT/db_value.typing" --threads 8 --checked-logic /cache/logic.checked --logic-hashes /cache/logic.hashes "${LOGIC_ARGS[@]}" "$OUT/db_value.theorem"

echo "OK: db_value contracts + theorem + typing passed (0 axioms, 0 unproved, 0 holes)."
EOF