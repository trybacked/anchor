//! Metrics: the calculations of the documents turned into queries that the database accepts.
//!
//! A model proposes each one. Nothing is published on trust: a query must pass the gate and be accepted by
//! the real database. One that fails gets a second chance, with the words of the database, and is then
//! dropped. What the documents define stays in any case, with its calculation in words.

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;

use crate::error::Result;
use indexmap::IndexMap;

use super::context::{Context, Step, can_wait};
use super::knowledge::{Knowledge, Measure};
use crate::naming::{match_key, slug, unique, words};
use crate::ontology::{Metric, Ontology, Origin, schema_of};
use crate::prompts::{self, MetricProposal, MetricProposals, SqlRepair};
use crate::render::{Only, describe};
use crate::search::{Index, Kind, speaks_of};
use crate::source::Database;
use crate::source::gate::{Admitted, admit};

const TABLES: usize = 30;
const MEASURES: usize = 25;
/// Definitions and rules are all shown up to this many; then, the closest to each measure.
const MANY: usize = 120;
const NEAR: usize = 8;

/// Some tables of one part of the organization, and the measures to write for them.
struct Job {
    context: String,
    /// By position in the knowledge.
    wanted: Vec<usize>,
    domain: Option<String>,
}

async fn verified(sql: &str, database: &Database, draft: &Ontology) -> Result<Admitted, String> {
    let admitted = admit(sql, database.dialect(), &draft.catalog).map_err(|e| e.0)?;
    database.explain(&admitted.sql).await.map_err(|e| e.0)?;
    Ok(admitted)
}

fn documented(measures: &[&Measure]) -> String {
    if measures.is_empty() {
        return String::new();
    }
    let lines: Vec<String> = measures
        .iter()
        .map(|m| {
            let formula = if m.formula.is_empty() { String::new() } else { format!(" Formula: {}", m.formula) };
            let unit = if m.unit.is_empty() { String::new() } else { format!(" Unit: {}", m.unit) };
            format!("- {}: {}{formula}{unit}", m.name, m.definition)
        })
        .collect();
    format!("\n\nMetrics defined in the company's documents:\n{}", lines.join("\n"))
}

/// A measure the data cannot compute yet: definition and proof, without a query.
fn in_words(measure: &Measure, taken: &mut HashSet<String>) -> Option<Metric> {
    // A document often gives the calculation as the definition itself.
    let formula = [&measure.formula, &measure.definition].into_iter().map(|t| t.trim()).find(|t| !t.is_empty())?;
    Some(Metric {
        id: unique(&slug(&measure.name, "metric"), taken),
        name: measure.name.clone(),
        synonyms: measure.synonyms.clone(),
        description: measure.definition.clone(),
        term: None,
        formula: Some(formula.to_owned()),
        sql: None,
        tables: Vec::new(),
        unit: Some(measure.unit.clone()).filter(|u| !u.is_empty()),
        domain: measure.domain.clone(),
        verified: false,
        evidence: measure.evidence.clone(),
        origin: Origin::Document,
    })
}

pub(super) async fn write(
    ctx: &Context<'_>,
    database: Option<&Database>,
    draft: &Arc<Ontology>,
    knowledge: &Knowledge,
) -> Result<Vec<Metric>> {
    let mut taken = HashSet::new();
    let (mut metrics, mut done) = (Vec::new(), HashSet::new());
    match database {
        Some(database) if ctx.has_model() && !draft.catalog.tables.is_empty() => {
            (metrics, done) = proposed(ctx, database, draft, &knowledge.measures, &mut taken).await?;
        }
        _ => ctx.at(Step::Metrics, 0, 0),
    }
    let left = knowledge.measures.iter().enumerate().filter(|(n, _)| !done.contains(n));
    metrics.extend(left.filter_map(|(_, m)| in_words(m, &mut taken)));
    Ok(metrics)
}

