//! Search over an ontology, and what to tell an agent.
//!
//! Terms, metrics, rules and passages of documents share one index, ranked by the words they have in
//! common with a question (BM25). It needs no model and nothing outside this computer. When parts of the
//! organization keep words of their own, a question that names one is answered from that part only.

mod entries;
mod lookup;
mod structure;

pub use lookup::{Found, Overview, look_up, overview};

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::sync::{Arc, LazyLock};

use indexmap::{IndexMap, IndexSet};

use serde::Serialize;

use crate::documents::Passage;
use crate::naming::{match_key, words};
use crate::ontology::{Evidence, Ontology, name_of, schema_of};
use structure::{Structure, coded};

/// Words that say nothing on their own.
const STOPWORDS: &str = "\
    a an and are as at be by che come con da dei del della delle di do does e for from gli how i il in is it \
    la le lo many much o of on or per quale quali su that the to un una what which who with";

/// Words of ordinary questions. Not finding them in an ontology means nothing.
const ORDINARY: &str = "\
    abbiamo after agli ai al all alla alle allo also anche anni anno any avuto been before between both can \
    chi ci cosa could cui current currently dal dalla dalle dallo day days degli dello did dove down during \
    each era erano essere every fa find fino fra get giorni giorno give già got ha had hanno has have her \
    his if indica into its just last latest let list loro ma made make may me mese mesi mi might month \
    months more most mostra must my ne need negli nei nel nella nelle nello new next no noi non nostra \
    nostre nostri nostro not now number numero oggi ogni oltre only oppure our out over own please poi prima \
    quando quanta quante quanti quanto quella quelle quelli quello questa queste questi questo return right \
    se sei senza settimana settimane shall she should show si sia siamo since so some sono sta stata stati \
    stato still such sugli sui sul sulla sulle suo than their them then there these they this those through \
    today total totale tra tutte tutti ultimi ultimo under uno until up us use used using viene voi want was \
    we week weeks were when where whether while whom whose why will within without would year years \
    yesterday you your";

static STOP: LazyLock<HashSet<&str>> = LazyLock::new(|| STOPWORDS.split_whitespace().collect());
static COMMON: LazyLock<HashSet<&str>> =
    LazyLock::new(|| STOPWORDS.split_whitespace().chain(ORDINARY.split_whitespace()).collect());

const K1: f64 = 1.5;
const B: f64 = 0.75;
const FAINT: f64 = 0.2;
const ORIGIN: f64 = 1.3;
/// Longer words also match on their beginning: approve, approved, approval.
const STEM: usize = 6;
/// A value found in more tables than this says nothing about which one is meant.
const SHARED_VALUE: usize = 3;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Term,
    Metric,
    Rule,
    Passage,
}

/// Something found, and how well it fits next to the best: the first has 1.
#[derive(Debug, Clone, PartialEq)]
pub struct Hit {
    pub kind: Kind,
    pub id: String,
    pub score: f64,
}

pub(crate) fn tokenize(text: &str) -> Vec<String> {
    words(text).iter().filter(|w| !STOP.contains(w.as_str())).map(|w| match_key(w)).filter(|k| !k.is_empty()).collect()
}

/// Whether a text contains one of the names, word for word.
pub(crate) fn speaks_of(text: &str, names: &[&str]) -> bool {
    let tokens = tokenize(text);
    names.iter().map(|n| tokenize(n)).any(|n| !n.is_empty() && tokens.windows(n.len()).any(|w| w == n))
}

/// Each word, and the beginning of a long one at half the weight.
fn forms(tokens: &[String]) -> Vec<(String, f64)> {
    let mut found = Vec::new();
    for token in tokens {
        found.push((token.clone(), 1.0));
        if token.chars().count() >= STEM {
            found.push((token.chars().take(STEM).chain(['*']).collect(), 0.5));
        }
    }
    found
}

fn common(word: &str) -> bool {
    COMMON.contains(word)
}

/// Where a token appears: for each part of the organization, the entries and how often.
type Places = HashMap<Option<String>, Vec<(usize, f64)>>;

struct Entry {
    kind: Kind,
    id: String,
    domain: Option<String>,
    length: f64,
}

