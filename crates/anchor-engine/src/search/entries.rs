//! Entries of the ontology written for an agent: complete, with their source, and as short as they can be.
//!
//! Every character is read again on each later turn of a conversation, so what a name already says is not
//! repeated, and schemas and names of files are written once.

use std::collections::{HashMap, HashSet, VecDeque};

use indexmap::{IndexMap, IndexSet};

use super::once;
use super::structure::{Structure, coded};
use crate::naming::{match_key, words};
use crate::ontology::{Column, Evidence, ForeignKey, Metric, Origin, Rule, Table, Term, name_of, schema_of};
use crate::render::{flat, join_condition};

const NOTE: usize = 80;
const VALUES: usize = 16;
const VALUES_LENGTH: usize = 80;
const HOPS: usize = 3;
/// A quote adds nothing when the definition already has this share of its words.
const TOLD: f64 = 0.6;
/// What a column holds is a number or a text far more often than not: only the rest is said.
const USUAL: [&str; 8] = ["text", "character varying", "character", "integer", "bigint", "smallint", "uuid", "varchar"];
/// Words that say nothing in the description of a column.
const FILLER: &str = "the and for when was that this with from was were date time code type name value record field column \
    identifier number amount unique which whether each one any its del della dei delle che data codice tipo nome valore \
    campo numero";

pub(super) fn short(text: &str, limit: usize) -> String {
    let text = flat(text);
    if text.chars().count() <= limit {
        return text;
    }
    let cut: String = text.chars().take(limit - 1).collect();
    format!("{}…", cut.trim_end())
}

fn also(names: &[String]) -> String {
    if names.is_empty() { String::new() } else { format!(" (also: {})", names.join(", ")) }
}

/// a, b, … z, a1, b1, …
fn mark(position: usize) -> String {
    let letter = char::from(b'a' + (position % 26) as u8);
    if position < 26 { letter.to_string() } else { format!("{letter}{}", position / 26) }
}

/// Writes entries, and knows how the tables of their ontology connect.
pub(super) struct Entries<'a> {
    pub structure: &'a Structure,
    /// Documents cited so far, each with the short mark that stands for it.
    marks: IndexMap<String, String>,
    /// The part of the organization the text is about, when it is about just one.
    pub home: Option<String>,
}

impl<'a> Entries<'a> {
    pub fn new(structure: &'a Structure) -> Self {
        Self { structure, marks: IndexMap::new(), home: None }
    }

