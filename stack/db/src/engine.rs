// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Running a statement on the tables in memory. Pure.
//!
//! A statement is all or nothing: it works on a copy of the one table it
//! changes and puts the copy in only when every row succeeded, so a
//! failed INSERT of many rows, or an UPDATE that breaks a key half way,
//! leaves the table as it was.
//!
//! NULL is unknown, as in SQL: a comparison with NULL is unknown, and
//! WHERE keeps a row only when its condition is true. Arithmetic that
//! overflows, or divides by zero, is an error, never a wrong number.
//!
//! A SELECT with GROUP BY or an aggregate returns one row per group: the
//! aggregates fold the group's rows as they are read (see `aggregate`),
//! `count(*)` counts the rows of a group, `count(expr)` counts the rows
//! where `expr` is not NULL, and HAVING keeps the groups whose condition
//! is true.
//!
//! `JOIN ... ON` builds one table from several before any of that (see
//! `join`).

use std::collections::{BTreeMap, BTreeSet, HashSet};

use crate::aggregate;
use crate::join::{self, Exprs};
use crate::parse::{ColumnDef, Expr, Op, Pick, Statement};
use crate::value::Value;

/// The most rows one table may hold.
pub const MAX_ROWS: usize = 10_000_000;

/// One table.
#[derive(Clone, Debug, PartialEq)]
pub struct Table {
    pub columns: Vec<ColumnDef>,
    pub rows: Vec<Vec<Value>>,
}

impl Table {
    fn column(&self, name: &str) -> Result<usize, String> {
        self.columns.iter().position(|c| c.name == name).ok_or_else(|| format!("no column {name}"))
    }

    /// Whether every row fits its columns: the type, NOT NULL, and a
    /// primary key that no two rows share.
    pub fn check(&self) -> Result<(), String> {
        let mut keys: Vec<Option<HashSet<&Value>>> = self
            .columns
            .iter()
            .map(|c| c.primary_key.then(|| HashSet::with_capacity(self.rows.len())))
            .collect();
        for row in &self.rows {
            if row.len() != self.columns.len() {
                return Err("a row has the wrong number of values".into());
            }
            for (i, (value, column)) in row.iter().zip(&self.columns).enumerate() {
                if !value.fits(column.ty) {
                    return Err(format!("column {}: {} does not fit {:?}", column.name, shown(value), column.ty));
                }
                if column.not_null && *value == Value::Null {
                    return Err(format!("column {} may not be NULL", column.name));
                }
                if let Some(seen) = keys[i].as_mut() {
                    if !seen.insert(value) {
                        return Err(format!("column {}: {} is there already", column.name, shown(value)));
                    }
                }
            }
        }
        Ok(())
    }
}

fn shown(value: &Value) -> String {
    match value {
        Value::Null => "NULL".into(),
        Value::Int(n) => n.to_string(),
        Value::Text(t) => format!("'{}'", t.replace('\'', "''")),
    }
}

/// The tables by name.
pub type Tables = BTreeMap<String, Table>;

/// What a statement gives back.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Output {
    /// The names of the columns a SELECT returns.
    pub columns: Vec<String>,
    pub rows: Vec<Vec<Value>>,
    /// How many rows an INSERT, UPDATE or DELETE changed.
    pub changed: usize,
}

/// Where a column is read from while an expression is evaluated: no row
/// (VALUES, LIMIT, OFFSET), one row, or every row of a group.
#[derive(Clone, Copy)]
enum Scope<'a> {
    None,
    Row(&'a [Value]),
    Group(&'a [&'a [Value]]),
}

fn and_truth(a: Option<bool>, b: Option<bool>) -> Option<bool> {
    match (a, b) {
        (Some(false), _) | (_, Some(false)) => Some(false),
        (Some(true), Some(true)) => Some(true),
        _ => None,
    }
}

fn or_truth(a: Option<bool>, b: Option<bool>) -> Option<bool> {
    match (a, b) {
        (Some(true), _) | (_, Some(true)) => Some(true),
        (Some(false), Some(false)) => Some(false),
        _ => None,
    }
}

