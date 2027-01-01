//! What the documents say: concepts, relationships, metrics and rules, each with its proof.
//!
//! A model reads each passage and proposes. Everything it proposes must quote the passage, and the quote
//! is then looked up in the text by plain search: what is not there is thrown away. That check, and not
//! the model, is what makes a definition worth trusting.

use std::collections::{HashMap, HashSet};
use std::sync::LazyLock;

use crate::error::{Error, Result};
use indexmap::IndexMap;
use regex::Regex;

use super::context::{Context, Step, can_wait};
use super::reconcile::{self, Statement, settle};
use crate::documents::{Chunk, Document, chunks};
use crate::naming::match_key;
use crate::ontology::{Domain, Evidence};
use crate::prompts::{self, Applies, ConceptKind, DocumentFindings, GlossaryGroups};
use crate::render::flat;

const MAX_EVIDENCE: usize = 4;
const MAX_QUOTE: usize = 400;
/// Concepts compared for synonyms in one request.
const GLOSSARY: usize = 250;

fn pattern(text: &str) -> Regex {
    Regex::new(text).unwrap_or_else(|e| unreachable!("{e}"))
}

/// Lines of a glossary: `Term: definition` and `Term - definition`.
static GLOSSARY_LINE: LazyLock<Regex> = LazyLock::new(|| {
    pattern(
        r"^\s*(?:[-*•]\s+)?(?:\*\*|__)?(?P<name>[A-ZÀ-Ý][^:*_\n|]{1,58}?)(?:\*\*|__)?\s*(?::|\s[—–-]\s)\s*(?P<definition>\S.{14,400})$",
    )
});
static DEFINITION: LazyLock<Regex> = LazyLock::new(|| {
    pattern(
        r"(?P<name>[A-ZÀ-Ý][\w'’\-]*(?: [\w'’\-]+){0,4}) (?:is defined as|are defined as|means|refers to|si intende|è definit[oa] come|significa) (?P<definition>[^.\n]{15,300}\.)",
    )
});
/// A definition that states a calculation describes a measure, and not a thing.
static CALCULATION: LazyLock<Regex> = LazyLock::new(|| {
    pattern(
        r"(?i)\b(?:minus|plus|divided by|multiplied by|sum of|total of|number of|count of|average of|ratio of|percentage of|share of|meno|più|diviso per|moltiplicato per|somma d|numero di|media d|rapporto tra|percentuale di)\b|[0-9a-z)] [-+/×÷*] [0-9a-z(]",
    )
});

#[derive(Debug, Clone)]
pub(super) struct Concept {
    pub name: String,
    pub kind: ConceptKind,
    pub definition: String,
    pub synonyms: Vec<String>,
    pub evidence: Vec<Evidence>,
    pub domain: Option<String>,
}

#[derive(Debug, Clone)]
pub(super) struct Relation {
    pub subject: String,
    pub predicate: String,
    pub object: String,
    pub description: String,
    pub evidence: Vec<Evidence>,
    pub domain: Option<String>,
}

#[derive(Debug, Clone, Default)]
pub(super) struct Measure {
    pub name: String,
    pub definition: String,
    pub formula: String,
    pub unit: String,
    pub evidence: Vec<Evidence>,
    pub synonyms: Vec<String>,
    pub domain: Option<String>,
}

#[derive(Debug, Clone)]
pub(super) struct Statute {
    pub statement: String,
    pub concepts: Vec<String>,
    pub evidence: Vec<Evidence>,
    pub always: bool,
    pub domain: Option<String>,
}

#[derive(Debug, Default)]
pub(super) struct Knowledge {
    pub concepts: Vec<Concept>,
    pub relations: Vec<Relation>,
    pub measures: Vec<Measure>,
    pub rules: Vec<Statute>,
}

impl Knowledge {
    fn merge(&mut self, other: Self) {
        self.concepts.extend(other.concepts);
        self.relations.extend(other.relations);
        self.measures.extend(other.measures);
        self.rules.extend(other.rules);
    }

    /// The same, holding in one part of the organization.
    fn placed(mut self, domain: Option<&String>) -> Self {
        let Some(domain) = domain else { return self };
        self.concepts.iter_mut().for_each(|c| c.domain = Some(domain.clone()));
        self.relations.iter_mut().for_each(|r| r.domain = Some(domain.clone()));
        self.measures.iter_mut().for_each(|m| m.domain = Some(domain.clone()));
        self.rules.iter_mut().for_each(|r| r.domain = Some(domain.clone()));
        self
    }
}