/// An index that never changes, over one version of an ontology.
pub struct Index {
    pub ontology: Arc<Ontology>,
    passages: HashMap<String, Passage>,
    pub(crate) structure: Structure,
    entries: Vec<Entry>,
    place: HashMap<(Kind, String), usize>,
    postings: HashMap<String, Places>,
    /// Words of the schemas and documents that entries come from.
    origins: HashMap<String, HashSet<usize>>,
    /// Names and synonyms, word by word, and the entries they name.
    names: HashMap<Vec<String>, Vec<usize>>,
    longest: usize,
    average: HashMap<Kind, f64>,
    domain_names: HashMap<Vec<String>, String>,
    /// Coded values, word by word, and the tables that hold them.
    values: HashMap<Vec<String>, Vec<String>>,
    vocabulary: BTreeSet<String>,
    rules_about: HashMap<usize, Vec<String>>,
    measures_about: HashMap<usize, Vec<String>>,
}

impl std::fmt::Debug for Index {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Index").field("entries", &self.entries.len()).finish_non_exhaustive()
    }
}

/// The name without what is in brackets at its end: "MRR (payments)" is also what people mean by "MRR".
fn plain(name: &str) -> &str {
    let name = name.trim_end();
    match name.strip_suffix(')').and_then(|n| n.rfind('(')) {
        Some(at) if !name[at + 1..name.len() - 1].contains(')') => name[..at].trim_end(),
        _ => name,
    }
}

impl Index {
    pub fn new(ontology: Arc<Ontology>, passages: Vec<Passage>) -> Self {
        let mut index = Self {
            structure: Structure::new(ontology.clone()),
            passages: HashMap::new(),
            entries: Vec::new(),
            place: HashMap::new(),
            postings: HashMap::new(),
            origins: HashMap::new(),
            names: HashMap::new(),
            longest: 0,
            average: HashMap::new(),
            domain_names: HashMap::new(),
            values: HashMap::new(),
            vocabulary: BTreeSet::new(),
            rules_about: HashMap::new(),
            measures_about: HashMap::new(),
            ontology: ontology.clone(),
        };
        let o = ontology.as_ref();
        let files: HashMap<&str, &str> = o
            .sources
            .iter()
            .map(|s| (s.id.as_str(), s.name.rsplit_once('.').map_or(s.name.as_str(), |(stem, _)| stem)))
            .collect();
        // Where an entry comes from is a hint about which part of the organization it belongs to.
        let origin = |tables: &[String], evidence: &[Evidence]| -> HashSet<String> {
            let schemas = tables.iter().map(|t| schema_of(t));
            let files = evidence.iter().map(|e| files.get(e.source.as_str()).copied().unwrap_or_default());
            tokenize(&schemas.chain(files).collect::<Vec<_>>().join(" ")).into_iter().collect()
        };
        for t in &o.terms {
            let tables: Vec<&str> = t.tables.iter().map(|t| name_of(t)).collect();
            let attributes: Vec<String> =
                t.attributes.iter().map(|a| format!("{} {} {}", a.name, a.column, a.description)).collect();
            let fields = [
                (t.name.as_str(), 4.0),
                (&t.synonyms.join(" "), 3.0),
                (&tables.join(" "), 2.0),
                (&attributes.join(" "), 1.0),
                (&t.description, 1.0),
            ];
            let names: Vec<&str> = std::iter::once(&t.name).chain(&t.synonyms).map(String::as_str).collect();
            index.add(Kind::Term, &t.id, &t.domain, &fields, origin(&t.tables, &t.evidence), &names);
        }
        for m in &o.metrics {
            let fields = [
                (m.name.as_str(), 4.0),
                (&m.synonyms.join(" "), 3.0),
                (&m.description, 1.0),
                (m.formula.as_deref().unwrap_or_default(), 1.0),
            ];
            let names: Vec<&str> = std::iter::once(&m.name).chain(&m.synonyms).map(String::as_str).collect();
            index.add(Kind::Metric, &m.id, &m.domain, &fields, origin(&m.tables, &m.evidence), &names);
        }
        for r in &o.rules {
            let about: Vec<&str> = r.terms.iter().filter_map(|id| o.term(id)).map(|t| t.name.as_str()).collect();
            // People ask in the words of the document as often as in those of the rule.
            let said: Vec<&str> = r.evidence.iter().map(|e| e.quote.as_str()).collect();
            let fields = [(r.statement.as_str(), 2.0), (&about.join(" "), 1.0), (&said.join(" "), 1.0)];
            index.add(Kind::Rule, &r.id, &r.domain, &fields, origin(&[], &r.evidence), &[]);
        }
        let speaker: HashMap<&str, &String> =
            o.domains.iter().flat_map(|d| d.documents.iter().map(move |s| (s.as_str(), &d.id))).collect();
        for p in passages {
            let fields = [(p.text.as_str(), 1.0), (p.section.as_deref().unwrap_or_default(), 1.0)];
            let file = files.get(p.source.as_str()).copied().unwrap_or_default();
            let domain = speaker.get(p.source.as_str()).map(|d| (*d).clone());
            index.add(Kind::Passage, &p.id, &domain, &fields, tokenize(file).into_iter().collect(), &[]);
            index.passages.insert(p.id.clone(), p);
        }
        index.finish();
        index
    }