/// Tables in groups small enough for one request, with those that join together. Two parts of the
/// organization are never mixed: their measures share names.
fn groups(draft: &Ontology) -> Vec<Vec<String>> {
    let tables: Vec<&str> = draft.catalog.tables.iter().map(|t| t.id.as_str()).collect();
    let domain: HashMap<&str, Option<String>> = tables.iter().map(|t| (*t, draft.domain_of(t))).collect();
    let owned = |group: &[&str]| group.iter().map(|t| (*t).to_owned()).collect();
    if tables.len() <= TABLES && domain.values().collect::<HashSet<_>>().len() < 2 {
        return vec![owned(&tables)];
    }
    let mut neighbors: HashMap<&str, HashSet<&str>> = HashMap::new();
    for k in &draft.catalog.foreign_keys {
        neighbors.entry(&k.table).or_default().insert(&k.references);
        neighbors.entry(&k.references).or_default().insert(&k.table);
    }
    let near = |table: &str, left: &HashSet<&str>| -> Vec<&str> {
        let mut found: Vec<&str> =
            neighbors.get(table).into_iter().flatten().copied().filter(|t| left.contains(t)).collect();
        found.sort_unstable();
        found
    };
    let mut left: HashSet<&str> = tables.iter().copied().collect();
    let mut clusters: Vec<Vec<&str>> = Vec::new();
    // From the most connected table: what surrounds it belongs together.
    while let Some(start) = left.iter().copied().max_by_key(|t| (near(t, &left).len(), *t)) {
        let mut cluster = Vec::new();
        let mut queue = VecDeque::from([start]);
        while let Some(table) = queue.pop_front().filter(|_| cluster.len() < TABLES) {
            if domain[table] != domain[start] || !left.remove(table) {
                continue;
            }
            cluster.push(table);
            queue.extend(near(table, &left));
        }
        clusters.push(cluster);
    }
    // Small clusters travel together, with those of their own schema first.
    clusters.sort_by(|a, b| schema_of(a[0]).cmp(schema_of(b[0])).then(b.len().cmp(&a.len())));
    let mut found: Vec<Vec<&str>> = Vec::new();
    for cluster in clusters {
        match found.last_mut() {
            Some(last) if last.len() + cluster.len() <= TABLES && domain[last[0]] == domain[cluster[0]] => {
                last.extend(cluster);
            }
            _ => found.push(cluster),
        }
    }
    found.iter().map(|g| owned(g)).collect()
}

/// Gives each measure to the tables of its part that share most of its words.
fn assigned(groups: &[Vec<String>], draft: &Ontology, measures: &[Measure]) -> Vec<Vec<usize>> {
    if groups.len() == 1 {
        return vec![(0..measures.len()).collect()];
    }
    let keys = |text: &str| words(text).into_iter().map(|w| match_key(&w)).collect::<Vec<_>>();
    let about: Vec<(Option<String>, HashSet<String>)> = groups
        .iter()
        .map(|group| {
            let mut vocabulary = HashSet::new();
            for table in group.iter().filter_map(|id| draft.catalog.table(id)) {
                vocabulary.extend(keys(&format!("{} {}", table.name, table.description)));
                vocabulary.extend(table.columns.iter().flat_map(|c| keys(&c.name)));
                if let Some(term) = draft.owner(&table.id) {
                    vocabulary.extend(keys(&format!("{} {}", term.name, term.description)));
                    vocabulary.extend(term.attributes.iter().flat_map(|a| keys(&a.name)));
                }
            }
            (draft.domain_of(&group[0]), vocabulary)
        })
        .collect();
    let mut found = vec![Vec::new(); groups.len()];
    for (n, m) in measures.iter().enumerate() {
        let asked: HashSet<String> = keys(&format!("{} {} {}", m.name, m.definition, m.formula)).into_iter().collect();
        let score = |(domain, vocabulary): &(Option<String>, HashSet<String>)| {
            (m.domain.is_none() || *domain == m.domain, asked.intersection(vocabulary).count())
        };
        let mut best = 0;
        for at in 1..about.len() {
            if score(&about[at]) > score(&about[best]) {
                best = at;
            }
        }
        found[best].push(n);
    }
    found
}

