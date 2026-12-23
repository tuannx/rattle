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
- **Stage 2b (not yet done):** refinement proof linking the `.antt` models directly to `.rt` function bodies via `ghost { ... }` contracts + `rattle verdict`.

## Verify AnTT proofs

```sh
./antt/target/release/antt check --no-cache stack/db-rt/proof-models/src
```

Note: `proof-models/` checks abstract invariants matching `stack/db` / `stack/db-rt`; it does not yet claim a refinement theorem over the compiled machine code.

## Build & test in Docker (x86-64 Linux)

```sh
docker run --rm --platform linux/amd64 \
  -v "$(pwd)/stack/db-rt:/src/db-rt:ro" \
  -v "$(pwd)/rattle/bazel/harness:/harness:ro" \
  dmitriiz/rattle:latest bash /src/db-rt/build.sh
```

`build.sh` compiles the `db-rt` CLI binary, runs a smoke test (including `i64::MIN` `-9223372036854775808`), builds `db_rt --tests` plus `rattle/bazel/harness/plain.rt`, and runs every test verifying exit status `50` (`protocol::PASSED`).
