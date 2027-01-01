//! Meaning on top of structure: terms, relationships and rules.

use std::cell::RefCell;
use std::collections::{HashMap, HashSet};

use crate::error::{Error, Result};
use indexmap::{IndexMap, IndexSet};

use super::context::{Context, Step, can_wait};
use super::knowledge::{Concept, Knowledge, Measure, merge_evidence};
use super::schema;
use crate::naming::{match_key, short_slug, slug, unique, words};
use crate::ontology::{Catalog, Domain, Origin, Relationship, Role, Rule, Table, Term, TermKind};
use crate::prompts::{self, ConceptKind, RelationshipText, RelationshipTexts, RowKind, TableSemantics};
use crate::render::{join_condition, table_block};

const CONCEPTS: usize = 8;
const SYNONYMS: usize = 8;
const RELATIONSHIPS: usize = 40;

/// Concepts that found their table, by position.
type Linked = HashSet<usize>;

fn vocabulary<'a>(texts: impl IntoIterator<Item = &'a String>) -> HashSet<String> {
    texts.into_iter().flat_map(|t| words(t)).map(|w| match_key(&w)).filter(|k| !k.is_empty()).collect()
}

/// Concepts worth showing next to a table: those that share its words.
fn candidates<'a>(table: &Table, concepts: Vec<(usize, &'a Concept)>) -> Vec<(usize, &'a Concept)> {
    if concepts.len() <= CONCEPTS {
        return concepts;
    }
    let names = table.columns.iter().map(|c| &c.name);
    let own = vocabulary([&table.name, &table.description].into_iter().chain(names));
    let mut scored: Vec<(usize, (usize, &Concept))> = concepts
        .into_iter()
        .map(|(n, c)| (vocabulary(std::iter::once(&c.name).chain(&c.synonyms)).intersection(&own).count(), (n, c)))
        .filter(|(overlap, _)| *overlap > 0)
        .collect();
    scored.sort_by_key(|s| std::cmp::Reverse(s.0));
    scored.into_iter().take(CONCEPTS).map(|(_, c)| c).collect()
}

/// Puts a concept of the documents into the term that stands for it.
fn link(term: &mut Term, concept: &Concept) {
    let mut taken: HashSet<String> = std::iter::once(&term.name).chain(&term.synonyms).map(|n| match_key(n)).collect();
    for name in std::iter::once(&concept.name).chain(&concept.synonyms) {
        let key = match_key(name);
        if !key.is_empty() && taken.insert(key) {
            term.synonyms.push(name.clone());
        }
    }
    term.synonyms.truncate(SYNONYMS);
    term.domain = term.domain.take().or_else(|| concept.domain.clone());
    term.evidence = merge_evidence(term.evidence.iter().chain(&concept.evidence));
    if term.origin == Origin::Schema && !concept.definition.trim().is_empty() {
        // No model described this table: the words of the company are the best there are.
        term.description = concept.definition.trim().to_owned();
        term.origin = Origin::Document;
    }
}

fn or_kept(new: &str, old: &mut String) {
    if !new.trim().is_empty() {
        *old = new.trim().to_owned();
    }
}

fn described(mut term: Term, reply: TableSemantics, shown: &[(usize, &Concept)], linked: &RefCell<Linked>) -> Term {
    let by_column: HashMap<&str, _> = reply.attributes.iter().map(|a| (a.column.as_str(), a)).collect();
    for attribute in &mut term.attributes {
        let Some(item) = by_column.get(attribute.column.as_str()) else { continue };
        or_kept(&item.name, &mut attribute.name);
        or_kept(&item.description, &mut attribute.description);
        // Keys are facts of the structure: a model does not overrule them.
        if !matches!(attribute.role, Role::ForeignKey | Role::Identifier) {
            attribute.role = item.role;
        }
        attribute.unit = Some(item.unit.trim().to_owned()).filter(|u| !u.is_empty());
    }
    or_kept(&reply.name, &mut term.name);
    or_kept(&reply.description, &mut term.description);
    if term.kind != TermKind::Bridge {
        term.kind = match reply.kind {
            RowKind::Entity => TermKind::Entity,
            RowKind::Event => TermKind::Event,
            RowKind::Bridge => TermKind::Bridge,
            RowKind::Lookup => TermKind::Lookup,
        };
    }
    let own = match_key(&reply.name);
    term.synonyms = reply
        .synonyms
        .iter()
        .map(|s| s.trim())
        .filter(|s| !s.is_empty())
        .take(SYNONYMS)
        .filter(|s| match_key(s) != own)
        .map(str::to_owned)
        .collect();
    term.origin = Origin::Model;
    for name in &reply.concepts {
        let key = match_key(name);
        if let Some((n, concept)) =
            shown.iter().rev().find(|(_, c)| match_key(&c.name) == key && c.kind != ConceptKind::Metric)
        {
            linked.borrow_mut().insert(*n);
            link(&mut term, concept);
        }
    }
    term
}