/// The value of `expr` in `scope`; `Scope::None` where no row is in scope
/// (VALUES, LIMIT, OFFSET), where naming a column is an error.
fn eval(expr: &Expr, table: &Table, scope: Scope, params: &[Value]) -> Result<Value, String> {
    Ok(match expr {
        Expr::Value(v) => v.clone(),
        Expr::Param(i) => params.get(*i).cloned().ok_or("a parameter is missing")?,
        Expr::Column(name) => match scope {
            Scope::Row(row) => row[table.column(name)?].clone(),
            Scope::Group(rows) => match rows.first() {
                Some(row) => row[table.column(name)?].clone(),
                None => return Err(format!("{name}: no column can be named in an empty group")),
            },
            Scope::None => return Err(format!("{name}: no column can be named here")),
        },
        Expr::Agg(agg, inner) => match scope {
            Scope::Group(rows) => {
                aggregate::fold(*agg, rows.iter().copied().map(|row| eval(inner, table, Scope::Row(row), params)))?
            }
            _ => return Err("an aggregate needs a group".into()),
        },
        Expr::Count(inner) => match scope {
            Scope::Group(rows) => match inner {
                None => Value::Int(rows.len() as i64),
                Some(inner) => {
                    let mut n: i64 = 0;
                    for row in rows {
                        if eval(inner, table, Scope::Row(row), params)? != Value::Null {
                            n += 1;
                        }
                    }
                    Value::Int(n)
                }
            },
            _ => return Err("an aggregate needs a group".into()),
        },
        Expr::Not(inner) => Value::of_truth(eval(inner, table, scope, params)?.truth()?.map(|b| !b)),
        Expr::Neg(inner) => match eval(inner, table, scope, params)? {
            Value::Null => Value::Null,
            Value::Int(n) => Value::Int(n.checked_neg().ok_or("an integer overflowed")?),
            Value::Text(_) => return Err("can't negate text".into()),
        },
        Expr::IsNull(inner, negated) => Value::of_truth(Some((eval(inner, table, scope, params)? == Value::Null) != *negated)),
        Expr::Binary(Op::And, a, b) => {
            let (a, b) = (eval(a, table, scope, params)?.truth()?, eval(b, table, scope, params)?.truth()?);
            Value::of_truth(and_truth(a, b))
        }
        Expr::Binary(Op::Or, a, b) => {
            let (a, b) = (eval(a, table, scope, params)?.truth()?, eval(b, table, scope, params)?.truth()?);
            Value::of_truth(or_truth(a, b))
        }
        Expr::Binary(op, a, b) => binary(*op, eval(a, table, scope, params)?, eval(b, table, scope, params)?)?,
    })
}

fn binary_cmp(op: Op, a: &Value, b: &Value) -> Result<Value, String> {
    if *a == Value::Null || *b == Value::Null {
        return Ok(Value::Null);
    }
    match (a, b) {
        (Value::Int(_), Value::Int(_)) | (Value::Text(_), Value::Text(_)) => {
            let order = a.sort_cmp(b);
            Ok(Value::of_truth(Some(match op {
                Op::Eq => order.is_eq(),
                Op::Ne => order.is_ne(),
                Op::Lt => order.is_lt(),
                Op::Le => order.is_le(),
                Op::Gt => order.is_gt(),
                _ => order.is_ge(),
            })))
        }
        _ => Err(format!("{op:?} can't take {} and {}", shown(a), shown(b))),
    }
}