/// The form in which a quote and its source are compared.
fn normal(text: &str) -> String {
    static HYPHEN: LazyLock<Regex> = LazyLock::new(|| pattern(r"-\s*\n\s*"));
    let text: String = text
        .chars()
        .filter(|c| *c != '\u{ad}')
        .map(|c| match c {
            '’' | '‘' => '\'',
            '“' | '”' => '"',
            '–' | '—' => '-',
            '\u{a0}' => ' ',
            c => c,
        })
        .collect();
    flat(&HYPHEN.replace_all(&text, "")).to_lowercase()
}

/// Finds a quote in a document and says where it is.
struct Locator<'a> {
    document: &'a Document,
    /// Where each section starts in the text.
    starts: Vec<usize>,
    text: String,
}

impl<'a> Locator<'a> {
    fn new(document: &'a Document) -> Self {
        let mut found = Self { document, starts: Vec::new(), text: String::new() };
        for section in &document.sections {
            if !found.starts.is_empty() {
                found.text.push(' ');
            }
            found.starts.push(found.text.len());
            found.text.push_str(&normal(&section.text));
        }
        found
    }

    fn find(&self, quote: &str) -> Option<Evidence> {
        static ELLIPSIS: LazyLock<Regex> = LazyLock::new(|| pattern(r"\.{3,}|…"));
        let needle = normal(quote);
        let needle = needle.trim_matches([' ', '.', '"', '\'']);
        let mut fragments = ELLIPSIS.split(needle).map(str::trim).filter(|f| f.chars().count() >= 8);
        let position = self.text.find(fragments.next()?)?;
        let mut cursor = position;
        for fragment in fragments {
            cursor += self.text[cursor..].find(fragment).filter(|d| d + fragment.len() <= 4000)?;
        }
        let section = &self.document.sections[self.starts.partition_point(|s| *s <= position) - 1];
        Some(Evidence {
            source: self.document.id.clone(),
            quote: flat(quote).chars().take(MAX_QUOTE).collect(),
            page: section.page,
            section: section.title.clone(),
            verified: true,
        })
    }
}

fn trimmed(list: Vec<String>) -> Vec<String> {
    list.iter().map(|s| s.trim()).filter(|s| !s.is_empty()).map(str::to_owned).collect()
}

/// Keeps what quotes the document. Returns it, and how much was thrown away.
fn grounded(findings: DocumentFindings, locator: &Locator<'_>) -> (Knowledge, usize) {
    let mut kept = Knowledge::default();
    let mut dropped = 0;
    let full = |texts: &[&String]| texts.iter().all(|t| !t.trim().is_empty());
    for c in findings.concepts {
        match locator.find(&c.quote).filter(|_| full(&[&c.name, &c.definition])) {
            Some(proof) => kept.concepts.push(Concept {
                name: c.name.trim().into(),
                kind: c.kind,
                definition: c.definition.trim().into(),
                synonyms: trimmed(c.synonyms),
                evidence: vec![proof],
                domain: None,
            }),
            None => dropped += 1,
        }
    }
    for r in findings.relationships {
        match locator.find(&r.quote).filter(|_| full(&[&r.subject, &r.object])) {
            Some(proof) => kept.relations.push(Relation {
                subject: r.subject.trim().into(),
                predicate: r.predicate.trim().into(),
                object: r.object.trim().into(),
                description: r.description.trim().into(),
                evidence: vec![proof],
                domain: None,
            }),
            None => dropped += 1,
        }
    }
    for m in findings.metrics {
        match locator.find(&m.quote).filter(|_| full(&[&m.name])) {
            Some(proof) => kept.measures.push(Measure {
                name: m.name.trim().into(),
                definition: m.definition.trim().into(),
                formula: m.formula.trim().into(),
                unit: m.unit.trim().into(),
                evidence: vec![proof],
                synonyms: trimmed(m.synonyms),
                domain: None,
            }),
            None => dropped += 1,
        }
    }
    for r in findings.rules {
        match locator.find(&r.quote).filter(|_| full(&[&r.statement])) {
            Some(proof) => kept.rules.push(Statute {
                statement: r.statement.trim().into(),
                concepts: trimmed(r.concepts),
                evidence: vec![proof],
                always: r.applies == Applies::Always,
                domain: None,
            }),
            None => dropped += 1,
        }
    }
    (kept, dropped)
}

