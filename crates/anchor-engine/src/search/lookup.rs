//! Everything an agent needs for one question, and nothing else.
//!
//! Words in common are only the way in. What makes an answer complete are the links of the ontology: a
//! definition brings the ones it rests on, a measure brings its tables and the rules that speak of it, a
//! table brings the ones it joins, and rules that always hold come along although nobody mentions them.
//! It also says what it does not know, so that an agent can say that something is undefined, not guess.

use std::collections::{HashMap, HashSet};

use indexmap::IndexSet;

use super::entries::Entries;
use super::structure::Structure;
use super::{Index, Kind, once, tokenize};
use crate::ontology::{Metric, Ontology, Origin, Rule, Term, name_of};
use crate::render::flat;

/// What is only nice to have stops at this share of the room.
const COMFORT: f64 = 0.75;
/// Much weaker than the best of its kind is noise.
const RELEVANT: f64 = 0.4;
const MAX_NAMED: usize = 6;
const MAX_SUPPORT: usize = 4;
const MAX_TERMS: usize = 3;
const MAX_METRICS: usize = 3;
/// Rules about each thing the question names, rules that look like it, and all together.
const MAX_LINKED: usize = 3;
const MAX_RULES: usize = 6;
const MAX_TOPICAL: usize = 10;
const MAX_ALWAYS: usize = 12;
const MAX_TABLES: usize = 12;
const MAX_SEEDS: usize = 4;
const MAX_PASSAGES: usize = 2;
const FEW: usize = 2;
/// A passage adds nothing when this share of its words is already on the page.
const COVERED: f64 = 0.75;
const ALWAYS: &str = "ALWAYS APPLIES, whether a question mentions it or not";
const ROOM: std::ops::RangeInclusive<usize> = 1000..=60_000;

/// What the ontology says about a question.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Found {
    pub text: String,
    /// What is in the text, in the order it appears.
    pub terms: Vec<String>,
    pub metrics: Vec<String>,
    pub rules: Vec<String>,
    pub tables: Vec<String>,
    pub passages: Vec<String>,
    /// Words of the question that are nowhere.
    pub unknown: Vec<String>,
    /// Something that matters was left out for lack of room.
    pub truncated: bool,
}

/// A text written block by block, never longer than its room.
struct Page {
    left: usize,
    spare: usize,
    sections: Vec<(String, Vec<String>)>,
    truncated: bool,
}

impl Page {
    fn new(room: usize) -> Self {
        Self { left: room, spare: room - (room as f64 * COMFORT) as usize, sections: Vec::new(), truncated: false }
    }

    /// Writes a block if it fits. An `optional` one leaves some room, and leaving it out is no loss.
    fn add(&mut self, title: &str, block: String, optional: bool) -> bool {
        let at = self.sections.iter().position(|(name, _)| name == title);
        let begun = at.is_some_and(|n| !self.sections[n].1.is_empty());
        let cost = block.chars().count() + 1 + if begun { 0 } else { title.chars().count() + 2 };
        if cost + if optional { self.spare } else { 0 } > self.left {
            self.truncated |= !optional;
            return false;
        }
        let at = at.unwrap_or_else(|| {
            self.sections.push((title.to_owned(), Vec::new()));
            self.sections.len() - 1
        });
        self.sections[at].1.push(block);
        self.left -= cost;
        true
    }

    fn text(&self) -> String {
        let full = self.sections.iter().filter(|(_, lines)| !lines.is_empty());
        full.map(|(title, lines)| format!("{title}\n{}", lines.join("\n"))).collect::<Vec<_>>().join("\n\n")
    }
}

/// Something the question names.
#[derive(Clone, Copy)]
enum Named<'a> {
    Term(&'a Term),
    Metric(&'a Metric),
}

impl<'a> Named<'a> {
    fn of(ontology: &'a Ontology, kind: Kind, id: &str) -> Option<Self> {
        match kind {
            Kind::Term => ontology.term(id).map(Self::Term),
            Kind::Metric => ontology.metric(id).map(Self::Metric),
            _ => None,
        }
    }
    fn name(self) -> &'a str {
        match self {
            Self::Term(t) => &t.name,
            Self::Metric(m) => &m.name,
        }
    }
    fn description(self) -> &'a str {
        match self {
            Self::Term(t) => &t.description,
            Self::Metric(m) => &m.description,
        }
    }
    fn domain(self) -> Option<&'a String> {
        match self {
            Self::Term(t) => t.domain.as_ref(),
            Self::Metric(m) => m.domain.as_ref(),
        }
    }
    /// Somebody had to define it: it is not a thing that is a table.
    fn is_defined(self) -> bool {
        match self {
            Self::Term(t) => t.tables.is_empty(),
            Self::Metric(_) => true,
        }
    }
    fn sources(self) -> HashSet<&'a str> {
        let evidence = match self {
            Self::Term(t) => &t.evidence,
            Self::Metric(m) => &m.evidence,
        };
        evidence.iter().map(|e| e.source.as_str()).collect()
    }
}

