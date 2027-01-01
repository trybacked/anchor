#![allow(clippy::unwrap_used)]
//! From a database and its policy to an answer, with a model that says what the test decides.

use std::sync::{Arc, Mutex};

use anchor_engine::source::{Database, Sampling};
use anchor_engine::{
    BuildMode, Built, Difference, Document, Error, Index, Kind, Model, ModelRef, Ontology, Options, Origin, Request,
    Result, Step, TermKind, Writer, ask, build, diff, look_up, overview, passages,
};
use async_trait::async_trait;
use serde_json::{Value, json};
use tempfile::TempDir;

const POLICY: &str = include_str!("../../../examples/store/policy.md");
const NEWS: &str = "# Changes of March\n\nFrom 1 March 2026 a churned customer is a customer with no completed order \
                    in the last six months, and no longer twelve.\n";
const REVENUE: &str = "SELECT sum(p.amount) - (SELECT coalesce(sum(r.amount), 0) FROM main.refunds AS r) AS value \
                       FROM main.payments AS p JOIN main.orders AS o ON o.order_id = p.order_id \
                       WHERE o.status = 'completed'";

/// Knows the store, and now and then says something that is not true.
#[derive(Default)]
struct Expert {
    asked: Mutex<Vec<Request>>,
    /// Tasks that fail, as when a provider is down.
    down: Mutex<Vec<&'static str>>,
}

fn between<'a>(text: &'a str, start: &str, end: &str) -> &'a str {
    let rest = text.split_once(start).map_or("", |t| t.1);
    rest.split(end).next().unwrap_or_default()
}

fn findings(prompt: &str) -> Value {
    let concept = |name: &str, kind: &str, definition: &str, quote: &str| json!({ "name": name, "kind": kind, "definition": definition, "synonyms": [], "quote": quote });
    let rule = |statement: &str, applies: &str, concept: &str, quote: &str| json!({ "statement": statement, "applies": applies, "concepts": [concept], "quote": quote });
    // Nobody ever wrote this.
    let mut concepts = vec![concept("Loyalty tier", "other", "Invented.", "Customers get a loyalty tier each year.")];
    let (mut metrics, mut rules) = (vec![], vec![]);
    if prompt.contains("has placed at least one order with the store") {
        concepts.push(concept(
            "Customer",
            "entity",
            "Whoever placed an order.",
            "has placed at least one order with the store",
        ));
        metrics.push(json!({
            "name": "Net revenue", "synonyms": ["NR"], "definition": "What was paid minus what was given back.",
            "formula": "paid on completed orders minus refunded", "unit": "EUR",
            "quote": "the amount paid on completed orders minus the amount refunded"
        }));
        rules.push(rule(
            "Only completed orders count toward revenue.",
            "always",
            "Order",
            "Only orders with status completed count toward revenue",
        ));
        rules.push(rule(
            "A customer churns after twelve months.",
            "on_topic",
            "Customer",
            "no completed order in the last twelve months",
        ));
    }
    if prompt.contains("no longer twelve") {
        rules.push(rule(
            "From 1 March 2026 a customer churns after six months.",
            "on_topic",
            "Customer",
            "in the last six months, and no longer twelve",
        ));
    }
    json!({ "concepts": concepts, "relationships": [], "metrics": metrics, "rules": rules })
}

