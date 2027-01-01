//! A SQLite file.

use std::collections::BTreeMap;
use std::path::PathBuf;
use std::time::{Duration, Instant};

use crate::error::{Error, Kind, Result};
use rusqlite::{self, Connection, OpenFlags, types::ValueRef};
use serde_json::Value;

use super::profile::{Known, fill};
use super::{Refusal, Rows, Sampling, key_name, quote, text_value};
use crate::ontology::{Catalog, Column, ForeignKey, KeyOrigin, Table, TableKind};

const SCHEMA: &str = "main";
const QUERY: Duration = Duration::from_secs(30);

#[derive(Debug, Clone)]
pub struct Sqlite {
    pub path: PathBuf,
    pub name: String,
}

fn unreadable(error: &rusqlite::Error) -> Error {
    Error::said(
        Kind::Invalid,
        format!("Non riesco a leggere il database: {error}"),
        format!("The database cannot be read: {error}"),
    )
}

impl Sqlite {
    pub fn new(path: impl Into<PathBuf>) -> Self {
        let path = path.into();
        let name = path.file_stem().unwrap_or_default().to_string_lossy().into_owned();
        Self { path, name }
    }

    fn open(&self, limit: Duration) -> rusqlite::Result<Connection> {
        // The flags refuse every write; a second barrier for whatever gets here.
        let db = Connection::open_with_flags(
            &self.path,
            OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        )?;
        db.pragma_update(None, "query_only", "ON")?;
        let end = Instant::now() + limit;
        db.progress_handler(5000, Some(move || Instant::now() > end));
        Ok(db)
    }

    /// Runs something on the file away from the window.
    async fn on<T: Send + 'static>(
        &self,
        limit: Duration,
        work: impl FnOnce(Connection) -> rusqlite::Result<T> + Send + 'static,
    ) -> rusqlite::Result<T> {
        let this = self.clone();
        tokio::task::spawn_blocking(move || work(this.open(limit)?))
            .await
            .unwrap_or_else(|_| Err(rusqlite::Error::InvalidQuery))
    }

    pub(super) async fn test(&self) -> Result<()> {
        if !self.path.is_file() {
            return Err(Error::said(
                Kind::NotFound,
                format!("Il file non c'è più: {}", self.path.display()),
                format!("The file is gone: {}", self.path.display()),
            ));
        }
        let count = |db: Connection| db.query_row("SELECT count(*) FROM sqlite_master", [], |r| r.get::<_, i64>(0));
        self.on(Duration::from_secs(10), count).await.map(drop).map_err(|e| unreadable(&e))
    }

    pub(super) async fn catalog(&self, source: String, sampling: Sampling) -> Result<Catalog> {
        self.test().await?;
        self.on(Duration::from_secs(120), move |db| read_catalog(&db, &source, sampling))
            .await
            .map_err(|e| unreadable(&e))
    }

    pub(super) async fn query(&self, sql: &str, most: usize) -> Result<Rows, Refusal> {
        let sql = sql.to_owned();
        let work = move |db: Connection| {
            let mut query = db.prepare(&sql)?;
            let columns: Vec<String> = query.column_names().into_iter().map(str::to_owned).collect();
            let mut found = query.query([])?;
            let mut rows = Vec::new();
            let mut truncated = false;
            while let Some(row) = found.next()? {
                if rows.len() == most {
                    truncated = true;
                    break;
                }
                rows.push((0..columns.len()).map(|n| row.get_ref(n).map(value)).collect::<rusqlite::Result<_>>()?);
            }
            Ok(Rows { columns, rows, truncated })
        };
        self.on(QUERY, work).await.map_err(refusal)
    }

    pub(super) async fn explain(&self, sql: &str) -> Result<(), Refusal> {
        let sql = format!("EXPLAIN QUERY PLAN {sql}");
        let work = move |db: Connection| {
            let mut query = db.prepare(&sql)?;
            let mut rows = query.query([])?;
            while rows.next()?.is_some() {}
            Ok(())
        };
        self.on(Duration::from_secs(10), work).await.map_err(refusal)
    }

    pub(super) async fn pair(&self, sql: String) -> Option<(i64, i64)> {
        self.on(Duration::from_secs(10), move |db| db.query_row(&sql, [], |r| Ok((r.get(0)?, r.get(1)?)))).await.ok()
    }
}

/// The message of SQLite, without the query it repeats.
fn refusal(error: rusqlite::Error) -> Refusal {
    Refusal(match error {
        rusqlite::Error::SqliteFailure(e, _) if e.code == rusqlite::ErrorCode::OperationInterrupted => {
            "the query took too long".into()
        }
        rusqlite::Error::SqlInputError { msg, .. } | rusqlite::Error::SqliteFailure(_, Some(msg)) => msg,
        other => other.to_string(),
    })
}

fn value(cell: ValueRef<'_>) -> Value {
    match cell {
        ValueRef::Null => Value::Null,
        ValueRef::Integer(n) => n.into(),
        ValueRef::Real(n) => serde_json::Number::from_f64(n).map_or_else(|| n.to_string().into(), Value::Number),
        ValueRef::Text(t) => text_value(&String::from_utf8_lossy(t)),
        ValueRef::Blob(b) => format!("\\x{}", b.iter().take(32).map(|b| format!("{b:02x}")).collect::<String>()).into(),
    }
}