fn binary(op: Op, a: Value, b: Value) -> Result<Value, String> {
    if a == Value::Null || b == Value::Null {
        return Ok(Value::Null);
    }
    let overflow = || "an integer overflowed".to_string();
    Ok(match (op, &a, &b) {
        (Op::Eq | Op::Ne | Op::Lt | Op::Le | Op::Gt | Op::Ge, Value::Int(_), Value::Int(_))
        | (Op::Eq | Op::Ne | Op::Lt | Op::Le | Op::Gt | Op::Ge, Value::Text(_), Value::Text(_)) => {
            let order = a.sort_cmp(&b);
            Value::of_truth(Some(match op {
                Op::Eq => order.is_eq(),
                Op::Ne => order.is_ne(),
                Op::Lt => order.is_lt(),
                Op::Le => order.is_le(),
                Op::Gt => order.is_gt(),
                _ => order.is_ge(),
            }))
        }
        (Op::Add, Value::Int(x), Value::Int(y)) => Value::Int(x.checked_add(*y).ok_or_else(overflow)?),
        (Op::Sub, Value::Int(x), Value::Int(y)) => Value::Int(x.checked_sub(*y).ok_or_else(overflow)?),
        (Op::Mul, Value::Int(x), Value::Int(y)) => Value::Int(x.checked_mul(*y).ok_or_else(overflow)?),
        (Op::Div, Value::Int(_), Value::Int(0)) => return Err("division by zero".into()),
        (Op::Div, Value::Int(x), Value::Int(y)) => Value::Int(x.checked_div(*y).ok_or_else(overflow)?),
        (Op::Concat, Value::Text(x), Value::Text(y)) => Value::Text(format!("{x}{y}")),
        _ => return Err(format!("{op:?} can't take {} and {}", shown(&a), shown(&b))),
    })
}

fn keeps(filter: &Option<Expr>, table: &Table, scope: Scope, params: &[Value]) -> Result<bool, String> {
    match filter {
        None => Ok(true),
        Some(expr) => Ok(eval(expr, table, scope, params)?.truth()? == Some(true)),
    }
}

/// Whether `expr` is true on `row` of `table`: the `ON` of a join.
pub(crate) fn holds(expr: &Expr, table: &Table, row: &[Value], params: &[Value]) -> Result<bool, String> {
    Ok(eval(expr, table, Scope::Row(row), params)?.truth()? == Some(true))
}

fn count(expr: &Option<Expr>, table: &Table, params: &[Value], what: &str) -> Result<Option<usize>, String> {
    let Some(expr) = expr else { return Ok(None) };
    match eval(expr, table, Scope::None, params)? {
        Value::Int(n) if n >= 0 => Ok(Some(usize::try_from(n).unwrap_or(usize::MAX))),
        other => Err(format!("{what} must be a whole number from 0, not {}", shown(&other))),
    }
}

/// Sorts `keyed` by the ORDER BY expressions, each ascending or descending.
fn sort_by_order<T>(keyed: &mut [(Vec<Value>, T)], order: &[(Expr, bool)]) {
    keyed.sort_by(|(a, _), (b, _)| {
        for ((x, y), (_, descending)) in a.iter().zip(b).zip(order) {
            let o = x.sort_cmp(y);
            if o.is_ne() {
                return if *descending { o.reverse() } else { o };
            }
        }
        std::cmp::Ordering::Equal
    });
}

/// The OFFSET and LIMIT as row counts: how many to skip, how many to take.
fn window(offset: &Option<Expr>, limit: &Option<Expr>, table: &Table, params: &[Value]) -> Result<(usize, usize), String> {
    let skip = count(offset, table, params, "OFFSET")?.unwrap_or(0);
    let take = count(limit, table, params, "LIMIT")?.unwrap_or(usize::MAX);
    Ok((skip, take))
}

/// The column names a SELECT returns, in pick order.
fn column_names(table: &Table, picks: &[Pick]) -> Vec<String> {
    let mut columns = Vec::new();
    for pick in picks {
        match pick {
            // A joined column is `q.col` inside; its name outside is `col`.
            Pick::All => columns.extend(table.columns.iter().map(|c| c.name.rsplit('.').next().unwrap_or(&c.name).to_string())),
            Pick::Expr(_, label) => columns.push(label.clone()),
            Pick::Count => columns.push("count".into()),
        }
    }
    columns
}

