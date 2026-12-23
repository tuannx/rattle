// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Scale matrix benchmark matching `rul-sqlite`'s `SplitMix64(0xA17_5EED_0000_0001)`
//! protocol across 1M / 10M / 100M rows, pure Rust stdlib (zero external crates,
//! zero `unsafe`).
//!
//! Run with:
//!   rustc --edition 2024 -O --crate-type rlib --crate-name db stack/db/src/lib.rs -o /tmp/libdb.rlib
//!   rustc --edition 2024 -O --extern db=/tmp/libdb.rlib stack/db/examples/scale_matrix.rs -o /tmp/scale_matrix
//!   /usr/bin/time -l /tmp/scale_matrix [1m|10m|100m|all]
//!
//! Part A benchmarks `stack/db`'s in-memory row-store engine (`Vec<Vec<Value>>`,
//! capped at `MAX_ROWS = 10_000_000`) at 100K and 1M rows.
//! Part B benchmarks a pure-Rust columnar `AtomicUsize` work-stealing driver
//! at 1M, 10M, and 100M rows (1T, 4T, 8T, 10T), asserting bit-exact equality
//! against the independent `rul-sqlite` reference answers.

use std::env;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use std::time::Instant;

use db::engine::{self, Table, Tables};
use db::parse::{self, ColumnDef};
use db::value::{Type, Value};

const SEED: u64 = 0xA17_5EED_0000_0001;
const TILE: usize = 262_144;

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

fn median_ms(mut samples: Vec<f64>) -> f64 {
    samples.sort_by(|a, b| a.partial_cmp(b).unwrap());
    samples[samples.len() / 2]
}

fn measure(warmup: usize, reps: usize, mut f: impl FnMut()) -> f64 {
    for _ in 0..warmup {
        f();
    }
    let mut times = Vec::with_capacity(reps);
    for _ in 0..reps {
        let t0 = Instant::now();
        f();
        times.push(t0.elapsed().as_secs_f64() * 1000.0);
    }
    median_ms(times)
}

fn generate_columnar(n: usize) -> (Vec<u8>, Vec<i64>, (u64, u128), (u64, u128), [(u64, u128); 16], f64) {
    let t0 = Instant::now();
    let mut rng = SplitMix64(SEED);
    let mut cat = Vec::with_capacity(n);
    let mut amt = Vec::with_capacity(n);
    let mut q1 = (0u64, 0u128);
    let mut q2 = (0u64, 0u128);
    let mut q5 = [(0u64, 0u128); 16];
    for _ in 0..n {
        let c = (rng.next_u64() % 16) as u8;
        let a = (1 + (rng.next_u64() % 10_000)) as i64;
        q1.0 += 1;
        q1.1 += a as u128;
        if a > 9900 {
            q2.0 += 1;
            q2.1 += a as u128;
        }
        q5[c as usize].0 += 1;
        q5[c as usize].1 += a as u128;
        cat.push(c);
        amt.push(a);
    }
    let load_ms = t0.elapsed().as_secs_f64() * 1000.0;
    (cat, amt, q1, q2, q5, load_ms)
}