fn passage(document: &Document, part: &Chunk) -> String {
    let place = match (part.from, part.to) {
        (Some(from), Some(to)) if from != to => format!(" (pages {from}-{to})"),
        (Some(from), _) => format!(" (page {from})"),
        _ => String::new(),
    };
    let title = part.title.as_ref().map(|t| format!("\nSection: {t}")).unwrap_or_default();
    format!("Document: {}{place}{title}\n\n<passage>\n{}\n</passage>", document.name, part.text)
}

/// Lines of a glossary and plain definitions, found without a model.
fn by_pattern(document: &Document, locator: &Locator<'_>) -> Knowledge {
    let mut found = Knowledge::default();
    let mut seen = HashSet::new();
    let mut add = |name: &str, definition: &str, quote: &str| {
        let name = name.trim_matches([' ', '*', '_']);
        let key = match_key(name);
        if key.is_empty() || seen.contains(&key) || name.split_whitespace().count() > 6 {
            return;
        }
        let Some(proof) = locator.find(quote) else { return };
        seen.insert(key);
        found.concepts.push(Concept {
            name: name.to_owned(),
            kind: if CALCULATION.is_match(definition) { ConceptKind::Metric } else { ConceptKind::Other },
            definition: definition.trim().to_owned(),
            synonyms: Vec::new(),
            evidence: vec![proof],
            domain: None,
        });
    };
    for section in &document.sections {
        for line in section.text.lines() {
            if let Some(m) = GLOSSARY_LINE.captures(line).filter(|m| !m["name"].trim().ends_with(['.', '?', '!'])) {
                add(&m["name"], &m["definition"], line);
            }
        }
        for m in DEFINITION.captures_iter(&section.text) {
            add(&m["name"], &m["definition"], &m[0]);
        }
    }
    found
}

pub(super) fn merge_evidence<'a>(groups: impl IntoIterator<Item = &'a Evidence>) -> Vec<Evidence> {
    let mut seen = HashSet::new();
    groups
        .into_iter()
        .filter(|e| seen.insert((e.source.clone(), normal(&e.quote))))
        .take(MAX_EVIDENCE)
        .cloned()
        .collect()
}

/// The longest text, the first of them when there are several.
fn longest<'a>(texts: impl Iterator<Item = &'a String>) -> String {
    let mut best: Option<&String> = None;
    for text in texts {
        if best.is_none_or(|b| text.chars().count() > b.chars().count()) {
            best = Some(text);
        }
    }
    best.cloned().unwrap_or_default()
}

/// What comes up most often, the first of them when there are several.
fn commonest<T: Clone + Eq + std::hash::Hash>(items: impl Iterator<Item = T>) -> Option<T> {
    let mut counts: IndexMap<T, usize> = IndexMap::new();
    for item in items {
        *counts.entry(item).or_default() += 1;
    }
    let most = *counts.values().max()?;
    counts.into_iter().find(|(_, n)| *n == most).map(|(item, _)| item)
}

fn combine(members: &[&Concept], canonical: Option<&str>) -> Concept {
    let name =
        canonical.map(str::to_owned).or_else(|| commonest(members.iter().map(|m| m.name.clone()))).unwrap_or_default();
    let mut taken = HashSet::from([match_key(&name)]);
    let names = members.iter().map(|m| &m.name).chain(members.iter().flat_map(|m| &m.synonyms));
    let synonyms = names
        .filter(|n| {
            let key = match_key(n);
            !key.is_empty() && taken.insert(key)
        })
        .cloned()
        .collect();
    Concept {
        kind: commonest(members.iter().map(|m| m.kind).filter(|k| *k != ConceptKind::Other))
            .unwrap_or(ConceptKind::Other),
        definition: longest(members.iter().map(|m| &m.definition)),
        evidence: merge_evidence(members.iter().flat_map(|m| &m.evidence)),
        domain: members.first().and_then(|m| m.domain.clone()),
        name,
        synonyms,
    }
}

/// Puts together the concepts of one domain that share a name or a synonym.
fn same_names(concepts: &[Concept]) -> Vec<Vec<usize>> {
    fn root(parent: &mut [usize], mut n: usize) -> usize {
        while parent[n] != n {
            parent[n] = parent[parent[n]];
            n = parent[n];
        }
        n
    }
    let mut parent: Vec<usize> = (0..concepts.len()).collect();
    let mut owner: HashMap<(Option<&str>, String), usize> = HashMap::new();
    for (n, c) in concepts.iter().enumerate() {
        for name in std::iter::once(&c.name).chain(&c.synonyms) {
            let key = (c.domain.as_deref(), match_key(name));
            if key.1.is_empty() {
                continue;
            }
            match owner.get(&key) {
                Some(other) => {
                    let (a, b) = (root(&mut parent, n), root(&mut parent, *other));
                    parent[a] = b;
                }
                None => {
                    owner.insert(key, n);
                }
            }
        }
    }
    let mut groups: IndexMap<usize, Vec<usize>> = IndexMap::new();
    for n in 0..concepts.len() {
        groups.entry(root(&mut parent, n)).or_default().push(n);
    }
    groups.into_values().collect()
}

