//! What holds today, when documents disagree.
//!
//! Real documents contradict each other: a notice changes a policy that is still on the shared drive, two
//! departments use one acronym for two things. Settling it once, while building, saves every agent from
//! doing it on every question. The model only says how the statements it was given relate.

use std::collections::{HashMap, HashSet};

use crate::error::Result;
use indexmap::IndexMap;

use super::context::{Context, Step, can_wait};
use super::knowledge::Measure;
use crate::naming::{match_key, words};
use crate::ontology::{Evidence, Rule, Term};
use crate::prompts::{self, Meanings, Replacements};

const GROUPS: usize = 12;
const CLAIMS: usize = 60;
/// Two claims are compared when they share this much of what is particular about them.
const CLOSE: f64 = 0.3;
const SAME_TOPIC: f64 = 0.2;
const GROUP: usize = 12;
const STEM: usize = 6;

/// What one document says about a name.
#[derive(Debug, Clone)]
pub(super) struct Statement {
    /// The name of the document.
    pub source: String,
    /// Its identifier.
    pub origin: String,
    pub definition: String,
    pub text: String,
}

/// One thing a name stands for.
#[derive(Debug, Clone)]
pub(super) struct Meaning {
    pub name: String,
    pub definition: String,
    pub formula: String,
    /// The statements that belong to it, by position.
    pub members: Vec<usize>,
}

/// Whether more than one document defines the name, and in different words.
pub(super) fn disagree(statements: &[Statement]) -> bool {
    let sources: HashSet<&str> = statements.iter().map(|s| s.origin.as_str()).filter(|s| !s.is_empty()).collect();
    let definitions: HashSet<String> = statements.iter().map(|s| match_key(&s.definition)).collect();
    sources.len() > 1 && definitions.len() > 1
}

/// The meanings of every group. None at all means that the model could not tell.
pub(super) async fn settle(ctx: &Context<'_>, groups: Vec<(String, Vec<Statement>)>) -> Result<Vec<Vec<Meaning>>> {
    let mut settled: Vec<Vec<Meaning>> = vec![Vec::new(); groups.len()];
    if groups.is_empty() {
        return Ok(settled);
    }
    let batches: Vec<std::ops::Range<usize>> =
        (0..groups.len()).step_by(GROUPS).map(|n| n..(n + GROUPS).min(groups.len())).collect();
    let replies = ctx
        .each(Step::Definitions, batches.iter().cloned(), |batch| {
            let blocks: Vec<String> = batch
                .map(|n| {
                    let (name, statements) = &groups[n];
                    let lines: Vec<String> = statements
                        .iter()
                        .enumerate()
                        .map(|(at, s)| format!("  {n}.{at} ({}) {}", s.source, s.text))
                        .collect();
                    format!("Group {n}: {name}\n{}", lines.join("\n"))
                })
                .collect();
            async move {
                match ctx.ask::<Meanings>("Meanings", prompts::SETTLE, blocks.join("\n\n")).await {
                    Ok(reply) => Ok(reply.meanings),
                    Err(e) if can_wait(&e) => {
                        ctx.warn(
                            "Alcune definizioni in disaccordo non sono state risolte: ho tenuto la più completa.",
                            "Some definitions that disagree were not settled: the longest was kept.",
                        );
                        Ok(Vec::new())
                    }
                    Err(e) => Err(e),
                }
            }
        })
        .await?;
    for (batch, meanings) in batches.iter().zip(replies) {
        for meaning in meanings {
            let Some(group) = usize::try_from(meaning.group).ok().filter(|n| batch.contains(n)) else { continue };
            let (name, statements) = &groups[group];
            let members: Vec<usize> = meaning
                .statements
                .iter()
                .filter_map(|id| id.strip_prefix(&format!("{group}."))?.parse().ok())
                .filter(|n| *n < statements.len())
                .collect();
            if members.is_empty() || meaning.definition.trim().is_empty() {
                continue;
            }
            let called = meaning.name.trim();
            settled[group].push(Meaning {
                name: if called.is_empty() { name.clone() } else { called.to_owned() },
                definition: meaning.definition.trim().to_owned(),
                formula: meaning.formula.trim().to_owned(),
                members,
            });
        }
    }
    Ok(settled)
}

