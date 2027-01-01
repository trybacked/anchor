//! What follows from the structure alone, without a model.
//!
//! It is where every build starts from. A model gives better names and words to it; it never changes
//! which tables, columns and keys there are.

use std::collections::{HashMap, HashSet};

use crate::locale::Locale;
use indexmap::IndexMap;

use super::context::{Context, Step};
use crate::naming::{humanize, match_key, slug, unique};
use crate::ontology::{
    Attribute, Cardinality, Catalog, Column, ForeignKey, KeyOrigin, Origin, Relationship, Role, Table, TableKind, Term,
    TermKind,
};
use crate::source::Database;

/// Names of keys that say nothing about whose they are.
const GENERIC: [&str; 8] = ["id", "uuid", "key", "code", "name", "number", "no", "pk"];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Family {
    Uuid,
    Flag,
    Integer,
    Number,
    Time,
    Text,
    Other,
}

/// Values of different families are never joined.
fn family(kind: &str) -> Family {
    let kind = kind.to_lowercase();
    let has = |words: &[&str]| words.iter().any(|w| kind.contains(w));
    if has(&["uuid"]) {
        Family::Uuid
    } else if has(&["bool"]) {
        Family::Flag
    } else if has(&["int", "serial"]) {
        Family::Integer
    } else if has(&["numeric", "decimal", "real", "double", "float", "money"]) {
        Family::Number
    } else if has(&["date", "time"]) {
        Family::Time
    } else if has(&["char", "text", "string", "citext"]) {
        Family::Text
    } else {
        Family::Other
    }
}

fn linked_columns<'a>(table: &'a Table, catalog: &'a Catalog) -> HashSet<&'a str> {
    catalog.keys_of(&table.id).flat_map(|k| &k.columns).map(String::as_str).collect()
}

/// A table that is nothing but two keys: it links the two sides of a many-to-many.
fn is_junction(table: &Table, catalog: &Catalog) -> bool {
    if catalog.keys_of(&table.id).count() != 2 {
        return false;
    }
    let linked = linked_columns(table, catalog);
    let identity: HashSet<&str> = if table.primary_key.is_empty() {
        table.columns.iter().map(|c| c.name.as_str()).collect()
    } else {
        table.primary_key.iter().map(String::as_str).collect()
    };
    identity == linked
}

fn role(table: &Table, column: &Column, linked: &HashSet<&str>) -> Role {
    let name = column.name.to_lowercase();
    if linked.contains(column.name.as_str()) {
        return Role::ForeignKey;
    }
    if table.is_key(&column.name) {
        return Role::Identifier;
    }
    let kind = family(&column.kind);
    if kind == Family::Flag || name.starts_with("is_") || name.starts_with("has_") {
        return Role::Flag;
    }
    match kind {
        Family::Time => Role::Timestamp,
        Family::Integer | Family::Number => {
            let key = name == "id" || ["_id", "_key", "_code"].iter().any(|e| name.ends_with(e));
            if key { Role::Identifier } else { Role::Measure }
        }
        Family::Text => {
            let rows = table.rows.unwrap_or(0);
            match column.profile.as_ref().and_then(|p| p.distinct) {
                Some(n) if n <= 50 || (rows > 0 && n * 10 <= rows) => Role::Dimension,
                _ => Role::Text,
            }
        }
        _ => Role::Other,
    }
}

fn term(table: &Table, catalog: &Catalog, taken: &mut HashSet<String>, locale: Locale) -> Term {
    let linked = linked_columns(table, catalog);
    let name = humanize(&table.name, true);
    let id = unique(&slug(&name, "table"), taken);
    let attributes = table
        .columns
        .iter()
        .map(|c| Attribute {
            id: format!("{id}.{}", slug(&c.name, "column")),
            name: humanize(&c.name, false),
            description: c.description.clone(),
            table: table.id.clone(),
            column: c.name.clone(),
            role: role(table, c, &linked),
            unit: None,
        })
        .collect();
    Term {
        kind: if is_junction(table, catalog) { TermKind::Bridge } else { TermKind::Entity },
        description: if table.description.is_empty() {
            format!("{} {}.", locale.pick("Una riga di", "A record in"), table.id)
        } else {
            table.description.clone()
        },
        tables: vec![table.id.clone()],
        attributes: distinct_ids(attributes),
        origin: Origin::Schema,
        id,
        name,
        ..Term::default()
    }
}

