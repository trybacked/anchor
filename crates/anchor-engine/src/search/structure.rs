//! What belongs to what in an ontology, worked out once for every look-up.

use std::collections::{BTreeSet, HashMap};
use std::sync::{Arc, LazyLock};

use regex::Regex;

use crate::ontology::{Column, ForeignKey, Ontology, Rule, Table, Term, schema_of};

/// A column with more different values holds data, and not codes.
const CODED: i64 = 24;

/// The values of a column that holds codes or categories, as far as they are known.
pub(crate) fn coded(column: &Column, rows: Option<i64>) -> Vec<&str> {
    static NOT_A_CODE: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"(?i)^(?:[\d.,:\-+ TZ]+|true|false)$").unwrap_or_else(|e| unreachable!("{e}")));
    let Some(profile) = &column.profile else { return Vec::new() };
    let Some(distinct) = profile.distinct.filter(|n| *n <= CODED) else { return Vec::new() };
    // A different value on each row is a name or an identifier, unless the table is a short list itself.
    if rows.is_some_and(|n| n > CODED && distinct >= n) {
        return Vec::new();
    }
    let values: Vec<&str> = profile.examples.iter().map(String::as_str).filter(|v| !v.is_empty()).collect();
    let plain = values.iter().all(|v| NOT_A_CODE.is_match(v));
    if plain || values.iter().any(|v| v.chars().count() > 40) { Vec::new() } else { values }
}

pub(crate) struct Structure {
    pub ontology: Arc<Ontology>,
    /// Schema to domain.
    home: HashMap<String, String>,
    tables: HashMap<String, usize>,
    owner: HashMap<String, usize>,
    pub neighbors: HashMap<String, BTreeSet<String>>,
}

impl Structure {
    pub fn new(ontology: Arc<Ontology>) -> Self {
        let mut neighbors: HashMap<String, BTreeSet<String>> = HashMap::new();
        for k in &ontology.catalog.foreign_keys {
            neighbors.entry(k.table.clone()).or_default().insert(k.references.clone());
            neighbors.entry(k.references.clone()).or_default().insert(k.table.clone());
        }
        let mut owner = HashMap::new();
        for (n, term) in ontology.terms.iter().enumerate() {
            for table in &term.tables {
                owner.entry(table.clone()).or_insert(n);
            }
        }
        let home = ontology.domains.iter().flat_map(|d| d.schemas.iter().map(|s| (s.clone(), d.id.clone()))).collect();
        let tables = ontology.catalog.tables.iter().enumerate().map(|(n, t)| (t.id.clone(), n)).collect();
        Self { home, tables, owner, neighbors, ontology }
    }

    pub fn domain_of(&self, table: &str) -> Option<&String> {
        self.home.get(schema_of(table))
    }
    pub fn table(&self, id: &str) -> Option<&Table> {
        self.tables.get(id).map(|n| &self.ontology.catalog.tables[*n])
    }
    pub fn owner(&self, table: &str) -> Option<&Term> {
        self.owner.get(table).map(|n| &self.ontology.terms[*n])
    }
    pub fn keys_of<'a>(&'a self, table: &'a str) -> impl Iterator<Item = &'a ForeignKey> {
        self.ontology.catalog.keys_of(table)
    }
    /// Rules in force that hold for every figure of one part, or of everyone.
    pub fn always(&self, domain: Option<&str>) -> Vec<&Rule> {
        let standing = |r: &&Rule| r.always && r.superseded_by.is_none() && r.domain.as_deref() == domain;
        self.ontology.rules.iter().filter(standing).collect()
    }
}