/// Whether a table's name and column definitions satisfy the invariants
/// CREATE TABLE enforces: non-empty names without `.`, no duplicate column
/// names, at most one primary key column, and every primary key NOT NULL.
pub(crate) fn check_schema(name: &str, columns: &[ColumnDef]) -> Result<(), String> {
    if name.is_empty() || name.contains('.') {
        return Err(format!("invalid table name {name:?}"));
    }
    let mut seen = BTreeSet::new();
    for column in columns {
        if column.name.is_empty() || column.name.contains('.') {
            return Err(format!("invalid column name {:?}", column.name));
        }
        if !seen.insert(&column.name) {
            return Err(format!("column {} is named twice", column.name));
        }
        if column.primary_key && !column.not_null {
            return Err(format!("column {}: primary key must be not null", column.name));
        }
    }
    if columns.iter().filter(|c| c.primary_key).count() > 1 {
        return Err("a table has one primary key column at most".into());
    }
    Ok(())
}

/// Runs a read-only SELECT without cloning the database tables.
pub fn select(tables: &Tables, statement: &Statement, params: &[Value]) -> Result<Output, String> {
    run_select(tables, statement, params)
}

/// Runs one statement that is not BEGIN, COMMIT or ROLLBACK (those belong
/// to the caller, who owns the copies).
pub fn run(tables: &mut Tables, statement: &Statement, params: &[Value]) -> Result<Output, String> {
    match statement {
        Statement::CreateTable { name, columns, if_not_exists } => {
            if tables.contains_key(name) {
                return if *if_not_exists { Ok(Output::default()) } else { Err(format!("table {name} is there already")) };
            }
            check_schema(name, columns)?;
            tables.insert(name.clone(), Table { columns: columns.clone(), rows: Vec::new() });
            Ok(Output::default())
        }
        Statement::DropTable { name, if_exists } => {
            if tables.remove(name).is_none() && !if_exists {
                return Err(format!("no table {name}"));
            }
            Ok(Output::default())
        }
        Statement::Insert { table: name, columns, rows } => {
            let table = tables.get(name).ok_or_else(|| format!("no table {name}"))?;
            let targets: Vec<usize> = match columns {
                Some(names) => names.iter().map(|n| table.column(n)).collect::<Result<_, _>>()?,
                None => (0..table.columns.len()).collect(),
            };
            if targets.iter().collect::<BTreeSet<_>>().len() != targets.len() {
                return Err("a column is named twice".into());
            }
            if table.rows.len().saturating_add(rows.len()) > MAX_ROWS {
                return Err(format!("a table holds {MAX_ROWS} rows at most"));
            }
            let mut copy = table.clone();
            let empty = vec![Value::Null; copy.columns.len()];
            for exprs in rows {
                if exprs.len() != targets.len() {
                    return Err(format!("{} values for {} columns", exprs.len(), targets.len()));
                }
                let mut row = empty.clone();
                for (expr, &target) in exprs.iter().zip(&targets) {
                    row[target] = eval(expr, table, Scope::None, params)?;
                }
                copy.rows.push(row);
            }
            copy.check()?;
            tables.insert(name.clone(), copy);
            Ok(Output { changed: rows.len(), ..Output::default() })
        }
        Statement::Update { table: name, set, filter } => {
            let table = tables.get(name).ok_or_else(|| format!("no table {name}"))?;
            let targets: Vec<(usize, &Expr)> = set.iter().map(|(n, e)| Ok((table.column(n)?, e))).collect::<Result<_, String>>()?;
            for &(_, expr) in &targets {
                aggregate::check_columns(expr, &table.columns)?;
            }
            if let Some(f) = filter {
                aggregate::check_columns(f, &table.columns)?;
            }
            let mut copy = table.clone();
            let mut changed = 0;
            for (old, new) in table.rows.iter().zip(copy.rows.iter_mut()) {
                if keeps(filter, table, Scope::Row(&old[..]), params)? {
                    for (target, expr) in &targets {
                        new[*target] = eval(expr, table, Scope::Row(&old[..]), params)?;
                    }
                    changed += 1;
                }
            }
            copy.check()?;
            tables.insert(name.clone(), copy);
            Ok(Output { changed, ..Output::default() })
        }
        Statement::Delete { table: name, filter } => {
            let table = tables.get(name).ok_or_else(|| format!("no table {name}"))?;
            if let Some(f) = filter {
                aggregate::check_columns(f, &table.columns)?;
            }
            // Collect matching row indices first so a zero-match DELETE clones
            // no rows at all, and a matching DELETE drops rows in place.
            let mut drop_indices = Vec::new();
            for (idx, row) in table.rows.iter().enumerate() {
                if keeps(filter, table, Scope::Row(&row[..]), params)? {
                    drop_indices.push(idx);
                }
            }
            let changed = drop_indices.len();
            if changed > 0 {
                if let Some(table) = tables.get_mut(name) {
                    let mut idx = 0usize;
                    let mut next = drop_indices.into_iter().peekable();
                    table.rows.retain(|_| {
                        let drop = next.peek() == Some(&idx);
                        if drop {
                            next.next();
                        }
                        idx += 1;
                        !drop
                    });
                }
            }
            Ok(Output { changed, ..Output::default() })
        }
        Statement::Select { .. } => run_select(tables, statement, params),
        Statement::Begin | Statement::Commit | Statement::Rollback => Err("BEGIN, COMMIT and ROLLBACK are run by the database".into()),
    }
}