fn statement<'a>(
    names: &HashMap<&str, &'a str>,
    definition: &str,
    formula: &str,
    evidence: &'a [Evidence],
) -> Statement {
    let first = evidence.first();
    let source = first.map(|e| e.source.as_str()).unwrap_or_default();
    let mut text = definition.to_owned();
    if !formula.is_empty() {
        text += &format!(" Formula: {formula}");
    }
    if let Some(e) = first {
        text += &format!(" Quote: \"{}\"", e.quote);
    }
    Statement {
        source: names.get(source).copied().unwrap_or(source).to_owned(),
        origin: source.to_owned(),
        definition: definition.to_owned(),
        text,
    }
}

/// One concept for each meaning. Names that several documents define in different ways are settled.
async fn merge_same_names(
    ctx: &Context<'_>,
    concepts: Vec<Concept>,
    names: &HashMap<&str, &str>,
    measures: &HashSet<(Option<String>, String)>,
) -> Result<Vec<Concept>> {
    let groups = same_names(&concepts);
    let mut open = Vec::new();
    for group in &groups {
        let members: Vec<&Concept> = group.iter().map(|n| &concepts[*n]).collect();
        // Measures are settled on their own, and need no second opinion here.
        let settled_later = members
            .iter()
            .all(|c| c.kind == ConceptKind::Metric && measures.contains(&(c.domain.clone(), match_key(&c.name))));
        let statements: Vec<_> = members.iter().map(|c| statement(names, &c.definition, "", &c.evidence)).collect();
        let disputed = ctx.has_model() && !settled_later && reconcile::disagree(&statements);
        open.push(disputed.then(|| (members[0].name.clone(), statements)));
    }
    let mut meanings = settle(ctx, open.iter().flatten().cloned().collect()).await?.into_iter();
    let mut found = Vec::new();
    for (group, open) in groups.iter().zip(&open) {
        let members: Vec<&Concept> = group.iter().map(|n| &concepts[*n]).collect();
        let meanings = open.as_ref().and_then(|_| meanings.next()).unwrap_or_default();
        if meanings.is_empty() {
            found.push(combine(&members, None));
        }
        for meaning in meanings {
            let own: Vec<&Concept> = meaning.members.iter().map(|n| members[*n]).collect();
            found.push(Concept { definition: meaning.definition, ..combine(&own, Some(&meaning.name)) });
        }
    }
    Ok(found)
}

/// Asks which concepts with different names are the same thing.
async fn merge_synonyms(ctx: &Context<'_>, concepts: Vec<Concept>) -> Result<Vec<Concept>> {
    let mut by_domain: IndexMap<Option<&str>, Vec<usize>> = IndexMap::new();
    for (n, c) in concepts.iter().enumerate() {
        by_domain.entry(c.domain.as_deref()).or_default().push(n);
    }
    let batches: Vec<Vec<usize>> =
        by_domain.values().filter(|m| m.len() > 2).flat_map(|m| m.chunks(GLOSSARY).map(<[usize]>::to_vec)).collect();
    let replies = ctx
        .each(Step::Definitions, batches.iter(), |batch| {
            let listing: Vec<String> = batch
                .iter()
                .map(|n| {
                    let short: String = concepts[*n].definition.chars().take(200).collect();
                    format!("- {}: {short}", concepts[*n].name)
                })
                .collect();
            let prompt = format!("Glossary:\n{}", listing.join("\n"));
            async move {
                match ctx.ask::<GlossaryGroups>("GlossaryGroups", prompts::CONSOLIDATE, prompt).await {
                    Ok(reply) => Ok(reply.groups),
                    Err(e) if can_wait(&e) => {
                        ctx.warn(
                            "Qualche definizione può essere doppia: una richiesta all'AI non è riuscita.",
                            "Some definitions may appear twice: a request to the AI failed.",
                        );
                        Ok(Vec::new())
                    }
                    Err(e) => Err(e),
                }
            }
        })
        .await?;
    let mut merged: HashSet<usize> = HashSet::new();
    let mut found = Vec::new();
    for (batch, groups) in batches.iter().zip(replies) {
        let by_key: HashMap<String, usize> = batch.iter().map(|n| (match_key(&concepts[*n].name), *n)).collect();
        for group in groups {
            let mut members = Vec::new();
            for name in std::iter::once(&group.canonical).chain(&group.members) {
                match by_key.get(&match_key(name)) {
                    Some(n) if !merged.contains(n) && !members.contains(n) => members.push(*n),
                    _ => {}
                }
            }
            if members.len() < 2 {
                continue;
            }
            merged.extend(&members);
            let canonical = by_key.contains_key(&match_key(&group.canonical)).then_some(group.canonical.as_str());
            let members: Vec<&Concept> = members.iter().map(|n| &concepts[*n]).collect();
            found.push(combine(&members, canonical));
        }
    }
    found.extend(concepts.into_iter().enumerate().filter(|(n, _)| !merged.contains(n)).map(|(_, c)| c));
    Ok(found)
}

