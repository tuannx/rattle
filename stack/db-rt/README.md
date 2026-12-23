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
- **Stage 2b (verified — zero-`core` machine-checked refinement & verdict):** [`value-proved/`](value-proved/src/lib.rt) has **`uses_core = False`** (0 `core`, 0 `std`, 0 `alloc`, 0 `#[derive]`, 0 axioms, 0 `unproved`, 0 holes from root to binary) and proves **15 functions** covering all four Stage 2a domains:
  - `ValueModel`: `fits`, `rank`, `of_truth`, `truth_int`
  - `Logic`: `not_truth`, `and_truth`, `or_truth`, `keeps`
  - `Aggregate`: `count_step`, `sum_step` (overflow-checked, `NULL`-skipping)
  - `FileBounds`: `schema_ok` (`pk => not_null`), `fits_rows` (**biconditional** `(result ≡ true) ↔ (n * each ≤ left)`)
  - Local equality helpers: `eq_truth`, `eq_maybe_u8`, `eq_maybe_u64`
  - Cold one-time cache (`rattle-logic-cache`): `rattle logic` (42 libraries incl. SHA-256-verified `RattleCallTable` from `/opt/rattle/x86-model`) **16.26 s** (**157 MB** — **no `core` cache needed**, saving 1.35 GB and 4m23s of `core.contracts` + `core.theorem`).
  - Measured before (8 fns, with `core`) vs after (15 fns, zero-`core`, warm `rattle-dx` sidecar):

| Metric | With `core` (8 fns) | Zero-`core` (15 fns) |
|---|---:|---:|
| Required dep cache | `1.50 GB` (`logic` + `core`) | **`157 MB`** (`logic` only, **9.5× smaller**) |
| Cold dep build | `16 s + 4m23s` | **`16 s`** (no `core` needed) |
| Upstream `--unproved-module` | `4` (in `core`) | **`0`** (from root to binary) |
| `db_value.contracts` | `852 KB` | **`590 KB`** |
| `db_value.theorem` | `2.1 MB` | **`732 KB`** (**2.87× smaller**) |
| `db_value.typing` | `2.3 MB` | **`744 KB`** (**3.09× smaller**) |
| `db_value` check (`interface`+`contracts`+`theorem`+`typing`) | `11.00 s` | **`10.39 s`** (`0.18 + 2.81 + 5.66 + 1.75 s`) |
| `db_value_check` + `rattle verdict` → ELF | `7.7 s` (`78 KB`) | **`7.22 s`** (**`78 KB`**, exit `0`) |
| Total end-to-end | `18.7 s` | **`17.61 s`** |

  - Exhaustive verified suite ([`check/src/main.rt`](value-proved/check/src/main.rt), `ensures { result ≡ 0 }`): tests **ALL** 6/6 `fits`, 3/3 `rank`/`of_truth`/`not_truth`/`keeps`, 9/9 `and_truth`, 9/9 `or_truth`, 4/4 `schema_ok`, `truth_int` classes, equality mismatches, and exact `u64::MAX - 1` / `u64::MAX` / `u64::MAX / 27` overflow boundaries.
  - Zero-`core` `-O3` microbenchmark ([`bench/src/main.rt`](value-proved/bench/src/main.rt), 10M mixed LCG-driven iterations = 80M kernel calls): compiled in **`0.755 s`** (**62 KB** ELF), ran in **`231.74 ms`** (**`23.17 ns/iter`**, **`43.2 M iters/s`**, Docker x86-64 via Rosetta).
  - Ablation verified (**3/3 caught**): mutating `and_truth`, `fits_rows` (`<=` → `<`), and `schema_ok` (`true`) are each rejected by zero-`core` `rattle theorem` with exact counterexamples.
  - Scope note: Stage 2b currently proves the 15-function zero-`core` kernel (`value-proved/`); wiring `db_value` into `stack/db-rt/src/*.rt` (parser, executor, joins, file codec) remains future work — those modules stay Stage 1 (`--unproved`) + Stage 2a model proofs (`proof-models/`).

## Verify AnTT proofs

```sh
./antt/target/release/antt check --no-cache stack/db-rt/proof-models/src
```

Note: `proof-models/` checks abstract invariants matching `stack/db` / `stack/db-rt`; it does not yet claim a refinement theorem over the compiled machine code.

## Fast DX (`dx.sh`)

```sh
./stack/db-rt/dx.sh proof          # AnTT warm-cache check (0.03–0.13 s)
./stack/db-rt/dx.sh proof-clean    # AnTT full --no-cache check (~0.63 s)
./stack/db-rt/dx.sh try and_truth  # Zero-core --trial --only <fn> --no-callees (~3.84 s)
./stack/db-rt/dx.sh prove-2b       # Zero-core Stage 2b check (15 fns, ~10.39 s, warm sidecar)
./stack/db-rt/dx.sh verdict        # Zero-core full rattle verdict -> 78 KB ELF (~17.61 s)
./stack/db-rt/dx.sh verdict-fresh  # Same with empty /tmp/db_value_zc caches
./stack/db-rt/dx.sh ablation       # Confirm 3/3 mutations (and_truth/fits_rows/schema_ok) are rejected
./stack/db-rt/dx.sh bench-2b       # Zero-core -O3 microbenchmark (0.76 s build, 231.7 ms / 10M iters)
./stack/db-rt/dx.sh stop           # Stop & remove warm container `rattle-dx`
./stack/db-rt/dx.sh build          # Rattle dev build in Docker (~3 s)
./stack/db-rt/dx.sh build-o3       # Rattle -O3 build in Docker (~5 s)
./stack/db-rt/dx.sh inc            # `rattle build --incremental` (3.83 s cold -> 0.00 s no-op)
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
