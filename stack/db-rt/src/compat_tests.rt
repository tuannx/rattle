// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! SQLite-compatibility and edge-case tests for `db`, keeping every test in
//! pure standard Rust so `stack/test.sh db` and `stack/rattle.sh` run it
//! without external libraries or subprocesses.
//!
//! Expected results for the positive cases below were checked against
//! SQLite (`sqlite3`) on identical integer-valued data. Intentional
//! divergences documented in `lib.rs` and `README.md` (strict typing,
//! truncating integer `avg`, error on overflow or division by zero,
//! bare `count(*)` under `LIMIT`, and unsupported SQL constructs) are
//! asserted explicitly so they cannot drift silently.

use crate::engine::{self, Output, Tables};
use crate::file::{self, MAGIC};
use crate::parse;
use crate::store::Database;
use crate::value::Value;
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

fn int(n: i64) -> Value {
    Value::Int(n)
}

fn text(t: &str) -> Value {
    Value::Text(t.into())
}

fn run_with(tables: &mut Tables, sql: &str, params: &[Value]) -> Result<Output, String> {
    let (statement, wanted) = parse::parse(sql)?;
    assert_eq!(wanted, params.len(), "{sql}");
    engine::run(tables, &statement, params)
}

fn run(tables: &mut Tables, sql: &str) -> Result<Output, String> {
    run_with(tables, sql, &[])
}

fn rows(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    run(tables, sql).unwrap().rows
}

fn scratch(name: &str) -> PathBuf {
    static N: AtomicUsize = AtomicUsize::new(0);
    let dir = std::env::temp_dir().join(format!("db-compat-{}-{}-{name}", std::process::id(), N.fetch_add(1, Ordering::SeqCst)));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir.join("compat.db")
}

/// FNV-1a 64 matching `file.rs`, for crafted-file invariant tests.
fn resum(mut body: Vec<u8>) -> Vec<u8> {
    let mut hash: u64 = 0xcbf2_9ce4_8422_2325;
    for &b in &body {
        hash ^= u64::from(b);
        hash = hash.wrapping_mul(0x0100_0000_01b3);
    }
    body.extend_from_slice(&hash.to_le_bytes());
    body
}

/// Dataset shaped after `rul-sqlite`'s `basic.test`, `join_group.test`, and
/// `sqlite_parity.rs` suites, restricted to `stack/db`'s INTEGER/TEXT schema.
fn parity_tables() -> Tables {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE t (id INTEGER PRIMARY KEY, cat INTEGER, amount INTEGER, city TEXT)").unwrap();
    run(
        &mut t,
        "INSERT INTO t VALUES \
         (1, 0, 100, 'Oslo'), \
         (2, 1, 200, 'Oslo'), \
         (3, 0, 300, 'Paris'), \
         (4, 1, 400, 'Paris'), \
         (5, 2, 500, 'Oslo'), \
         (6, 2, 600, 'Paris')",
    )
    .unwrap();
    run(&mut t, "CREATE TABLE events (id INTEGER PRIMARY KEY, cat INTEGER, amount INTEGER)").unwrap();
    run(&mut t, "INSERT INTO events VALUES (1, 0, 100), (2, 1, 200), (3, 0, 300), (4, 2, 400)").unwrap();
    run(&mut t, "CREATE TABLE dim (k INTEGER PRIMARY KEY, bonus INTEGER, label TEXT)").unwrap();
    run(&mut t, "INSERT INTO dim VALUES (0, 10, 'alpha'), (1, 20, 'beta'), (2, 30, 'gamma'), (3, 40, 'orphan')").unwrap();
    run(&mut t, "CREATE TABLE facts (bucket INTEGER, score INTEGER)").unwrap();
    run(&mut t, "INSERT INTO facts VALUES (0, 5), (0, 7), (1, 11), (2, 13), (2, 17), (2, 19), (4, 23), (9, 29)").unwrap();
    t
}

// ---- SQLite parity: basic aggregates, filters, grouping, ordering -------

