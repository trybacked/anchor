//! PostgreSQL. Every operation is a transaction that cannot write, with a limit on its time.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use crate::error::{Error, Kind, Result};
use futures_util::{StreamExt as _, TryStreamExt as _};
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::crypto::CryptoProvider;
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use rustls::{ClientConfig, DigitallySignedStruct, RootCertStore, SignatureScheme};
use serde_json::Value;
use tokio_postgres::config::{Host, SslMode};
use tokio_postgres::types::{ToSql, Type};
use tokio_postgres::{Client, Config, NoTls, Transaction};
use tokio_postgres_rustls::MakeRustlsConnect;

use super::profile::{Known, fill};
use super::{Refusal, Rows, Sampling, key_name, quote, text_value};
use crate::ontology::{Catalog, Column, ForeignKey, KeyOrigin, Table, TableKind};

#[derive(Clone)]
pub struct Postgres {
    config: Config,
    pub name: String,
    /// Talks to a server whose certificate nobody vouches for.
    accept_any: bool,
}

impl std::fmt::Debug for Postgres {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Postgres").field("name", &self.name).finish_non_exhaustive()
    }
}

/// Types whose text is large or says nothing as an example.
const UNSAMPLED: [&str; 8] = ["bytea", "json", "xml", "tsvector", "tsquery", "vector", "geometry", "geography"];
const MOST_COUNTED: i64 = 1_000_000;

const TABLES: &str = "
SELECT c.oid, n.nspname::text, c.relname::text, c.relkind::text, c.reltuples::bigint,
       pg_catalog.obj_description(c.oid, 'pg_class')
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND NOT c.relispartition
  AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
  AND pg_catalog.has_schema_privilege(n.oid, 'USAGE')
  AND pg_catalog.has_table_privilege(c.oid, 'SELECT')
ORDER BY n.nspname, c.relname
LIMIT $1";
const COLUMNS: &str = "
SELECT a.attrelid, a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod),
       NOT a.attnotnull, pg_catalog.col_description(a.attrelid, a.attnum)
FROM pg_catalog.pg_attribute a
WHERE a.attrelid = ANY($1) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attrelid, a.attnum";
const CONSTRAINTS: &str = "
SELECT k.conrelid, k.contype::text, k.confrelid,
       ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
             WHERE a.attrelid = k.conrelid AND a.attnum = ANY(k.conkey)
             ORDER BY pg_catalog.array_position(k.conkey, a.attnum)),
       ARRAY(SELECT a.attname::text FROM pg_catalog.pg_attribute a
             WHERE a.attrelid = k.confrelid AND a.attnum = ANY(k.confkey)
             ORDER BY pg_catalog.array_position(k.confkey, a.attnum))
FROM pg_catalog.pg_constraint k
WHERE k.conrelid = ANY($1) AND k.contype IN ('p', 'f')
ORDER BY k.conrelid, k.conname";
const STATISTICS: &str = "
SELECT schemaname::text, tablename::text, attname::text, null_frac, n_distinct
FROM pg_catalog.pg_stats
WHERE schemaname = ANY($1)";

fn refuse(kind: Kind, it: impl Into<String>, en: impl Into<String>) -> Error {
    Error::said(kind, it, en)
}

/// Settings of other tools that often travel in an address and mean nothing here.
fn without_strangers(address: &str) -> String {
    const KNOWN: [&str; 10] = [
        "user",
        "password",
        "dbname",
        "options",
        "application_name",
        "sslmode",
        "host",
        "port",
        "connect_timeout",
        "channel_binding",
    ];
    let Some((base, query)) = address.split_once('?') else { return address.to_owned() };
    let kept: Vec<String> = query
        .split('&')
        .filter_map(|pair| {
            let (name, value) = pair.split_once('=')?;
            // Certificates are always checked: these ask for what is done anyway.
            let value = if matches!(value, "verify-full" | "verify-ca") { "require" } else { value };
            KNOWN.contains(&name).then(|| format!("{name}={value}"))
        })
        .collect();
    if kept.is_empty() { base.to_owned() } else { format!("{base}?{}", kept.join("&")) }
}