/// Whose words a claim is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum About {
    Rule(usize),
    Term(usize),
    Measure(usize),
}

/// Something a document states: a rule, or the definition of a term or of a measure.
struct Claim {
    text: String,
    source: String,
    quote: String,
    topics: HashSet<String>,
    domain: Option<String>,
    about: About,
}

fn claims(rules: &[Rule], terms: &[Term], measures: &[Measure]) -> Vec<Claim> {
    let one_source = |e: &[Evidence]| e.iter().map(|e| &e.source).collect::<HashSet<_>>().len() == 1;
    let claim = |text: String, e: &Evidence, topics: HashSet<String>, domain: &Option<String>, about: About| Claim {
        text,
        source: e.source.clone(),
        quote: e.quote.clone(),
        topics,
        domain: domain.clone(),
        about,
    };
    let mut found = Vec::new();
    for (n, r) in rules.iter().enumerate() {
        if let Some(e) = r.evidence.first() {
            found.push(claim(r.statement.clone(), e, r.terms.iter().cloned().collect(), &r.domain, About::Rule(n)));
        }
    }
    for (n, t) in terms.iter().enumerate() {
        if let Some(e) = t.evidence.first().filter(|_| !t.description.is_empty() && one_source(&t.evidence)) {
            let text = format!("{}: {}", t.name, t.description);
            found.push(claim(text, e, HashSet::from([t.id.clone()]), &t.domain, About::Term(n)));
        }
    }
    for (n, m) in measures.iter().enumerate() {
        if let Some(e) = m.evidence.first().filter(|_| one_source(&m.evidence)) {
            let text = format!("{}: {} {}", m.name, m.definition, m.formula).trim().to_owned();
            found.push(claim(text, e, HashSet::from([match_key(&m.name)]), &m.domain, About::Measure(n)));
        }
    }
    found
}

/// A part of the organization cannot change the rules of another one.
fn comparable(a: &Claim, b: &Claim) -> bool {
    a.source != b.source && (a.domain == b.domain || a.domain.is_none() || b.domain.is_none())
}

/// Words by their beginning, *approves* and *approval* alike, and numbers as they are: a change usually
/// mentions the value it changes.
fn tokens(text: &str) -> HashSet<String> {
    let number = |w: &str| w.chars().all(|c| c.is_ascii_digit());
    words(text)
        .into_iter()
        .filter(|w| number(w) || w.len() > 2)
        .map(|w| if number(&w) { w } else { match_key(&w).chars().take(STEM).collect() })
        .collect()
}

/// Small groups of claims from different documents about the same thing.
///
/// Claims are close when they share words that few others use. The closest pairs come together first, and
/// groups stay small: joining all that is linked to something would put a whole company in one group.
fn alike(claims: &[Claim]) -> Vec<Vec<usize>> {
    let tokens: Vec<HashSet<String>> = claims.iter().map(|c| tokens(&c.text)).collect();
    let mut users: HashMap<&str, Vec<usize>> = HashMap::new();
    for (n, vocabulary) in tokens.iter().enumerate() {
        for token in vocabulary {
            users.entry(token).or_default().push(n);
        }
    }
    let rarity = |token: &str| (claims.len() as f64 / users[token].len() as f64).ln();
    let weight: Vec<f64> = tokens
        .iter()
        .map(|v| Some(v.iter().map(|t| rarity(t)).sum::<f64>()).filter(|w| *w > 0.0).unwrap_or(1.0))
        .collect();
    // Words that many claims contain weigh little: when there are many, they are not even counted.
    let common = (claims.len() / 20).max(40);
    let mut shared: HashMap<(usize, usize), f64> = HashMap::new();
    for (token, users) in users.iter().filter(|(_, u)| u.len() <= common) {
        for (at, left) in users.iter().enumerate() {
            for right in users[at + 1..].iter().filter(|r| comparable(&claims[*left], &claims[**r])) {
                *shared.entry((*left, *right)).or_default() += rarity(token);
            }
        }
    }
    let mut pairs: Vec<(f64, usize, usize)> = shared
        .into_iter()
        .map(|((left, right), common)| {
            let topic = if claims[left].topics.is_disjoint(&claims[right].topics) { 0.0 } else { SAME_TOPIC };
            (common / weight[left].min(weight[right]) + topic, left, right)
        })
        .filter(|(closeness, ..)| *closeness >= CLOSE)
        .collect();
    pairs.sort_by(|a, b| b.0.total_cmp(&a.0).then((a.1, a.2).cmp(&(b.1, b.2))));
    let mut groups: IndexMap<usize, Vec<usize>> = IndexMap::new();
    let mut place: HashMap<usize, usize> = HashMap::new();
    for (_, left, right) in pairs {
        let (one, other) = (*place.entry(left).or_insert(left), *place.entry(right).or_insert(right));
        groups.entry(one).or_insert_with(|| vec![left]);
        groups.entry(other).or_insert_with(|| vec![right]);
        if one != other && groups[&one].len() + groups[&other].len() <= GROUP {
            let moved = groups.shift_remove(&other).unwrap_or_default();
            for n in &moved {
                place.insert(*n, one);
            }
            groups[&one].extend(moved);
        }
    }
    let mut found: Vec<Vec<usize>> = groups.into_values().filter(|g| g.len() > 1).collect();
    found.iter_mut().for_each(|g| g.sort_unstable());
    found
}