    fn add(
        &mut self,
        kind: Kind,
        id: &str,
        domain: &Option<String>,
        fields: &[(&str, f64)],
        origin: HashSet<String>,
        names: &[&str],
    ) {
        let entry = self.entries.len();
        let mut tokens: HashMap<String, f64> = HashMap::new();
        for (text, weight) in fields {
            for (token, share) in forms(&tokenize(text)) {
                *tokens.entry(token).or_default() += weight * share;
            }
        }
        for name in names {
            for form in [*name, plain(name)] {
                let sequence = tokenize(form);
                if !sequence.is_empty() {
                    let owners = self.names.entry(sequence).or_default();
                    if !owners.contains(&entry) {
                        owners.push(entry);
                    }
                }
            }
        }
        for token in origin {
            self.origins.entry(token).or_default().insert(entry);
        }
        let length = tokens.values().sum();
        for (token, frequency) in tokens {
            self.postings.entry(token).or_default().entry(domain.clone()).or_default().push((entry, frequency));
        }
        self.place.insert((kind, id.to_owned()), entry);
        self.entries.push(Entry { kind, id: id.to_owned(), domain: domain.clone(), length });
    }

    fn finish(&mut self) {
        // Rules are one sentence and terms can list fifty columns: like is compared with like.
        for kind in [Kind::Term, Kind::Metric, Kind::Rule, Kind::Passage] {
            let lengths: Vec<f64> = self.entries.iter().filter(|e| e.kind == kind).map(|e| e.length).collect();
            let mean = lengths.iter().sum::<f64>() / lengths.len().max(1) as f64;
            self.average.insert(kind, if mean > 0.0 { mean } else { 1.0 });
        }
        self.longest = self.names.keys().map(Vec::len).max().unwrap_or(0);
        self.name_domains();
        let ontology = self.ontology.clone();
        for table in &ontology.catalog.tables {
            for column in &table.columns {
                for value in coded(column, table.rows) {
                    let sequence = tokenize(value);
                    if sequence.iter().map(String::len).sum::<usize>() > 2 {
                        let tables = self.values.entry(sequence).or_default();
                        if !tables.contains(&table.id) {
                            tables.push(table.id.clone());
                        }
                    }
                }
                let examples = column.profile.iter().flat_map(|p| &p.examples);
                for text in [&table.name, &column.name].into_iter().chain(examples) {
                    self.vocabulary.extend(tokenize(text));
                }
            }
        }
        self.vocabulary.extend(self.origins.keys().cloned());
        self.vocabulary.extend(self.postings.keys().filter(|t| !t.ends_with('*')).cloned());

        // Rules by what they speak of, whoever linked them or not.
        for rule in &ontology.rules {
            let only: Option<Vec<String>> = rule.domain.clone().map(|d| vec![d]);
            for entry in self.named_entries(&rule.statement, only.as_deref()) {
                self.rules_about.entry(entry).or_default().push(rule.id.clone());
            }
        }
        // Measures by the concepts in their names: "Make-good credits" is about make-goods.
        for metric in &ontology.metrics {
            let mut about: IndexSet<usize> = IndexSet::new();
            for name in std::iter::once(&metric.name).chain(&metric.synonyms) {
                let tokens = tokenize(name);
                for start in 0..tokens.len() {
                    for end in start + 1..=tokens.len() {
                        about.extend(self.names.get(&tokens[start..end]).into_iter().flatten());
                    }
                }
            }
            for entry in about {
                let e = &self.entries[entry];
                if e.kind == Kind::Term && (e.domain.is_none() || e.domain == metric.domain) {
                    self.measures_about.entry(entry).or_default().push(metric.id.clone());
                }
            }
        }
    }