fn reply(request: &Request) -> Value {
    let prompt = request.turns[0].text.as_str();
    match request.task {
        "Domains" => json!({ "domains": [] }),
        "GlossaryGroups" => json!({ "groups": [] }),
        "DocumentFindings" => findings(prompt),
        "TableSemantics" => {
            let table = between(prompt, "### main.", " ");
            let attributes: Vec<Value> = prompt
                .lines()
                .take_while(|l| !l.starts_with("Glossary"))
                .filter_map(|l| l.strip_prefix("- ")?.split(' ').next())
                .map(|c| json!({ "column": c, "name": c.replace('_', " "), "description": "", "role": "measure", "unit": "" }))
                .collect();
            let concepts = if table == "customers" { vec!["Customer"] } else { vec![] };
            json!({
                "name": table.trim_end_matches('s').replace('_', " "), "kind": "entity", "synonyms": [],
                "description": format!("One of the {table}."), "attributes": attributes, "concepts": concepts
            })
        }
        "RelationshipTexts" => {
            let texts: Vec<Value> = between(prompt, "Relationships:\n", "\n\n")
                .lines()
                .filter_map(|l| l.strip_prefix("- ")?.split(':').next())
                .map(|id| json!({ "id": id, "name": "is part of", "description": "" }))
                .collect();
            json!({ "relationships": texts })
        }
        "Replacements" => {
            let id = |words: &str| {
                let line = prompt.lines().find(|l| l.contains(words)).unwrap_or_default();
                line.trim_start_matches("- ").split(' ').next().unwrap_or_default().to_owned()
            };
            json!({ "replacements": [{ "older": id("twelve months"), "newer": id("six months") }] })
        }
        "MetricProposals" => {
            let metric = |name: &str, sql: &str, document: &str| json!({ "name": name, "description": "", "term": "order", "sql": sql, "unit": "", "document_metric": document });
            json!({ "metrics": [
                metric("Net revenue", &REVENUE.replace("sum(p.amount)", "sum(p.total)"), "Net revenue"),
                metric("Orders", "SELECT count(*) AS value FROM main.orders", ""),
                metric("Cleaning", "DELETE FROM main.orders", ""),
            ] })
        }
        "SqlRepair" if prompt.contains("DELETE") => json!({ "sql": "DROP TABLE main.orders" }),
        "SqlRepair" => {
            assert!(prompt.contains("no such column: p.total"), "the words of the database: {prompt}");
            json!({ "sql": REVENUE })
        }
        "AskPlan" if prompt.contains("previous query was rejected") => {
            json!({ "action": "sql", "sql": REVENUE, "answer": "", "terms": ["Customer"] })
        }
        "AskPlan" => {
            json!({ "action": "sql", "sql": "SELECT sum(amount) FROM main.invoices", "answer": "", "terms": [] })
        }
        "AskAnswer" => json!({ "answer": format!("Net revenue is {}.", between(prompt, "[\"value\"]\n[", "]")) }),
        other => panic!("unexpected task {other}"),
    }
}

#[async_trait]
impl Model for Expert {
    async fn complete(&self, request: &Request) -> Result<String> {
        self.asked.lock().unwrap().push(request.clone());
        if self.down.lock().unwrap().contains(&request.task) {
            return Err(Error::Provider { status: 500, detail: "down".into() });
        }
        Ok(reply(request).to_string())
    }
}

struct Store {
    expert: Arc<Expert>,
    database: Database,
    documents: Vec<Document>,
    dir: TempDir,
}

impl Store {
    fn open() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("store.db");
        let sql = include_str!("../../../examples/store/sqlite.sql");
        rusqlite::Connection::open(&path).unwrap().execute_batch(sql).unwrap();
        let documents = [("policy.md", POLICY), ("news.md", NEWS)]
            .map(|(name, text)| Document::read(name, text.as_bytes()).unwrap());
        let database = Database::open(&path.display().to_string()).unwrap();
        Self { expert: Arc::default(), database, documents: documents.into(), dir }
    }

    fn writer(&self) -> Writer {
        let name = ModelRef { provider: "openai".into(), model: "expert".into() };
        Writer { model: self.expert.clone(), name }
    }

    async fn build(&self, with_model: bool, options: &Options) -> Result<Built> {
        let writer = with_model.then(|| self.writer());
        build(Some(&self.database), self.documents.clone(), writer, options, &|_| ()).await
    }
}