/// Marks what a newer document replaces. Rules point to the newer one; definitions say what changed.
pub(super) async fn in_force(
    ctx: &Context<'_>,
    rules: &mut [Rule],
    terms: &mut [Term],
    measures: &mut [Measure],
    names: &HashMap<&str, &str>,
) -> Result<()> {
    let claims = if ctx.has_model() && names.len() > 1 { claims(rules, terms, measures) } else { Vec::new() };
    // One request compares a limited number of claims, however many documents there are.
    let mut batches: Vec<Vec<Vec<usize>>> = Vec::new();
    for group in alike(&claims) {
        match batches.last_mut() {
            Some(last) if last.iter().map(Vec::len).sum::<usize>() + group.len() <= CLAIMS => last.push(group),
            _ => batches.push(vec![group]),
        }
    }
    let called = |id: &str| names.get(id).copied().unwrap_or(id).to_owned();
    let replies = ctx
        .each(Step::Rules, batches, |batch| {
            let blocks: Vec<String> = batch
                .iter()
                .map(|group| {
                    let line = |n: &usize| {
                        format!("- r{n} ({}) {} Quote: \"{}\"", called(&claims[*n].source), claims[*n].text, claims[*n].quote)
                    };
                    group.iter().map(line).collect::<Vec<_>>().join("\n")
                })
                .collect();
            async move {
                match ctx.ask::<Replacements>("Replacements", prompts::IN_FORCE, blocks.join("\n\n")).await {
                    Ok(reply) => Ok(reply.replacements),
                    Err(e) if can_wait(&e) => {
                        ctx.warn(
                            "Non ho confrontato tutte le regole: qualcuna può essere stata sostituita da una più nuova.",
                            "Rules were not all compared: some may have been replaced by newer ones.",
                        );
                        Ok(Vec::new())
                    }
                    Err(e) => Err(e),
                }
            }
        })
        .await?;
    let number = |id: &str| id.trim().trim_start_matches('r').parse::<usize>().ok().filter(|n| *n < claims.len());
    let mut newer_of: IndexMap<usize, usize> = IndexMap::new();
    for pair in replies.into_iter().flatten() {
        let (Some(older), Some(newer)) = (number(&pair.older), number(&pair.newer)) else { continue };
        if claims[older].source == claims[newer].source {
            continue;
        }
        // Following the chain: nothing can end up replaced by itself.
        let mut step = Some(newer);
        while let Some(n) = step.filter(|n| *n != older) {
            step = newer_of.get(&n).copied();
        }
        if step.is_none() {
            newer_of.insert(older, newer);
        }
    }
    for (older, newer) in newer_of {
        let change = &claims[newer];
        let note = format!(" Changed by a newer document ({}): {}", called(&change.source), change.text);
        match (claims[older].about, change.about) {
            (About::Rule(old), About::Rule(new)) => rules[old].superseded_by = Some(rules[new].id.clone()),
            (About::Term(old), _) => terms[old].description += &note,
            (About::Measure(old), _) => measures[old].definition += &note,
            (About::Rule(_), _) => {}
        }
    }
    Ok(())
}