impl Postgres {
    /// `address` is what every provider gives: `postgresql://user:password@host/database`.
    pub fn new(address: &str, accept_any: bool) -> Result<Self> {
        let address = address.trim();
        let wrong = || {
            refuse(
                Kind::Invalid,
                "L'indirizzo deve essere così: postgresql://utente:password@server/database. \
                 Se la password ha simboli come @ o #, vanno scritti come %40 e %23.",
                "The address must look like postgresql://user:password@server/database. \
                 If the password has signs like @ or #, write them as %40 and %23.",
            )
        };
        if !(address.starts_with("postgres://") || address.starts_with("postgresql://")) {
            return Err(wrong());
        }
        let mut config: Config = without_strangers(address).parse().map_err(|_| wrong())?;
        if config.get_hosts().is_empty() {
            return Err(wrong());
        }
        config.connect_timeout(Duration::from_secs(8)).application_name("anchor");
        let name = config.get_dbname().or(config.get_user()).unwrap_or("postgres").to_owned();
        Ok(Self { config, name, accept_any })
    }

    /// Where it is, without who enters and with which password.
    pub fn place(&self) -> String {
        let host = match self.config.get_hosts().first() {
            Some(Host::Tcp(host)) => host.clone(),
            #[cfg(unix)]
            Some(Host::Unix(path)) => path.display().to_string(),
            _ => String::new(),
        };
        format!("{host}/{}", self.name)
    }

    fn is_local(&self) -> bool {
        self.config.get_hosts().iter().all(|h| match h {
            Host::Tcp(host) => matches!(host.as_str(), "localhost" | "127.0.0.1" | "::1"),
            #[cfg(unix)]
            Host::Unix(_) => true,
        })
    }

    async fn connect(&self) -> Result<Client> {
        if self.config.get_ssl_mode() == SslMode::Disable {
            let (client, connection) = self.config.connect(NoTls).await.map_err(|e| unreachable(&e))?;
            tokio::spawn(connection);
            return Ok(client);
        }
        let tls = MakeRustlsConnect::new(trust(self.accept_any || self.is_local())?);
        let (client, connection) = self.config.connect(tls).await.map_err(|e| unreachable(&e))?;
        tokio::spawn(connection);
        Ok(client)
    }