fn run_select(tables: &Tables, statement: &Statement, params: &[Value]) -> Result<Output, String> {
            let Statement::Select { table: name, alias, joins, picks, filter, group, having, order, limit, offset } = statement else {
                return Err("select expects a SELECT statement".into());
            };
            // The names are rewritten first, so what follows sees one table
            // and plain names whether or not the query joins or qualifies.
            let mut exprs = Exprs { picks: picks.clone(), filter: filter.clone(), group: group.clone(), having: having.clone(), order: order.clone() };
            let joined;
            let table = if joins.is_empty() {
                let table = tables.get(name).ok_or_else(|| format!("no table {name}"))?;
                join::plain(name, alias.as_deref(), table, &mut exprs)?;
                table
            } else {
                joined = join::joined(tables, name, alias.as_deref(), joins, &mut exprs, params)?;
                &joined
            };
            let Exprs { picks, filter, group, having, order } = &exprs;
            let mut rows: Vec<&[Value]> = Vec::new();
            let filter_idx = filter.as_ref().map(|f| resolve_cols(f, table)).transpose()?;
            if let Some(ref f) = filter_idx {
                for row in &table.rows {
                    let row: &[Value] = row;
                    if eval_idx(f, Scope::Row(row), params)?.truth()? == Some(true) {
                        rows.push(row);
                    }
                }
            } else {
                rows.reserve(table.rows.len());
                for row in &table.rows {
                    rows.push(row);
                }
            }
            // A bare `count(*)` picked on its own is an aggregate too: with
            // HAVING present the query runs as grouped, so HAVING is
            // evaluated over the one implicit group instead of being ignored.
            let grouped = !group.is_empty()
                || picks.iter().any(|p| matches!(p, Pick::Expr(e, _) if aggregate::has_agg(e)))
                || having.as_ref().map_or(false, aggregate::has_agg)
                || order.iter().any(|(e, _)| aggregate::has_agg(e))
                || (having.is_some() && picks.iter().any(|p| *p == Pick::Count));
            if having.is_some() && !grouped {
                return Err("HAVING needs GROUP BY or an aggregate".into());
            }
            if !grouped {
                // A plain SELECT names its columns whatever rows the table
                // holds, as in SQL: on an empty table no row is ever read,
                // so the names are checked before any row.
                for pick in picks {
                    if let Pick::Expr(e, _) = pick {
                        aggregate::check_columns(e, &table.columns)?;
                    }
                }
                if let Some(f) = filter {
                    aggregate::check_columns(f, &table.columns)?;
                }
                for (e, _) in order {
                    aggregate::check_columns(e, &table.columns)?;
                }
                // One output row per table row, and `count(*)` picked alone.
                let counting = picks.iter().any(|p| *p == Pick::Count);
                if counting && picks.iter().any(|p| *p != Pick::Count) {
                    return Err("count(*) can't be picked with anything else".into());
                }
                if !order.is_empty() {
                    let mut keyed = Vec::with_capacity(rows.len());
                    for row in rows {
                        let key: Vec<Value> = order.iter().map(|(e, _)| eval(e, table, Scope::Row(row), params)).collect::<Result<_, _>>()?;
                        keyed.push((key, row));
                    }
                    sort_by_order(&mut keyed, order);
                    rows = keyed.into_iter().map(|(_, row)| row).collect();
                }
                let (skip, take) = window(offset, limit, table, params)?;
                if counting {
                    let n = rows.len().saturating_sub(skip).min(take);
                    return Ok(Output { columns: vec!["count".into(); picks.len()], rows: vec![vec![Value::Int(n as i64); picks.len()]], changed: 0 });
                }
                let columns = column_names(table, picks);
                let mut out = Vec::new();
                for row in rows.into_iter().skip(skip).take(take) {
                    let mut values = Vec::with_capacity(columns.len());
                    for pick in picks {
                        match pick {
                            Pick::All => values.extend(row.iter().cloned()),
                            Pick::Expr(expr, _) => values.push(eval(expr, table, Scope::Row(row), params)?),
                            Pick::Count => {}
                        }
                    }
                    out.push(values);
                }
                return Ok(Output { columns, rows: out, changed: 0 });
            }
            // GROUP BY or an aggregate: one output row per group.
            if picks.iter().any(|p| *p == Pick::All) {
                return Err("SELECT * can't be used with GROUP BY or an aggregate".into());
            }
            for pick in picks {
                if let Pick::Expr(e, _) = pick {
                    aggregate::check_grouped(e, group)?;
                    aggregate::check_nested(e)?;
                    aggregate::check_types(e, &table.columns)?;
                    aggregate::check_columns(e, &table.columns)?;
                }
            }
            if let Some(f) = filter {
                // WHERE is read per row before the groups form: the columns it
                // names must exist whatever rows the table holds, but need not
                // be grouping columns.
                aggregate::check_columns(f, &table.columns)?;
            }
            if let Some(h) = having {
                aggregate::check_grouped(h, group)?;
                aggregate::check_nested(h)?;
                aggregate::check_types(h, &table.columns)?;
                aggregate::check_columns(h, &table.columns)?;
            }
            for (e, _) in order {
                aggregate::check_grouped(e, group)?;
                aggregate::check_nested(e)?;
                aggregate::check_types(e, &table.columns)?;
                aggregate::check_columns(e, &table.columns)?;
            }
            for e in group {
                aggregate::check_columns(e, &table.columns)?;
            }
            let mut groups: Vec<Vec<&[Value]>> = Vec::new();
            if group.is_empty() {
                groups.push(rows);
            } else if group.len() == 1 {
                if let Expr::Column(col_name) = &group[0] {
                    // Single-column GROUP BY: borrow `&Value` keys directly to
                    // avoid allocating one `Vec<Value>` per input row while
                    // preserving `BTreeMap` sorted group order.
                    let idx = table.column(col_name)?;
                    let mut by_key: BTreeMap<&Value, Vec<&[Value]>> = BTreeMap::new();
                    for row in rows {
                        by_key.entry(&row[idx]).or_default().push(row);
                    }
                    groups = by_key.into_values().collect();
                } else {
                    let g0 = resolve_cols(&group[0], table)?;
                    let mut by_key: BTreeMap<Value, Vec<&[Value]>> = BTreeMap::new();
                    for row in rows {
                        let key = eval_idx(&g0, Scope::Row(row), params)?;
                        by_key.entry(key).or_default().push(row);
                    }
                    groups = by_key.into_values().collect();
                }
            } else {
                let g_idx: Vec<IExpr> = group.iter().map(|e| resolve_cols(e, table)).collect::<Result<_, _>>()?;
                let mut by_key: BTreeMap<Vec<Value>, Vec<&[Value]>> = BTreeMap::new();
                for row in rows {
                    let key: Vec<Value> = g_idx.iter().map(|e| eval_idx(e, Scope::Row(row), params)).collect::<Result<_, _>>()?;
                    by_key.entry(key).or_default().push(row);
                }
                groups = by_key.into_values().collect();
            }
            let having_idx = having.as_ref().map(|h| resolve_cols(h, table)).transpose()?;
            let pick_idx: Vec<Option<IExpr>> = picks
                .iter()
                .map(|p| match p {
                    Pick::Expr(e, _) => resolve_cols(e, table).map(Some),
                    Pick::All | Pick::Count => Ok(None),
                })
                .collect::<Result<_, _>>()?;
            let order_idx: Vec<IExpr> = order.iter().map(|(e, _)| resolve_cols(e, table)).collect::<Result<_, _>>()?;
            let mut keyed: Vec<(Vec<Value>, Vec<Value>)> = Vec::new();
            for g in groups {
                if let Some(ref h) = having_idx {
                    if eval_idx(h, Scope::Group(&g[..]), params)?.truth()? != Some(true) {
                        continue;
                    }
                }
                let mut values = Vec::with_capacity(picks.len());
                for (pick, compiled) in picks.iter().zip(&pick_idx) {
                    match pick {
                        Pick::All => return Err("SELECT * can't be used with GROUP BY or an aggregate".into()),
                        Pick::Count => values.push(Value::Int(g.len() as i64)),
                        Pick::Expr(_, _) => {
                            let e = compiled.as_ref().ok_or("missing expression")?;
                            values.push(eval_idx(e, Scope::Group(&g[..]), params)?);
                        }
                    }
                }
                let keys: Vec<Value> = order_idx.iter().map(|e| eval_idx(e, Scope::Group(&g[..]), params)).collect::<Result<_, _>>()?;
                keyed.push((keys, values));
            }
            if !order.is_empty() {
                sort_by_order(&mut keyed, order);
            }
            let (skip, take) = window(offset, limit, table, params)?;
            let columns = column_names(table, picks);
            let out: Vec<Vec<Value>> = keyed.into_iter().skip(skip).take(take).map(|(_, row)| row).collect();
            Ok(Output { columns, rows: out, changed: 0 })
}