/// A term for each table, by table, and the concepts that found one.
pub(super) async fn table_terms(
    ctx: &Context<'_>,
    catalog: &Catalog,
    knowledge: &Knowledge,
    domains: &[Domain],
) -> Result<(IndexMap<String, Term>, Linked)> {
    let tables: HashMap<&str, &Table> = catalog.tables.iter().map(|t| (t.id.as_str(), t)).collect();
    let mut terms = schema::terms(catalog, ctx.plain_words());
    for (table, term) in &mut terms {
        let schema = &tables[table.as_str()].schema;
        term.domain = domains.iter().find(|d| d.schemas.contains(schema)).map(|d| d.id.clone());
    }
    let things: Vec<(usize, &Concept)> =
        knowledge.concepts.iter().enumerate().filter(|(_, c)| c.kind != ConceptKind::Metric).collect();
    let linked = RefCell::new(Linked::new());

    if ctx.has_model() && !terms.is_empty() {
        let total = terms.len();
        let results = ctx
            .each(Step::Terms, std::mem::take(&mut terms), |(id, term)| {
                let table = tables[id.as_str()];
                // A table is described with the words of its own part and those of everyone.
                let glossary =
                    things.iter().filter(|(_, c)| c.domain.is_none() || c.domain == term.domain).copied().collect();
                let shown = candidates(table, glossary);
                let linked = &linked;
                async move {
                    let mut prompt = table_block(table, catalog, None);
                    if !shown.is_empty() {
                        prompt += "\n\nGlossary concepts from the company's documents:\n";
                        let lines: Vec<String> =
                            shown.iter().map(|(_, c)| format!("- {}: {}", c.name, c.definition)).collect();
                        prompt += &lines.join("\n");
                    }
                    match ctx.ask::<TableSemantics>("TableSemantics", prompts::TABLE, prompt).await {
                        Ok(reply) => Ok((id, described(term, reply, &shown, linked), None)),
                        Err(e) if can_wait(&e) => Ok((id, term, Some(e))),
                        Err(e) => Err(e),
                    }
                }
            })
            .await?;
        let mut errors: Vec<Error> = Vec::new();
        for (id, term, error) in results {
            terms.insert(id, term);
            errors.extend(error);
        }
        let failed = errors.len();
        if failed * 2 > total {
            return Err(errors.pop().unwrap_or(Error::Refused));
        }
        if failed > 0 {
            ctx.warn(
                &format!("{failed} tabelle hanno solo la descrizione presa dalla struttura: l'AI non ha risposto."),
                &format!("{failed} tables only have a description taken from the structure: the AI did not answer."),
            );
        }
    } else {
        ctx.at(Step::Terms, terms.len(), terms.len());
    }

    // Names are proof too: a concept called like a table describes that table.
    let mut by_name: HashMap<(Option<String>, String), String> = HashMap::new();
    for (id, term) in &terms {
        for name in [&term.name, &tables[id.as_str()].name].into_iter().chain(&term.synonyms) {
            by_name.entry((term.domain.clone(), match_key(name))).or_insert_with(|| id.clone());
        }
    }
    let mut linked = linked.into_inner();
    for (n, concept) in things {
        if linked.contains(&n) {
            continue;
        }
        let mut names = std::iter::once(&concept.name).chain(&concept.synonyms);
        let found = names.find_map(|name| by_name.get(&(concept.domain.clone(), match_key(name))));
        if let Some(term) = found.and_then(|id| terms.get_mut(id)) {
            linked.insert(n);
            link(term, concept);
        }
    }
    Ok((terms, linked))
}

