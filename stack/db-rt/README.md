# db-rt

Standalone **pure `.rt`** port of [`stack/db`](../db/README.md), compiled exclusively with the self-hosted Rattle compiler (no `rustc`, no Cargo, no external crates).

`stack/db/src/*.rs` is intentionally left untouched so `stack/test.sh`, `stack/test.ps1`, `stack/controls.py`, `stack/migrate`, and `stack/notes` continue to build cleanly on every platform.

## Status

- **Stage 1 (current):** `#![dialect(Rust)]`, all 20 `.rt` source and test files, built and verified with **`--unproved`** under `docker.io/dmitriiz/rattle:latest`. No AnTT proof covers `db-rt` yet.
- **Stage 2 (planned):** add `ghost { ... }` contracts, `specs/*.antt`, and `proofs/*.antt` starting from pure cores: `value.rt` → `file.rt` → `aggregate.rt`.

## Build & test in Docker (x86-64 Linux)

```sh
docker run --rm --platform linux/amd64 \
  -v "$(pwd)/stack/db-rt:/src/db-rt:ro" \
  -v "$(pwd)/rattle/bazel/harness:/harness:ro" \
  dmitriiz/rattle:latest bash /src/db-rt/build.sh
```

`build.sh` compiles the `db-rt` CLI binary, runs a smoke test (including `i64::MIN` `-9223372036854775808`), builds `db_rt --tests` plus `rattle/bazel/harness/plain.rt`, and runs every test verifying exit status `50` (`protocol::PASSED`).