/// Expression with column names pre-resolved to positional indices so hot
/// SELECT scans avoid linear column-name lookups on every row.
enum IExpr {
    Value(Value),
    Param(usize),
    Col(usize),
    Not(Box<IExpr>),
    Neg(Box<IExpr>),
    IsNull(Box<IExpr>, bool),
    Binary(Op, Box<IExpr>, Box<IExpr>),
    Agg(crate::parse::Agg, Box<IExpr>),
    Count(Option<Box<IExpr>>),
}

fn resolve_cols(expr: &Expr, table: &Table) -> Result<IExpr, String> {
    Ok(match expr {
        Expr::Value(v) => IExpr::Value(v.clone()),
        Expr::Param(i) => IExpr::Param(*i),
        Expr::Column(name) => IExpr::Col(table.column(name)?),
        Expr::Not(inner) => IExpr::Not(Box::new(resolve_cols(inner, table)?)),
        Expr::Neg(inner) => IExpr::Neg(Box::new(resolve_cols(inner, table)?)),
        Expr::IsNull(inner, neg) => IExpr::IsNull(Box::new(resolve_cols(inner, table)?), *neg),
        Expr::Binary(op, a, b) => IExpr::Binary(*op, Box::new(resolve_cols(a, table)?), Box::new(resolve_cols(b, table)?)),
        Expr::Agg(agg, inner) => IExpr::Agg(*agg, Box::new(resolve_cols(inner, table)?)),
        Expr::Count(None) => IExpr::Count(None),
        Expr::Count(Some(inner)) => IExpr::Count(Some(Box::new(resolve_cols(inner, table)?))),
    })
}

