// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Aggressive stress, boundary, and exact-oracle tests for `db`.
//!
//! Default tests run in milliseconds under `stack/test.sh db`.
//! Large-scale row-store stress tests (100K and 1M rows) are marked
//! `#[ignore]` so skips stay visible in test output; run them with
//! `rustc --test` and `--ignored --nocapture` or via
//! `stack/db/examples/scale_matrix.rs`.

use crate::engine::{self, Output, Tables};
use crate::file;
use crate::join::{MAX_JOINS, MAX_JOIN_WORK};
use crate::parse::{self, MAX_DEPTH, MAX_TOKENS};
use crate::value::Value;

fn int(n: i64) -> Value {
    Value::Int(n)
}

fn run(tables: &mut Tables, sql: &str) -> Result<Output, String> {
    let (statement, wanted) = parse::parse(sql)?;
    assert_eq!(wanted, 0, "{sql}");
    engine::run(tables, &statement, &[])
}

fn rows(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    run(tables, sql).unwrap().rows
}

/// Exact SplitMix64 generator matching `rul-sqlite`'s scale matrix benchmark.
struct SplitMix64(u64);

impl SplitMix64 {
    fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
}

/// Builds `events(id, category, amount)` with `n` rows and returns exact
/// independent `i128` oracle totals for Q1, Q2 (`amount > 9900`), and Q5 (16 groups).
fn build_splitmix_events(n: usize) -> (Tables, (i64, i128), (i64, i128), [(i64, i128); 16]) {
    let mut rng = SplitMix64(0xA17_5EED_0000_0001);
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE events (id INTEGER PRIMARY KEY, category INTEGER, amount INTEGER)").unwrap();
    let mut q1 = (0i64, 0i128);
    let mut q2 = (0i64, 0i128);
    let mut q5 = [(0i64, 0i128); 16];
    let mut table_rows = Vec::with_capacity(n);
    for i in 0..n {
        let cat = (rng.next_u64() % 16) as i64;
        let amt = (1 + (rng.next_u64() % 10_000)) as i64;
        q1.0 += 1;
        q1.1 += amt as i128;
        if amt > 9900 {
            q2.0 += 1;
            q2.1 += amt as i128;
        }
        q5[cat as usize].0 += 1;
        q5[cat as usize].1 += amt as i128;
        table_rows.push(vec![Value::Int(i as i64), Value::Int(cat), Value::Int(amt)]);
    }
    t.get_mut("events").unwrap().rows = table_rows;
    (t, q1, q2, q5)
}

fn check_splitmix_oracle(n: usize) {
    let (t, q1, q2, q5) = build_splitmix_events(n);
    let (s1, _) = parse::parse("SELECT COUNT(*), SUM(amount) FROM events").unwrap();
    assert_eq!(
        engine::select(&t, &s1, &[]).unwrap().rows,
        vec![vec![int(q1.0), int(q1.1 as i64)]],
        "Q1 mismatch at {n}"
    );
    let (s2, _) = parse::parse("SELECT COUNT(*), SUM(amount) FROM events WHERE amount > 9900").unwrap();
    assert_eq!(
        engine::select(&t, &s2, &[]).unwrap().rows,
        vec![vec![int(q2.0), int(q2.1 as i64)]],
        "Q2 mismatch at {n}"
    );
    let (s5, _) = parse::parse("SELECT category, COUNT(*), SUM(amount) FROM events GROUP BY category ORDER BY category").unwrap();
    let got5 = engine::select(&t, &s5, &[]).unwrap().rows;
    assert_eq!(got5.len(), 16, "Q5 group count mismatch at {n}");
    for (cat, row) in got5.iter().enumerate() {
        assert_eq!(
            *row,
            vec![int(cat as i64), int(q5[cat].0), int(q5[cat].1 as i64)],
            "Q5 group {cat} mismatch at {n}"
        );
    }
}

#[test]
fn splitmix64_10k_matches_independent_oracle_and_file_roundtrips() {
    check_splitmix_oracle(10_000);
    // File encode/decode round-trip at 5,000 rows + corruption check.
    let (t, q1, _, _) = build_splitmix_events(5_000);
    let bytes = file::encode(&t);
    let decoded = file::decode(&bytes).unwrap();
    assert_eq!(decoded.get("events").unwrap().rows.len(), q1.0 as usize);
    let mut flipped = bytes.clone();
    flipped[bytes.len() / 2] ^= 0x04;
    assert!(file::decode(&flipped).is_err());
    assert!(file::decode(&bytes[..bytes.len() - 1]).is_err());
}

#[test]
fn parser_and_join_limits_hold_at_exact_boundaries() {
    // Exact MAX_DEPTH boundary for parenthesized literals and chains.
    let ok_parens = format!("SELECT {}1{} FROM t", "(".repeat(MAX_DEPTH - 1), ")".repeat(MAX_DEPTH - 1));
    assert!(parse::parse(&ok_parens).is_ok());
    let too_deep = format!("SELECT {}1{} FROM t", "(".repeat(MAX_DEPTH), ")".repeat(MAX_DEPTH));
    assert!(parse::parse(&too_deep).is_err());

    // Exact MAX_TOKENS boundary (>100k tokens rejected).
    let mut huge = String::from("SELECT 1");
    for _ in 0..(MAX_TOKENS / 2 + 5) {
        huge.push_str(",1");
    }
    huge.push_str(" FROM t");
    assert!(parse::parse(&huge).unwrap_err().contains("tokens"));

    // Exact MAX_JOINS boundary (64 joins allowed, 65 refused).
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (x INTEGER PRIMARY KEY)").unwrap();
    run(&mut t, "INSERT INTO a VALUES (1)").unwrap();
    let ok_joins: Vec<String> = (0..MAX_JOINS).map(|i| format!("JOIN a t{i} ON a.x = t{i}.x")).collect();
    assert_eq!(rows(&mut t, &format!("SELECT COUNT(*) FROM a {}", ok_joins.join(" "))), vec![vec![int(1)]]);
    let bad_joins: Vec<String> = (0..=MAX_JOINS).map(|i| format!("JOIN a t{i} ON a.x = t{i}.x")).collect();
    assert!(run(&mut t, &format!("SELECT COUNT(*) FROM a {}", bad_joins.join(" "))).unwrap_err().contains("tables at most"));

    // Skewed join exceeding MAX_JOIN_WORK is rejected before allocating pairs.
    let mut sk = Tables::new();
    run(&mut sk, "CREATE TABLE s (k INTEGER)").unwrap();
    let vals: Vec<String> = (0..6_000).map(|_| "(1)".to_string()).collect();
    for chunk in vals.chunks(500) {
        run(&mut sk, &format!("INSERT INTO s VALUES {}", chunk.join(","))).unwrap();
    }
    assert!(run(&mut sk, "SELECT COUNT(*) FROM s p JOIN s q ON p.k = q.k").unwrap_err().contains(&MAX_JOIN_WORK.to_string()));
}

#[test]
#[ignore = "aggressive scale test (100K rows in row-store)"]
fn splitmix64_100k_row_store_stress() {
    check_splitmix_oracle(100_000);
}

#[test]
#[ignore = "aggressive scale test (1M rows in row-store)"]
fn splitmix64_1m_row_store_stress() {
    check_splitmix_oracle(1_000_000);
}