    /// A transaction that reads and then goes away.
    async fn reading(client: &mut Client, seconds: u32) -> Result<Transaction<'_>, tokio_postgres::Error> {
        let transaction = client.build_transaction().read_only(true).start().await?;
        transaction
            .batch_execute(&format!("SET LOCAL statement_timeout = '{seconds}s'; SET LOCAL lock_timeout = '2s'"))
            .await?;
        Ok(transaction)
    }

    pub(super) async fn test(&self) -> Result<()> {
        let mut client = self.connect().await?;
        let transaction = Self::reading(&mut client, 10).await.map_err(|e| unreachable(&e))?;
        transaction.query_one("SELECT 1", &[]).await.map_err(|e| unreachable(&e))?;
        Ok(())
    }

    pub(super) async fn catalog(&self, source: &str, sampling: Sampling) -> Result<Catalog> {
        let mut client = self.connect().await?;
        let found = read_structure(&mut client, sampling.tables).await.map_err(|e| {
            let why = said(&e);
            refuse(
                Kind::Provider,
                format!("Non riesco a leggere la struttura del database: {why}"),
                format!("The structure of the database cannot be read: {why}"),
            )
        })?;
        let Structure { relations, mut columns, constraints, statistics } = found;
        let mut catalog = Catalog::default();
        let names: HashMap<u32, String> =
            relations.iter().map(|r| (r.oid, format!("{}.{}", r.schema, r.name))).collect();
        for r in &relations {
            let mut columns = columns.remove(&r.oid).unwrap_or_default();
            // A dot in a name would make the identifiers ambiguous.
            if columns.is_empty() || r.name.contains('.') || r.schema.contains('.') {
                continue;
            }
            let rows = profile(&mut client, r, &mut columns, &statistics, sampling).await;
            let key = constraints.iter().find(|k| k.table == r.oid && k.kind == "p").map(|k| k.columns.clone());
            catalog.tables.push(Table {
                id: names[&r.oid].clone(),
                source: source.to_owned(),
                schema: r.schema.clone(),
                name: r.name.clone(),
                kind: if matches!(r.kind.as_str(), "v" | "m") { TableKind::View } else { TableKind::Table },
                description: r.comment.clone().unwrap_or_default(),
                rows,
                primary_key: key.unwrap_or_default(),
                columns,
            });
        }
        for k in constraints.into_iter().filter(|k| k.kind == "f") {
            let (Some(table), Some(references)) = (names.get(&k.table), names.get(&k.parent)) else { continue };
            if catalog.table(table).is_none() || catalog.table(references).is_none() {
                continue;
            }
            catalog.foreign_keys.push(ForeignKey {
                id: key_name(table, &k.columns, &catalog.foreign_keys),
                table: table.clone(),
                columns: k.columns,
                references: references.clone(),
                referenced_columns: k.referenced,
                origin: KeyOrigin::Declared,
                confidence: 1.0,
            });
        }
        Ok(catalog)
    }

    pub(super) async fn query(&self, sql: &str, most: usize) -> Result<Rows, Refusal> {
        let mut client = self.connect().await.map_err(|e| Refusal(e.to_string()))?;
        let run = async {
            let transaction = Self::reading(&mut client, 30).await?;
            // Preparing refuses more than one statement, whatever the text pretends to be.
            let prepared = transaction.prepare(sql).await?;
            let columns: Vec<String> = prepared.columns().iter().map(|c| c.name().to_owned()).collect();
            let types: Vec<Type> = prepared.columns().iter().map(|c| c.type_().clone()).collect();
            if columns.is_empty() {
                return Ok(Rows::default());
            }
            // Every type has a form as text, and only some have one in this program.
            let names: Vec<String> = (0..columns.len()).map(|n| format!("c{n}")).collect();
            let as_text: Vec<String> = names.iter().map(|n| format!("{n}::text")).collect();
            let wrapped = format!("SELECT {} FROM (\n{sql}\n) AS q({})", as_text.join(", "), names.join(", "));
            let none: [&(dyn ToSql + Sync); 0] = [];
            let found = transaction.query_raw(&wrapped, none).await?;
            let found: Vec<_> = found.take(most + 1).try_collect().await?;
            let truncated = found.len() > most;
            let rows = found
                .iter()
                .take(most)
                .map(|r| types.iter().enumerate().map(|(n, t)| value(t, r.get::<_, Option<&str>>(n))).collect())
                .collect();
            Ok(Rows { columns, rows, truncated })
        };
        match run.await.map_err(|e: tokio_postgres::Error| Refusal(said(&e)))? {
            rows if rows.columns.is_empty() => Err(Refusal("The statement gives back no rows.".into())),
            rows => Ok(rows),
        }
    }

    pub(super) async fn explain(&self, sql: &str) -> Result<(), Refusal> {
        let mut client = self.connect().await.map_err(|e| Refusal(e.to_string()))?;
        let run = async {
            let transaction = Self::reading(&mut client, 10).await?;
            transaction.prepare(sql).await?;
            transaction.query(&format!("EXPLAIN {sql}"), &[]).await.map(drop)
        };
        run.await.map_err(|e: tokio_postgres::Error| Refusal(said(&e)))
    }

    pub(super) async fn pair(&self, sql: &str) -> Option<(i64, i64)> {
        let mut client = self.connect().await.ok()?;
        let transaction = Self::reading(&mut client, 10).await.ok()?;
        let row = transaction.query_one(sql, &[]).await.ok()?;
        Some((row.try_get(0).ok()?, row.try_get(1).ok()?))
    }
}

/// The words of the server, with its advice and never the address.
fn said(error: &tokio_postgres::Error) -> String {
    match error.as_db_error() {
        Some(e) if e.code().code() == "57014" => "the query took too long".into(),
        Some(e) => match e.hint() {
            Some(hint) => format!("{} Hint: {hint}", e.message()),
            None => e.message().to_owned(),
        },
        None => "the connection was lost".into(),
    }
}