/// Terms for what the documents define and no table records. Measures go with the measures.
pub(super) fn concept_terms(knowledge: &mut Knowledge, linked: &Linked, taken: &mut HashSet<String>) -> Vec<Term> {
    let mut found = Vec::new();
    let mut known: HashMap<(Option<String>, String), usize> = HashMap::new();
    for (n, m) in knowledge.measures.iter().enumerate() {
        for name in std::iter::once(&m.name).chain(&m.synonyms) {
            known.insert((m.domain.clone(), match_key(name)), n);
        }
    }
    for (_, concept) in knowledge.concepts.iter().enumerate().filter(|(n, _)| !linked.contains(n)) {
        if concept.kind == ConceptKind::Metric {
            let key = (concept.domain.clone(), match_key(&concept.name));
            let at = *known.entry(key).or_insert_with(|| {
                knowledge.measures.push(Measure {
                    name: concept.name.clone(),
                    definition: concept.definition.clone(),
                    evidence: concept.evidence.clone(),
                    domain: concept.domain.clone(),
                    ..Measure::default()
                });
                knowledge.measures.len() - 1
            });
            let synonyms = &mut knowledge.measures[at].synonyms;
            for synonym in &concept.synonyms {
                if !synonyms.contains(synonym) {
                    synonyms.push(synonym.clone());
                }
            }
            continue;
        }
        let mut id = slug(&concept.name, "concept");
        if let Some(domain) = concept.domain.as_ref().filter(|_| taken.contains(&id)) {
            id = format!("{domain}_{id}");
        }
        found.push(Term {
            id: unique(&id, taken),
            name: concept.name.clone(),
            kind: TermKind::Concept,
            description: concept.definition.clone(),
            synonyms: concept.synonyms.iter().take(SYNONYMS).cloned().collect(),
            domain: concept.domain.clone(),
            evidence: concept.evidence.clone(),
            origin: Origin::Document,
            ..Term::default()
        });
    }
    found
}

/// From a name in a document to a term. What a word means in one part of the organization is looked up
/// there first, and never in another part.
struct Names(HashMap<(Option<String>, String), String>);

impl Names {
    fn new(terms: &[Term]) -> Self {
        let mut ids = HashMap::new();
        for term in terms {
            for name in [&term.name, &term.id].into_iter().chain(&term.synonyms) {
                ids.entry((term.domain.clone(), match_key(name))).or_insert_with(|| term.id.clone());
            }
        }
        Self(ids)
    }

    fn find(&self, name: &str, domain: &Option<String>) -> Option<&String> {
        let key = match_key(name);
        self.0.get(&(domain.clone(), key.clone())).or_else(|| self.0.get(&(None, key)))
    }
}