    /// Where an entry holds, and the marks of the documents it is written in.
    pub fn cited<'e>(&mut self, domain: Option<&str>, sources: impl IntoIterator<Item = &'e String>) -> String {
        let ontology = &self.structure.ontology;
        let mut parts = Vec::new();
        if let Some(domain) = domain.filter(|d| self.home.as_deref() != Some(d)) {
            parts.extend(ontology.domains.iter().find(|d| d.id == domain).map(|d| d.name.clone()));
        }
        let files: IndexSet<&str> =
            sources.into_iter().map(|id| ontology.source(id).map_or(id.as_str(), |s| &s.name)).collect();
        for file in files {
            let next = mark(self.marks.len());
            parts.push(self.marks.entry(file.to_owned()).or_insert(next).clone());
        }
        parts.join(", ")
    }

    fn proven(&mut self, domain: &Option<String>, evidence: &[Evidence]) -> String {
        self.cited(domain.as_deref(), evidence.iter().map(|e| &e.source))
    }

    /// The documents behind the marks that made it into the text.
    pub fn legend(&self, text: &str) -> String {
        let used = |mark: &str| {
            ["[", ",", "[ ", ", "]
                .iter()
                .any(|open| ["]", ","].iter().any(|end| text.contains(&format!("{open}{mark}{end}"))))
        };
        let used: Vec<String> =
            self.marks.iter().filter(|(_, m)| used(m)).map(|(name, m)| format!("{m} = {name}")).collect();
        if used.is_empty() { String::new() } else { format!("SOURCES: {}", used.join("; ")) }
    }

    pub fn term(&mut self, term: &Term) -> String {
        let mut line = format!("- {}{}", term.name, also(&term.synonyms));
        if !term.description.is_empty() {
            line += &format!(": {}", flat(&term.description));
        }
        if !term.tables.is_empty() {
            line += &format!(" Table: {}.", term.tables.join(", "));
        }
        let cited = self.proven(&term.domain, &term.evidence);
        if !cited.is_empty() {
            line += &format!(" [{cited}]");
        }
        // Two documents can each hold a part of the definition: what it leaves out is shown.
        if term.evidence.iter().map(|e| &e.source).collect::<HashSet<_>>().len() > 1 {
            let said = match_key(&term.description);
            let said: HashSet<&str> = said.split(' ').collect();
            for quote in once(term.evidence.iter().map(|e| flat(&e.quote))) {
                let told = match_key(&quote);
                let told: Vec<&str> = told.split_whitespace().collect();
                if (told.iter().filter(|w| said.contains(*w)).count() as f64) < TOLD * told.len() as f64 {
                    line += &format!("\n  \"{quote}\"");
                }
            }
        }
        line
    }

    pub fn metric(&mut self, metric: &Metric, brief: bool) -> String {
        let mut line = format!("- {}{}", metric.name, also(&metric.synonyms));
        if let Some(unit) = &metric.unit {
            line += &format!(" ({unit})");
        }
        if !metric.description.is_empty() {
            line += &format!(": {}", flat(&metric.description));
        }
        let cited = self.proven(&metric.domain, &metric.evidence);
        let official = if metric.origin == Origin::Document { "official" } else { "suggested" };
        line += &if cited.is_empty() { format!(" [{official}]") } else { format!(" [{official}, {cited}]") };
        if brief {
            return line;
        }
        if let Some(formula) =
            metric.formula.as_ref().filter(|f| !match_key(&metric.description).contains(&match_key(f)))
        {
            line += &format!("\n  Formula: {}", flat(formula));
        }
        if let Some(sql) = &metric.sql {
            line += &format!("\n  SQL: {}", flat(sql));
        }
        line
    }

    /// A numbered rule. An older one points to the rule that changed it.
    pub fn rule(&mut self, rule: &Rule, numbers: &HashMap<&str, usize>) -> String {
        let cited = self.proven(&rule.domain, &rule.evidence);
        let number = numbers.get(rule.id.as_str()).copied().unwrap_or_default();
        let mut line = format!("{number}. {}", flat(&rule.statement));
        if !cited.is_empty() {
            line += &format!(" [{cited}]");
        }
        if let Some(newer) = rule.superseded_by.as_deref().and_then(|id| numbers.get(id)) {
            line += &format!(" (OLDER: changed by rule {newer})");
        }
        line
    }

    /// A table as whoever writes a query needs it: columns, joins and how codes are spelled.
    pub fn table(&self, table: &Table, brief: bool) -> String {
        let term = self.structure.owner(&table.id);
        let about = term.map(|t| t.description.as_str()).filter(|d| !d.is_empty()).unwrap_or(&table.description);
        let size = table.rows.map(|n| format!(" ({n} rows)")).unwrap_or_default();
        let mut line = format!("- {}{size}", table.name);
        if !about.is_empty() {
            line += &format!(": {}", short(about, if brief { 60 } else { 140 }));
        }
        let notes: HashMap<&str, &str> = term
            .into_iter()
            .flat_map(|t| &t.attributes)
            .filter(|a| a.table == table.id)
            .map(|a| (a.column.as_str(), a.description.as_str()))
            .collect();
        let targets: HashMap<&str, String> = self
            .structure
            .keys_of(&table.id)
            .flat_map(|k| k.columns.iter().enumerate().map(move |(n, c)| (c.as_str(), target(table, c, k, n))))
            .collect();
        let parts: Vec<String> = table
            .columns
            .iter()
            .map(|c| {
                let key = table.is_key(&c.name);
                let mut text = if key { format!("{} key", c.name) } else { c.name.clone() };
                if let Some(target) = targets.get(c.name.as_str()) {
                    return format!("{text} -> {target}");
                }
                let kind = plain_type(&c.kind);
                if !kind.is_empty() {
                    text += &format!(" {kind}");
                }
                let codes = coded(c, table.rows);
                if !key && !codes.is_empty() {
                    text += &format!(" {}", values(c, &codes));
                }
                let note = notes.get(c.name.as_str()).copied().unwrap_or_default();
                let meaning = if c.description.is_empty() { note } else { &c.description };
                let known = [c.name.as_str(), &table.name, term.map_or("", |t| &t.name)].into_iter().chain(codes);
                if !brief && !key && tells(meaning, known) {
                    text += &format!(" ({})", short(meaning, NOTE).trim_end_matches('.'));
                }
                text
            })
            .collect();
        format!("{line}\n  {}", parts.join(", "))
    }

    /// Joins on several columns, which the list of columns cannot show.
    pub fn composite_joins(&self, tables: &[String]) -> Vec<String> {
        let keys = self.structure.ontology.catalog.foreign_keys.iter();
        keys.filter(|k| k.columns.len() > 1 && tables.contains(&k.table) && tables.contains(&k.references))
            .map(|k| format!("- {}", join_condition(k)))
            .collect()
    }

    /// The tables, and those on the shortest way between them.
    pub fn connect(&self, tables: &[String]) -> Vec<String> {
        let mut found: IndexSet<String> = tables.iter().cloned().collect();
        for (n, start) in tables.iter().enumerate() {
            for end in &tables[n + 1..] {
                found.extend(self.path(start, end));
            }
        }
        found.into_iter().collect()
    }

    fn path(&self, start: &str, end: &str) -> Vec<String> {
        let mut previous: HashMap<&str, Option<&str>> = HashMap::from([(start, None)]);
        let mut queue = VecDeque::from([(start, 0)]);
        while let Some((table, hops)) = queue.pop_front() {
            if table == end {
                let mut path = Vec::new();
                let mut step = Some(table);
                while let Some(table) = step {
                    path.push(table.to_owned());
                    step = previous[table];
                }
                path.reverse();
                return path;
            }
            if hops < HOPS {
                for next in self.structure.neighbors.get(table).into_iter().flatten() {
                    if !previous.contains_key(next.as_str()) {
                        previous.insert(next, Some(table));
                        queue.push_back((next, hops + 1));
                    }
                }
            }
        }
        Vec::new()
    }

    /// Every table that can be reached from these, the nearest first, without the tables themselves.
    pub fn around(&self, tables: &[String]) -> Vec<String> {
        let mut seen: IndexSet<&str> = tables.iter().map(String::as_str).collect();
        let own = seen.len();
        let mut queue: VecDeque<&str> = tables.iter().map(String::as_str).collect();
        while let Some(table) = queue.pop_front() {
            for next in self.structure.neighbors.get(table).into_iter().flatten() {
                if seen.insert(next) {
                    queue.push_back(next);
                }
            }
        }
        seen.into_iter().skip(own).map(str::to_owned).collect()
    }
}

