//! The ontology as text for a model, the same when it writes metrics and when it answers questions.

use std::collections::{HashMap, HashSet};

use crate::ontology::{Catalog, Column, Evidence, ForeignKey, KeyOrigin, Ontology, Origin, Table, Term};

const MAX_EXAMPLES: usize = 6;

fn column_line(table: &Table, column: &Column, catalog: &Catalog, note: &str) -> String {
    let mut parts = vec![format!("- {} {}", column.name, column.kind)];
    if !column.nullable {
        parts.push("not null".into());
    }
    if table.is_key(&column.name) {
        parts.push("primary key".into());
    }
    for fk in catalog.keys_of(&table.id) {
        if let Some(at) = fk.columns.iter().position(|c| *c == column.name) {
            let marker = if fk.origin == KeyOrigin::Declared { "references" } else { "joins (inferred)" };
            parts.push(format!("{marker} {}.{}", fk.references, fk.referenced_columns[at]));
        }
    }
    let mut line = parts.join(", ");
    if let Some(profile) = &column.profile {
        if let Some(distinct) = profile.distinct {
            line += &format!("; {distinct} distinct");
        }
        if !profile.examples.is_empty() {
            line += "; examples: ";
            line += &profile.examples[..profile.examples.len().min(MAX_EXAMPLES)].join(", ");
        }
    }
    let text = if note.is_empty() { &column.description } else { note };
    if text.is_empty() { line } else { format!("{line} — {text}") }
}

/// A table with every column, as a model needs it to write correct SQL.
pub(crate) fn table_block(table: &Table, catalog: &Catalog, term: Option<&Term>) -> String {
    let size = table.rows.map(|n| format!(", about {n} rows")).unwrap_or_default();
    let mut title = format!("### {} ({}{size})", table.id, table.kind.as_str());
    if let Some(term) = term {
        title += &format!(" — term {}: {}", term.id, term.name);
    }
    let mut lines = vec![title];
    let about = term.map(|t| t.description.as_str()).filter(|d| !d.is_empty()).unwrap_or(&table.description);
    if !about.is_empty() {
        lines.push(about.to_owned());
    }
    let notes: HashMap<&str, String> = term
        .into_iter()
        .flat_map(|t| &t.attributes)
        .filter(|a| a.table == table.id)
        .map(|a| {
            let note = if a.description.is_empty() { a.name.clone() } else { format!("{}: {}", a.name, a.description) };
            (a.column.as_str(), note)
        })
        .collect();
    for column in &table.columns {
        let note = notes.get(column.name.as_str()).map(String::as_str).unwrap_or_default();
        lines.push(column_line(table, column, catalog, note));
    }
    let referenced: Vec<_> = catalog
        .foreign_keys
        .iter()
        .filter(|fk| fk.references == table.id)
        .map(|fk| format!("{}.{}", fk.table, fk.columns.join("+")))
        .collect();
    if !referenced.is_empty() {
        lines.push(format!("Referenced by: {}", referenced.join(", ")));
    }
    lines.join("\n")
}

pub(crate) fn join_condition(fk: &ForeignKey) -> String {
    let pairs = fk.columns.iter().zip(&fk.referenced_columns);
    pairs
        .map(|(child, parent)| format!("{}.{child} = {}.{parent}", fk.table, fk.references))
        .collect::<Vec<_>>()
        .join(" AND ")
}

fn citation(evidence: &Evidence, ontology: &Ontology) -> String {
    let source = ontology.source(&evidence.source).map_or(evidence.source.as_str(), |s| &s.name);
    let page = evidence.page.map(|p| format!(", p. {p}")).unwrap_or_default();
    format!("\"{}\" ({source}{page})", evidence.quote)
}

fn also(names: &[String]) -> String {
    if names.is_empty() { String::new() } else { format!(" (also: {})", names.join(", ")) }
}

/// What to leave out. Nothing chosen means everything.
#[derive(Default)]
pub(crate) struct Only {
    pub terms: Option<HashSet<String>>,
    pub rules: Option<HashSet<String>>,
}