/// Why a server could not be reached, as somebody can solve it.
fn unreachable(error: &tokio_postgres::Error) -> Error {
    if let Some(e) = error.as_db_error() {
        return refuse(
            Kind::Setup,
            format!("Il database ha risposto: {}", e.message()),
            format!("The database answered: {}", e.message()),
        );
    }
    let mut causes = Vec::new();
    let mut cause = std::error::Error::source(error);
    while let Some(e) = cause {
        causes.push(e.to_string());
        cause = e.source();
    }
    let why = causes.join(": ").to_lowercase();
    if why.contains("certificate") {
        return refuse(
            Kind::Setup,
            "Il server usa un certificato che nessuno garantisce. Se sai che è il tuo, accetta il certificato e riprova.",
            "The server uses a certificate that nobody vouches for. If you know it is yours, accept the certificate and try again.",
        );
    }
    refuse(
        Kind::Setup,
        "Il database non risponde. Controlla indirizzo, rete e che il server accetti questo computer.",
        "The database does not answer. Check the address, the network and that the server accepts this computer.",
    )
}

fn trust(accept_any: bool) -> Result<ClientConfig> {
    // The other provider wants a C toolchain and CMake to build, and the keys of the AI already travel with this one.
    #[allow(deprecated)]
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let builder = ClientConfig::builder_with_provider(provider.clone())
        .with_safe_default_protocol_versions()
        .map_err(|e| Error::Invalid(e.to_string()))?;
    Ok(if accept_any {
        builder.dangerous().with_custom_certificate_verifier(Arc::new(AnyCertificate(provider))).with_no_client_auth()
    } else {
        let roots = RootCertStore { roots: webpki_roots::TLS_SERVER_ROOTS.to_vec() };
        builder.with_root_certificates(roots).with_no_client_auth()
    })
}

/// For a server on this computer, and for those the person said are theirs. What travels is still
/// encrypted; who answers is taken on trust.
#[derive(Debug)]
struct AnyCertificate(Arc<CryptoProvider>);

impl ServerCertVerifier for AnyCertificate {
    fn verify_server_cert(
        &self,
        _: &CertificateDer<'_>,
        _: &[CertificateDer<'_>],
        _: &ServerName<'_>,
        _: &[u8],
        _: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        Ok(ServerCertVerified::assertion())
    }
    fn verify_tls12_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        signed: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls12_signature(message, cert, signed, &self.0.signature_verification_algorithms)
    }
    fn verify_tls13_signature(
        &self,
        message: &[u8],
        cert: &CertificateDer<'_>,
        signed: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls13_signature(message, cert, signed, &self.0.signature_verification_algorithms)
    }
    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.0.signature_verification_algorithms.supported_schemes()
    }
}

/// Exact decimals and dates stay text: a number of this program could not hold them as they are.
fn value(kind: &Type, text: Option<&str>) -> Value {
    let Some(text) = text else { return Value::Null };
    let number = match *kind {
        Type::INT2 | Type::INT4 | Type::INT8 | Type::OID => text.parse::<i64>().ok().map(Value::from),
        Type::FLOAT4 | Type::FLOAT8 => {
            text.parse::<f64>().ok().and_then(serde_json::Number::from_f64).map(Value::Number)
        }
        Type::BOOL => Some(Value::Bool(text == "true")),
        _ => None,
    };
    number.unwrap_or_else(|| text_value(text))
}

struct Relation {
    oid: u32,
    schema: String,
    name: String,
    kind: String,
    estimate: i64,
    comment: Option<String>,
}

struct Constraint {
    table: u32,
    kind: String,
    parent: u32,
    columns: Vec<String>,
    referenced: Vec<String>,
}

struct Structure {
    relations: Vec<Relation>,
    columns: HashMap<u32, Vec<Column>>,
    constraints: Vec<Constraint>,
    /// Share of empty values and number of different ones, as the database estimates them.
    statistics: HashMap<(String, String, String), (f32, f32)>,
}

