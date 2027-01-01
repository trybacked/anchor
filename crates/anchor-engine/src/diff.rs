//! What one ontology says that another does not.

use serde::Serialize;

use crate::naming::match_key;
use crate::ontology::Ontology;
use crate::search::Kind;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Difference {
    Added,
    Changed,
    Removed,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Changed {
    pub what: Difference,
    pub kind: Kind,
    pub name: String,
}

/// What is compared of an entry: how it is called, what it says, and how it is shown.
type Entry = (String, String, String);

fn terms(o: &Ontology) -> Vec<Entry> {
    o.terms.iter().map(|t| (match_key(&t.name), format!("{}{:?}", t.description, t.tables), t.name.clone())).collect()
}

fn metrics(o: &Ontology) -> Vec<Entry> {
    let says = |m: &crate::ontology::Metric| format!("{:?}{:?}{}", m.sql, m.formula, m.description);
    o.metrics.iter().map(|m| (match_key(&m.name), says(m), m.name.clone())).collect()
}

fn rules(o: &Ontology) -> Vec<Entry> {
    let says = |r: &crate::ontology::Rule| format!("{:?}{}", r.superseded_by, r.always);
    o.rules.iter().map(|r| (match_key(&r.statement), says(r), r.statement.clone())).collect()
}

/// The entries that were added, changed or removed, going from `older` to `newer`.
pub fn diff(older: &Ontology, newer: &Ontology) -> Vec<Changed> {
    let mut found = Vec::new();
    for (kind, old, new) in [
        (Kind::Term, terms(older), terms(newer)),
        (Kind::Metric, metrics(older), metrics(newer)),
        (Kind::Rule, rules(older), rules(newer)),
    ] {
        for (key, says, name) in &new {
            let what = match old.iter().find(|e| e.0 == *key) {
                None => Difference::Added,
                Some((_, said, _)) if said != says => Difference::Changed,
                Some(_) => continue,
            };
            found.push(Changed { what, kind, name: name.clone() });
        }
        for (_, _, name) in old.iter().filter(|(key, ..)| !new.iter().any(|e| e.0 == *key)) {
            found.push(Changed { what: Difference::Removed, kind, name: name.clone() });
        }
    }
    found
}