/// The choice of what belongs to one question.
struct Choice<'a> {
    index: &'a Index,
    o: &'a Ontology,
    write: Entries<'a>,
    domains: Vec<String>,
    asked: String,
    named: Vec<usize>,
    /// Measures whose calculation is already in the query of one that is named.
    implied: HashSet<String>,
    metrics: Vec<&'a Metric>,
    terms: Vec<&'a Term>,
    rules: Vec<&'a Rule>,
    always: Vec<&'a Rule>,
    seeds: Vec<String>,
    tables: Vec<String>,
}

impl<'a> Choice<'a> {
    fn new(query: &str, index: &'a Index) -> Self {
        let domains = index.domains(query);
        let mut write = Entries::new(&index.structure);
        write.home = Some(&domains).filter(|d| d.len() == 1).and_then(|d| d.first().cloned());
        let mut named = index.named_entries(query, Some(domains.as_slice()).filter(|d| !d.is_empty()));
        named.truncate(MAX_NAMED);
        let mut choice = Self {
            asked: index.asked(query),
            index,
            o: index.ontology.as_ref(),
            write,
            domains,
            named,
            implied: HashSet::new(),
            metrics: Vec::new(),
            terms: Vec::new(),
            rules: Vec::new(),
            always: Vec::new(),
            seeds: Vec::new(),
            tables: Vec::new(),
        };
        choice.support();
        choice.metrics = choice.pick_metrics();
        choice.terms = choice.pick_terms();
        choice.rules = choice.pick_rules();
        choice.always = choice.pick_always();
        choice.seeds = choice.pick_seeds();
        choice.tables = choice.pick_tables(query);
        choice
    }

    fn only(&self) -> Option<&[String]> {
        Some(self.domains.as_slice()).filter(|d| !d.is_empty())
    }

    fn best(&self, kind: Kind, limit: usize) -> Vec<String> {
        self.index.relevant(&self.asked, kind, limit, RELEVANT, self.only())
    }