fn eval_idx(expr: &IExpr, scope: Scope, params: &[Value]) -> Result<Value, String> {
    Ok(match expr {
        IExpr::Value(v) => v.clone(),
        IExpr::Param(i) => params.get(*i).cloned().ok_or("a parameter is missing")?,
        IExpr::Col(idx) => match scope {
            Scope::Row(row) => row[*idx].clone(),
            Scope::Group(rows) => match rows.first() {
                Some(row) => row[*idx].clone(),
                None => return Err("no column can be named in an empty group".into()),
            },
            Scope::None => return Err("no column can be named here".into()),
        },
        IExpr::Agg(agg, inner) => match scope {
            Scope::Group(rows) => match inner.as_ref() {
                IExpr::Col(idx) => {
                    aggregate::fold_refs(*agg, rows.iter().copied().map(|row| &row[*idx]))?
                }
                _ => aggregate::fold(*agg, rows.iter().copied().map(|row| eval_idx(inner, Scope::Row(row), params)))?,
            },
            _ => return Err("an aggregate needs a group".into()),
        },
        IExpr::Count(inner) => match scope {
            Scope::Group(rows) => match inner {
                None => Value::Int(rows.len() as i64),
                Some(inner) => {
                    let mut n: i64 = 0;
                    for row in rows {
                        if eval_idx(inner, Scope::Row(row), params)? != Value::Null {
                            n += 1;
                        }
                    }
                    Value::Int(n)
                }
            },
            _ => return Err("an aggregate needs a group".into()),
        },
        IExpr::Not(inner) => Value::of_truth(eval_idx(inner, scope, params)?.truth()?.map(|b| !b)),
        IExpr::Neg(inner) => match eval_idx(inner, scope, params)? {
            Value::Null => Value::Null,
            Value::Int(n) => Value::Int(n.checked_neg().ok_or("an integer overflowed")?),
            Value::Text(_) => return Err("can't negate text".into()),
        },
        IExpr::IsNull(inner, negated) => Value::of_truth(Some((eval_idx(inner, scope, params)? == Value::Null) != *negated)),
        IExpr::Binary(Op::And, a, b) => {
            let (a, b) = (eval_idx(a, scope, params)?.truth()?, eval_idx(b, scope, params)?.truth()?);
            Value::of_truth(and_truth(a, b))
        }
        IExpr::Binary(Op::Or, a, b) => {
            let (a, b) = (eval_idx(a, scope, params)?.truth()?, eval_idx(b, scope, params)?.truth()?);
            Value::of_truth(or_truth(a, b))
        }
        IExpr::Binary(op, a, b) => match (op, a.as_ref(), b.as_ref()) {
            (
                Op::Eq | Op::Ne | Op::Lt | Op::Le | Op::Gt | Op::Ge,
                IExpr::Col(idx),
                IExpr::Value(rhs),
            ) => match scope {
                Scope::Row(row) => binary_cmp(*op, &row[*idx], rhs)?,
                Scope::Group(rows) => match rows.first() {
                    Some(row) => binary_cmp(*op, &row[*idx], rhs)?,
                    None => return Err("no column can be named in an empty group".into()),
                },
                Scope::None => return Err("no column can be named here".into()),
            },
            (
                Op::Eq | Op::Ne | Op::Lt | Op::Le | Op::Gt | Op::Ge,
                IExpr::Value(lhs),
                IExpr::Col(idx),
            ) => match scope {
                Scope::Row(row) => binary_cmp(*op, lhs, &row[*idx])?,
                Scope::Group(rows) => match rows.first() {
                    Some(row) => binary_cmp(*op, lhs, &row[*idx])?,
                    None => return Err("no column can be named in an empty group".into()),
                },
                Scope::None => return Err("no column can be named here".into()),
            },
            _ => binary(*op, eval_idx(a, scope, params)?, eval_idx(b, scope, params)?)?,
        },
    })
}

/// Whether a statement can change the tables.
pub fn writes(statement: &Statement) -> bool {
    !matches!(statement, Statement::Select { .. } | Statement::Begin | Statement::Commit | Statement::Rollback)
}
