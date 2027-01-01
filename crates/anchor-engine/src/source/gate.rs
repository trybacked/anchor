//! Lets through one query that only reads, over tables the catalog knows.
//!
//! What a model writes is input nobody checked. Before it reaches a database it is parsed, and it must
//! be a single `SELECT` that calls nothing able to write, wait, open files or reach another server. The
//! connection refuses to write as well: this is the first barrier, not the only one.

use std::collections::HashSet;
use std::ops::ControlFlow;
use std::sync::LazyLock;

use regex::Regex;
use sqlparser::ast::{Expr, ObjectName, Query, Select, SetExpr, Statement, TableFactor, Visit as _, Visitor};
use sqlparser::dialect::{Dialect, PostgreSqlDialect, SQLiteDialect};
use sqlparser::parser::Parser;

use super::Refusal;
use crate::ontology::Catalog;

static FORBIDDEN: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"(?i)^(pg_(sleep|read|ls|stat_file|terminate|cancel|reload|rotate|advisory|logical|create|drop|switch|notify|export|import|replication|promote|wal|backup|file|try_advisory|start|stop|signal)|lo_|dblink|set_config|query_to_xml|table_to_xml|schema_to_xml|database_to_xml|cursor_to_xml|nextval$|setval$|currval$|lastval$|copy_|load_extension$|readfile$|writefile$|edit$|fts3_tokenizer$|sqlite_)",
    )
    .unwrap_or_else(|e| unreachable!("{e}"))
});
/// Functions that stand where a table would and only give rows.
const TABLE_FUNCTIONS: [&str; 6] =
    ["generate_series", "unnest", "json_each", "jsonb_each", "json_array_elements", "jsonb_array_elements"];

/// A query that can be run, and the tables it reads.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Admitted {
    pub sql: String,
    pub tables: Vec<String>,
}

pub(crate) fn admit(sql: &str, dialect: &str, catalog: &Catalog) -> Result<Admitted, Refusal> {
    let refuse = |why: &str| Err(Refusal(why.to_owned()));
    let text = sql.trim().trim_end_matches(';').trim();
    if text.is_empty() {
        return refuse("The query is empty.");
    }
    let grammar: &dyn Dialect = if dialect == "sqlite" { &SQLiteDialect {} } else { &PostgreSqlDialect {} };
    let statements = Parser::parse_sql(grammar, text).map_err(|e| {
        Refusal(format!("The query could not be parsed: {}", e.to_string().replace("sql parser error: ", "")))
    })?;
    let [statement] = statements.as_slice() else {
        return refuse("Exactly one statement is allowed.");
    };
    if !matches!(statement, Statement::Query(_)) {
        return refuse("Only SELECT queries are allowed.");
    }
    let mut guard = Guard { catalog, scopes: Vec::new(), tables: Vec::new() };
    if let ControlFlow::Break(refusal) = statement.visit(&mut guard) {
        return Err(refusal);
    }
    let mut tables = guard.tables;
    tables.sort();
    Ok(Admitted { sql: text.to_owned(), tables })
}

struct Guard<'a> {
    catalog: &'a Catalog,
    /// Names given with `WITH`, by the query they belong to.
    scopes: Vec<HashSet<String>>,
    tables: Vec<String>,
}

fn stop(why: impl Into<String>) -> ControlFlow<Refusal> {
    ControlFlow::Break(Refusal(why.into()))
}

fn last(name: &ObjectName) -> String {
    name.0.last().and_then(|p| p.as_ident()).map(|i| i.value.clone()).unwrap_or_default()
}

fn function(name: &ObjectName) -> ControlFlow<Refusal> {
    let name = last(name);
    if name.is_empty() || FORBIDDEN.is_match(&name) {
        return stop(format!("Function {name} is not allowed."));
    }
    ControlFlow::Continue(())
}

/// What a query is made of: only selections, put together or not.
fn body(part: &SetExpr) -> ControlFlow<Refusal> {
    match part {
        SetExpr::Select(select) => plain(select),
        SetExpr::SetOperation { left, right, .. } => {
            body(left)?;
            body(right)
        }
        SetExpr::Query(_) | SetExpr::Values(_) => ControlFlow::Continue(()),
        _ => stop("Only read-only SELECT queries are allowed."),
    }
}

fn plain(select: &Select) -> ControlFlow<Refusal> {
    if select.into.is_some() {
        stop("SELECT INTO writes a table and is not allowed.")
    } else {
        ControlFlow::Continue(())
    }
}

impl Guard<'_> {
    fn table(&mut self, name: &ObjectName) -> ControlFlow<Refusal> {
        let parts: Vec<String> = name.0.iter().filter_map(|p| p.as_ident()).map(|i| i.value.clone()).collect();
        let (schema, table) = match parts.as_slice() {
            [table] => (None, table),
            [schema, table] => (Some(schema), table),
            _ => return stop("Cross-database references are not allowed."),
        };
        let same = |a: &str, b: &str| a.to_lowercase() == b.to_lowercase();
        if schema.is_none() && self.scopes.iter().any(|s| s.contains(&table.to_lowercase())) {
            return ControlFlow::Continue(());
        }
        let found: Vec<&str> = self
            .catalog
            .tables
            .iter()
            .filter(|t| same(&t.name, table) && schema.is_none_or(|s| same(&t.schema, s)))
            .map(|t| t.id.as_str())
            .collect();
        match found.as_slice() {
            [] => stop(format!("Table {name} is not part of the ontology.")),
            [id] => {
                if !self.tables.iter().any(|t| t == id) {
                    self.tables.push((*id).to_owned());
                }
                ControlFlow::Continue(())
            }
            _ => stop(format!("Qualify table {table} with its schema.")),
        }
    }
}

