//! Parts of the organization that use words in their own way.
//!
//! In a group of companies "active customer" can have eight definitions, all correct. In one list, each
//! of them is wrong for the other seven. So one short request first asks which parts there are and what
//! belongs to each. Most organizations have one vocabulary, and then there are no domains at all.

use std::collections::{HashMap, HashSet};
use std::fmt::Write as _;

use crate::error::Result;
use indexmap::{IndexMap, IndexSet};
use regex::RegexBuilder;

use super::context::{Context, Step, can_wait};
use crate::documents::Document;
use crate::naming::{match_key, slug, unique};
use crate::ontology::{Catalog, Domain};
use crate::prompts::{self, DomainOut, Domains};

/// Documents whose beginning fits in one request, and names that do.
const DOCUMENTS: usize = 80;
const NAMES: usize = 400;
const TABLES: usize = 25;

/// The beginning of a document, in one line.
fn start(document: &Document) -> String {
    let text: Vec<&str> = document.sections.iter().take(3).flat_map(|s| s.text.split_whitespace()).collect();
    text.join(" ").chars().take(300).collect()
}

/// Lines that say which schema is whose, wherever in the documents they are.
fn hints(documents: &[Document], schemas: &[&str]) -> Vec<String> {
    if schemas.len() < 2 {
        return Vec::new();
    }
    let names = schemas.iter().map(|s| regex::escape(s)).collect::<Vec<_>>().join("|");
    let text = format!(r#"[`'"](?:{names})[`'".]|\bschema\b.*\b(?:{names})\b"#);
    let Ok(speaks) = RegexBuilder::new(&text).case_insensitive(true).build() else { return Vec::new() };
    let mut found = IndexSet::new();
    for document in documents {
        for line in document.sections.iter().flat_map(|s| s.text.lines()).filter(|l| speaks.is_match(l)) {
            let line: String = crate::render::flat(line).chars().take(240).collect();
            found.insert(format!("- {}: {line}", document.name));
        }
    }
    found.into_iter().take(30).collect()
}

fn beginnings(documents: &[(usize, &Document)]) -> String {
    documents.iter().map(|(n, d)| format!("{n}. {}: {}", d.name, start(d))).collect::<Vec<_>>().join("\n")
}

pub(super) async fn find(ctx: &Context<'_>, catalog: &Catalog, documents: &[Document]) -> Result<Vec<Domain>> {
    let mut schemas: IndexMap<&str, Vec<&str>> = IndexMap::new();
    for table in &catalog.tables {
        schemas.entry(&table.schema).or_default().push(&table.name);
    }
    if !ctx.has_model() || schemas.len() + documents.len() < 2 {
        ctx.at(Step::Domains, 0, 0);
        return Ok(Vec::new());
    }
    // Documents go by number: a reply that repeats hundreds of names is slow and gets them wrong.
    let numbered: Vec<(usize, &Document)> = (1..).zip(documents).collect();
    let few = documents.len() <= DOCUMENTS;
    let listing: Vec<String> = schemas
        .iter()
        .map(|(name, tables)| {
            let more = if tables.len() > TABLES { ", …" } else { "" };
            format!("- {name}: {}{more}", tables[..tables.len().min(TABLES)].join(", "))
        })
        .collect();
    let listing = if listing.is_empty() { "(no database)".into() } else { listing.join("\n") };
    let mut prompt = format!("Database schemas and their tables:\n{listing}");
    let names: Vec<&str> = schemas.keys().copied().collect();
    let hints = hints(documents, &names);
    // Writing to a String cannot fail.
    if !hints.is_empty() {
        let _ = write!(prompt, "\n\nLines of the documents that mention a schema:\n{}", hints.join("\n"));
    }
    if few {
        let _ = write!(prompt, "\n\nDocuments:\n{}", beginnings(&numbered));
    } else {
        // An even sample of names shows which parts there are, whatever their number.
        let sample: Vec<_> = numbered.iter().step_by(documents.len().div_ceil(NAMES)).collect();
        let names: Vec<_> = sample.iter().map(|(n, d)| format!("{n}. {}", d.name)).collect();
        let _ =
            write!(prompt, "\n\nNames of the documents:\n{}\n\nLeave every list of documents empty.", names.join("\n"));
    }
    let found = ask(ctx, prompts::DOMAINS, vec![prompt]).await?;
    let known: HashSet<&str> = names.into_iter().collect();
    if few || found.is_empty() {
        return Ok(by_name(merge(&found, &known, documents), documents));
    }
    // The parts are known: now each one gets its documents, some at a time.
    let parts: Vec<String> = found
        .iter()
        .map(|d| {
            let aliases = if d.aliases.is_empty() { String::new() } else { format!(" ({})", d.aliases.join(", ")) };
            format!("- {}{aliases}", d.name)
        })
        .collect();
    let batches: Vec<String> = numbered
        .chunks(DOCUMENTS)
        .map(|b| format!("Parts of the organization:\n{}\n\nDocuments:\n{}", parts.join("\n"), beginnings(b)))
        .collect();
    let assigned = ask(ctx, prompts::DOMAIN_DOCUMENTS, batches).await?;
    let names: HashSet<String> =
        found.iter().flat_map(|d| std::iter::once(&d.name).chain(&d.aliases)).map(|n| match_key(n)).collect();
    // What the first request guessed from names alone gives way to the second.
    let mut all: Vec<DomainOut> = found.into_iter().map(|d| DomainOut { documents: Vec::new(), ..d }).collect();
    all.extend(assigned.into_iter().filter(|d| names.contains(&match_key(&d.name))));
    Ok(by_name(merge(&all, &known, documents), documents))
}

async fn ask(ctx: &Context<'_>, task: &str, prompts: Vec<String>) -> Result<Vec<DomainOut>> {
    let replies = ctx
        .each(Step::Domains, prompts, |prompt| async move {
            match ctx.ask::<Domains>("Domains", task, prompt).await {
                Ok(reply) => Ok(reply.domains),
                Err(e) if can_wait(&e) => {
                    ctx.warn(
                        "Non ho distinto le parti dell'organizzazione: una richiesta all'AI non è riuscita.",
                        "Parts of the organization were not told apart: a request to the AI failed.",
                    );
                    Ok(Vec::new())
                }
                Err(e) => Err(e),
            }
        })
        .await?;
    Ok(replies.into_iter().flatten().collect())
}

/// One domain for each part, with only the documents and schemas that exist.
fn merge(found: &[DomainOut], schemas: &HashSet<&str>, documents: &[Document]) -> Vec<Domain> {
    let mut domains: Vec<Domain> = Vec::new();
    let mut by_name: HashMap<String, usize> = HashMap::new();
    let mut taken = HashSet::new();
    // What two parts claim belongs to the first that did.
    let mut claimed: HashSet<String> = HashSet::new();
    for item in found {
        let names: Vec<&str> =
            std::iter::once(&item.name).chain(&item.aliases).map(|n| n.trim()).filter(|n| !n.is_empty()).collect();
        let Some(first) = names.first() else { continue };
        let own_schemas: Vec<String> = item
            .schemas
            .iter()
            .filter(|s| schemas.contains(s.as_str()) && claimed.insert((*s).clone()))
            .cloned()
            .collect();
        let own_documents: Vec<String> = item
            .documents
            .iter()
            .filter_map(|n| n.trim_matches([' ', '.']).parse::<usize>().ok()?.checked_sub(1))
            .filter_map(|n| documents.get(n))
            .map(|d| d.id.clone())
            .filter(|id| claimed.insert(id.clone()))
            .collect();
        let place = names.iter().find_map(|n| by_name.get(&match_key(n)).copied()).unwrap_or_else(|| {
            let id = unique(&slug(first, "domain"), &mut taken);
            domains.push(Domain { id, name: (*first).to_owned(), ..Domain::default() });
            domains.len() - 1
        });
        let current = &mut domains[place];
        for name in &names {
            if match_key(name) != match_key(&current.name) && !current.aliases.iter().any(|a| a == name) {
                current.aliases.push((*name).to_owned());
            }
            by_name.entry(match_key(name)).or_insert(place);
        }
        current.schemas.extend(own_schemas);
        current.documents.extend(own_documents);
    }
    domains.retain(|d| !d.schemas.is_empty() || !d.documents.is_empty());
    // One part next to nothing else is the whole organization.
    if domains.len() > 1 { domains } else { Vec::new() }
}

/// Gives a part the documents called after it that the model forgot to mention.
fn by_name(mut domains: Vec<Domain>, documents: &[Document]) -> Vec<Domain> {
    let taken: HashSet<String> = domains.iter().flat_map(|d| d.documents.clone()).collect();
    let names: Vec<(String, usize)> = domains
        .iter()
        .enumerate()
        .flat_map(|(n, d)| std::iter::once(&d.name).chain(&d.aliases).map(move |name| (match_key(name), n)))
        .collect();
    for document in documents.iter().filter(|d| !taken.contains(&d.id)) {
        let title = match_key(&document.name);
        let owners: HashSet<usize> = names
            .iter()
            .filter(|(name, _)| {
                !name.is_empty() && title.strip_prefix(name.as_str()).is_some_and(|r| r.starts_with(' '))
            })
            .map(|(_, n)| *n)
            .collect();
        if let (1, Some(owner)) = (owners.len(), owners.iter().next()) {
            domains[*owner].documents.push(document.id.clone());
        }
    }
    domains
}
