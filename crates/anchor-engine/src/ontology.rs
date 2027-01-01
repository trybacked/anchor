//! The ontology: what the database holds, and what it means.
//!
//! The *catalog* is the physical side: tables, columns and keys, always read from the database. Terms,
//! relationships, metrics and rules are the meaning, each with the words that prove it. The format is
//! `anchor.ontology/v1`, the same that Anchor writes and reads everywhere else.

use std::collections::{HashMap, HashSet};

use crate::error::{Error, Result};
use serde::{Deserialize, Serialize};
use sha2::{Digest as _, Sha256};

pub const FORMAT: &str = "anchor.ontology/v1";
const MAX_BYTES: usize = 32 * 1024 * 1024;

/// An enum that is written as a word, with the one that is taken for granted.
macro_rules! word {
    ($(#[$meta:meta])* $name:ident { $($(#[$v:meta])* $variant:ident = $text:literal),+ $(,)? }) => {
        $(#[$meta])*
        #[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, Serialize, Deserialize, schemars::JsonSchema)]
        pub enum $name { $($(#[$v])* #[serde(rename = $text)] $variant),+ }
        impl $name {
            pub fn as_str(self) -> &'static str {
                match self { $(Self::$variant => $text),+ }
            }
        }
    };
}

word! {
    /// Who said it.
    Origin { #[default] Schema = "schema", Model = "model", Document = "document" }
}
word! {
    Role {
        Identifier = "identifier", ForeignKey = "foreign_key", Dimension = "dimension", Measure = "measure",
        Timestamp = "timestamp", Flag = "flag", Text = "text", #[default] Other = "other",
    }
}
word! {
    TermKind { #[default] Entity = "entity", Event = "event", Bridge = "bridge", Lookup = "lookup", Concept = "concept" }
}
word! {
    Cardinality {
        OneToOne = "one_to_one", #[default] ManyToOne = "many_to_one", OneToMany = "one_to_many", ManyToMany = "many_to_many",
    }
}
word! {
    TableKind { #[default] Table = "table", View = "view" }
}
word! {
    /// Declared by the database, or confirmed on the data.
    KeyOrigin { #[default] Declared = "declared", Inferred = "inferred" }
}
word! {
    SourceKind { #[default] Database = "database", Document = "document" }
}
word! {
    BuildMode { #[default] Deterministic = "deterministic", Llm = "llm" }
}

fn yes() -> bool {
    true
}
fn is_yes(value: &bool) -> bool {
    *value
}
fn is_no(value: &bool) -> bool {
    !*value
}
fn whole() -> f64 {
    1.0
}
fn is_whole(value: &f64) -> bool {
    (*value - 1.0).abs() < f64::EPSILON
}
fn is_usual<T: Default + PartialEq>(value: &T) -> bool {
    *value == T::default()
}

/// The words of a document that support a definition, exactly as they are written there.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Evidence {
    pub source: String,
    pub quote: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub page: Option<u32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub section: Option<String>,
    /// False when the quote could not be looked up in the text, as in a scan.
    #[serde(default = "yes", skip_serializing_if = "is_yes")]
    pub verified: bool,
}

#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ColumnProfile {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub null_fraction: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub distinct: Option<i64>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub examples: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Column {
    pub name: String,
    #[serde(rename = "type")]
    pub kind: String,
    #[serde(default = "yes", skip_serializing_if = "is_yes")]
    pub nullable: bool,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub description: String,
    /// Personal data: its values are never shown, kept or sent.
    #[serde(default, skip_serializing_if = "is_no")]
    pub sensitive: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub profile: Option<ColumnProfile>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Table {
    pub id: String,
    pub source: String,
    pub schema: String,
    pub name: String,
    #[serde(default, skip_serializing_if = "is_usual")]
    pub kind: TableKind,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub description: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rows: Option<i64>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub primary_key: Vec<String>,
    pub columns: Vec<Column>,
}

impl Table {
    pub fn column(&self, name: &str) -> Option<&Column> {
        self.columns.iter().find(|c| c.name == name)
    }
    pub(crate) fn is_key(&self, column: &str) -> bool {
        self.primary_key.iter().any(|k| k == column)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ForeignKey {
    pub id: String,
    pub table: String,
    pub columns: Vec<String>,
    pub references: String,
    pub referenced_columns: Vec<String>,
    #[serde(default, skip_serializing_if = "is_usual")]
    pub origin: KeyOrigin,
    #[serde(default = "whole", skip_serializing_if = "is_whole")]
    pub confidence: f64,
}

#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Catalog {
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tables: Vec<Table>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub foreign_keys: Vec<ForeignKey>,
}

impl Catalog {
    pub fn table(&self, id: &str) -> Option<&Table> {
        self.tables.iter().find(|t| t.id == id)
    }
    /// The keys a table points with.
    pub(crate) fn keys_of<'a>(&'a self, table: &'a str) -> impl Iterator<Item = &'a ForeignKey> {
        self.foreign_keys.iter().filter(move |fk| fk.table == table)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SourceInfo {
    pub id: String,
    pub kind: SourceKind,
    pub name: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub dialect: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub media_type: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sha256: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pages: Option<u32>,
}

/// A part of the organization with words of its own: a company of a group, a country.
#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Domain {
    pub id: String,
    pub name: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub aliases: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub schemas: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub documents: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Attribute {
    pub id: String,
    pub name: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub description: String,
    pub table: String,
    pub column: String,
    #[serde(default, skip_serializing_if = "is_usual")]
    pub role: Role,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unit: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Term {
    pub id: String,
    pub name: String,
    #[serde(default, skip_serializing_if = "is_usual")]
    pub kind: TermKind,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub description: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub synonyms: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tables: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub attributes: Vec<Attribute>,
    /// Where the meaning holds. Nothing is the whole organization.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub domain: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub evidence: Vec<Evidence>,
    #[serde(default, skip_serializing_if = "is_usual")]
    pub origin: Origin,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Relationship {
    pub id: String,
    pub name: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub description: String,
    pub from_term: String,
    pub to_term: String,
    pub cardinality: Cardinality,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub foreign_keys: Vec<String>,
    /// The table that links the two sides of a many-to-many.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub through: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub evidence: Vec<Evidence>,
    #[serde(default, skip_serializing_if = "is_usual")]
    pub origin: Origin,
}

fn by_model() -> Origin {
    Origin::Model
}
fn is_by_model(value: &Origin) -> bool {
    *value == Origin::Model
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Metric {
    pub id: String,
    pub name: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub synonyms: Vec<String>,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub description: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub term: Option<String>,
    /// The calculation as the business says it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub formula: Option<String>,
    /// A whole query that returns the figure.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sql: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub tables: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub unit: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub domain: Option<String>,
    /// The database accepted the query. It does not say that the figure is right.
    #[serde(default, skip_serializing_if = "is_no")]
    pub verified: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub evidence: Vec<Evidence>,
    #[serde(default = "by_model", skip_serializing_if = "is_by_model")]
    pub origin: Origin,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rule {
    pub id: String,
    pub statement: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub terms: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub domain: Option<String>,
    /// Holds for every figure, also when a question does not mention it.
    #[serde(default, skip_serializing_if = "is_no")]
    pub always: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub evidence: Vec<Evidence>,
    /// The newer rule that took its place.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub superseded_by: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ModelRef {
    pub provider: String,
    pub model: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Generator {
    pub engine: String,
    pub mode: BuildMode,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub chat: Option<ModelRef>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub embedding: Option<ModelRef>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Ontology {
    pub format: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub name: String,
    pub generated_at: String,
    pub generator: Generator,
    #[serde(default)]
    pub sources: Vec<SourceInfo>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub domains: Vec<Domain>,
    #[serde(default)]
    pub catalog: Catalog,
    #[serde(default)]
    pub terms: Vec<Term>,
    #[serde(default)]
    pub relationships: Vec<Relationship>,
    #[serde(default)]
    pub metrics: Vec<Metric>,
    #[serde(default)]
    pub rules: Vec<Rule>,
}

impl Ontology {
    pub fn term(&self, id: &str) -> Option<&Term> {
        self.terms.iter().find(|t| t.id == id)
    }
    pub fn metric(&self, id: &str) -> Option<&Metric> {
        self.metrics.iter().find(|m| m.id == id)
    }
    pub fn rule(&self, id: &str) -> Option<&Rule> {
        self.rules.iter().find(|r| r.id == id)
    }
    pub fn source(&self, id: &str) -> Option<&SourceInfo> {
        self.sources.iter().find(|s| s.id == id)
    }
    /// The term that stands for a table.
    pub fn owner(&self, table: &str) -> Option<&Term> {
        self.terms.iter().find(|t| t.tables.iter().any(|x| x == table))
    }

    /// The part of the organization whose schema holds a table.
    pub(crate) fn domain_of(&self, table: &str) -> Option<String> {
        let schema = schema_of(table);
        self.domains.iter().find(|d| d.schemas.iter().any(|s| s == schema)).map(|d| d.id.clone())
    }

    /// The document people export, review and give to other programs.
    pub fn to_yaml(&self) -> Result<String> {
        Ok(crate::yaml::write(&serde_json::to_value(self)?))
    }

    /// Reads a document written here or by any other Anchor, and refuses one that does not hold together.
    pub fn from_yaml(text: &str) -> Result<Self> {
        let refuse = |it: &str, en: &str| Error::said(crate::error::Kind::Invalid, it, en);
        if text.len() > MAX_BYTES {
            return Err(refuse("L'ontologia è troppo grande.", "The ontology is too large."));
        }
        let ontology: Self = serde_yaml_ng::from_str(text).map_err(|e| {
            refuse(
                &format!("Questo file non è un'ontologia di Anchor: {e}"),
                &format!("This file is not an ontology of Anchor: {e}"),
            )
        })?;
        if ontology.format != FORMAT {
            return Err(refuse("Formato di ontologia sconosciuto.", "Unknown ontology format."));
        }
        ontology.check()?;
        Ok(ontology)
    }

    /// The fingerprint of a published document.
    pub fn digest(yaml: &str) -> String {
        Sha256::digest(yaml.as_bytes()).iter().map(|b| format!("{b:02x}")).collect()
    }

    /// Fails unless everything it mentions exists.
    pub fn check(&self) -> Result<()> {
        let found = self.issues();
        let Some(first) = found.first() else { return Ok(()) };
        Err(Error::said(
            crate::error::Kind::Internal,
            format!("L'ontologia non è coerente: {first} (e altri {})", found.len() - 1),
            format!("The ontology does not hold together: {first} (and {} more)", found.len() - 1),
        ))
    }

    /// Everything that points at something that is not there.
    pub fn issues(&self) -> Vec<String> {
        let mut found = Vec::new();
        let sources: HashSet<&str> = self.sources.iter().map(|s| s.id.as_str()).collect();
        let tables: HashMap<&str, HashSet<&str>> = self
            .catalog
            .tables
            .iter()
            .map(|t| (t.id.as_str(), t.columns.iter().map(|c| c.name.as_str()).collect()))
            .collect();
        let terms: HashSet<&str> = self.terms.iter().map(|t| t.id.as_str()).collect();
        let keys: HashSet<&str> = self.catalog.foreign_keys.iter().map(|k| k.id.as_str()).collect();
        let domains: HashSet<&str> = self.domains.iter().map(|d| d.id.as_str()).collect();
        let rules: HashSet<&str> = self.rules.iter().map(|r| r.id.as_str()).collect();

        let attributes = self.terms.iter().flat_map(|t| &t.attributes).map(|a| a.id.as_str()).collect();
        for (kind, ids) in [
            ("source", self.sources.iter().map(|s| s.id.as_str()).collect::<Vec<_>>()),
            ("domain", self.domains.iter().map(|d| d.id.as_str()).collect()),
            ("table", self.catalog.tables.iter().map(|t| t.id.as_str()).collect()),
            ("foreign key", self.catalog.foreign_keys.iter().map(|k| k.id.as_str()).collect()),
            ("term", self.terms.iter().map(|t| t.id.as_str()).collect()),
            ("attribute", attributes),
            ("relationship", self.relationships.iter().map(|r| r.id.as_str()).collect()),
            ("metric", self.metrics.iter().map(|m| m.id.as_str()).collect()),
            ("rule", self.rules.iter().map(|r| r.id.as_str()).collect()),
        ] {
            let mut seen = HashSet::new();
            for id in ids {
                if id.trim().is_empty() {
                    found.push(format!("{kind} has an empty id"));
                } else if !seen.insert(id) {
                    found.push(format!("duplicate {kind} id: {id}"));
                }
            }
        }

        let proof = |owner: String, items: &[Evidence], found: &mut Vec<String>| {
            for item in items {
                if !sources.contains(item.source.as_str()) {
                    found.push(format!("{owner} cites unknown source {}", item.source));
                }
                if item.quote.trim().is_empty() {
                    found.push(format!("{owner} has evidence without a quote"));
                }
            }
        };
        let place = |owner: String, domain: &Option<String>, found: &mut Vec<String>| {
            if let Some(domain) = domain.as_deref().filter(|d| !domains.contains(d)) {
                found.push(format!("{owner} belongs to unknown domain {domain}"));
            }
        };

        for d in &self.domains {
            for document in d.documents.iter().filter(|id| !sources.contains(id.as_str())) {
                found.push(format!("domain {} lists unknown document {document}", d.id));
            }
        }
        for t in &self.catalog.tables {
            let columns = &tables[t.id.as_str()];
            if !sources.contains(t.source.as_str()) {
                found.push(format!("table {} belongs to unknown source {}", t.id, t.source));
            }
            if t.columns.is_empty() {
                found.push(format!("table {} has no columns", t.id));
            }
            if columns.len() != t.columns.len() {
                found.push(format!("table {} has duplicate column names", t.id));
            }
            for key in t.primary_key.iter().filter(|k| !columns.contains(k.as_str())) {
                found.push(format!("table {} primary key uses unknown column {key}", t.id));
            }
        }
        for k in &self.catalog.foreign_keys {
            if k.columns.is_empty() || k.columns.len() != k.referenced_columns.len() {
                found.push(format!("foreign key {} has mismatched columns", k.id));
            }
            for (table, columns) in [(&k.table, &k.columns), (&k.references, &k.referenced_columns)] {
                let Some(known) = tables.get(table.as_str()) else {
                    found.push(format!("foreign key {} uses unknown table {table}", k.id));
                    continue;
                };
                for column in columns.iter().filter(|c| !known.contains(c.as_str())) {
                    found.push(format!("foreign key {} uses unknown column {table}.{column}", k.id));
                }
            }
        }
        for t in &self.terms {
            let owner = format!("term {}", t.id);
            if t.name.trim().is_empty() {
                found.push(format!("{owner} has no name"));
            }
            for table in t.tables.iter().filter(|id| !tables.contains_key(id.as_str())) {
                found.push(format!("{owner} represents unknown table {table}"));
            }
            for a in &t.attributes {
                if !tables.get(a.table.as_str()).is_some_and(|c| c.contains(a.column.as_str())) {
                    found.push(format!("attribute {} maps unknown column {}.{}", a.id, a.table, a.column));
                }
            }
            place(owner.clone(), &t.domain, &mut found);
            proof(owner, &t.evidence, &mut found);
        }
        for r in &self.relationships {
            let owner = format!("relationship {}", r.id);
            for end in [&r.from_term, &r.to_term].into_iter().filter(|id| !terms.contains(id.as_str())) {
                found.push(format!("{owner} uses unknown term {end}"));
            }
            for key in r.foreign_keys.iter().filter(|id| !keys.contains(id.as_str())) {
                found.push(format!("{owner} uses unknown foreign key {key}"));
            }
            if let Some(table) = r.through.as_deref().filter(|id| !tables.contains_key(id)) {
                found.push(format!("{owner} goes through unknown table {table}"));
            }
            proof(owner, &r.evidence, &mut found);
        }
        let blank = |text: &Option<String>| text.as_deref().unwrap_or_default().trim().is_empty();
        for m in &self.metrics {
            let owner = format!("metric {}", m.id);
            if blank(&m.sql) && blank(&m.formula) {
                found.push(format!("{owner} has neither SQL nor a formula"));
            }
            if let Some(term) = m.term.as_deref().filter(|id| !terms.contains(id)) {
                found.push(format!("{owner} belongs to unknown term {term}"));
            }
            for table in m.tables.iter().filter(|id| !tables.contains_key(id.as_str())) {
                found.push(format!("{owner} reads unknown table {table}"));
            }
            place(owner.clone(), &m.domain, &mut found);
            proof(owner, &m.evidence, &mut found);
        }
        for r in &self.rules {
            let owner = format!("rule {}", r.id);
            if let Some(newer) = r.superseded_by.as_deref().filter(|id| *id == r.id || !rules.contains(id)) {
                found.push(format!("{owner} is replaced by unknown rule {newer}"));
            }
            if r.statement.trim().is_empty() {
                found.push(format!("{owner} has no statement"));
            }
            for term in r.terms.iter().filter(|id| !terms.contains(id.as_str())) {
                found.push(format!("{owner} mentions unknown term {term}"));
            }
            place(owner.clone(), &r.domain, &mut found);
            proof(owner, &r.evidence, &mut found);
        }
        found
    }
}

/// `public` of `public.orders`.
pub(crate) fn schema_of(table: &str) -> &str {
    table.rsplit_once('.').map_or("", |(schema, _)| schema)
}

/// `orders` of `public.orders`.
pub(crate) fn name_of(table: &str) -> &str {
    table.rsplit_once('.').map_or(table, |(_, name)| name)
}