impl Visitor for Guard<'_> {
    type Break = Refusal;

    fn pre_visit_query(&mut self, query: &Query) -> ControlFlow<Refusal> {
        let names = query.with.iter().flat_map(|w| &w.cte_tables).map(|c| c.alias.name.value.to_lowercase());
        self.scopes.push(names.collect());
        if !query.locks.is_empty() {
            return stop("Locking rows is not allowed.");
        }
        body(&query.body)
    }

    fn post_visit_query(&mut self, _: &Query) -> ControlFlow<Refusal> {
        self.scopes.pop();
        ControlFlow::Continue(())
    }

    fn pre_visit_table_factor(&mut self, factor: &TableFactor) -> ControlFlow<Refusal> {
        match factor {
            TableFactor::Table { name, args: None, .. } => self.table(name),
            TableFactor::Table { name, args: Some(_), .. } | TableFactor::Function { name, .. } => {
                if TABLE_FUNCTIONS.contains(&last(name).to_lowercase().as_str()) {
                    ControlFlow::Continue(())
                } else {
                    stop("Table functions are not allowed.")
                }
            }
            TableFactor::Derived { .. } | TableFactor::NestedJoin { .. } | TableFactor::UNNEST { .. } => {
                ControlFlow::Continue(())
            }
            _ => stop("Table functions are not allowed."),
        }
    }

    fn pre_visit_expr(&mut self, expr: &Expr) -> ControlFlow<Refusal> {
        match expr {
            Expr::Function(f) => function(&f.name),
            _ => ControlFlow::Continue(()),
        }
    }
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use super::*;
    use crate::ontology::{Table, TableKind};

    fn catalog() -> Catalog {
        let table = |schema: &str, name: &str| Table {
            id: format!("{schema}.{name}"),
            source: "db".into(),
            schema: schema.into(),
            name: name.into(),
            kind: TableKind::Table,
            description: String::new(),
            rows: None,
            primary_key: vec![],
            columns: vec![],
        };
        Catalog {
            tables: vec![table("public", "orders"), table("public", "payments"), table("hr", "payments")],
            foreign_keys: vec![],
        }
    }

    #[test]
    fn a_query_that_reads_known_tables_passes() {
        for sql in [
            "SELECT count(*) FROM public.orders;",
            "WITH paid AS (SELECT * FROM public.payments) SELECT sum(amount) AS value FROM paid JOIN orders o ON o.id = paid.order_id",
            "SELECT o.id, (SELECT max(amount) FROM hr.payments p WHERE p.id = o.id) FROM orders o ORDER BY 1 LIMIT 3",
            "SELECT 1 FROM orders UNION ALL SELECT 2 FROM public.payments",
            "SELECT date_trunc('month', o.day)::date, count(*) FILTER (WHERE o.ok) FROM orders o GROUP BY 1",
            "SELECT d FROM generate_series(1, 3) AS d",
        ] {
            admit(sql, "postgres", &catalog()).unwrap_or_else(|e| panic!("{sql}: {e:?}"));
        }
        let found = admit("SELECT 1 FROM ORDERS, hr.payments", "postgres", &catalog()).unwrap();
        assert_eq!(found.tables, ["hr.payments", "public.orders"]);
        admit("SELECT strftime('%Y', day) FROM orders WHERE name LIKE 'a%'", "sqlite", &catalog()).unwrap();
    }

    #[test]
    fn everything_else_is_refused() {
        for sql in [
            "",
            "not sql at all",
            "DELETE FROM public.orders",
            "SELECT 1; DROP TABLE orders",
            "WITH gone AS (DELETE FROM public.orders RETURNING *) SELECT * FROM gone",
            "WITH new AS (INSERT INTO public.orders VALUES (1) RETURNING *) SELECT * FROM new",
            "SELECT * INTO copy FROM public.orders",
            "SELECT * FROM public.orders FOR UPDATE",
            "SELECT pg_sleep(10)",
            "SELECT pg_catalog.pg_read_file('/etc/passwd')",
            "SELECT \"pg_sleep\"(10) FROM orders",
            "SELECT * FROM pg_read_file('/etc/passwd')",
            "SELECT * FROM dblink('host=x', 'select 1') AS t(a int)",
            "SELECT load_extension('x')",
            "SELECT * FROM public.salaries",
            "SELECT * FROM other.public.orders",
            "SELECT * FROM payments",
            "SELECT * FROM pg_shadow WHERE 1 = (WITH pg_shadow AS (SELECT 1 AS a) SELECT a FROM pg_shadow)",
            "COPY orders TO '/tmp/x'",
            "PRAGMA writable_schema = 1",
            "ATTACH DATABASE 'x' AS y",
            "TABLE secrets",
            "EXPLAIN ANALYZE SELECT 1",
        ] {
            assert!(admit(sql, "postgres", &catalog()).is_err(), "{sql}");
            assert!(admit(sql, "sqlite", &catalog()).is_err(), "sqlite: {sql}");
        }
    }
}
