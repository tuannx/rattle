# db-rt

Standalone **pure `.rt`** port of [`stack/db`](../db/README.md), compiled exclusively with the self-hosted Rattle compiler (no `rustc`, no Cargo, no external crates).

`stack/db/src/*.rs` is intentionally left untouched so `stack/test.sh`, `stack/test.ps1`, `stack/controls.py`, `stack/migrate`, and `stack/notes` continue to build cleanly on every platform.

## Status

- **Stage 1 (verified):** `#![dialect(Rust)]`, 20 `.rt` source and test files, built and verified with **`--unproved`** under `docker.io/dmitriiz/rattle:latest` (535 KB native binary, `90 passed; 0 failed; 2 ignored`).
- **Stage 2a (verified — model-level AnTT proofs):** [`proof-models/`](proof-models/src/Lib.antt) proves **51 declarations across 5 `.antt` modules (0 rejected, 0 holes)** using the real AnTT checker (`antt check --no-cache`, 0.57 s):
  - `ValueModel.antt` (19): strict typing (`fits`), `truth`/`of_truth` round-trip, text truth error, `rank` ordering.
  - `Logic.antt` (16): Kleene 3-valued logic laws (`not` involutive, `and`/`or` commutative & absorbing, De Morgan, `WHERE` keeps only `TTrue`).
  - `Aggregate.antt` (12): `NULL`-skipping, empty-group `NULL`/`0`, `opt-add` commutativity/associativity, append homomorphisms for `sql-sum` and `sql-count`.
  - `FileBounds.antt` (4): pre-allocation guard (`n ≤ left / suc each → n * suc each ≤ left`) and `primary_key => not_null`.
- **Stage 2b (verified — machine-checked refinement & verdict):** [`value-proved/`](value-proved/src/lib.rt) links `.rt` function bodies (`#![targets("x86_64-linux")]`, `#![total(derives)]`, `#[total]`) directly to [`value-proved/specs/Lib.antt`](value-proved/specs/Lib.antt) via `ensures { result ≡ specs.* }` across all 8 core value/logic functions (`fits`, `rank`, `of_truth`, `truth_int`, `not_truth`, `and_truth`, `or_truth`, `keeps`).
  - Full chain passed with **0 axioms, 0 `unproved`, 0 holes** in `db_value` / `db_value_check` (upstream `core.theorem --sliced` uses its standard 4 `--unproved-module` flags from `rattle/library/core/BUILD.bazel`):
    - `db_value`: `interface` 0.23 s → `contracts` 3.43 s → `theorem` 5.25 s → `typing` 2.09 s (**~11.0 s total**)
    - `db_value_check` ([`check/src/main.rt`](value-proved/check/src/main.rt), `ensures { result ≡ 0 }`): `interface` 0.12 s → `theorem` 4.23 s → `bodies` 0.41 s → **`rattle verdict` 2.97 s** → **78 KB** verified x86-64 Linux ELF, exited `0` (**~18.7 s total** with cached `rattle-logic-cache`).
  - Cold one-time Docker volume `rattle-logic-cache` (`RattleCallTable` generated from `/opt/rattle/x86-model` with SHA-256 verification against `model.lock` + 42 logic libraries): `rattle logic` **16.26 s** (157 MB), `core.contracts` **40.10 s**, `core.theorem --sliced` **3m42.58 s**.
  - Ablation verified: mutating `and_truth` to drop `(Truth::False, _) | (_, Truth::False)` makes `rattle theorem` reject the crate with counterexample `(False, Unknown) -> Unknown ≠ False`.
  - Scope note: Stage 2b currently proves the value-typing & 3-valued logic kernel (`value-proved/`); the rest of `stack/db-rt/src/*.rt` (parser, executor, joins, file codec) remains Stage 1 (`--unproved`) + Stage 2a model proofs (`proof-models/`).

## Verify AnTT proofs

```sh
./antt/target/release/antt check --no-cache stack/db-rt/proof-models/src
```

Note: `proof-models/` checks abstract invariants matching `stack/db` / `stack/db-rt`; it does not yet claim a refinement theorem over the compiled machine code.

## Fast DX (`dx.sh`)

```sh
./stack/db-rt/dx.sh proof         # AnTT warm-cache check (~0.03 s)
./stack/db-rt/dx.sh proof-clean   # AnTT full --no-cache check (~0.63 s)
./stack/db-rt/dx.sh prove-2b      # Stage 2b rattle contracts+theorem+typing (~11.0 s)
./stack/db-rt/dx.sh verdict       # Full Stage 2b rattle verdict -> 78 KB verified ELF (~18.7 s)
./stack/db-rt/dx.sh ablation      # Confirm broken and_truth is rejected by rattle theorem
./stack/db-rt/dx.sh build         # Rattle dev build in Docker (~3 s)
./stack/db-rt/dx.sh build-o3      # Rattle -O3 build in Docker (~5 s)
./stack/db-rt/dx.sh test          # All 92 tests via real Rattle harness (~20 s)
./stack/db-rt/dx.sh bench all     # SplitMix64 100K/1M -O3 benchmark in Docker
```

## Measured performance (`SplitMix64(0xA17_5EED_0000_0001)`, Apple M1 Max)

| Metric | `db-rt` (`rattle dev`) | `db-rt` (`rattle -O3`, Docker x86-64) | `stack/db` (`rustc -O`, native arm64) | SQLite |
|---|---:|---:|---:|---:|
| Compile | **3 s** | **5 s** | `2.3 s` | — |
| Binary size | **539 KB** | **636 KB** | `793 KB` | `6.27 MB` |
| 100K `Q1` / `Q2` / `Q5` | `0.43 / 1.92 / 4.04 ms` | **`0.36 / 1.21 / 2.61 ms`** | `0.38 / 0.77 / 2.80 ms` | `3.09 / 2.88 / 23.33 ms` (`3.35.5`) |
| 100K `file_encode` / `decode` | `6.68 / 12.16 ms` | **`4.99 / 10.11 ms`** | `4.32 / 11.03 ms` | — |
| 1M `load` | — | **`13.2 ms`** | `17.3 ms` | — |
| 1M `Q1` / `Q2` / `Q5` | — | **`3.25 / 12.39 / 37.13 ms`** | `3.69 / 6.78 / 32.75 ms` | `34.67 / 32.58 / 267.12 ms` (`3.55.0`) |

On-disk size at 100K rows (3 INT cols): `2,700,108 B` (`27.00 B/row`).

## Build & test directly in Docker (x86-64 Linux)

```sh
docker run --rm --platform linux/amd64 \
  -v "$(pwd)/stack/db-rt:/src/db-rt:ro" \
  -v "$(pwd)/rattle/bazel/harness:/harness:ro" \
  dmitriiz/rattle:latest bash /src/db-rt/build.sh
```

`build.sh` compiles the `db-rt` CLI binary, runs a smoke test (including `i64::MIN` `-9223372036854775808`), builds `db_rt --tests` plus `rattle/bazel/harness/plain.rt`, and runs every test verifying exit status `50` (`protocol::PASSED`).
