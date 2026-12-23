// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Compatibility tests adapted from two sources, keeping everything in pure
//! standard Rust (no external crates, no subprocesses):
//!
//! 1. Official SQLite public-domain TCL tests (`github.com/sqlite/sqlite`,
//!    `test/select1.test`, `test/count.test`, `test/select3.test`,
//!    `test/orderby1.test`, `test/join.test`), cited by upstream test ID.
//! 2. `rul-sqlite` (`crates/sql/tests/sqlite_parity.rs`,
//!    `non_tpc_analytical.rs`, `quality.rs`), restricted to `stack/db`'s
//!    supported SQL subset (INTEGER/TEXT strict typing, truncating integer
//!    `avg`, `[INNER] JOIN ... ON`, no `IN`/`BETWEEN`/`DISTINCT`/subqueries).

use crate::engine::{self, Output, Tables};
use crate::parse;
use crate::value::Value;

fn int(n: i64) -> Value {
    Value::Int(n)
}

fn text(t: &str) -> Value {
    Value::Text(t.into())
}

fn run(tables: &mut Tables, sql: &str) -> Result<Output, String> {
    let (statement, wanted) = parse::parse(sql)?;
    assert_eq!(wanted, 0, "{sql}");
    engine::run(tables, &statement, &[])
}

fn rows(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    run(tables, sql).unwrap().rows
}

/// Canonical sorted row representation for multiset comparison.
fn canon(mut r: Vec<Vec<Value>>) -> Vec<Vec<Value>> {
    r.sort();
    r
}

// =========================================================================
// Part 1: Tests adapted from official SQLite TCL suite (public domain)
// =========================================================================