    /// What people call each part: its name, its aliases, and any word of them that nobody else uses.
    fn name_domains(&mut self) {
        let mut owners: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
        for domain in &self.ontology.domains {
            for name in std::iter::once(&domain.name).chain(&domain.aliases) {
                let sequence = tokenize(name);
                for token in &sequence {
                    owners.entry(token.clone()).or_default().insert(domain.id.clone());
                }
                if !sequence.is_empty() {
                    self.domain_names.entry(sequence).or_insert_with(|| domain.id.clone());
                }
            }
        }
        for (token, domains) in owners {
            let (1, Some(domain)) = (domains.len(), domains.iter().next()) else { continue };
            let others = self.postings.get(&token).is_some_and(|p| p.keys().flatten().any(|d| d != domain));
            if !others && !common(&token) {
                self.domain_names.entry(vec![token]).or_insert_with(|| domain.clone());
            }
        }
    }

    /// The parts a question names, and the positions of the words that name them.
    fn address(&self, query: &str) -> (Vec<String>, HashSet<usize>) {
        let tokens: Vec<(usize, String)> = words(query)
            .iter()
            .enumerate()
            .filter(|(_, w)| !STOP.contains(w.as_str()))
            .map(|(n, w)| (n, match_key(w)))
            .filter(|(_, k)| !k.is_empty())
            .collect();
        let longest = self.domain_names.keys().map(Vec::len).max().unwrap_or(0);
        let (mut found, mut taken) = (IndexSet::new(), HashSet::new());
        let mut start = 0;
        while start < tokens.len() {
            let mut step = 1;
            for size in (1..=longest.min(tokens.len() - start)).rev() {
                let span = &tokens[start..start + size];
                let sequence: Vec<String> = span.iter().map(|t| t.1.clone()).collect();
                if let Some(domain) = self.domain_names.get(&sequence) {
                    found.insert(domain.clone());
                    taken.extend(span.iter().map(|t| t.0));
                    step = size;
                    break;
                }
            }
            start += step;
        }
        (found.into_iter().collect(), taken)
    }

    fn domains(&self, query: &str) -> Vec<String> {
        self.address(query).0
    }

    /// The question without the names of the parts it is addressed to.
    fn asked(&self, query: &str) -> String {
        let (_, taken) = self.address(query);
        let rest: Vec<String> =
            words(query).into_iter().enumerate().filter(|(n, _)| !taken.contains(n)).map(|(_, w)| w).collect();
        let rest = rest.join(" ");
        if !taken.is_empty() && !tokenize(&rest).is_empty() { rest } else { query.to_owned() }
    }

    /// Tables with a coded value that the question mentions.
    fn tables_holding(&self, query: &str, domains: Option<&[String]>) -> Vec<String> {
        let tokens = tokenize(query);
        let mut found: IndexSet<String> = IndexSet::new();
        for size in [3, 2, 1] {
            for sequence in tokens.windows(size) {
                let Some(tables) = self.values.get(sequence) else { continue };
                let here = |t: &&String| {
                    domains.is_none_or(|d| self.structure.domain_of(t).is_none_or(|home| d.contains(home)))
                };
                let tables: Vec<&String> = tables.iter().filter(here).collect();
                if tables.len() <= SHARED_VALUE && !sequence.iter().all(|t| common(t)) {
                    found.extend(tables.into_iter().cloned());
                }
            }
        }
        found.into_iter().collect()
    }

    fn allowed(&self, entry: usize, domains: Option<&[String]>) -> bool {
        let home = &self.entries[entry].domain;
        domains.is_none_or(|d| home.as_ref().is_none_or(|h| d.contains(h)))
    }

    /// Entries whose name or synonym is in the question, the longest names first.
    fn named_entries(&self, query: &str, domains: Option<&[String]>) -> Vec<usize> {
        let tokens = tokenize(query);
        let (mut found, mut taken) = (Vec::new(), HashSet::new());
        for size in (1..=self.longest.min(tokens.len())).rev() {
            for start in 0..=tokens.len() - size {
                // "Net sales" names the measure, and not also something called "Sale".
                if (start..start + size).all(|n| taken.contains(&n)) {
                    continue;
                }
                let Some(owners) = self.names.get(&tokens[start..start + size]) else { continue };
                let owners: Vec<usize> = owners.iter().copied().filter(|e| self.allowed(*e, domains)).collect();
                if !owners.is_empty() {
                    for entry in owners {
                        if !found.contains(&entry) {
                            found.push(entry);
                        }
                    }
                    taken.extend(start..start + size);
                }
            }
        }
        found
    }