/// `Total` and `total` in one table are two columns, and need two identifiers.
fn distinct_ids(mut attributes: Vec<Attribute>) -> Vec<Attribute> {
    let mut taken = HashSet::new();
    for a in &mut attributes {
        a.id = unique(&a.id, &mut taken);
    }
    attributes
}

/// One term for each table, by table. A table that only links two others gets none.
pub(super) fn terms(catalog: &Catalog, locale: Locale) -> IndexMap<String, Term> {
    let mut taken = HashSet::new();
    let mut found = IndexMap::new();
    for table in &catalog.tables {
        let linked = linked_columns(table, catalog);
        let only_keys = table.columns.iter().all(|c| linked.contains(c.name.as_str()));
        if !(only_keys && is_junction(table, catalog)) {
            found.insert(table.id.clone(), term(table, catalog, &mut taken, locale));
        }
    }
    found
}

/// Tables that other columns may point to, by the names those columns have: `customer_id` suggests
/// `customers.id`, and so does `billing_customer_id`.
struct Parents<'a> {
    by_key: HashMap<String, Vec<(&'a Table, &'a Column)>>,
    by_ending: HashMap<String, Vec<(&'a Table, &'a Column)>>,
}

impl<'a> Parents<'a> {
    fn new(catalog: &'a Catalog) -> Self {
        let mut found = Self { by_key: HashMap::new(), by_ending: HashMap::new() };
        for table in &catalog.tables {
            let [key] = table.primary_key.as_slice() else { continue };
            let (Some(key), name) = (table.column(key), match_key(&table.name)) else { continue };
            if name.is_empty() || table.kind != TableKind::Table {
                continue;
            }
            let spoken = match_key(&key.name);
            if !GENERIC.contains(&spoken.as_str()) {
                found.by_key.entry(key.name.to_lowercase()).or_default().push((table, key));
            }
            for ending in HashSet::from([format!("{name} {spoken}"), format!("{name} id")]) {
                found.by_ending.entry(ending).or_default().push((table, key));
            }
        }
        found
    }

    fn of(&self, table: &Table, column: &Column) -> Vec<(&'a Table, &'a Column)> {
        let spoken = match_key(&column.name);
        let words: Vec<&str> = spoken.split(' ').collect();
        let endings = (0..words.len()).filter_map(|n| self.by_ending.get(&words[n..].join(" "))).flatten();
        let suggested = self.by_key.get(&column.name.to_lowercase()).into_iter().flatten().chain(endings);
        let mut fits: IndexMap<&str, (&'a Table, &'a Column)> = IndexMap::new();
        for (parent, key) in suggested {
            if parent.id != table.id && family(&column.kind) == family(&key.kind) {
                fits.insert(&parent.id, (parent, key));
            }
        }
        let near: Vec<_> = fits.values().filter(|(p, _)| p.schema == table.schema).copied().collect();
        if !near.is_empty() {
            return near;
        }
        // The "invoice_id" of one department is not the one of another, although both count from 1.
        if table.primary_key == [column.name.clone()] { Vec::new() } else { fits.into_values().collect() }
    }
}

/// Keys the database does not declare, kept only when every value looked at is on the other side.
pub(super) async fn inferred_keys(ctx: &Context<'_>, database: &Database, catalog: &Catalog) -> Vec<ForeignKey> {
    let declared: HashSet<(&str, &str)> =
        catalog.foreign_keys.iter().flat_map(|k| k.columns.iter().map(|c| (k.table.as_str(), c.as_str()))).collect();
    let parents = Parents::new(catalog);
    let mut candidates = Vec::new();
    for table in &catalog.tables {
        for column in table.columns.iter().filter(|c| !declared.contains(&(table.id.as_str(), c.name.as_str()))) {
            candidates.extend(parents.of(table, column).into_iter().map(|(parent, key)| (table, column, parent, key)));
        }
    }
    // Each is a query on a sample: more of them for a large database, never without end.
    candidates.truncate((4 * catalog.tables.len()).max(300));
    let total = candidates.len();
    let mut accepted: IndexMap<(&str, &str), Vec<ForeignKey>> = IndexMap::new();
    for (n, (table, column, parent, key)) in candidates.into_iter().enumerate() {
        ctx.at(Step::Catalog, n, total);
        let child = (table.schema.as_str(), table.name.as_str(), column.name.as_str());
        let Some((seen, found)) = database
            .inclusion(child, (&parent.schema, &parent.name, &key.name))
            .await
            .filter(|(s, f)| *s > 0 && s == f)
        else {
            continue;
        };
        accepted.entry((&table.id, &column.name)).or_default().push(ForeignKey {
            id: format!("{}.{}", table.id, column.name),
            table: table.id.clone(),
            columns: vec![column.name.clone()],
            references: parent.id.clone(),
            referenced_columns: vec![key.name.clone()],
            origin: KeyOrigin::Inferred,
            confidence: if seen >= 20 && found >= 20 { 1.0 } else { 0.8 },
        });
    }
    // A column that fits two tables equally well says nothing about either.
    accepted.into_values().filter(|k| k.len() == 1).flatten().collect()
}