/// What a model must read to write these measures: all definitions and rules of their part while they are
/// few, and otherwise those that concern a measure to write.
fn context(draft: &Ontology, index: &Index, tables: &[String], wanted: &[&Measure]) -> String {
    let domain = draft.domain_of(&tables[0]);
    let here = |d: &Option<String>| d.is_none() || *d == domain;
    let concepts: Vec<&String> =
        draft.terms.iter().filter(|t| t.tables.is_empty() && here(&t.domain)).map(|t| &t.id).collect();
    let rules: Vec<_> = draft.rules.iter().filter(|r| here(&r.domain)).collect();
    let near = |kind: Kind| -> HashSet<String> {
        let texts = wanted.iter().map(|m| format!("{} {} {}", m.name, m.definition, m.formula));
        texts.flat_map(|t| index.search(&t, &[kind], NEAR)).map(|h| h.id).collect()
    };
    let close = (concepts.len() > MANY).then(|| near(Kind::Term));
    let mut terms: HashSet<String> =
        draft.terms.iter().filter(|t| t.tables.iter().any(|id| tables.contains(id))).map(|t| t.id.clone()).collect();
    terms.extend(concepts.into_iter().filter(|id| close.as_ref().is_none_or(|c| c.contains(*id))).cloned());
    let close = (rules.len() > MANY).then(|| near(Kind::Rule));
    let names: Vec<&str> =
        wanted.iter().flat_map(|m| std::iter::once(&m.name).chain(&m.synonyms)).map(String::as_str).collect();
    let kept = rules
        .iter()
        .filter(|r| r.always || close.as_ref().is_none_or(|c| c.contains(&r.id)) || speaks_of(&r.statement, &names))
        .map(|r| r.id.clone())
        .collect();
    describe(draft, &Only { terms: Some(terms), rules: Some(kept) })
}

fn filled(text: &str) -> Option<String> {
    Some(text.trim().to_owned()).filter(|t| !t.is_empty())
}