    /// Words of the question that are nowhere: not in the ontology, nor in the documents or the data.
    fn unknown(&self, query: &str) -> Vec<String> {
        let words: IndexSet<String> = words(query).into_iter().collect();
        words
            .into_iter()
            .filter(|word| {
                let key = match_key(word);
                if common(word) || common(&key) || key.len() < 2 || key.chars().all(|c| c.is_ascii_digit()) {
                    return false;
                }
                // "owns" is known when a document says "owner". Halves go to the even number.
                let most = (key.len() as f64 * 0.75).round_ties_even() as usize;
                let start = &key[..most.max(3).min(key.len())];
                !self.vocabulary.range(start.to_owned()..).next().is_some_and(|t| t.starts_with(start))
            })
            .collect()
    }

    fn lexical(&self, query: &str, kinds: &[Kind], domains: Option<&[String]>) -> HashMap<usize, f64> {
        let tokens = tokenize(query);
        let count = self.entries.len() as f64;
        let mut scores: HashMap<usize, f64> = HashMap::new();
        for (token, mut share) in forms(&tokens) {
            if common(&token) {
                share *= FAINT;
            }
            let Some(places) = self.postings.get(&token) else { continue };
            let users = places.values().map(Vec::len).sum::<usize>() as f64;
            let rarity = (1.0 + (count - users + 0.5) / (users + 0.5)).ln();
            let here =
                |home: &Option<String>| domains.is_none_or(|d| home.as_ref().is_none_or(|home| d.contains(home)));
            for (entry, frequency) in places.iter().filter(|(d, _)| here(d)).flat_map(|(_, e)| e) {
                let e = &self.entries[*entry];
                if kinds.contains(&e.kind) {
                    let norm = frequency + K1 * (1.0 - B + B * e.length / self.average[&e.kind]);
                    *scores.entry(*entry).or_default() += share * rarity * frequency * (K1 + 1.0) / norm;
                }
            }
        }
        // Where an entry comes from can favour it, and is never a reason to show it.
        for entry in tokens.iter().filter_map(|t| self.origins.get(t)).flatten() {
            if let Some(score) = scores.get_mut(entry) {
                *score *= ORIGIN;
            }
        }
        scores
    }

    /// The best first. What has the same score goes by name, so that results never move on their own.
    fn top(&self, scores: HashMap<usize, f64>, limit: usize) -> Vec<(usize, f64)> {
        let mut ranked: Vec<(usize, f64)> = scores.into_iter().collect();
        let key = |n: usize| {
            let e = &self.entries[n];
            let kind = match e.kind {
                Kind::Metric => 0,
                Kind::Passage => 1,
                Kind::Rule => 2,
                Kind::Term => 3,
            };
            (kind, &e.id)
        };
        ranked.sort_by(|a, b| b.1.total_cmp(&a.1).then_with(|| key(a.0).cmp(&key(b.0))));
        ranked.truncate(limit);
        ranked
    }

    /// What is worth showing of one kind. Nothing at all, when nothing fits.
    fn relevant(&self, query: &str, kind: Kind, limit: usize, floor: f64, domains: Option<&[String]>) -> Vec<String> {
        let ranked = self.top(self.lexical(query, &[kind], domains), limit * 2);
        let best = ranked.first().map_or(0.0, |r| r.1);
        let kept = ranked.into_iter().filter(|(_, score)| *score >= floor * best);
        kept.take(limit).map(|(n, _)| self.entries[n].id.clone()).collect()
    }

    /// The entries that fit best, of the kinds asked for.
    pub fn search(&self, query: &str, kinds: &[Kind], limit: usize) -> Vec<Hit> {
        // Naming a part of the organization asks for that part.
        let domains = Some(self.domains(query)).filter(|d| !d.is_empty());
        let ranked = self.top(self.lexical(&self.asked(query), kinds, domains.as_deref()), limit);
        let best = ranked.first().map_or(1.0, |r| r.1);
        ranked
            .into_iter()
            .map(|(n, score)| Hit { kind: self.entries[n].kind, id: self.entries[n].id.clone(), score: score / best })
            .collect()
    }

    pub fn passage(&self, id: &str) -> Option<&Passage> {
        self.passages.get(id)
    }

    fn entry(&self, kind: Kind, id: &str) -> Option<usize> {
        self.place.get(&(kind, id.to_owned())).copied()
    }
}

/// Keeps the first of each, in order.
pub(crate) fn once<T: Clone + Eq + std::hash::Hash>(items: impl IntoIterator<Item = T>) -> Vec<T> {
    items.into_iter().map(|i| (i, ())).collect::<IndexMap<T, ()>>().into_keys().collect()
}