/// Names relationships in the language of the business and attaches what documents say of them. What a
/// document states and no key shows becomes a rule, so that nothing is lost.
pub(super) async fn describe_relationships(
    ctx: &Context<'_>,
    mut relationships: Vec<Relationship>,
    terms: &[Term],
    catalog: &Catalog,
    knowledge: &Knowledge,
) -> Result<(Vec<Relationship>, Vec<Rule>)> {
    let names = Names::new(terms);
    let by_id: HashMap<&str, &Term> = terms.iter().map(|t| (t.id.as_str(), t)).collect();
    let (mut leftover, mut taken) = (Vec::new(), HashSet::new());
    for relation in &knowledge.relations {
        let subject = names.find(&relation.subject, &relation.domain);
        let object = names.find(&relation.object, &relation.domain);
        if let (Some(a), Some(b)) = (subject, object)
            && let Some(known) = relationships
                .iter_mut()
                .find(|r| (&r.from_term, &r.to_term) == (a, b) || (&r.from_term, &r.to_term) == (b, a))
        {
            known.evidence = merge_evidence(known.evidence.iter().chain(&relation.evidence));
            continue;
        }
        let mut statement = format!("{} {} {}.", relation.subject, relation.predicate, relation.object);
        if !relation.description.is_empty() {
            statement += &format!(" {}", relation.description);
        }
        leftover.push(Rule {
            id: unique(&short_slug(&statement, "rule"), &mut taken),
            statement,
            terms: [subject, object].into_iter().flatten().cloned().collect(),
            domain: relation.domain.clone(),
            always: false,
            evidence: relation.evidence.clone(),
            superseded_by: None,
        });
    }
    if !ctx.has_model() || relationships.is_empty() {
        ctx.at(Step::Relationships, relationships.len(), relationships.len());
        return Ok((relationships, leftover));
    }

    // Each request carries what concerns its own relationships, and not the whole glossary.
    let documented: Vec<(HashSet<&String>, String)> = knowledge
        .relations
        .iter()
        .map(|r| {
            let about = [names.find(&r.subject, &r.domain), names.find(&r.object, &r.domain)];
            (
                about.into_iter().flatten().collect(),
                format!("- {} {} {}: {}", r.subject, r.predicate, r.object, r.description),
            )
        })
        .collect();
    let keys: HashMap<&str, _> = catalog.foreign_keys.iter().map(|k| (k.id.as_str(), k)).collect();
    let prompt = |batch: &[Relationship]| {
        let ends: IndexSet<&String> = batch.iter().flat_map(|r| [&r.from_term, &r.to_term]).collect();
        let glossary: Vec<String> = ends
            .iter()
            .filter_map(|id| by_id.get(id.as_str()))
            .filter(|t| !t.description.is_empty())
            .map(|t| format!("- {}: {}", t.name, t.description))
            .collect();
        let lines: Vec<String> = batch
            .iter()
            .map(|r| {
                let joins: Vec<String> =
                    r.foreign_keys.iter().filter_map(|id| keys.get(id.as_str())).map(|k| join_condition(k)).collect();
                let through = r.through.as_ref().map(|t| format!(" through {t}")).unwrap_or_default();
                let name = |id: &str| by_id.get(id).map_or(id, |t| &t.name).to_owned();
                format!(
                    "- {}: {} -> {} ({}{through}) join {}",
                    r.id,
                    name(&r.from_term),
                    name(&r.to_term),
                    r.cardinality.as_str(),
                    joins.join("; ")
                )
            })
            .collect();
        let mut text = format!("Terms:\n{}\n\nRelationships:\n{}", glossary.join("\n"), lines.join("\n"));
        let stated: Vec<&str> = documented
            .iter()
            .filter(|(about, _)| about.iter().any(|id| ends.contains(*id)))
            .map(|(_, line)| line.as_str())
            .collect();
        if !stated.is_empty() {
            text += &format!("\n\nRelationships stated in the company's documents:\n{}", stated.join("\n"));
        }
        text
    };
    let replies = ctx
        .each(
            Step::Relationships,
            relationships.chunks(RELATIONSHIPS).map(prompt).collect::<Vec<_>>(),
            |prompt| async move {
                match ctx.ask::<RelationshipTexts>("RelationshipTexts", prompts::RELATIONSHIPS, prompt).await {
                    Ok(reply) => Ok(reply.relationships),
                    Err(e) if can_wait(&e) => {
                        ctx.warn(
                            "Alcuni legami hanno un nome generico: una richiesta all'AI non è riuscita.",
                            "Some relationships kept a generic name: a request to the AI failed.",
                        );
                        Ok(Vec::new())
                    }
                    Err(e) => Err(e),
                }
            },
        )
        .await?;
    let texts: HashMap<String, RelationshipText> = replies.into_iter().flatten().map(|t| (t.id.clone(), t)).collect();
    for r in &mut relationships {
        if let Some(text) = texts.get(&r.id).filter(|t| !t.name.trim().is_empty()) {
            or_kept(&text.name, &mut r.name);
            or_kept(&text.description, &mut r.description);
            r.origin = Origin::Model;
        }
    }
    Ok((relationships, leftover))
}

/// The rules of the documents, tied to the terms they speak of.
pub(super) fn rules(knowledge: &Knowledge, terms: &[Term], mut found: Vec<Rule>) -> Vec<Rule> {
    let names = Names::new(terms);
    let mut taken: HashSet<String> = found.iter().map(|r| r.id.clone()).collect();
    for rule in &knowledge.rules {
        let about: IndexSet<&String> = rule.concepts.iter().filter_map(|c| names.find(c, &rule.domain)).collect();
        found.push(Rule {
            id: unique(&short_slug(&rule.statement, "rule"), &mut taken),
            statement: rule.statement.clone(),
            terms: about.into_iter().cloned().collect(),
            domain: rule.domain.clone(),
            always: rule.always,
            evidence: rule.evidence.clone(),
            superseded_by: None,
        });
    }
    found
}