fn merge_measures(members: &[&Measure]) -> Measure {
    let mut synonyms: Vec<String> = Vec::new();
    for synonym in members.iter().flat_map(|m| &m.synonyms) {
        if !synonyms.contains(synonym) {
            synonyms.push(synonym.clone());
        }
    }
    Measure {
        name: members[0].name.clone(),
        definition: longest(members.iter().map(|m| &m.definition)),
        formula: longest(members.iter().map(|m| &m.formula)),
        unit: members.iter().map(|m| &m.unit).find(|u| !u.is_empty()).cloned().unwrap_or_default(),
        evidence: merge_evidence(members.iter().flat_map(|m| &m.evidence)),
        synonyms,
        domain: members[0].domain.clone(),
    }
}

/// One measure for each meaning, with the calculation that holds today.
async fn unique_measures(
    ctx: &Context<'_>,
    measures: Vec<Measure>,
    names: &HashMap<&str, &str>,
) -> Result<Vec<Measure>> {
    let mut groups: IndexMap<(Option<&str>, String), Vec<&Measure>> = IndexMap::new();
    for m in &measures {
        groups.entry((m.domain.as_deref(), match_key(&m.name))).or_default().push(m);
    }
    let groups: Vec<Vec<&Measure>> = groups.into_values().collect();
    let open: Vec<_> = groups
        .iter()
        .map(|g| {
            let statements: Vec<_> =
                g.iter().map(|m| statement(names, &m.definition, &m.formula, &m.evidence)).collect();
            (ctx.has_model() && reconcile::disagree(&statements)).then(|| (g[0].name.clone(), statements))
        })
        .collect();
    let mut meanings = settle(ctx, open.iter().flatten().cloned().collect()).await?.into_iter();
    let mut found = Vec::new();
    for (group, open) in groups.iter().zip(&open) {
        let meanings = open.as_ref().and_then(|_| meanings.next()).unwrap_or_default();
        if meanings.is_empty() {
            found.push(merge_measures(group));
        }
        for meaning in meanings {
            let own: Vec<&Measure> = meaning.members.iter().map(|n| group[*n]).collect();
            let mut measure = merge_measures(&own);
            if match_key(&meaning.name) != match_key(&measure.name) {
                measure.synonyms.insert(0, measure.name.clone());
            }
            measure.name = meaning.name;
            measure.definition = meaning.definition;
            if !meaning.formula.is_empty() {
                measure.formula = meaning.formula;
            }
            found.push(measure);
        }
    }
    Ok(found)
}

fn unique_rules(rules: Vec<Statute>) -> Vec<Statute> {
    let mut found: IndexMap<(Option<String>, String), Statute> = IndexMap::new();
    for rule in rules {
        let key = (rule.domain.clone(), normal(&rule.statement));
        match found.get_mut(&key) {
            Some(same) => {
                same.evidence = merge_evidence(same.evidence.iter().chain(&rule.evidence));
                same.always |= rule.always;
            }
            None => {
                found.insert(key, rule);
            }
        }
    }
    found.into_values().collect()
}