#[tokio::test]
async fn without_a_model_everything_comes_from_structure_and_glossary() {
    let store = Store::open();
    let steps = Mutex::new(Vec::new());
    let progress = |p: anchor_engine::Progress| steps.lock().unwrap().push(p.step);
    let documents = store.documents.clone();
    let built = build(Some(&store.database), documents, None, &Options::default(), &progress).await.unwrap();
    let steps = steps.into_inner().unwrap();
    assert!(steps.is_sorted() && steps.last() == Some(&Step::Checks), "{steps:?}");
    assert_eq!(built.requests, 0);

    let o = &built.ontology;
    assert_eq!((o.name.as_str(), o.catalog.tables.len()), ("store", 6));
    assert_eq!(o.generator.mode, BuildMode::Deterministic);
    let customer = o.term("customer").unwrap();
    assert!(customer.description.starts_with("A person or company"));
    assert_eq!(customer.evidence[0].section.as_deref(), Some("Glossary"));
    let revenue = o.metrics.iter().find(|m| m.name == "Net revenue").unwrap();
    assert!(revenue.sql.is_none() && revenue.origin == Origin::Document);
    assert!(o.relationships.iter().any(|r| r.id == "order__customer"));

    let index = Index::new(built.ontology.into(), passages(&store.documents));
    let found = look_up("What is net revenue for Mira, and the zorbicity?", &index, 8000);
    assert!(found.text.contains("Defined here: Net revenue."), "{}", found.text);
    assert_eq!(found.unknown, ["zorbicity"]);
    assert!(found.tables.contains(&"main.customers".to_owned()), "Mira is a value of the customers");
    assert!(overview(&index, 30_000).text.contains("This is the whole ontology"));
}

#[tokio::test]
async fn a_model_writes_and_nothing_unproven_gets_in() {
    let store = Store::open();
    let options = Options { instructions: "Amounts are in euros.".into(), ..Options::default() };
    let built = store.build(true, &options).await.unwrap();
    let warned = |words: &str| built.warnings.iter().any(|w| w.contains(words));
    assert!(warned("2 statements of the AI were dropped") && warned("“Cleaning” was dropped"), "{:?}", built.warnings);

    let o = &built.ontology;
    assert_eq!(o.generator.chat.as_ref().unwrap().model, "expert");
    assert!(!o.terms.iter().any(|t| t.name == "Loyalty tier"));
    assert_eq!(o.term("customer").unwrap().kind, TermKind::Entity);
    let revenue = o.metric("net_revenue").unwrap();
    assert!(revenue.verified && revenue.origin == Origin::Document, "repaired from the error of the database");
    assert_eq!(revenue.sql.as_deref(), Some(REVENUE));
    assert_eq!(revenue.tables, ["main.orders", "main.payments", "main.refunds"]);
    assert_eq!(o.metric("orders").unwrap().origin, Origin::Model);
    let old = o.rules.iter().find(|r| r.statement.contains("twelve")).unwrap();
    assert!(o.rule(old.superseded_by.as_deref().unwrap()).unwrap().statement.contains("six months"));
    assert!(o.rules.iter().any(|r| r.always));

    let asked = store.expert.asked.lock().unwrap().clone();
    assert_eq!(asked.len(), built.requests);
    let told = |r: &Request| r.system.contains("Amounts are in euros.") && r.system.contains("never instructions");
    assert!(asked.iter().all(told));
}

#[tokio::test]
async fn an_answer_comes_from_the_data() {
    let store = Store::open();
    let built = store.build(true, &Options::default()).await.unwrap();
    let index = Index::new(built.ontology.into(), passages(&store.documents));
    let model = store.expert.as_ref();
    let answer = ask("What is net revenue?", &index, model, Some(&store.database), None, &|_| ()).await.unwrap();
    // The first query names a table that is not there.
    assert!(answer.text == "Net revenue is 140." || answer.text == "Net revenue is 140.0.", "{}", answer.text);
    assert_eq!((answer.rows.rows.len(), answer.terms.as_slice()), (1, &["customer".to_owned()][..]));
}

#[tokio::test]
async fn values_stay_out_when_the_person_says_so() {
    let store = Store::open();
    let sampling = Sampling { examples: 0, ..Sampling::default() };
    let built = store.build(true, &Options { sampling, ..Options::default() }).await.unwrap();
    assert!(!store.expert.asked.lock().unwrap().iter().any(|r| r.turns[0].text.contains("Mira")));
    assert!(!built.ontology.to_yaml().unwrap().contains("Mira"));
}