/// Relationships the keys imply: one for each key, and one through each table that links two others.
pub(super) fn relationships(catalog: &Catalog, terms: &IndexMap<String, Term>, locale: Locale) -> Vec<Relationship> {
    let mut pairs: HashMap<(&str, &str), usize> = HashMap::new();
    let ends = |k: &ForeignKey| Some((terms.get(&k.table)?, terms.get(&k.references)?));
    for (child, parent) in catalog.foreign_keys.iter().filter_map(ends) {
        *pairs.entry((&child.id, &parent.id)).or_default() += 1;
    }
    let mut found = Vec::new();
    let mut taken = HashSet::new();
    for key in &catalog.foreign_keys {
        let (Some((child, parent)), Some(table)) = (ends(key), catalog.table(&key.table)) else { continue };
        let mut base = format!("{}__{}", child.id, parent.id);
        if pairs[&(child.id.as_str(), parent.id.as_str())] > 1 {
            base += &format!("__{}", slug(&key.columns.join("_"), "item"));
        }
        let keys: HashSet<&String> = key.columns.iter().collect();
        let one = !table.primary_key.is_empty() && table.primary_key.iter().collect::<HashSet<_>>() == keys;
        let optional = key.columns.iter().any(|c| table.column(c).is_some_and(|c| c.nullable));
        found.push(Relationship {
            id: unique(&base, &mut taken),
            name: if one {
                locale.pick("corrisponde a", "corresponds to")
            } else {
                locale.pick("appartiene a", "belongs to")
            }
            .into(),
            description: format!(
                "{} {} {} {} {} {} {}.",
                locale.pick("Ogni", "Each"),
                child.name.to_lowercase(),
                locale.pick("indica", "references"),
                if optional {
                    locale.pick("al massimo un solo", "at most one")
                } else {
                    locale.pick("sempre un solo", "exactly one")
                },
                parent.name.to_lowercase(),
                locale.pick("con", "through"),
                key.columns.join(", ")
            ),
            from_term: child.id.clone(),
            to_term: parent.id.clone(),
            cardinality: if one { Cardinality::OneToOne } else { Cardinality::ManyToOne },
            foreign_keys: vec![key.id.clone()],
            through: None,
            evidence: Vec::new(),
            origin: Origin::Schema,
        });
    }
    for table in catalog.tables.iter().filter(|t| is_junction(t, catalog)) {
        let keys: Vec<&ForeignKey> = catalog.keys_of(&table.id).collect();
        let [first, second] = keys.as_slice() else { continue };
        let (Some(left), Some(right)) = (terms.get(&first.references), terms.get(&second.references)) else { continue };
        found.push(Relationship {
            id: unique(&format!("{}__{}__via_{}", left.id, right.id, slug(&table.name, "item")), &mut taken),
            name: locale.pick("è legato a", "is linked to").into(),
            description: match locale {
                Locale::It => format!(
                    "{} può avere più righe di {}, e viceversa, attraverso {}.",
                    left.name,
                    right.name.to_lowercase(),
                    table.id
                ),
                Locale::En => format!(
                    "A {} can be linked to many {} records and the reverse, through {}.",
                    left.name.to_lowercase(),
                    right.name.to_lowercase(),
                    table.id
                ),
            },
            from_term: left.id.clone(),
            to_term: right.id.clone(),
            cardinality: Cardinality::ManyToMany,
            foreign_keys: vec![first.id.clone(), second.id.clone()],
            through: Some(table.id.clone()),
            evidence: Vec::new(),
            origin: Origin::Schema,
        });
    }
    found
}