    fn entry(&self, n: usize) -> Option<Named<'a>> {
        let e = &self.index.entries[n];
        Named::of(self.o, e.kind, &e.id)
    }

    fn ids(&self, kind: Kind) -> Vec<&'a str> {
        let entries = self.named.iter().map(|n| &self.index.entries[*n]);
        entries.filter(|e| e.kind == kind).map(|e| e.id.as_str()).collect()
    }

    /// What the question names and somebody had to define.
    fn defined(&self) -> Vec<(usize, Named<'a>)> {
        self.named.iter().filter_map(|n| Some((*n, self.entry(*n).filter(|e| e.is_defined())?))).collect()
    }

    /// What the named definitions rest on: "over-seated" needs "seats in use".
    fn support(&mut self) {
        let mut found: IndexSet<usize> = IndexSet::new();
        for (n, entry) in self.defined() {
            // A word that half of the measures contain points to none of them.
            let measures = self.index.measures_about.get(&n).map(Vec::as_slice).unwrap_or_default();
            if measures.len() <= FEW {
                found.extend(measures.iter().filter_map(|id| self.index.entry(Kind::Metric, id)));
            }
            let formula = if let Named::Metric(m) = entry { m.formula.as_deref().unwrap_or_default() } else { "" };
            let only: Option<Vec<String>> = entry.domain().map(|d| vec![d.clone()]);
            for other in self.index.named_entries(&format!("{} {formula}", entry.description()), only.as_deref()) {
                // A thing with a table is known by its table.
                let Some(support) = self.entry(other).filter(|s| s.is_defined()) else { continue };
                found.insert(other);
                if let (Named::Metric(m), Named::Metric(s)) = (entry, support)
                    && m.sql.is_some()
                {
                    self.implied.insert(s.id.clone());
                }
            }
        }
        let more: Vec<usize> = found.into_iter().filter(|n| !self.named.contains(n)).take(MAX_SUPPORT).collect();
        self.named.extend(more);
    }

    fn pick_metrics(&self) -> Vec<&'a Metric> {
        let named: Vec<String> = self.ids(Kind::Metric).into_iter().map(str::to_owned).collect();
        // A question that names its measure is not asking about others like it.
        let ids = if named.is_empty() { self.best(Kind::Metric, MAX_METRICS) } else { named };
        once(ids).iter().filter_map(|id| self.o.metric(id)).collect()
    }

    fn pick_terms(&self) -> Vec<&'a Term> {
        let named: Vec<&Term> = self.ids(Kind::Term).into_iter().filter_map(|id| self.o.term(id)).collect();
        let similar = self.best(Kind::Term, MAX_TERMS);
        // Next to what the question names, a concept that only looks like it is a distraction.
        let others = similar
            .iter()
            .filter_map(|id| self.o.term(id))
            .filter(|t| !named.iter().any(|n| n.id == t.id) && (!t.tables.is_empty() || named.is_empty()));
        named.iter().copied().chain(others).collect()
    }

    fn pick_rules(&self) -> Vec<&'a Rule> {
        // Rules about what the question names come first, although worded in another way: those written
        // next to the definition, and then the others.
        let mut ids: IndexSet<&str> = IndexSet::new();
        for (n, entry) in self.defined() {
            let home = entry.sources();
            let about = self.index.rules_about.get(&n).map(Vec::as_slice).unwrap_or_default();
            let mut about: Vec<&Rule> = about.iter().filter_map(|id| self.o.rule(id)).collect();
            about.sort_by_key(|r| !r.evidence.iter().any(|e| home.contains(e.source.as_str())));
            ids.extend(about.iter().take(MAX_LINKED).map(|r| r.id.as_str()));
        }
        let similar = self.best(Kind::Rule, MAX_RULES);
        let ids: IndexSet<&str> = ids.into_iter().chain(similar.iter().map(String::as_str)).collect();
        let mut rules: Vec<&Rule> = ids.into_iter().filter_map(|id| self.o.rule(id)).take(MAX_TOPICAL).collect();
        // A rule that was changed never travels without the one that changed it.
        for rule in rules.clone() {
            if let Some(newer) = rule.superseded_by.as_deref().and_then(|id| self.o.rule(id))
                && !rules.iter().any(|r| r.id == newer.id)
                && let Some(at) = rules.iter().position(|r| r.id == rule.id)
            {
                rules.insert(at, newer);
            }
        }
        rules.sort_by_key(|r| r.superseded_by.is_some());
        rules
    }

    /// Rules nobody thinks of asking for: what never counts, which date a figure uses.
    fn pick_always(&self) -> Vec<&'a Rule> {
        let mut places: Vec<Option<&str>> = if self.domains.is_empty() {
            let closest = [
                self.metrics.first().and_then(|m| m.domain.as_deref()),
                self.terms.first().and_then(|t| t.domain.as_deref()),
                self.rules.first().and_then(|r| r.domain.as_deref()),
            ];
            let closest: std::collections::BTreeSet<&str> = closest.into_iter().flatten().collect();
            closest.into_iter().map(Some).collect()
        } else {
            self.domains.iter().map(|d| Some(d.as_str())).collect()
        };
        places.push(None);
        let mut rules: Vec<&Rule> = places.iter().flat_map(|place| self.index.structure.always(*place)).collect();
        if rules.len() > MAX_ALWAYS {
            let ranked = self.index.relevant(&self.asked, Kind::Rule, self.o.rules.len(), 0.0, self.only());
            let order: HashMap<&str, usize> = ranked.iter().enumerate().map(|(n, id)| (id.as_str(), n)).collect();
            let near: HashSet<&str> = self.terms.iter().map(|t| t.id.as_str()).collect();
            rules.sort_by_key(|r| {
                let apart = !r.terms.iter().any(|t| near.contains(t.as_str()));
                (apart, order.get(r.id.as_str()).copied().unwrap_or(order.len()))
            });
            rules.truncate(MAX_ALWAYS);
        }
        rules
    }

    /// The tables a question is about, before following any join.
    fn pick_seeds(&self) -> Vec<String> {
        let (named_metrics, named_terms) = (self.ids(Kind::Metric), self.ids(Kind::Term));
        let of_metrics = self.metrics.iter().filter(|m| named_metrics.contains(&m.id.as_str())).flat_map(|m| &m.tables);
        let of_terms = self.terms.iter().filter(|t| named_terms.contains(&t.id.as_str())).flat_map(|t| &t.tables);
        let named = once(of_metrics.chain(of_terms).cloned());
        let mut similar: Vec<String> = Vec::new();
        if named.is_empty() {
            similar.extend(self.metrics.first().into_iter().flat_map(|m| m.tables.clone()));
        }
        similar.extend(self.terms.iter().flat_map(|t| &t.tables).filter(|t| !named.contains(t)).cloned());
        // A value can point to a table that no name points to, and so can a code in a definition.
        let mut texts = vec![self.asked.as_str()];
        texts.extend(self.defined().iter().filter(|(_, e)| matches!(e, Named::Term(_))).map(|(_, e)| e.description()));
        let values: Vec<String> =
            texts.iter().flat_map(|t| self.index.tables_holding(t, self.only()).into_iter().take(FEW)).collect();
        let room = MAX_SEEDS.saturating_sub(named.len());
        let all = named.into_iter().chain(once(similar).into_iter().take(room)).chain(values);
        once(all).into_iter().filter(|t| self.index.structure.table(t).is_some()).collect()
    }

    /// The seeds, what connects them, and then what they join, the nearest first.
    fn pick_tables(&self, query: &str) -> Vec<String> {
        let needed: Vec<String> = self
            .rules
            .iter()
            .chain(&self.always)
            .flat_map(|r| &r.terms)
            .filter_map(|id| self.o.term(id))
            .flat_map(|t| t.tables.clone())
            .collect();
        let mut start = self.seeds.clone();
        if start.is_empty() {
            start = once(needed.clone()).into_iter().take(MAX_SEEDS).collect();
        }
        if start.is_empty() {
            // Nothing points to a table: the ones whose own words fit best.
            let hits = self.index.search(query, &[Kind::Term], 20);
            let terms = hits.iter().filter_map(|h| self.o.term(&h.id)).filter(|t| !t.tables.is_empty());
            start = terms.take(2).flat_map(|t| t.tables.clone()).collect();
        }
        let chosen = self.write.connect(&start);
        let mut near = self.write.around(&chosen);
        // A definition or a rule can depend on a table the question never mentions.
        let mut said: HashSet<String> = HashSet::new();
        for text in
            self.defined().iter().map(|(_, e)| e.description()).chain(self.rules.iter().map(|r| r.statement.as_str()))
        {
            said.extend(tokenize(text));
        }
        near.sort_by_cached_key(|t| (!needed.contains(t), !tokenize(name_of(t)).iter().all(|w| said.contains(w))));
        chosen.into_iter().chain(near).take(MAX_TABLES.max(self.seeds.len())).collect()
    }
}