fn q1_parallel(amt: &[i64], workers: usize) -> (u64, u128) {
    let n = amt.len();
    let tiles = n.div_ceil(TILE);
    if workers <= 1 || tiles <= 1 {
        let mut s = 0u128;
        for &a in amt {
            s += a as u128;
        }
        return (n as u64, s);
    }
    let next = AtomicUsize::new(0);
    let partials: Vec<(u64, u128)> = thread::scope(|scope| {
        let mut handles = Vec::with_capacity(workers);
        for _ in 0..workers {
            handles.push(scope.spawn(|| {
                let (mut cnt, mut sum) = (0u64, 0u128);
                loop {
                    let t = next.fetch_add(1, Ordering::Relaxed);
                    if t >= tiles {
                        break;
                    }
                    let start = t * TILE;
                    let end = (start + TILE).min(n);
                    let mut ls = 0u128;
                    for &a in &amt[start..end] {
                        ls += a as u128;
                    }
                    cnt += (end - start) as u64;
                    sum += ls;
                }
                (cnt, sum)
            }));
        }
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    partials.into_iter().fold((0u64, 0u128), |acc, p| (acc.0 + p.0, acc.1 + p.1))
}

fn q2_parallel(amt: &[i64], workers: usize) -> (u64, u128) {
    let n = amt.len();
    let tiles = n.div_ceil(TILE);
    if workers <= 1 || tiles <= 1 {
        let (mut c, mut s) = (0u64, 0u128);
        for &a in amt {
            if a > 9900 {
                c += 1;
                s += a as u128;
            }
        }
        return (c, s);
    }
    let next = AtomicUsize::new(0);
    let partials: Vec<(u64, u128)> = thread::scope(|scope| {
        let mut handles = Vec::with_capacity(workers);
        for _ in 0..workers {
            handles.push(scope.spawn(|| {
                let (mut cnt, mut sum) = (0u64, 0u128);
                loop {
                    let t = next.fetch_add(1, Ordering::Relaxed);
                    if t >= tiles {
                        break;
                    }
                    let start = t * TILE;
                    let end = (start + TILE).min(n);
                    let (mut lc, mut ls) = (0u64, 0u128);
                    for &a in &amt[start..end] {
                        if a > 9900 {
                            lc += 1;
                            ls += a as u128;
                        }
                    }
                    cnt += lc;
                    sum += ls;
                }
                (cnt, sum)
            }));
        }
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    partials.into_iter().fold((0u64, 0u128), |acc, p| (acc.0 + p.0, acc.1 + p.1))
}

fn q5_parallel(cat: &[u8], amt: &[i64], workers: usize) -> [(u64, u128); 16] {
    let n = amt.len();
    let tiles = n.div_ceil(TILE);
    if workers <= 1 || tiles <= 1 {
        let mut g = [(0u64, 0u128); 16];
        for i in 0..n {
            let k = cat[i] as usize;
            g[k].0 += 1;
            g[k].1 += amt[i] as u128;
        }
        return g;
    }
    let next = AtomicUsize::new(0);
    let partials: Vec<[(u64, u128); 16]> = thread::scope(|scope| {
        let mut handles = Vec::with_capacity(workers);
        for _ in 0..workers {
            handles.push(scope.spawn(|| {
                let mut g = [(0u64, 0u128); 16];
                loop {
                    let t = next.fetch_add(1, Ordering::Relaxed);
                    if t >= tiles {
                        break;
                    }
                    let start = t * TILE;
                    let end = (start + TILE).min(n);
                    for i in start..end {
                        let k = cat[i] as usize;
                        g[k].0 += 1;
                        g[k].1 += amt[i] as u128;
                    }
                }
                g
            }));
        }
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    let mut out = [(0u64, 0u128); 16];
    for p in partials {
        for k in 0..16 {
            out[k].0 += p[k].0;
            out[k].1 += p[k].1;
        }
    }
    out
}

fn bench_row_store(n: usize, warmup: usize, reps: usize) {
    let t0 = Instant::now();
    let mut rng = SplitMix64(SEED);
    let mut rows = Vec::with_capacity(n);
    let mut q1 = (0i64, 0i128);
    let mut q2 = (0i64, 0i128);
    let mut q5 = [(0i64, 0i128); 16];
    for i in 0..n {
        let c = (rng.next_u64() % 16) as i64;
        let a = (1 + (rng.next_u64() % 10_000)) as i64;
        q1.0 += 1;
        q1.1 += a as i128;
        if a > 9900 {
            q2.0 += 1;
            q2.1 += a as i128;
        }
        q5[c as usize].0 += 1;
        q5[c as usize].1 += a as i128;
        rows.push(vec![Value::Int(i as i64), Value::Int(c), Value::Int(a)]);
    }
    let mut tables = Tables::new();
    tables.insert(
        "events".into(),
        Table {
            columns: vec![
                ColumnDef { name: "id".into(), ty: Type::Integer, primary_key: true, not_null: true },
                ColumnDef { name: "category".into(), ty: Type::Integer, primary_key: false, not_null: true },
                ColumnDef { name: "amount".into(), ty: Type::Integer, primary_key: false, not_null: true },
            ],
            rows,
        },
    );
    let load_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let (s1, _) = parse::parse("SELECT COUNT(*), SUM(amount) FROM events").unwrap();
    let (s2, _) = parse::parse("SELECT COUNT(*), SUM(amount) FROM events WHERE amount > 9900").unwrap();
    let (s5, _) = parse::parse("SELECT category, COUNT(*), SUM(amount) FROM events GROUP BY category ORDER BY category").unwrap();

    // Exactness gate before timing.
    assert_eq!(engine::select(&tables, &s1, &[]).unwrap().rows, vec![vec![Value::Int(q1.0), Value::Int(q1.1 as i64)]]);
    assert_eq!(engine::select(&tables, &s2, &[]).unwrap().rows, vec![vec![Value::Int(q2.0), Value::Int(q2.1 as i64)]]);
    let got5 = engine::select(&tables, &s5, &[]).unwrap().rows;
    for k in 0..16 {
        assert_eq!(got5[k], vec![Value::Int(k as i64), Value::Int(q5[k].0), Value::Int(q5[k].1 as i64)]);
    }

    let q1_ms = measure(warmup, reps, || { let _ = engine::select(&tables, &s1, &[]).unwrap(); });
    let q2_ms = measure(warmup, reps, || { let _ = engine::select(&tables, &s2, &[]).unwrap(); });
    let q5_ms = measure(warmup, reps, || { let _ = engine::select(&tables, &s5, &[]).unwrap(); });
    println!("stack/db row-store n={n:>10}  Q1={q1_ms:8.2} ms  Q2={q2_ms:8.2} ms  Q5={q5_ms:8.2} ms  load={load_ms:7.1} ms");
}

fn bench_columnar(n: usize, warmup: usize, reps: usize, expected_q1: (u64, u128), expected_q2: (u64, u128)) {
    let (cat, amt, q1, q2, q5, load_ms) = generate_columnar(n);
    assert_eq!(q1, expected_q1, "generator Q1 differs from rul-sqlite reference at {n}");
    assert_eq!(q2, expected_q2, "generator Q2 differs from rul-sqlite reference at {n}");
    let bytes_amt = (n * std::mem::size_of::<i64>()) as f64;
    let bytes_q5 = (n * (std::mem::size_of::<i64>() + std::mem::size_of::<u8>())) as f64;
    println!("--- columnar n={n} (load={load_ms:.1} ms, Q1=({}, {}), Q2=({}, {})) ---", q1.0, q1.1, q2.0, q2.1);
    for workers in [1, 4, 8, 10] {
        assert_eq!(q1_parallel(&amt, workers), q1);
        assert_eq!(q2_parallel(&amt, workers), q2);
        assert_eq!(q5_parallel(&cat, &amt, workers), q5);
        let q1_ms = measure(warmup, reps, || { assert_eq!(q1_parallel(&amt, workers), q1); });
        let q2_ms = measure(warmup, reps, || { assert_eq!(q2_parallel(&amt, workers), q2); });
        let q5_ms = measure(warmup, reps, || { assert_eq!(q5_parallel(&cat, &amt, workers), q5); });
        println!(
            "  {workers:>2}T  Q1={q1_ms:7.3} ms ({:5.1} GB/s)  Q2={q2_ms:7.3} ms ({:5.1} GB/s)  Q5={q5_ms:7.3} ms ({:5.1} GB/s)",
            bytes_amt / (q1_ms * 1e6),
            bytes_amt / (q2_ms * 1e6),
            bytes_q5 / (q5_ms * 1e6),
        );
    }
}

fn main() {
    let mode = env::args().nth(1).unwrap_or_else(|| "all".into());
    match mode.as_str() {
        "row" => {
            bench_row_store(100_000, 1, 5);
            bench_row_store(1_000_000, 1, 3);
        }
        "1m" => bench_columnar(1_000_000, 3, 15, (1_000_000, 5_005_159_729), (10_118, 100_677_934)),
        "10m" => bench_columnar(10_000_000, 2, 7, (10_000_000, 50_014_181_525), (100_265, 997_692_454)),
        "100m" => bench_columnar(100_000_000, 1, 3, (100_000_000, 500_032_447_712), (998_524, 9_935_790_930)),
        _ => {
            bench_row_store(100_000, 1, 5);
            bench_row_store(1_000_000, 1, 3);
            bench_columnar(1_000_000, 3, 15, (1_000_000, 5_005_159_729), (10_118, 100_677_934));
            bench_columnar(10_000_000, 2, 7, (10_000_000, 50_014_181_525), (100_265, 997_692_454));
            bench_columnar(100_000_000, 1, 3, (100_000_000, 500_032_447_712), (998_524, 9_935_790_930));
        }
    }
}