async fn read_structure(client: &mut Client, most: usize) -> Result<Structure, tokio_postgres::Error> {
    let t = Postgres::reading(client, 30).await?;
    let most = i64::try_from(most).unwrap_or(i64::MAX);
    let relations: Vec<Relation> = t
        .query(TABLES, &[&most])
        .await?
        .iter()
        .map(|r| Relation {
            oid: r.get(0),
            schema: r.get(1),
            name: r.get(2),
            kind: r.get(3),
            estimate: r.get(4),
            comment: r.get(5),
        })
        .collect();
    let oids: Vec<u32> = relations.iter().map(|r| r.oid).collect();
    let mut columns: HashMap<u32, Vec<Column>> = HashMap::new();
    for r in t.query(COLUMNS, &[&oids]).await? {
        columns.entry(r.get(0)).or_default().push(Column {
            name: r.get(1),
            kind: r.get(2),
            nullable: r.get(3),
            description: r.get::<_, Option<String>>(4).unwrap_or_default(),
            sensitive: false,
            profile: None,
        });
    }
    let constraints = t
        .query(CONSTRAINTS, &[&oids])
        .await?
        .iter()
        .map(|r| Constraint {
            table: r.get(0),
            kind: r.get(1),
            parent: r.get(2),
            columns: r.get(3),
            referenced: r.get(4),
        })
        .collect();
    let mut schemas: Vec<&str> = relations.iter().map(|r| r.schema.as_str()).collect();
    schemas.dedup();
    let statistics = t
        .query(STATISTICS, &[&schemas])
        .await?
        .iter()
        .map(|r| ((r.get(0), r.get(1), r.get(2)), (r.get(3), r.get(4))))
        .collect();
    Ok(Structure { relations, columns, constraints, statistics })
}

/// Counts the rows and fills the columns. A table that cannot be sampled keeps its structure.
async fn profile(
    client: &mut Client,
    relation: &Relation,
    columns: &mut [Column],
    statistics: &HashMap<(String, String, String), (f32, f32)>,
    sampling: Sampling,
) -> Option<i64> {
    let table = format!("{}.{}", quote(&relation.schema), quote(&relation.name));
    let mut rows = (relation.estimate > 0).then_some(relation.estimate);
    let sample = async {
        let t = Postgres::reading(client, 15).await?;
        if rows.is_none() && matches!(relation.kind.as_str(), "r" | "p") {
            let count = format!("SELECT count(*) FROM (SELECT 1 FROM {table} LIMIT {MOST_COUNTED}) s");
            rows = Some(t.query_one(&count, &[]).await?.get(0));
        }
        if sampling.rows == 0 {
            return Ok(Vec::new());
        }
        let wanted: Vec<String> = columns
            .iter()
            .map(|c| {
                if c.kind.ends_with("[]") || UNSAMPLED.iter().any(|t| c.kind.starts_with(t)) {
                    "NULL::text".into()
                } else {
                    format!("left({}::text, 200)", quote(&c.name))
                }
            })
            .collect();
        t.query(&format!("SELECT {} FROM {table} LIMIT {}", wanted.join(", "), sampling.rows), &[]).await
    };
    let Ok::<_, tokio_postgres::Error>(sample) = sample.await else { return rows };
    if sampling.rows == 0 {
        return rows;
    }
    let seen = sample.len() as i64;
    let complete = rows.is_some_and(|n| n <= seen);
    for (n, column) in columns.iter_mut().enumerate() {
        let values: Vec<Option<String>> = sample.iter().map(|r| r.get(n)).collect();
        let mut known = Known::default();
        let key = (relation.schema.clone(), relation.name.clone(), column.name.clone());
        if let Some((empty, different)) = statistics.get(&key).filter(|_| !complete) {
            known.null_fraction = Some((f64::from(*empty) * 10_000.0).round() / 10_000.0);
            known.distinct = match (f64::from(*different), rows) {
                (d, _) if d > 0.0 => Some(d as i64),
                (d, Some(rows)) if d < 0.0 => Some(((-d * rows as f64).round() as i64).max(1)),
                _ => None,
            };
        }
        fill(column, &values, complete, sampling.examples, known);
    }
    rows
}