#[test]
fn basic_aggregates_filters_group_order_and_limit_match_sqlite() {
    let mut t = parity_tables();
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM t"), vec![vec![int(6)]]);
    assert_eq!(rows(&mut t, "SELECT SUM(amount) FROM t"), vec![vec![int(2100)]]);
    assert_eq!(rows(&mut t, "SELECT MIN(amount) FROM t"), vec![vec![int(100)]]);
    assert_eq!(rows(&mut t, "SELECT MAX(amount) FROM t"), vec![vec![int(600)]]);
    assert_eq!(rows(&mut t, "SELECT AVG(amount) FROM t"), vec![vec![int(350)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM t WHERE cat = 0"), vec![vec![int(2)]]);
    assert_eq!(rows(&mut t, "SELECT SUM(amount) FROM t WHERE cat = 0"), vec![vec![int(400)]]);
    assert_eq!(rows(&mut t, "SELECT SUM(amount) FROM t WHERE city = 'Oslo'"), vec![vec![int(800)]]);
    assert_eq!(
        rows(&mut t, "SELECT cat, SUM(amount) FROM t GROUP BY cat ORDER BY cat"),
        vec![vec![int(0), int(400)], vec![int(1), int(600)], vec![int(2), int(1100)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT city, COUNT(*) FROM t GROUP BY city ORDER BY city"),
        vec![vec![text("Oslo"), int(3)], vec![text("Paris"), int(3)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT amount FROM t ORDER BY amount DESC LIMIT 2"),
        vec![vec![int(600)], vec![int(500)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT id FROM t WHERE amount >= 400 ORDER BY id"),
        vec![vec![int(4)], vec![int(5)], vec![int(6)]]
    );
    assert_eq!(rows(&mut t, "SELECT city FROM t WHERE id = 3"), vec![vec![text("Paris")]]);
    assert_eq!(
        rows(&mut t, "SELECT amount FROM t WHERE cat = 2 ORDER BY amount"),
        vec![vec![int(500)], vec![int(600)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT COUNT(*) FROM t GROUP BY cat HAVING COUNT(*) > 1 ORDER BY cat"),
        vec![vec![int(2)], vec![int(2)], vec![int(2)]]
    );
    assert_eq!(rows(&mut t, "SELECT id FROM t ORDER BY id LIMIT 0"), Vec::<Vec<Value>>::new());
    assert_eq!(rows(&mut t, "SELECT id FROM t ORDER BY id LIMIT 2 OFFSET 99"), Vec::<Vec<Value>>::new());
    // Multi-column GROUP BY and OR predicate.
    assert_eq!(
        rows(&mut t, "SELECT cat, city, SUM(amount) FROM t WHERE cat = 0 OR cat = 2 GROUP BY cat, city ORDER BY cat, city"),
        vec![
            vec![int(0), text("Oslo"), int(100)],
            vec![int(0), text("Paris"), int(300)],
            vec![int(2), text("Oslo"), int(500)],
            vec![int(2), text("Paris"), int(600)],
        ]
    );
    // Multi-key ORDER BY with mixed directions.
    assert_eq!(
        rows(&mut t, "SELECT id FROM t ORDER BY cat ASC, amount DESC LIMIT 3"),
        vec![vec![int(3)], vec![int(1)], vec![int(4)]]
    );
}

// ---- SQLite parity: joins, fan-out, grouping over joins -----------------

#[test]
fn joins_grouping_and_fanout_match_sqlite() {
    let mut t = parity_tables();
    assert_eq!(
        rows(&mut t, "SELECT bonus FROM events JOIN dim ON events.cat = dim.k ORDER BY events.id"),
        vec![vec![int(10)], vec![int(20)], vec![int(10)], vec![int(30)]]
    );
    assert_eq!(rows(&mut t, "SELECT SUM(bonus) FROM events JOIN dim ON events.cat = dim.k"), vec![vec![int(70)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM events JOIN dim ON events.cat = dim.k"), vec![vec![int(4)]]);
    assert_eq!(
        rows(&mut t, "SELECT label, SUM(amount) FROM events JOIN dim ON events.cat = dim.k GROUP BY label ORDER BY label"),
        vec![vec![text("alpha"), int(400)], vec![text("beta"), int(200)], vec![text("gamma"), int(400)]]
    );
    // Duplicate keys on both sides produce the exact cross-product fan-out.
    // events.cat=0 (2 rows) x facts.bucket=0 (2 rows) = 4
    // events.cat=1 (1 row)  x facts.bucket=1 (1 row)  = 1
    // events.cat=2 (1 row)  x facts.bucket=2 (3 rows) = 3
    // total = 8 rows, SUM(score) = 2*(5+7) + 11 + (13+17+19) = 84
    assert_eq!(
        rows(&mut t, "SELECT COUNT(*), SUM(facts.score) FROM events JOIN facts ON events.cat = facts.bucket"),
        vec![vec![int(8), int(84)]]
    );
    // 3-way join with DESC ordering.
    assert_eq!(
        rows(
            &mut t,
            "SELECT e.id, d.label, f.score FROM events e \
             JOIN dim d ON e.cat = d.k \
             JOIN facts f ON e.cat = f.bucket \
             WHERE f.score >= 17 ORDER BY e.id ASC, f.score DESC"
        ),
        vec![vec![int(4), text("gamma"), int(19)], vec![int(4), text("gamma"), int(17)]]
    );
    // Self-join with NULL keys: NULL never matches NULL.
    run(&mut t, "CREATE TABLE self_k (x INTEGER)").unwrap();
    run(&mut t, "INSERT INTO self_k VALUES (NULL), (1)").unwrap();
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM self_k p JOIN self_k q ON p.x = q.x"), vec![vec![int(1)]]);
}

// ---- SQLite parity: 3-valued NULL logic, precedence, text byte order ----

#[test]
fn three_valued_logic_precedence_and_text_order_match_sqlite() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE one (x INTEGER)").unwrap();
    run(&mut t, "INSERT INTO one VALUES (0)").unwrap();

    // NULL comparisons, IS NULL / IS NOT NULL, unary ops, concat.
    assert_eq!(
        rows(&mut t, "SELECT NULL IS NULL, NULL IS NOT NULL, 0 IS NULL, 0 IS NOT NULL FROM one"),
        vec![vec![int(1), int(0), int(0), int(1)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT (NULL || 'a') IS NULL, ('a' || NULL) IS NULL, ('' || '') = '' FROM one"),
        vec![vec![int(1), int(1), int(1)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT (-NULL) IS NULL, (NOT NULL) IS NULL FROM one"),
        vec![vec![int(1), int(1)]]
    );
    // 3-valued truth table for AND / OR / NOT.
    assert_eq!(
        rows(&mut t, "SELECT 0 AND NULL, 1 AND NULL, 2 OR NULL, 0 OR NULL, NOT 2, NOT 0 FROM one"),
        vec![vec![int(0), Value::Null, int(1), Value::Null, int(0), int(1)]]
    );
    // Precedence and associativity.
    assert_eq!(
        rows(&mut t, "SELECT 1 = 1 OR 1 = 2 AND 1 = 3, (1 = 1 OR 1 = 2) AND 1 = 3 FROM one"),
        vec![vec![int(1), int(0)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT 1 + 2 * 3, 1 - 2 - 3, 8 / 2 / 2, - -1, NOT NOT 1 FROM one"),
        vec![vec![int(7), int(-4), int(2), int(1), int(1)]]
    );
    // Binary (unsigned byte) text ordering and Unicode round-trip.
    assert_eq!(
        rows(&mut t, "SELECT 'Z' < 'a', '' < 'a', 'é' > 'z', 'Oslo' <> 'Zürich' FROM one"),
        vec![vec![int(1), int(1), int(1), int(1)]]
    );
    run(&mut t, "CREATE TABLE u (city TEXT PRIMARY KEY)").unwrap();
    run(&mut t, "INSERT INTO u VALUES ('Oslo'), ('Zürich'), (''), ('New York'), ('Đà Nẵng'), ('it''s')").unwrap();
    assert_eq!(
        rows(&mut t, "SELECT city FROM u ORDER BY city"),
        vec![
            vec![text("")],
            vec![text("New York")],
            vec![text("Oslo")],
            vec![text("Zürich")],
            vec![text("it's")],
            vec![text("Đà Nẵng")],
        ]
    );
}

// ---- SQLite parity: UPDATE semantics & empty-table HAVING ---------------

#[test]
fn update_swap_duplicate_assignment_and_empty_having_match_sqlite() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE s (id INTEGER PRIMARY KEY, a INTEGER, b INTEGER)").unwrap();
    run(&mut t, "INSERT INTO s VALUES (1, 10, 20)").unwrap();
    // Both RHS read the pre-update row, so the swap is atomic.
    assert_eq!(run(&mut t, "UPDATE s SET a = b, b = a WHERE id = 1").unwrap().changed, 1);
    assert_eq!(rows(&mut t, "SELECT a, b FROM s"), vec![vec![int(20), int(10)]]);
    // Repeated target column: last assignment wins (matches SQLite).
    assert_eq!(run(&mut t, "UPDATE s SET a = 2, a = 3 WHERE id = 1").unwrap().changed, 1);
    assert_eq!(rows(&mut t, "SELECT a FROM s"), vec![vec![int(3)]]);
    // Empty table with HAVING and no GROUP BY: one implicit empty group.
    run(&mut t, "CREATE TABLE e (x INTEGER)").unwrap();
    assert_eq!(rows(&mut t, "SELECT count(*) FROM e HAVING count(*) = 0"), vec![vec![int(0)]]);
    assert_eq!(rows(&mut t, "SELECT sum(x) FROM e HAVING count(*) > 0"), Vec::<Vec<Value>>::new());
    // Documented integer-truncating AVG divergence (SQLite gives -1.5).
    run(&mut t, "INSERT INTO e VALUES (-1), (-2)").unwrap();
    assert_eq!(rows(&mut t, "SELECT avg(x) FROM e"), vec![vec![int(-1)]]);
}

// ---- SQLite parity: i64::MIN literal and persistence --------------------

#[test]
fn min_i64_literal_parses_computes_and_persists() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE n (x INTEGER PRIMARY KEY)").unwrap();
    run(&mut t, "INSERT INTO n VALUES (-9223372036854775808)").unwrap();
    assert_eq!(rows(&mut t, "SELECT x, x + 1 FROM n"), vec![vec![int(i64::MIN), int(i64::MIN + 1)]]);
    assert_eq!(rows(&mut t, "SELECT -9223372036854775808 FROM n"), vec![vec![int(i64::MIN)]]);
    assert_eq!(rows(&mut t, "SELECT min(x), max(x), sum(x), avg(x) FROM n"), vec![vec![int(i64::MIN); 4]]);
    // Positive 9223372036854775808 still overflows i64 and must fail to parse.
    assert!(parse::parse("SELECT 9223372036854775808 FROM n").is_err());
    // Negating i64::MIN at runtime still overflows.
    assert!(run(&mut t, "SELECT - -9223372036854775808 FROM n").unwrap_err().contains("overflowed"));
    // Parenthesized positive overflow must not sneak past as i64::MIN.
    assert!(parse::parse("SELECT -(9223372036854775808) FROM n").is_err());
    // Persistence round-trip through Database.
    let path = scratch("min-i64");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE n (x INTEGER PRIMARY KEY)", &[]).unwrap();
    db.execute("INSERT INTO n VALUES (-9223372036854775808)", &[]).unwrap();
    drop(db);
    let mut reopened = Database::open(&path).unwrap();
    assert_eq!(reopened.execute("SELECT x FROM n", &[]).unwrap().rows, vec![vec![int(i64::MIN)]]);
}

// ---- SQLite parity: unknown columns on empty UPDATE / DELETE ------------

#[test]
fn update_and_delete_refuse_unknown_columns_even_on_empty_tables() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE e (x INTEGER, y INTEGER)").unwrap();
    for sql in [
        "DELETE FROM e WHERE nope = 1",
        "UPDATE e SET x = 1 WHERE nope = 1",
        "UPDATE e SET x = nope",
        "UPDATE e SET nope = 1",
    ] {
        assert!(run(&mut t, sql).unwrap_err().contains("no column nope"), "{sql}");
    }
    // Valid statements on an empty table still succeed with 0 rows changed.
    assert_eq!(run(&mut t, "DELETE FROM e WHERE x = 1").unwrap().changed, 0);
    assert_eq!(run(&mut t, "UPDATE e SET x = y WHERE x = 1").unwrap().changed, 0);
}

// ---- Crafted file schema invariants -------------------------------------

#[test]
fn crafted_file_schema_invariants_are_enforced() {
    // Helper to build a file body with a single table definition and no rows.
    let encode_schema = |table: &str, cols: &[(&str, u8, u8)]| -> Vec<u8> {
        let put_text = |out: &mut Vec<u8>, s: &str| {
            out.extend_from_slice(&(s.len() as u64).to_le_bytes());
            out.extend_from_slice(s.as_bytes());
        };
        let mut body = MAGIC.to_vec();
        body.extend_from_slice(&1u64.to_le_bytes());
        put_text(&mut body, table);
        body.extend_from_slice(&(cols.len() as u64).to_le_bytes());
        for &(name, ty, flags) in cols {
            put_text(&mut body, name);
            body.push(ty);
            body.push(flags);
        }
        body.extend_from_slice(&0u64.to_le_bytes()); // 0 rows
        resum(body)
    };
    // primary_key=1 without not_null=2 violates the schema invariant.
    assert!(file::decode(&encode_schema("a", &[("id", 0, 1)])).unwrap_err().contains("not null"));
    // Duplicate column name.
    assert!(file::decode(&encode_schema("a", &[("x", 0, 0), ("x", 1, 0)])).unwrap_err().contains("named twice"));
    // More than one primary key column.
    assert!(file::decode(&encode_schema("a", &[("x", 0, 3), ("y", 0, 3)])).unwrap_err().contains("one primary key"));
    // Dot in a column name would collide with qualified `t.col` names in joins.
    assert!(file::decode(&encode_schema("a", &[("b.x", 0, 0)])).is_err());
    // Dot in a table name would collide with qualified `t.col` names in joins.
    assert!(file::decode(&encode_schema("a.b", &[("x", 0, 0)])).is_err());
    // Valid schema still decodes cleanly.
    assert!(file::decode(&encode_schema("a", &[("id", 0, 3), ("name", 1, 2)])).is_ok());
}

// ---- Out-of-subset SQL constructs are cleanly refused -------------------

#[test]
fn unsupported_sqlite_constructs_are_refused() {
    for sql in [
        "SELECT 1 + 1",
        "SELECT DISTINCT city FROM t",
        "SELECT id FROM t WHERE cat IN (0, 2)",
        "SELECT id FROM t WHERE amount BETWEEN 200 AND 400",
        "SELECT id FROM t WHERE city LIKE 'O%'",
        "SELECT CASE WHEN cat = 0 THEN 1 ELSE 0 END FROM t",
        "SELECT id FROM t UNION ALL SELECT id FROM t",
        "SELECT * FROM events LEFT JOIN dim ON events.cat = dim.k",
        "SELECT * FROM events RIGHT JOIN dim ON events.cat = dim.k",
        "SELECT * FROM events FULL JOIN dim ON events.cat = dim.k",
        "SELECT * FROM events CROSS JOIN dim",
        "SELECT * FROM events NATURAL JOIN dim",
        "SELECT id FROM t WHERE id IN (SELECT k FROM dim)",
        "SELECT id FROM t OFFSET 1",
        "CREATE TABLE f (x REAL)",
        "ALTER TABLE t ADD COLUMN z INTEGER",
    ] {
        assert!(parse::parse(sql).is_err(), "{sql:?} should be refused");
    }
}

// ---- Optimization and full-clause regression tests ----------------------

#[test]
fn read_only_select_api_and_transaction_visibility() {
    let path = scratch("readonly-select");
    let mut db = Database::open(&path).unwrap();
    db.execute("CREATE TABLE kv (k INTEGER PRIMARY KEY, v TEXT NOT NULL)", &[]).unwrap();
    db.execute("INSERT INTO kv VALUES (1, 'one'), (2, 'two'), (3, 'three')", &[]).unwrap();
    // Repeated reads through Database::execute must stay consistent without
    // modifying the file on disk.
    let before = fs::read(&path).unwrap();
    for (k, want) in [(1, "one"), (2, "two"), (3, "three"), (2, "two")] {
        let out = db.execute("SELECT v FROM kv WHERE k = ?", &[int(k)]).unwrap();
        assert_eq!(out.rows, vec![vec![text(want)]]);
    }
    assert_eq!(fs::read(&path).unwrap(), before);
    // Transaction sees uncommitted writes, rollback restores committed state.
    db.execute("BEGIN", &[]).unwrap();
    db.execute("INSERT INTO kv VALUES (4, 'four')", &[]).unwrap();
    assert_eq!(db.execute("SELECT COUNT(*) FROM kv", &[]).unwrap().rows, vec![vec![int(4)]]);
    db.execute("ROLLBACK", &[]).unwrap();
    assert_eq!(db.execute("SELECT COUNT(*) FROM kv", &[]).unwrap().rows, vec![vec![int(3)]]);
    // Direct engine::select rejects non-SELECT statements and works on &Tables.
    let mut t = parity_tables();
    let (sel, _) = parse::parse("SELECT COUNT(*) FROM t").unwrap();
    assert_eq!(engine::select(&t, &sel, &[]).unwrap().rows, vec![vec![int(6)]]);
    let (ins, _) = parse::parse("INSERT INTO t VALUES (99, 0, 0, 'x')").unwrap();
    assert!(engine::select(&t, &ins, &[]).is_err());
    // Ensure `t` is unchanged.
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM t"), vec![vec![int(6)]]);
}

#[test]
fn delete_in_place_handles_empty_edges_alternating_nulls_and_errors() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE d (id INTEGER PRIMARY KEY, v INTEGER)").unwrap();
    run(&mut t, "INSERT INTO d VALUES (1, 10), (2, NULL), (3, 30), (4, 40), (5, 50)").unwrap();
    // Zero-match DELETE changes nothing.
    assert_eq!(run(&mut t, "DELETE FROM d WHERE id = 999").unwrap().changed, 0);
    assert_eq!(rows(&mut t, "SELECT id FROM d ORDER BY id"), vec![vec![int(1)], vec![int(2)], vec![int(3)], vec![int(4)], vec![int(5)]]);
    // Error during predicate evaluation leaves the table untouched.
    let snapshot = t.clone();
    assert!(run(&mut t, "DELETE FROM d WHERE id = 1 OR 1 / (id - 4) = 0").is_err());
    assert_eq!(t, snapshot);
    // NULL predicate is unknown and is NOT deleted.
    assert_eq!(run(&mut t, "DELETE FROM d WHERE v = 30").unwrap().changed, 1);
    // Delete first, last, and alternating rows.
    assert_eq!(run(&mut t, "DELETE FROM d WHERE id = 1 OR id = 5").unwrap().changed, 2);
    assert_eq!(rows(&mut t, "SELECT id FROM d ORDER BY id"), vec![vec![int(2)], vec![int(4)]]);
    // Delete all remaining rows.
    assert_eq!(run(&mut t, "DELETE FROM d").unwrap().changed, 2);
    assert!(rows(&mut t, "SELECT id FROM d").is_empty());
}

#[test]
fn table_check_enforces_pk_null_type_and_width_invariants() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE text_pk (k TEXT PRIMARY KEY, note TEXT)").unwrap();
    run(&mut t, "INSERT INTO text_pk VALUES ('a', NULL), ('b', NULL)").unwrap();
    assert!(t.get("text_pk").unwrap().check().is_ok());
    assert!(run(&mut t, "INSERT INTO text_pk VALUES ('a', 'dup')").is_err());
    assert!(run(&mut t, "INSERT INTO text_pk VALUES (NULL, 'bad')").is_err());
    // Table without a primary key allows duplicate values across all columns.
    run(&mut t, "CREATE TABLE no_pk (a INTEGER, b TEXT)").unwrap();
    run(&mut t, "INSERT INTO no_pk VALUES (1, 'x'), (1, 'x'), (NULL, NULL), (NULL, NULL)").unwrap();
    assert!(t.get("no_pk").unwrap().check().is_ok());
    // Corrupt row width and wrong type are caught by Table::check().
    let mut bad = t.get("no_pk").unwrap().clone();
    bad.rows.push(vec![int(1)]);
    assert!(bad.check().is_err());
    let mut bad_ty = t.get("no_pk").unwrap().clone();
    bad_ty.rows.push(vec![text("wrong"), text("ok")]);
    assert!(bad_ty.check().is_err());
}

#[test]
fn hash_join_matches_pair_scan_order_and_handles_edge_keys() {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE l (id INTEGER PRIMARY KEY, k TEXT, n INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE r (id INTEGER PRIMARY KEY, k TEXT, n INTEGER)").unwrap();
    run(
        &mut t,
        "INSERT INTO l VALUES \
         (1, 'Đà Nẵng', -9223372036854775808), \
         (2, '', 0), \
         (3, NULL, NULL), \
         (4, 'a', 9223372036854775807), \
         (5, 'a', 1)",
    )
    .unwrap();
    run(
        &mut t,
        "INSERT INTO r VALUES \
         (10, 'a', 9223372036854775807), \
         (11, 'A', 1), \
         (12, 'Đà Nẵng', -9223372036854775808), \
         (13, '', 0), \
         (14, NULL, NULL), \
         (15, 'a', 1)",
    )
    .unwrap();
    // Text key join: exact byte match ('a' != 'A'), NULL skipped, order preserved.
    let via_hash = rows(&mut t, "SELECT l.id, r.id FROM l JOIN r ON l.k = r.k");
    let via_loop = rows(&mut t, "SELECT l.id, r.id FROM l JOIN r ON l.k = r.k AND 1");
    assert_eq!(via_hash, via_loop);
    assert_eq!(
        via_hash,
        vec![
            vec![int(1), int(12)],
            vec![int(2), int(13)],
            vec![int(4), int(10)],
            vec![int(4), int(15)],
            vec![int(5), int(10)],
            vec![int(5), int(15)],
        ]
    );
    // Boundary i64 join keys (i64::MIN, 0, i64::MAX).
    let via_hash_i = rows(&mut t, "SELECT l.id, r.id FROM l JOIN r ON l.n = r.n");
    let via_loop_i = rows(&mut t, "SELECT l.id, r.id FROM l JOIN r ON l.n = r.n AND 1");
    assert_eq!(via_hash_i, via_loop_i);
    assert_eq!(
        via_hash_i,
        vec![
            vec![int(1), int(12)],
            vec![int(2), int(13)],
            vec![int(4), int(10)],
            vec![int(5), int(11)],
            vec![int(5), int(15)],
        ]
    );
}

#[test]
fn full_clause_pipeline_column_permutation_comments_and_count_limit_contract() {
    let mut t = parity_tables();
    // INSERT with permuted column list.
    run(&mut t, "INSERT INTO t (city, amount, id, cat) VALUES ('Berlin', 700, 7, 2)").unwrap();
    // All SELECT clauses together + SQL line comment with and without trailing newline.
    let sql = "SELECT city, COUNT(*), SUM(amount) FROM t \
               WHERE amount >= 200 -- filter low rows\n\
               GROUP BY city HAVING COUNT(*) >= 2 \
               ORDER BY SUM(amount) DESC, city ASC \
               LIMIT 2 OFFSET 0; -- trailing comment";
    assert_eq!(
        rows(&mut t, sql),
        vec![vec![text("Paris"), int(3), int(1300)], vec![text("Oslo"), int(2), int(700)]]
    );
    // Update 0 rows and verify unchanged.
    assert_eq!(run(&mut t, "UPDATE t SET amount = 0 WHERE id = 999").unwrap().changed, 0);
    // Document the upstream count(*) LIMIT divergence:
    // bare `count(*)` applies LIMIT to input rows (`tests.rs:102`, `having_tests.rs:142`),
    // while `count(*) AS n` runs as a grouped aggregate over all rows (matching SQLite).
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM t LIMIT 2"), vec![vec![int(2)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) AS n FROM t LIMIT 2"), vec![vec![int(7)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM t LIMIT 0"), vec![vec![int(0)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) AS n FROM t LIMIT 0"), Vec::<Vec<Value>>::new());
}