fn target(table: &Table, column: &str, key: &ForeignKey, position: usize) -> String {
    let near = schema_of(&key.references) == table.schema;
    let shown = if near { name_of(&key.references) } else { &key.references };
    let other = &key.referenced_columns[position];
    if other == column { shown.to_owned() } else { format!("{shown}.{other}") }
}

/// `timestamp without time zone` is a `timestamp`, and plain text or numbers are not worth a word.
fn plain_type(kind: &str) -> String {
    let base = kind.split('(').next().unwrap_or_default().trim().to_lowercase();
    match base.as_str() {
        b if USUAL.contains(&b) => String::new(),
        "timestamp without time zone" => "timestamp".into(),
        "timestamp with time zone" => "timestamptz".into(),
        "double precision" => "float".into(),
        _ => base,
    }
}

/// The values of a coded column, so that nobody has to guess how a status is spelled.
fn values(column: &Column, codes: &[&str]) -> String {
    let known = column.profile.as_ref().and_then(|p| p.distinct).filter(|n| *n > 0).unwrap_or(codes.len() as i64);
    let (mut shown, mut length): (Vec<&str>, usize) = (Vec::new(), 0);
    for value in &codes[..codes.len().min(VALUES)] {
        let more = value.chars().count() + if shown.is_empty() { 0 } else { 2 };
        if !shown.is_empty() && length + more > VALUES_LENGTH {
            break;
        }
        length += more;
        shown.push(value);
    }
    format!("{{{}{}", shown.join(", "), if known > shown.len() as i64 { ", …}" } else { "}" })
}

/// Whether a description says more than the names and codes next to it.
fn tells<'a>(meaning: &str, names: impl IntoIterator<Item = &'a str>) -> bool {
    let known: HashSet<String> = names.into_iter().flat_map(words).map(|w| match_key(&w)).collect();
    let filler: HashSet<String> = FILLER.split_whitespace().map(match_key).collect();
    // "cust" stands for "customer", and "sbcuststate" contains "state".
    let like = |w: &str| known.iter().any(|k| k.len() > 2 && (w.starts_with(k.as_str()) || k.contains(w)));
    let said: HashSet<String> = words(meaning).iter().filter(|w| w.len() > 2).map(|w| match_key(w)).collect();
    said.iter().filter(|w| !known.contains(*w) && !filler.contains(*w) && !like(w)).count() > 1
}