/// A value as an example. Whole numbers stored as real keep their `.0`, as they are read elsewhere.
fn example(cell: ValueRef<'_>) -> Option<String> {
    match cell {
        ValueRef::Null | ValueRef::Blob(_) => None,
        ValueRef::Integer(n) => Some(n.to_string()),
        ValueRef::Real(n) => Some(format!("{n:?}")),
        ValueRef::Text(t) => Some(String::from_utf8_lossy(t).into_owned()),
    }
}

fn read_catalog(db: &Connection, source: &str, sampling: Sampling) -> rusqlite::Result<Catalog> {
    let mut query = db.prepare(
        "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY name LIMIT ?1",
    )?;
    let objects: Vec<(String, String)> = query
        .query_map([i64::try_from(sampling.tables).unwrap_or(i64::MAX)], |r| Ok((r.get(0)?, r.get(1)?)))?
        .collect::<rusqlite::Result<_>>()?;
    let mut catalog = Catalog::default();
    for (name, kind) in &objects {
        catalog.tables.push(read_table(db, source, name, kind == "view", sampling)?);
    }
    for (name, _) in &objects {
        read_keys(db, name, &mut catalog)?;
    }
    Ok(catalog)
}

fn read_table(db: &Connection, source: &str, name: &str, view: bool, sampling: Sampling) -> rusqlite::Result<Table> {
    let mut query = db.prepare(&format!("PRAGMA table_info({})", quote(name)))?;
    let info: Vec<(String, Option<String>, bool, i64)> =
        query.query_map([], |r| Ok((r.get(1)?, r.get(2)?, r.get(3)?, r.get(5)?)))?.collect::<rusqlite::Result<_>>()?;
    let mut columns: Vec<Column> = info
        .iter()
        .map(|(name, kind, not_null, key)| Column {
            name: name.clone(),
            kind: kind.as_deref().filter(|k| !k.is_empty()).unwrap_or("any").to_lowercase(),
            nullable: !(*not_null || *key > 0),
            description: String::new(),
            sensitive: false,
            profile: None,
        })
        .collect();
    let mut keys: Vec<(i64, String)> = info.iter().filter(|c| c.3 > 0).map(|c| (c.3, c.0.clone())).collect();
    keys.sort();
    let rows: i64 = db.query_row(&format!("SELECT count(*) FROM {}", quote(name)), [], |r| r.get(0))?;
    if sampling.rows > 0 {
        let mut query = db.prepare(&format!("SELECT * FROM {} LIMIT {}", quote(name), sampling.rows))?;
        let mut sample: Vec<Vec<Option<String>>> = vec![Vec::new(); columns.len()];
        let mut found = query.query([])?;
        let mut seen = 0;
        while let Some(row) = found.next()? {
            seen += 1;
            for (n, values) in sample.iter_mut().enumerate() {
                values.push(example(row.get_ref(n)?));
            }
        }
        for (column, values) in columns.iter_mut().zip(&sample) {
            fill(column, values, rows <= seen, sampling.examples, Known::default());
        }
    }
    Ok(Table {
        id: format!("{SCHEMA}.{name}"),
        source: source.to_owned(),
        schema: SCHEMA.into(),
        name: name.to_owned(),
        kind: if view { TableKind::View } else { TableKind::Table },
        description: String::new(),
        rows: Some(rows),
        primary_key: keys.into_iter().map(|k| k.1).collect(),
        columns,
    })
}

fn read_keys(db: &Connection, name: &str, catalog: &mut Catalog) -> rusqlite::Result<()> {
    type Part = (i64, String, String, Option<String>);
    let mut query = db.prepare(&format!("PRAGMA foreign_key_list({})", quote(name)))?;
    let mut groups: BTreeMap<i64, Vec<Part>> = BTreeMap::new();
    let mut rows = query.query([])?;
    while let Some(r) = rows.next()? {
        groups.entry(r.get(0)?).or_default().push((r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?));
    }
    for (_, mut parts) in groups {
        parts.sort();
        let wanted = parts[0].1.to_lowercase();
        let Some(parent) = catalog.tables.iter().find(|t| t.name.to_lowercase() == wanted) else { continue };
        let columns: Vec<String> = parts.iter().map(|p| p.2.clone()).collect();
        let referenced: Option<Vec<String>> = parts.into_iter().map(|p| p.3).collect();
        let referenced = referenced.unwrap_or_else(|| parent.primary_key.clone());
        if referenced.len() != columns.len() {
            continue;
        }
        let (table, references) = (format!("{SCHEMA}.{name}"), parent.id.clone());
        catalog.foreign_keys.push(ForeignKey {
            id: key_name(&table, &columns, &catalog.foreign_keys),
            table,
            columns,
            references,
            referenced_columns: referenced,
            origin: KeyOrigin::Declared,
            confidence: 1.0,
        });
    }
    Ok(())
}