fn tables_title(schema: &str) -> String {
    if matches!(schema, "" | "public") {
        "TABLES (column -> table it joins)".into()
    } else {
        format!("TABLES in schema {schema}")
    }
}

/// The part of the ontology a question depends on, in at most `room` characters.
pub fn look_up(query: &str, index: &Index, room: usize) -> Found {
    let query = flat(query);
    let mut c = Choice::new(&query, index);
    let mut page = Page::new(room.clamp(*ROOM.start(), *ROOM.end()));
    for title in ["DEFINITIONS", "MEASURES", ALWAYS, "RULES"] {
        page.sections.push((title.to_owned(), Vec::new()));
    }
    let mut found = Found::default();
    let (named_terms, named_metrics) = (c.ids(Kind::Term), c.ids(Kind::Metric));

    // The order of writing is the order of importance: what comes last is the first to be cut.
    for term in c.terms.clone() {
        let optional = !named_terms.contains(&term.id.as_str());
        if (term.tables.is_empty() || !term.evidence.is_empty())
            && page.add("DEFINITIONS", c.write.term(term), optional)
        {
            found.terms.push(term.id.clone());
        }
    }
    for metric in c.metrics.clone() {
        // A query is long: only a measure that the question names comes with it.
        let brief = !named_metrics.contains(&metric.id.as_str()) || c.implied.contains(&metric.id);
        if page.add("MEASURES", c.write.metric(metric, brief), brief) {
            found.metrics.push(metric.id.clone());
        }
    }
    let is_always = |r: &Rule| c.always.iter().any(|a| a.id == r.id);
    let numbered: Vec<&Rule> = c.always.iter().chain(c.rules.iter().filter(|r| !is_always(r))).copied().collect();
    let numbers: HashMap<&str, usize> = numbered.iter().enumerate().map(|(n, r)| (r.id.as_str(), n + 1)).collect();
    for (n, rule) in numbered.iter().enumerate() {
        let title = if n < c.always.len() { ALWAYS } else { "RULES" };
        if page.add(title, c.write.rule(rule, &numbers), false) {
            found.rules.push(rule.id.clone());
        }
    }
    let explained: HashSet<&String> = c
        .metrics
        .iter()
        .filter(|m| named_metrics.contains(&m.id.as_str()) && m.sql.is_some())
        .flat_map(|m| &m.tables)
        .collect();
    for id in &c.tables {
        let Some(table) = index.structure.table(id) else { continue };
        let central = c.seeds.contains(id);
        // Around the tables in question, names and codes are enough to write a join. They are also enough
        // for the tables of a measure, whose query shows how to use them.
        let brief = !central || explained.contains(id);
        if page.add(&tables_title(&table.schema), c.write.table(table, brief), !central) {
            found.tables.push(id.clone());
        }
    }
    for join in c.write.composite_joins(&found.tables) {
        page.add("JOINS", join, false);
    }
    for id in &found.tables {
        if let Some(owner) = index.structure.owner(id).filter(|t| !found.terms.contains(&t.id)) {
            found.terms.push(owner.id.clone());
        }
    }
    let on_page: HashSet<String> = tokenize(&page.text()).into_iter().collect();
    let asked: HashSet<String> = tokenize(&query).into_iter().collect();
    for passage in c.best(Kind::Passage, MAX_PASSAGES).iter().filter_map(|id| index.passage(id)) {
        let said: HashSet<String> = tokenize(&passage.text).into_iter().collect();
        // The text itself is for what the ontology does not already say.
        let covered = said.intersection(&on_page).count() as f64 >= COVERED * said.len() as f64;
        if covered || asked.intersection(&said).all(|w| on_page.contains(w)) {
            continue;
        }
        let mut place = c.write.cited(None, [&passage.source]);
        if let Some(page) = passage.page {
            place += &format!(", p. {page}");
        }
        if page.add("FROM THE DOCUMENTS", format!("- {} [{place}]", flat(&passage.text)), true) {
            found.passages.push(passage.id.clone());
        }
    }

    found.unknown = index.unknown(&query);
    found.truncated = page.truncated;
    let body = Some(page.text()).filter(|t| !t.is_empty()).unwrap_or("Nothing in the ontology matches.".into());
    let legend = c.write.legend(&body);
    let parts = [opening(&c, &found.unknown), body, legend];
    found.text = parts.into_iter().filter(|p| !p.is_empty()).collect::<Vec<_>>().join("\n\n");
    found
}