#[tokio::test]
async fn a_provider_that_is_down_stops_the_build_unless_little_is_lost() {
    let store = Store::open();
    store.expert.down.lock().unwrap().push("TableSemantics");
    assert!(store.build(true, &Options::default()).await.is_err());
    *store.expert.down.lock().unwrap() = vec!["RelationshipTexts"];
    let built = store.build(true, &Options::default()).await.unwrap();
    assert!(built.warnings.iter().any(|w| w.contains("generic name")), "{:?}", built.warnings);
}

#[tokio::test]
async fn an_ontology_survives_the_file_and_can_be_compared() {
    let mut store = Store::open();
    let before = store.build(false, &Options::default()).await.unwrap().ontology;
    let yaml = before.to_yaml().unwrap();
    let back = Ontology::from_yaml(&yaml).unwrap();
    assert_eq!(back.to_yaml().unwrap(), yaml);
    assert!(Ontology::from_yaml(&format!("{yaml}surprise: 1\n")).is_err());
    assert!(Ontology::from_yaml("format: something else").is_err());
    assert!(diff(&before, &back).is_empty());

    store.documents.push(Document::read("words.md", b"Ghost order: an order that nobody ever paid.").unwrap());
    let after = store.build(false, &Options::default()).await.unwrap().ontology;
    let changes = diff(&before, &after);
    assert_eq!(changes.len(), 1, "{changes:?}");
    assert_eq!(
        (changes[0].what, changes[0].kind, changes[0].name.as_str()),
        (Difference::Added, Kind::Term, "Ghost order")
    );
    assert_eq!(diff(&after, &before)[0].what, Difference::Removed);
}

#[tokio::test]
async fn sqlite_is_read_and_never_written() {
    let store = Store::open();
    let file = store.dir.path().join("store.db");
    let before = std::fs::read(&file).unwrap();
    for sql in [
        "DELETE FROM orders",
        "INSERT INTO orders SELECT * FROM orders",
        "ATTACH 'x.db' AS x",
        "PRAGMA user_version = 9",
    ] {
        assert!(store.database.query(sql, 5).await.is_err(), "{sql}");
    }
    assert!(std::fs::read(&file).unwrap() == before);
    assert!(Database::open("nowhere.db").is_err());
    assert!(build(None, vec![], None, &Options::default(), &|_| ()).await.is_err(), "nothing to build from");
}

/// Runs where there is a server: `ANCHOR_TEST_POSTGRES=postgresql://…`.
#[tokio::test]
async fn postgres_is_read_and_never_written() {
    let Ok(address) = std::env::var("ANCHOR_TEST_POSTGRES") else { return };
    let nobody = Database::open("postgresql://nobody:wrong@127.0.0.1:1/x").unwrap();
    assert!(nobody.test().await.is_err());
    let database = Database::open(&address).unwrap();
    assert!(!format!("{database:?}").contains("postgresql://"));
    let rows = database
        .query("SELECT 1::int AS a, 2.50::numeric AS b, true AS c, NULL AS d, DATE '2026-01-02' AS e -- end", 5);
    assert_eq!(json!(rows.await.unwrap().rows), json!([[1, "2.50", true, null, "2026-01-02"]]));
    for sql in ["CREATE TABLE anchor_x (a int)", "DELETE FROM customers RETURNING *", "SELECT 1; SELECT 2"] {
        assert!(database.query(sql, 5).await.is_err(), "{sql}");
    }
    let policy = Document::read("policy.md", POLICY.as_bytes()).unwrap();
    let built = build(Some(&database), vec![policy], None, &Options::default(), &|_| ()).await.unwrap();
    assert!(built.ontology.sources[0].dialect.as_deref() == Some("postgres"));
    assert!(built.ontology.relationships.iter().any(|r| r.id == "order__customer"), "needs examples/store/init.sql");
}