async fn proposed(
    ctx: &Context<'_>,
    database: &Database,
    draft: &Arc<Ontology>,
    measures: &[Measure],
    taken: &mut HashSet<String>,
) -> Result<(Vec<Metric>, HashSet<usize>)> {
    let index = Index::new(draft.clone(), Vec::new());
    let most = ctx.options.extra_metrics;
    let task = prompts::METRICS.replace("{dialect}", database.dialect()).replace("{limit}", &most.to_string());
    let groups = groups(draft);
    let mut jobs: Vec<Job> = Vec::new();
    for (group, wanted) in groups.iter().zip(assigned(&groups, draft, measures)) {
        // A long list is written a part at a time, so that no reply is cut short.
        let parts: Vec<Vec<usize>> =
            if wanted.is_empty() { vec![Vec::new()] } else { wanted.chunks(MEASURES).map(<[usize]>::to_vec).collect() };
        for part in parts {
            let texts: Vec<&Measure> = part.iter().map(|n| &measures[*n]).collect();
            let context = context(draft, &index, group, &texts);
            jobs.push(Job { context, wanted: part, domain: draft.domain_of(&group[0]) });
        }
    }
    let replies = ctx
        .each(Step::Metrics, jobs.iter(), |job| {
            let wanted: Vec<&Measure> = job.wanted.iter().map(|n| &measures[*n]).collect();
            let prompt = format!("{}{}", job.context, documented(&wanted));
            let task = task.as_str();
            async move {
                let reply = match ctx.ask::<MetricProposals>("MetricProposals", task, prompt).await {
                    Ok(reply) => reply.metrics,
                    Err(e) if can_wait(&e) => {
                        ctx.warn(
                            "Alcune misure sono rimaste senza query: una richiesta all'AI non è riuscita.",
                            "Some metrics were left without a query: a request to the AI failed.",
                        );
                        Vec::new()
                    }
                    Err(e) => return Err(e),
                };
                let names: HashSet<String> = wanted.iter().map(|m| match_key(&m.name)).collect();
                let whole = reply.into_iter().filter(|p| !p.name.trim().is_empty() && !p.sql.trim().is_empty());
                let (mut official, extra): (Vec<_>, Vec<_>) = whole.partition(|p| {
                    names.contains(&match_key(if p.document_metric.is_empty() { &p.name } else { &p.document_metric }))
                });
                official.extend(extra.into_iter().take(most));
                Ok(official)
            }
        })
        .await?;

    let repair = prompts::REPAIR.replace("{dialect}", database.dialect());
    let proposals: Vec<(&Job, MetricProposal)> =
        jobs.iter().zip(replies).flat_map(|(job, found)| found.into_iter().map(move |p| (job, p))).collect();
    let settled = ctx
        .each(Step::Checks, proposals, |(job, proposal)| {
            let repair = repair.as_str();
            async move {
                let problem = match verified(&proposal.sql, database, draft).await {
                    Ok(admitted) => return Ok((job, proposal, Some(admitted))),
                    Err(problem) => problem,
                };
                let prompt = format!(
                    "{}\n\nMetric: {} — {}\n\nRejected SQL:\n{}\n\nProblem reported:\n{problem}",
                    job.context, proposal.name, proposal.description, proposal.sql
                );
                match ctx.ask::<SqlRepair>("SqlRepair", repair, prompt).await {
                    Ok(fixed) => {
                        let admitted = verified(&fixed.sql, database, draft).await.ok();
                        Ok((job, proposal, admitted))
                    }
                    Err(e) if can_wait(&e) => Ok((job, proposal, None)),
                    Err(e) => Err(e),
                }
            }
        })
        .await?;

    let (mut metrics, mut done, mut seen) = (Vec::new(), HashSet::new(), HashSet::new());
    for (job, proposal, admitted) in settled {
        let key = (job.domain.clone(), match_key(&proposal.name));
        let wanted: IndexMap<String, usize> = job.wanted.iter().map(|n| (match_key(&measures[*n].name), *n)).collect();
        let source = wanted.get(&match_key(&proposal.document_metric)).or_else(|| wanted.get(&key.1)).copied();
        if seen.contains(&key) || source.is_some_and(|n| done.contains(&n)) {
            continue;
        }
        let Some(admitted) = admitted else {
            ctx.warn(
                &format!("Ho scartato la misura «{}»: il database non accetta la sua query.", proposal.name),
                &format!("Metric “{}” was dropped: the database does not accept its query.", proposal.name),
            );
            continue;
        };
        seen.insert(key);
        done.extend(source);
        let source = source.map(|n| &measures[n]);
        metrics.push(Metric {
            id: unique(&slug(&proposal.name, "metric"), taken),
            // The name in the documents wins: it is the one people will ask for.
            name: source.map_or_else(|| proposal.name.trim().to_owned(), |m| m.name.clone()),
            synonyms: source.map(|m| m.synonyms.clone()).unwrap_or_default(),
            description: filled(&proposal.description).or(source.map(|m| m.definition.clone())).unwrap_or_default(),
            term: draft.term(&proposal.term).map(|t| t.id.clone()),
            formula: source.and_then(|m| filled(&m.formula)),
            sql: Some(admitted.sql),
            tables: admitted.tables,
            domain: source.map_or_else(|| job.domain.clone(), |m| m.domain.clone()),
            unit: filled(&proposal.unit).or_else(|| source.and_then(|m| filled(&m.unit))),
            verified: true,
            evidence: source.map(|m| m.evidence.clone()).unwrap_or_default(),
            origin: if source.is_some() { Origin::Document } else { Origin::Model },
        });
    }
    Ok((metrics, done))
}