/// What is defined, where, and what is not known at all.
fn opening(c: &Choice<'_>, unknown: &[String]) -> String {
    let called = |id: &str| c.o.domains.iter().find(|d| d.id == id).map_or(id, |d| d.name.as_str()).to_owned();
    let names: Vec<Named<'_>> = c.named.iter().filter_map(|n| c.entry(*n)).collect();
    let mut lines = Vec::new();
    if let Some(home) = &c.write.home {
        lines.push(format!("About {}, unless another name is given.", called(home)));
    }
    if names.is_empty() {
        lines.push("The question names no term or measure defined here. Closest matches:".into());
    } else {
        lines.push(format!("Defined here: {}.", once(names.iter().map(|n| n.name())).join(", ")));
    }
    let places = once(names.iter().filter_map(|n| n.domain()));
    if c.domains.is_empty() && places.len() > 1 {
        let parts: Vec<String> = places.iter().map(|id| called(id)).collect();
        lines.push(format!("These parts of the organization define them separately: {}. Name one.", parts.join(", ")));
    }
    if !unknown.is_empty() {
        lines.push(format!("Found nowhere in the ontology, documents or data: {}.", unknown.join(", ")));
    }
    lines.join("\n")
}

const WHOLE: &str =
    "This is the whole ontology: every definition, measure, rule and table. What is not here is not defined.";
const MAP: &str = "This ontology is too large to read at once. Look up each question with its own words.";