#[test]
fn sqlite_select1_and_count_suite() {
    let mut t = Tables::new();
    // select1-1.1: selecting from a missing table is an error.
    assert!(run(&mut t, "SELECT * FROM test1").unwrap_err().contains("no table test1"));
    // count-1.1.1 / 1.1.2: empty table and two-row table.
    run(&mut t, "CREATE TABLE test1 (f1 INTEGER, f2 INTEGER)").unwrap();
    assert_eq!(rows(&mut t, "SELECT count(*) FROM test1"), vec![vec![int(0)]]);
    // count-2.7 / 2.9a / 2.9b: count(*)+1 and HAVING over empty table.
    assert_eq!(rows(&mut t, "SELECT count(*) + 1 FROM test1"), vec![vec![int(1)]]);
    assert!(rows(&mut t, "SELECT count(*) FROM test1 HAVING count(*) > 1").is_empty());
    assert_eq!(rows(&mut t, "SELECT count(*) FROM test1 HAVING count(*) < 10"), vec![vec![int(0)]]);
    // select1-1.4..1.8: column extraction order and SELECT *.
    run(&mut t, "INSERT INTO test1 (f1, f2) VALUES (11, 22)").unwrap();
    assert_eq!(rows(&mut t, "SELECT f1 FROM test1"), vec![vec![int(11)]]);
    assert_eq!(rows(&mut t, "SELECT f2 FROM test1"), vec![vec![int(22)]]);
    assert_eq!(rows(&mut t, "SELECT f2, f1 FROM test1"), vec![vec![int(22), int(11)]]);
    assert_eq!(rows(&mut t, "SELECT f1, f2 FROM test1"), vec![vec![int(11), int(22)]]);
    assert_eq!(rows(&mut t, "SELECT * FROM test1"), vec![vec![int(11), int(22)]]);
    assert_eq!(rows(&mut t, "SELECT *, * FROM test1"), vec![vec![int(11), int(22), int(11), int(22)]]);
    // select1-2.1, 2.2, 2.4, 2.5.
    run(&mut t, "INSERT INTO test1 VALUES (33, 44)").unwrap();
    assert!(parse::parse("SELECT count(f1, f2) FROM test1").is_err());
    assert_eq!(rows(&mut t, "SELECT count(f1) FROM test1"), vec![vec![int(2)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM test1"), vec![vec![int(2)]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) + 1 FROM test1"), vec![vec![int(3)]]);
    // count-2.2, 2.5, 2.6: unsupported / malformed count() forms are refused.
    for bad in [
        "SELECT count(DISTINCT *) FROM test1",
        "SELECT count() FROM test1",
        "SELECT count(DISTINCT) FROM test1",
    ] {
        assert!(parse::parse(bad).is_err(), "{bad}");
    }
}

#[test]
fn sqlite_select3_groupby_and_having_suite() {
    // Classic SQLite select3-1.0 dataset: n = 1..31, log = ceil(log2(n)).
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE t1 (n INTEGER, log INTEGER)").unwrap();
    let mut vals = Vec::new();
    for i in 1..32i64 {
        let mut j = 0i64;
        while (1i64 << j) < i {
            j += 1;
        }
        vals.push(format!("({i}, {j})"));
    }
    run(&mut t, &format!("INSERT INTO t1 VALUES {}", vals.join(","))).unwrap();

    // select3-1.1 / 1.2 (all averages are exact integers on this dataset).
    assert_eq!(rows(&mut t, "SELECT count(*) FROM t1"), vec![vec![int(31)]]);
    assert_eq!(
        rows(&mut t, "SELECT min(n), min(log), max(n), max(log), sum(n), sum(log), avg(n), avg(log) FROM t1"),
        vec![vec![int(1), int(0), int(31), int(5), int(496), int(124), int(16), int(4)]]
    );
    // select3-2.1: group counts.
    assert_eq!(
        rows(&mut t, "SELECT log, count(*) FROM t1 GROUP BY log ORDER BY log"),
        vec![
            vec![int(0), int(1)],
            vec![int(1), int(1)],
            vec![int(2), int(2)],
            vec![int(3), int(4)],
            vec![int(4), int(8)],
            vec![int(5), int(15)],
        ]
    );
    // select3-2.2: min(n) per group.
    assert_eq!(
        rows(&mut t, "SELECT log, min(n) FROM t1 GROUP BY log ORDER BY log"),
        vec![
            vec![int(0), int(1)],
            vec![int(1), int(2)],
            vec![int(2), int(3)],
            vec![int(3), int(5)],
            vec![int(4), int(9)],
            vec![int(5), int(17)],
        ]
    );
    // select3-2.13 / 2.14: empty GROUP BY is a syntax error.
    assert!(parse::parse("SELECT log, count(*) FROM t1 GROUP BY ORDER BY log").is_err());
    assert!(parse::parse("SELECT log, count(*) FROM t1 GROUP BY;").is_err());
    // select3-4.1 / 4.2 / 4.3: HAVING filters and ORDER BY aggregate expression.
    assert_eq!(
        rows(&mut t, "SELECT log, count(*) FROM t1 GROUP BY log HAVING log >= 4 ORDER BY log"),
        vec![vec![int(4), int(8)], vec![int(5), int(15)]]
    );
    let want_ge4 = vec![vec![int(3), int(4)], vec![int(4), int(8)], vec![int(5), int(15)]];
    assert_eq!(
        rows(&mut t, "SELECT log, count(*) FROM t1 GROUP BY log HAVING count(*) >= 4 ORDER BY log"),
        want_ge4
    );
    assert_eq!(
        rows(&mut t, "SELECT log, count(*) FROM t1 GROUP BY log HAVING count(*) >= 4 ORDER BY max(n) + 0"),
        want_ge4
    );
    // select3-5.1 (integer-truncated avg per group: 3.5->3, 6.5->6, 12.5->12).
    assert_eq!(
        rows(
            &mut t,
            "SELECT log, count(*), avg(n), max(n + log * 2) FROM t1 \
             GROUP BY log ORDER BY max(n + log * 2) + 0, avg(n) + 0"
        ),
        vec![
            vec![int(0), int(1), int(1), int(1)],
            vec![int(1), int(1), int(2), int(4)],
            vec![int(2), int(2), int(3), int(8)],
            vec![int(3), int(4), int(6), int(14)],
            vec![int(4), int(8), int(12), int(24)],
            vec![int(5), int(15), int(24), int(41)],
        ]
    );
}

#[test]
fn sqlite_orderby1_and_join_suite() {
    // Adapted from SQLite orderby1-1.0 / 1.1a / 1.4a (USING rewritten to ON).
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE album (aid INTEGER PRIMARY KEY, title TEXT NOT NULL)").unwrap();
    run(&mut t, "CREATE TABLE track (tid INTEGER PRIMARY KEY, aid INTEGER NOT NULL, tn INTEGER NOT NULL, name TEXT)").unwrap();
    run(&mut t, "INSERT INTO album VALUES (1, '1-one'), (2, '2-two'), (3, '3-three')").unwrap();
    run(
        &mut t,
        "INSERT INTO track VALUES \
         (1, 1, 1, 'one-a'), (2, 2, 2, 'two-b'), (3, 3, 3, 'three-c'), \
         (4, 1, 3, 'one-c'), (5, 2, 1, 'two-a'), (6, 3, 1, 'three-a')",
    )
    .unwrap();
    assert_eq!(
        rows(&mut t, "SELECT name FROM album JOIN track ON album.aid = track.aid ORDER BY title, tn"),
        vec![
            vec![text("one-a")],
            vec![text("one-c")],
            vec![text("two-a")],
            vec![text("two-b")],
            vec![text("three-a")],
            vec![text("three-c")],
        ]
    );
    assert_eq!(
        rows(&mut t, "SELECT name FROM album JOIN track ON album.aid = track.aid ORDER BY title DESC, tn"),
        vec![
            vec![text("three-a")],
            vec![text("three-c")],
            vec![text("two-a")],
            vec![text("two-b")],
            vec![text("one-a")],
            vec![text("one-c")],
        ]
    );
    // Adapted from SQLite join-1.1 / 1.2 (USING / NATURAL refused cleanly).
    run(&mut t, "CREATE TABLE j1 (a INTEGER, b INTEGER, c INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE j2 (b INTEGER, c INTEGER, d INTEGER)").unwrap();
    run(&mut t, "INSERT INTO j1 VALUES (1, 2, 3), (2, 3, 4), (3, 4, 5)").unwrap();
    run(&mut t, "INSERT INTO j2 VALUES (1, 2, 3), (2, 3, 4), (3, 4, 5)").unwrap();
    assert_eq!(
        rows(&mut t, "SELECT j1.a, j1.b, j1.c, j2.d FROM j1 INNER JOIN j2 ON j1.b = j2.b AND j1.c = j2.c ORDER BY j1.a"),
        vec![vec![int(1), int(2), int(3), int(4)], vec![int(2), int(3), int(4), int(5)]]
    );
    assert!(parse::parse("SELECT * FROM j1 NATURAL JOIN j2").is_err());
    assert!(parse::parse("SELECT * FROM j1 INNER JOIN j2 USING (b, c)").is_err());
}

// =========================================================================
// Part 2: Tests adapted from rul-sqlite (sqlite_parity / analytical / quality)
// =========================================================================

fn rulite_parity_tables() -> Tables {
    const CITIES: [&str; 5] = ["Oslo", "Zürich", "", "New York", "Đà Nẵng"];
    const STATUSES: [&str; 3] = ["paid", "unpaid", "pending"];
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE events (id INTEGER, category INTEGER, amount INTEGER, bucket INTEGER, city TEXT, status TEXT)").unwrap();
    run(&mut t, "CREATE TABLE dim (k INTEGER, bonus INTEGER, tier INTEGER, label TEXT)").unwrap();
    run(&mut t, "CREATE TABLE facts (bucket INTEGER, score INTEGER)").unwrap();
    run(&mut t, "CREATE TABLE empty_t (id INTEGER, amount INTEGER, city TEXT)").unwrap();
    let mut ev_rows = Vec::new();
    for i in 0..60usize {
        ev_rows.push(format!(
            "({},{},{},{},'{}','{}')",
            i,
            i % 4,
            (i * 37) % 900 + 10,
            i % 5,
            CITIES[i % 5],
            STATUSES[i % 3]
        ));
    }
    run(&mut t, &format!("INSERT INTO events VALUES {}", ev_rows.join(","))).unwrap();
    run(&mut t, "INSERT INTO dim VALUES (0,10,0,'alpha'),(1,20,0,'beta'),(2,30,1,'gamma'),(3,40,1,'delta'),(4,50,2,'orphan')").unwrap();
    run(&mut t, "INSERT INTO facts VALUES (0,5),(0,7),(1,11),(2,13),(2,17),(2,19),(4,23),(9,29)").unwrap();
    t
}

#[test]
fn rulite_parity_events_aggregates_groups_and_joins() {
    let mut t = rulite_parity_tables();

    // Whole-table aggregates (exact counts/sums/min/max; truncating integer avg).
    assert_eq!(
        rows(&mut t, "SELECT COUNT(*), SUM(amount), MIN(amount), MAX(amount), AVG(amount) FROM events"),
        vec![vec![int(60), int(24690), int(10), int(898), int(411)]]
    );
    // Single-table filter matrix from rul-sqlite sqlite_parity.rs.
    let checks: &[(&str, Vec<Vec<Value>>)] = &[
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE amount > 400", vec![vec![int(28), int(18242)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE amount >= 400", vec![vec![int(28), int(18242)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE amount < 200", vec![vec![int(16), int(1645)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE amount <= 200", vec![vec![int(16), int(1645)]]),
        ("SELECT COUNT(*) FROM events WHERE amount = 410", vec![vec![int(0)]]),
        ("SELECT COUNT(*) FROM events WHERE amount != 410", vec![vec![int(60)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE category = 2", vec![vec![int(15), int(6000)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE city = 'Oslo'", vec![vec![int(12), int(4230)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE city = ''", vec![vec![int(12), int(5118)]]),
        ("SELECT COUNT(*) FROM events WHERE status != 'paid'", vec![vec![int(40)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE city = 'Oslo' AND amount >= 500", vec![vec![int(4), int(2680)]]),
        ("SELECT COUNT(*) FROM events WHERE amount > 100 AND category = 1 AND id < 50", vec![vec![int(10)]]),
        ("SELECT COUNT(*) FROM events WHERE 400 < amount", vec![vec![int(28)]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE amount > 999999", vec![vec![int(0), Value::Null]]),
        ("SELECT MIN(city), MAX(city) FROM events", vec![vec![text(""), text("Đà Nẵng")]]),
        ("SELECT MIN(city), MAX(city) FROM events WHERE amount > 999999", vec![vec![Value::Null, Value::Null]]),
        ("SELECT COUNT(*), SUM(amount) FROM events WHERE city = 'Zürich' AND (category = 0 OR category = 2)", vec![vec![int(6), int(2442)]]),
        ("SELECT SUM(amount) AS total, COUNT(*) AS n FROM events WHERE status = 'pending'", vec![vec![int(8370), int(20)]]),
    ];
    for &(sql, ref want) in checks {
        assert_eq!(rows(&mut t, sql), *want, "{sql}");
    }

    // GROUP BY and ORDER BY.
    assert_eq!(
        rows(&mut t, "SELECT category, COUNT(*), SUM(amount), MIN(amount), MAX(amount), AVG(amount) FROM events GROUP BY category ORDER BY category"),
        vec![
            vec![int(0), int(15), int(6690), int(10), int(898), int(446)],
            vec![int(1), int(15), int(5445), int(23), int(787), int(363)],
            vec![int(2), int(15), int(6000), int(60), int(824), int(400)],
            vec![int(3), int(15), int(6555), int(97), int(861), int(437)],
        ]
    );
    assert_eq!(
        rows(&mut t, "SELECT city, COUNT(*) FROM events GROUP BY city ORDER BY city"),
        vec![
            vec![text(""), int(12)],
            vec![text("New York"), int(12)],
            vec![text("Oslo"), int(12)],
            vec![text("Zürich"), int(12)],
            vec![text("Đà Nẵng"), int(12)],
        ]
    );
    assert_eq!(
        rows(&mut t, "SELECT id, amount FROM events WHERE city = 'Đà Nẵng' ORDER BY amount DESC, id LIMIT 3"),
        vec![vec![int(24), int(898)], vec![int(44), int(738)], vec![int(19), int(713)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT id FROM events ORDER BY id LIMIT 5 OFFSET 55"),
        vec![vec![int(55)], vec![int(56)], vec![int(57)], vec![int(58)], vec![int(59)]]
    );
    // Multi-column GROUP BY.
    assert_eq!(
        rows(&mut t, "SELECT category, status, COUNT(*) FROM events GROUP BY category, status ORDER BY category, status").len(),
        12
    );

    // Joins: events ⋈ dim (orphan key 4 dropped) and events ⋈ facts (fan-out).
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM events JOIN dim ON events.category = dim.k"), vec![vec![int(60)]]);
    assert_eq!(
        rows(&mut t, "SELECT SUM(events.amount), SUM(dim.bonus) FROM events JOIN dim ON category = k"),
        vec![vec![int(24690), int(1500)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT tier, COUNT(*), SUM(amount) FROM events JOIN dim ON category = k GROUP BY tier ORDER BY tier"),
        vec![vec![int(0), int(30), int(12135)], vec![int(1), int(30), int(12555)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT e.id, d.label FROM events e JOIN dim d ON e.category = d.k WHERE e.id < 4 ORDER BY e.id"),
        vec![
            vec![int(0), text("alpha")],
            vec![int(1), text("beta")],
            vec![int(2), text("gamma")],
            vec![int(3), text("delta")],
        ]
    );
    assert_eq!(
        rows(&mut t, "SELECT COUNT(*), SUM(score) FROM events JOIN facts ON events.bucket = facts.bucket"),
        vec![vec![int(84), int(1140)]]
    );
    assert_eq!(
        rows(&mut t, "SELECT events.bucket, COUNT(*), SUM(score) FROM events JOIN facts ON events.bucket = facts.bucket GROUP BY events.bucket ORDER BY events.bucket"),
        vec![
            vec![int(0), int(24), int(144)],
            vec![int(1), int(12), int(132)],
            vec![int(2), int(36), int(588)],
            vec![int(4), int(12), int(276)],
        ]
    );
    // Empty table selections.
    assert_eq!(
        rows(&mut t, "SELECT COUNT(*), SUM(amount), MIN(amount), MAX(amount), AVG(amount) FROM empty_t"),
        vec![vec![int(0), Value::Null, Value::Null, Value::Null, Value::Null]]
    );
    assert!(rows(&mut t, "SELECT city, COUNT(*) FROM empty_t GROUP BY city").is_empty());
}

#[test]
fn rulite_update_delete_script_and_insert_variants() {
    let mut t = rulite_parity_tables();
    let steps: &[(&str, usize)] = &[
        ("UPDATE events SET amount = 999 WHERE id = 3", 1),
        ("UPDATE events SET category = 0 WHERE city = 'Oslo' AND amount < 300", 6),
        ("UPDATE dim SET label = 'zed' WHERE k = 2", 1),
        ("DELETE FROM events WHERE amount > 900", 1),
        ("DELETE FROM events WHERE city = '' AND status = 'paid'", 4),
        ("UPDATE events SET status = 'paid' WHERE status != 'paid' AND (category = 1 OR category = 2)", 17),
        ("DELETE FROM facts WHERE bucket = 2", 3),
        ("DELETE FROM empty_t WHERE id > 0", 0),
    ];
    for &(sql, expected_changed) in steps {
        assert_eq!(run(&mut t, sql).unwrap().changed, expected_changed, "{sql}");
    }
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM events"), vec![vec![int(55)]]);
    assert_eq!(rows(&mut t, "SELECT label FROM dim WHERE k = 2"), vec![vec![text("zed")]]);
    assert_eq!(rows(&mut t, "SELECT COUNT(*) FROM facts"), vec![vec![int(5)]]);
    assert_eq!(canon(rows(&mut t, "SELECT id FROM events WHERE id < 5")), vec![vec![int(0)], vec![int(1)], vec![int(2)], vec![int(4)]]);

    // insert_variants_match_sqlite
    let mut ins = Tables::new();
    run(&mut ins, "CREATE TABLE iv (a INTEGER, b TEXT)").unwrap();
    run(&mut ins, "INSERT INTO iv VALUES (1, 'x'), (2, 'y')").unwrap();
    run(&mut ins, "INSERT INTO iv (b, a) VALUES ('z', 3)").unwrap();
    run(&mut ins, "INSERT INTO iv VALUES (-4, 'neg'), (5, '')").unwrap();
    assert_eq!(
        rows(&mut ins, "SELECT a, b FROM iv ORDER BY a"),
        vec![
            vec![int(-4), text("neg")],
            vec![int(1), text("x")],
            vec![int(2), text("y")],
            vec![int(3), text("z")],
            vec![int(5), text("")],
        ]
    );
}

#[test]
fn rulite_non_tpc_analytical_shapes_and_quality_guards() {
    // Non-TPC analytical fixture from rul-sqlite/crates/sql/tests/non_tpc_analytical.rs.
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE sales (id INTEGER, region INTEGER, category INTEGER, customer INTEGER, amount INTEGER, qty INTEGER, status TEXT)").unwrap();
    run(&mut t, "CREATE TABLE regions (k INTEGER, name TEXT, tier INTEGER)").unwrap();
    let statuses = ["paid", "unpaid", "pending"];
    let mut vals = Vec::new();
    for i in 0..48usize {
        vals.push(format!("({},{},{},{},{},{},'{}')", i, i % 4, i % 3, i % 8, (i * 53) % 800 + 20, (i % 5) + 1, statuses[i % 3]));
    }
    run(&mut t, &format!("INSERT INTO sales VALUES {}", vals.join(","))).unwrap();
    run(&mut t, "INSERT INTO regions VALUES (0,'north',0),(1,'south',0),(2,'east',1),(3,'west',1),(4,'orphan',2)").unwrap();

    // A1: multi-predicate filter + aggregates.
    assert_eq!(
        rows(
            &mut t,
            "SELECT COUNT(*), SUM(amount), AVG(amount) FROM sales \
             WHERE amount >= 100 AND amount <= 600 AND (region = 0 OR region = 2) AND status = 'paid'"
        ),
        vec![vec![int(4), int(1332), int(333)]]
    );
    // A3: two-column GROUP BY with filter.
    assert_eq!(
        rows(
            &mut t,
            "SELECT region, category, COUNT(*), SUM(amount) FROM sales \
             WHERE status != 'unpaid' GROUP BY region, category ORDER BY region, category"
        )
        .len(),
        8
    );
    // A4: inner equi-join + grouped aggregate.
    assert_eq!(
        rows(
            &mut t,
            "SELECT name, COUNT(*), SUM(amount) FROM sales JOIN regions ON sales.region = regions.k \
             WHERE tier = 1 GROUP BY name ORDER BY name"
        ),
        vec![vec![text("east"), int(12), int(5104)], vec![text("west"), int(12), int(4940)]]
    );
    // A5: join + whole-table aggregates.
    assert_eq!(
        rows(&mut t, "SELECT COUNT(*), SUM(sales.amount), SUM(regions.tier) FROM sales JOIN regions ON region = k"),
        vec![vec![int(48), int(19944), int(24)]]
    );
    // A6: ranked top-N.
    assert_eq!(
        rows(&mut t, "SELECT category, SUM(amount) FROM sales GROUP BY category ORDER BY SUM(amount) DESC, category LIMIT 2"),
        vec![vec![int(0), int(7400)], vec![int(2), int(6696)]]
    );
    // A7: row-level ORDER BY + LIMIT slice.
    assert_eq!(
        rows(&mut t, "SELECT id, amount FROM sales WHERE amount >= 700 AND amount <= 820 ORDER BY amount DESC, id LIMIT 4"),
        vec![vec![int(15), int(815)], vec![int(30), int(810)], vec![int(45), int(805)], vec![int(14), int(762)]]
    );

    // quality.rs: atomic multi-row insert, duplicate target column, empty/whitespace input.
    let mut qt = Tables::new();
    run(&mut qt, "CREATE TABLE q (id INTEGER, label TEXT)").unwrap();
    run(&mut qt, "INSERT INTO q VALUES (1, 'ok')").unwrap();
    assert!(run(&mut qt, "INSERT INTO q VALUES (2, 'temp'), (3, 4)").is_err());
    assert!(run(&mut qt, "INSERT INTO q VALUES (2, 'temp'), (3)").is_err());
    assert!(run(&mut qt, "INSERT INTO q (id, id) VALUES (2, 3)").is_err());
    assert_eq!(rows(&mut qt, "SELECT COUNT(*) FROM q"), vec![vec![int(1)]]);
    for empty in ["", "   ", " \n\t "] {
        assert!(parse::parse(empty).is_err(), "{empty:?}");
    }
}