pub(crate) fn describe(o: &Ontology, only: &Only) -> String {
    let all = only.terms.is_none();
    let wanted = |id: &str| only.terms.as_ref().is_none_or(|t| t.contains(id));
    let selected: Vec<&Term> = o.terms.iter().filter(|t| wanted(&t.id)).collect();
    let chosen: HashSet<&str> = selected.iter().map(|t| t.id.as_str()).collect();
    let keys: HashMap<&str, &ForeignKey> = o.catalog.foreign_keys.iter().map(|k| (k.id.as_str(), k)).collect();

    let relationships: Vec<_> = o
        .relationships
        .iter()
        .filter(|r| all || chosen.contains(r.from_term.as_str()) || chosen.contains(r.to_term.as_str()))
        .collect();
    let mut tables: HashSet<&str> = selected.iter().flat_map(|t| &t.tables).map(String::as_str).collect();
    for r in &relationships {
        tables.extend(r.through.as_deref());
        for key in r.foreign_keys.iter().filter_map(|id| keys.get(id.as_str())) {
            tables.extend([key.table.as_str(), key.references.as_str()]);
        }
    }
    let metrics: Vec<_> = o
        .metrics
        .iter()
        .filter(|m| {
            all || m.term.as_deref().is_some_and(|t| chosen.contains(t))
                || m.tables.iter().any(|t| tables.contains(t.as_str()))
        })
        .collect();
    for m in &metrics {
        tables.extend(m.tables.iter().map(String::as_str));
    }

    let mut sections = Vec::new();
    let blocks: Vec<_> = o
        .catalog
        .tables
        .iter()
        .filter(|t| all || tables.contains(t.id.as_str()))
        .map(|t| table_block(t, &o.catalog, o.owner(&t.id)))
        .collect();
    if !blocks.is_empty() {
        sections.push(format!("## Tables\n\n{}", blocks.join("\n\n")));
    }
    if !relationships.is_empty() {
        let lines: Vec<_> = relationships
            .iter()
            .map(|r| {
                let joins: Vec<_> =
                    r.foreign_keys.iter().filter_map(|id| keys.get(id.as_str())).map(|k| join_condition(k)).collect();
                let through = r.through.as_ref().map(|t| format!(" through {t}")).unwrap_or_default();
                let join = if joins.is_empty() { String::new() } else { format!(" | join: {}", joins.join("; ")) };
                let text = if r.description.is_empty() { String::new() } else { format!(" — {}", r.description) };
                format!(
                    "- {}: {} {} {} ({}{through}){join}{text}",
                    r.id,
                    r.from_term,
                    r.name,
                    r.to_term,
                    r.cardinality.as_str()
                )
            })
            .collect();
        sections.push(format!("## Relationships\n\n{}", lines.join("\n")));
    }
    if !metrics.is_empty() {
        let lines: Vec<_> = metrics
            .iter()
            .map(|m| {
                let mut head = format!("- {}: {}", m.id, m.name);
                if let Some(unit) = &m.unit {
                    head += &format!(" [{unit}]");
                }
                head += &also(&m.synonyms);
                if m.origin == Origin::Model && m.sql.is_some() {
                    head += " (suggested, not in any document)";
                }
                if !m.description.is_empty() {
                    head += &format!(" — {}", m.description);
                }
                if let Some(formula) = &m.formula {
                    head += &format!("\n  Formula: {formula}");
                }
                if let Some(sql) = &m.sql {
                    head += &format!("\n  SQL: {}", flat(sql));
                }
                head
            })
            .collect();
        sections.push(format!("## Metrics\n\n{}", lines.join("\n")));
    }
    let mut rules: Vec<_> =
        o.rules.iter().filter(|r| only.rules.as_ref().is_none_or(|ids| ids.contains(&r.id))).collect();
    if !rules.is_empty() {
        // What always applies comes first: it is what a reader must not miss.
        rules.sort_by_key(|r| !r.always);
        let lines: Vec<_> = rules
            .iter()
            .map(|r| {
                let newer = r.superseded_by.as_deref().and_then(|id| o.rule(id));
                let note = newer.map(|n| format!(" (REPLACED by: {})", n.statement)).unwrap_or_default();
                format!("- {}{note}", r.statement)
            })
            .collect();
        sections.push(format!("## Business rules\n\n{}", lines.join("\n")));
    }
    let definitions: Vec<_> = selected
        .iter()
        .filter(|t| !t.evidence.is_empty() || t.tables.is_empty())
        .map(|t| {
            let mut line = format!("- {}: {}{}", t.id, t.name, also(&t.synonyms));
            if !t.description.is_empty() {
                line += &format!(" — {}", t.description);
            }
            if let Some(first) = t.evidence.first() {
                line += &format!("\n  Source: {}", citation(first, o));
            }
            line
        })
        .collect();
    if !definitions.is_empty() {
        sections.push(format!("## Definitions\n\n{}", definitions.join("\n")));
    }
    sections.join("\n\n")
}

/// One line, one space between words.
pub(crate) fn flat(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}