/// Reads every document and returns what they say, put together and proven.
pub(super) async fn extract(ctx: &Context<'_>, documents: &[Document], domains: &[Domain]) -> Result<Knowledge> {
    let mut knowledge = Knowledge::default();
    if documents.is_empty() {
        ctx.at(Step::Reading, 0, 0);
        return Ok(knowledge);
    }
    let home: HashMap<&String, &String> =
        domains.iter().flat_map(|d| d.documents.iter().map(move |id| (id, &d.id))).collect();
    let locators: Vec<Locator<'_>> = documents.iter().map(Locator::new).collect();
    if !ctx.has_model() {
        for (n, (document, locator)) in documents.iter().zip(&locators).enumerate() {
            knowledge.merge(by_pattern(document, locator));
            ctx.at(Step::Reading, n + 1, documents.len());
        }
    } else {
        let parts: Vec<(usize, Chunk)> =
            documents.iter().enumerate().flat_map(|(n, d)| chunks(d).into_iter().map(move |c| (n, c))).collect();
        let total = parts.len();
        let results = ctx
            .each(Step::Reading, parts, |(n, part)| {
                let (document, locator) = (&documents[n], &locators[n]);
                let domain = home.get(&document.id).copied();
                async move {
                    let prompt = passage(document, &part);
                    match ctx.ask::<DocumentFindings>("DocumentFindings", prompts::EXTRACT, prompt).await {
                        Ok(findings) => {
                            let (found, lost) = grounded(findings, locator);
                            Ok(Ok((found.placed(domain), lost)))
                        }
                        Err(e) if can_wait(&e) => Ok(Err(e)),
                        Err(e) => Err(e),
                    }
                }
            })
            .await?;
        let (mut dropped, mut errors) = (0, Vec::<Error>::new());
        for result in results {
            match result {
                Ok((found, lost)) => {
                    knowledge.merge(found);
                    dropped += lost;
                }
                Err(e) => errors.push(e),
            }
        }
        let failed = errors.len();
        if failed * 2 > total {
            // A provider that fails on most passages is down or misconfigured.
            return Err(errors.pop().unwrap_or(Error::Refused));
        }
        if failed > 0 {
            ctx.warn(
                &format!("L'AI non è riuscita a leggere {failed} passaggi dei documenti."),
                &format!("The AI could not read {failed} passages of the documents."),
            );
        }
        if dropped > 0 {
            ctx.warn(
                &format!("Ho scartato {dropped} affermazioni dell'AI: la frase che citavano non è nei documenti."),
                &format!(
                    "{dropped} statements of the AI were dropped: the words they quoted are not in the documents."
                ),
            );
        }
    }
    let names: HashMap<&str, &str> = documents.iter().map(|d| (d.id.as_str(), d.name.as_str())).collect();
    let measures = knowledge.measures.iter().map(|m| (m.domain.clone(), match_key(&m.name))).collect();
    let concepts = merge_same_names(ctx, std::mem::take(&mut knowledge.concepts), &names, &measures).await?;
    knowledge.concepts = if ctx.has_model() { merge_synonyms(ctx, concepts).await? } else { concepts };
    knowledge.measures = unique_measures(ctx, std::mem::take(&mut knowledge.measures), &names).await?;
    knowledge.rules = unique_rules(std::mem::take(&mut knowledge.rules));
    Ok(knowledge)
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use super::*;

    #[test]
    fn a_quote_is_found_as_people_read_it() {
        let text = "# Regole\nIl cliente “attivo” ha un ordine negli ulti-\nmi dodici mesi.\n\nAltro testo qui. # fine";
        let document = Document::read("a.md", text.as_bytes()).unwrap();
        let locator = Locator::new(&document);
        let found = locator.find("il cliente \"attivo\" ha un ordine negli ultimi dodici mesi").unwrap();
        assert_eq!(found.section.as_deref(), Some("Regole"));
        assert!(locator.find("Il cliente “attivo” ha … Altro testo qui.").is_some());
        assert!(locator.find("Un cliente fedele ha tre ordini").is_none());
        assert!(locator.find("short").is_none(), "a few letters prove nothing");
    }

    #[test]
    fn a_glossary_is_read_without_a_model() {
        let text = "- **Cliente**: chi ha fatto almeno un ordine.\nMargine - ricavi meno costi diretti del mese\n\
                    Churn rate is defined as customers lost divided by customers at the start.\nWhat is it?: nothing to see here";
        let document = Document::read("a.txt", text.as_bytes()).unwrap();
        let found = by_pattern(&document, &Locator::new(&document));
        let names: Vec<_> = found.concepts.iter().map(|c| (c.name.as_str(), c.kind)).collect();
        assert_eq!(
            names,
            [("Cliente", ConceptKind::Other), ("Margine", ConceptKind::Metric), ("Churn rate", ConceptKind::Metric)]
        );
    }
}
