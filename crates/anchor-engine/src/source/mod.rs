//! Databases, only ever read.

pub(crate) mod gate;
mod postgres;
mod profile;
mod sqlite;

use std::path::Path;

use crate::error::{Error, Kind, Result};
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub use postgres::Postgres;
pub use sqlite::Sqlite;

use crate::naming::slug;
use crate::ontology::{Catalog, ForeignKey};

/// How much of the data itself may be looked at.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Sampling {
    /// Rows read from each table to see how its columns are filled.
    pub rows: usize,
    /// Values kept for each column. None keeps every value out of the ontology and of the prompts.
    pub examples: usize,
    pub tables: usize,
}

impl Default for Sampling {
    fn default() -> Self {
        Self { rows: 2000, examples: 5, tables: 500 }
    }
}

/// What a query gave back.
#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
pub struct Rows {
    pub columns: Vec<String>,
    pub rows: Vec<Vec<Value>>,
    /// There were more.
    pub truncated: bool,
}

/// A database of the customer.
#[derive(Debug, Clone)]
#[allow(clippy::large_enum_variant)]
pub enum Database {
    Sqlite(Sqlite),
    Postgres(Postgres),
}

/// Schema, table and column.
pub(crate) type Place<'a> = (&'a str, &'a str, &'a str);

impl Database {
    /// A PostgreSQL address, or a SQLite file with or without `sqlite:///` in front.
    pub fn open(address: &str) -> Result<Self> {
        let address = address.trim();
        if address.starts_with("postgres://") || address.starts_with("postgresql://") {
            return Ok(Self::Postgres(Postgres::new(address, false)?));
        }
        let path = Path::new(address.strip_prefix("sqlite:///").unwrap_or(address));
        if !path.is_file() {
            return Err(Error::said(
                Kind::NotFound,
                format!("Non c'è nessun database in {}", path.display()),
                format!("There is no database in {}", path.display()),
            ));
        }
        Ok(Self::Sqlite(Sqlite::new(path)))
    }

    pub fn name(&self) -> &str {
        match self {
            Self::Sqlite(db) => &db.name,
            Self::Postgres(db) => &db.name,
        }
    }

    pub(crate) fn id(&self) -> String {
        format!("db.{}", slug(self.name(), "database"))
    }

    pub fn dialect(&self) -> &'static str {
        match self {
            Self::Sqlite(_) => "sqlite",
            Self::Postgres(_) => "postgres",
        }
    }

    /// Tables, columns, keys and how the columns are filled.
    pub async fn catalog(&self, sampling: Sampling) -> Result<Catalog> {
        let id = self.id();
        match self {
            Self::Sqlite(db) => db.catalog(id, sampling).await,
            Self::Postgres(db) => db.catalog(&id, sampling).await,
        }
    }

    /// Runs one query that only reads. What the database complains about comes back in its own words.
    pub async fn query(&self, sql: &str, most: usize) -> Result<Rows, Refusal> {
        match self {
            Self::Sqlite(db) => db.query(sql, most).await,
            Self::Postgres(db) => db.query(sql, most).await,
        }
    }

    /// Whether the database accepts a query, without running it.
    pub async fn explain(&self, sql: &str) -> Result<(), Refusal> {
        match self {
            Self::Sqlite(db) => db.explain(sql).await,
            Self::Postgres(db) => db.explain(sql).await,
        }
    }

    /// Of up to 500 different values of `child`, how many were looked at and how many are in `parent`.
    /// Nothing when the two cannot be compared.
    pub(crate) async fn inclusion(&self, child: Place<'_>, parent: Place<'_>) -> Option<(i64, i64)> {
        let sql = inclusion_sql(child, parent);
        match self {
            Self::Sqlite(db) => db.pair(sql).await,
            Self::Postgres(db) => db.pair(&sql).await,
        }
    }

    /// Opens it and looks at the first table, to say at once whether it works.
    pub async fn test(&self) -> Result<()> {
        match self {
            Self::Sqlite(db) => db.test().await,
            Self::Postgres(db) => db.test().await,
        }
    }
}

/// Why a query was not run, in the words a model needs to correct it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Refusal(pub String);

impl From<Refusal> for Error {
    fn from(refusal: Refusal) -> Self {
        Self::said(
            Kind::Invalid,
            format!("Il database ha rifiutato la domanda: {}", refusal.0),
            format!("The database refused the query: {}", refusal.0),
        )
    }
}

/// An identifier as both databases want it.
pub(crate) fn quote(identifier: &str) -> String {
    format!("\"{}\"", identifier.replace('"', "\"\""))
}

fn inclusion_sql(child: Place<'_>, parent: Place<'_>) -> String {
    let (child_table, parent_table) =
        (format!("{}.{}", quote(child.0), quote(child.1)), format!("{}.{}", quote(parent.0), quote(parent.1)));
    let (from, to) = (quote(child.2), quote(parent.2));
    format!(
        "SELECT count(*), coalesce(sum(CASE WHEN EXISTS (SELECT 1 FROM {parent_table} p WHERE p.{to} = c.k) \
         THEN 1 ELSE 0 END), 0) FROM (SELECT DISTINCT {from} AS k FROM {child_table} WHERE {from} IS NOT NULL LIMIT 500) c"
    )
}

/// A cell of text, never longer than a person would read.
fn text_value(text: &str) -> Value {
    const MOST: usize = 2000;
    if text.chars().count() <= MOST {
        return text.into();
    }
    Value::String(text.chars().take(MOST).chain(['…']).collect())
}

/// The name of a key, from its table and columns.
fn key_name(table: &str, columns: &[String], known: &[ForeignKey]) -> String {
    let base = format!("{table}.{}", columns.join("+"));
    let mut name = base.clone();
    let mut n = 2;
    while known.iter().any(|k| k.id == name) {
        name = format!("{base}_{n}");
        n += 1;
    }
    name
}