/// The ontology at a glance.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Overview {
    pub text: String,
    /// The text holds everything. Otherwise it is a map to look things up with.
    pub complete: bool,
}

/// The whole ontology if it fits in `room` characters, or a map of it.
pub fn overview(index: &Index, room: usize) -> Overview {
    let room = room.clamp(*ROOM.start(), *ROOM.end());
    let mut page = Page::new(room - WHOLE.len());
    let mut write = Entries::new(&index.structure);
    if everything(&mut page, &mut write) {
        let text = page.text();
        let parts = [WHOLE.to_owned(), text.clone(), write.legend(&text)];
        let text = parts.into_iter().filter(|p| !p.is_empty()).collect::<Vec<_>>().join("\n\n");
        return Overview { text, complete: true };
    }
    let mut page = Page::new(room - MAP.len());
    map(&mut page, &index.structure);
    Overview { text: format!("{MAP}\n\n{}", page.text()), complete: false }
}

/// Terms that say more than the table they stand for.
fn concepts(o: &Ontology) -> impl Iterator<Item = &Term> {
    o.terms.iter().filter(|t| t.tables.is_empty() || !t.evidence.is_empty())
}

fn everything(page: &mut Page, write: &mut Entries<'_>) -> bool {
    let o = write.structure.ontology.clone();
    // An older rule can still hold for what the newer one does not mention.
    let mut rules: Vec<&Rule> = o.rules.iter().collect();
    rules.sort_by_key(|r| if r.superseded_by.is_some() { 2 } else { u8::from(!r.always) });
    let numbers: HashMap<&str, usize> = rules.iter().enumerate().map(|(n, r)| (r.id.as_str(), n + 1)).collect();
    let mut metrics: Vec<&Metric> = o.metrics.iter().collect();
    metrics.sort_by_key(|m| m.origin != Origin::Document);
    let tables: Vec<String> = o.catalog.tables.iter().map(|t| t.id.clone()).collect();

    concepts(&o).all(|t| page.add("DEFINITIONS", write.term(t), false))
        && metrics.iter().all(|m| page.add("MEASURES", write.metric(m, m.origin != Origin::Document), false))
        && rules
            .iter()
            .all(|r| page.add(if r.always { "ALWAYS APPLIES" } else { "RULES" }, write.rule(r, &numbers), false))
        && o.catalog.tables.iter().all(|t| page.add(&tables_title(&t.schema), write.table(t, false), false))
        && write.composite_joins(&tables).into_iter().all(|j| page.add("JOINS", j, false))
}

fn map(page: &mut Page, structure: &Structure) {
    let o = structure.ontology.as_ref();
    page.add(
        "SIZE",
        format!(
            "{} terms, {} measures, {} rules, {} tables.",
            o.terms.len(),
            o.metrics.len(),
            o.rules.len(),
            o.catalog.tables.len()
        ),
        false,
    );
    for d in &o.domains {
        let names = if d.aliases.is_empty() { String::new() } else { format!(" (also: {})", d.aliases.join(", ")) };
        let schemas =
            if d.schemas.is_empty() { String::new() } else { format!(" Database schema: {}.", d.schemas.join(", ")) };
        let line = format!("- {}{names}.{schemas}", d.name);
        page.add("PARTS WITH THEIR OWN VOCABULARY: name the one you ask about", line, false);
    }
    for rule in structure.always(None) {
        page.add("ALWAYS APPLIES", format!("- {}", rule.statement), true);
    }
    let official: Vec<_> = o
        .metrics
        .iter()
        .filter(|m| m.origin == Origin::Document)
        .map(|m| (m.domain.as_deref(), m.name.as_str()))
        .collect();
    let terms: Vec<_> = concepts(o).map(|t| (t.domain.as_deref(), t.name.as_str())).collect();
    for (title, entries) in [("OFFICIAL MEASURES", official), ("TERMS DEFINED", terms)] {
        // Names only, one line for each part of the organization.
        for place in std::iter::once(None).chain(o.domains.iter().map(Some)) {
            let names: Vec<&str> =
                entries.iter().filter(|(d, _)| *d == place.map(|p| p.id.as_str())).map(|(_, n)| *n).collect();
            if !names.is_empty() {
                let label = place.map(|p| format!("{}: ", p.name)).unwrap_or_default();
                page.add(title, format!("- {label}{}", names.join(", ")), true);
            }
        }
    }
}
