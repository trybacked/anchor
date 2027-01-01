#![allow(clippy::unwrap_used)]
//! The real program, against a local server that answers like OpenAI. No test uses the network.

use std::path::Path;

use assert_cmd::Command;
use predicates::prelude::*;
use predicates::str::contains;
use serde_json::{Value, json};
use tempfile::TempDir;
use wiremock::matchers::{header, method, path};
use wiremock::{Mock, MockServer, Request, ResponseTemplate};

const REVENUE: &str = "SELECT sum(p.amount) - (SELECT sum(r.amount) FROM main.refunds AS r) AS value \
                       FROM main.payments AS p JOIN main.orders AS o ON o.order_id = p.order_id \
                       WHERE o.status = 'completed'";

/// The program in a folder, with nothing of the environment of who runs the tests.
fn anchor(folder: &Path) -> Command {
    let mut command = Command::cargo_bin("anchor").unwrap();
    command.current_dir(folder);
    for (name, _) in std::env::vars() {
        if name.starts_with("ANCHOR_") || name.ends_with("_API_KEY") || name == "DATABASE_URL" {
            command.env_remove(name);
        }
    }
    command
}

/// A folder with the example and, when asked, its ontology made without a model.
fn store(built: bool) -> TempDir {
    let dir = tempfile::tempdir().unwrap();
    anchor(dir.path()).arg("example").assert().success();
    if built {
        let build = ["build", "--database", "store/store.db", "--documents", "store", "--structure-only"];
        anchor(dir.path()).args(build).assert().success().stdout(contains("6 tables"));
    }
    dir
}

fn output(command: &mut Command) -> Value {
    serde_json::from_slice(&command.assert().success().get_output().stdout).unwrap()
}

fn answer(request: &Request) -> ResponseTemplate {
    let body: Value = serde_json::from_slice(&request.body).unwrap();
    let reply = match body["response_format"]["json_schema"]["name"].as_str().unwrap() {
        "Domains" => json!({ "domains": [] }),
        "GlossaryGroups" => json!({ "groups": [] }),
        "DocumentFindings" => json!({ "concepts": [], "relationships": [], "metrics": [], "rules": [] }),
        "TableSemantics" => json!({
            "name": "Thing", "kind": "entity", "description": "Something.", "synonyms": [], "attributes": [], "concepts": []
        }),
        "RelationshipTexts" => json!({ "relationships": [] }),
        "Replacements" => json!({ "replacements": [] }),
        "MetricProposals" => json!({ "metrics": [{
            "name": "Net revenue", "description": "", "term": "", "sql": REVENUE, "unit": "EUR",
            "document_metric": "Net revenue"
        }] }),
        "AskPlan" => json!({ "action": "sql", "sql": REVENUE, "answer": "", "terms": ["Order"] }),
        "AskAnswer" => json!({ "answer": "Net revenue is 140 euros." }),
        other => panic!("unexpected task {other}"),
    };
    let choice = json!({ "message": { "content": reply.to_string() } });
    ResponseTemplate::new(200).set_body_json(json!({ "choices": [choice] }))
}

/// Something that answers like OpenAI to one key only.
async fn provider() -> MockServer {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path("/chat/completions"))
        .and(header("authorization", "Bearer secret"))
        .respond_with(answer)
        .mount(&server)
        .await;
    Mock::given(method("GET"))
        .and(path("/models"))
        .and(header("authorization", "Bearer secret"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({ "data": [{ "id": "gpt-5.2" }] })))
        .mount(&server)
        .await;
    Mock::given(wiremock::matchers::any())
        .respond_with(ResponseTemplate::new(401))
        .with_priority(9)
        .mount(&server)
        .await;
    server
}

fn with_model<'a>(command: &'a mut Command, server: &MockServer, key: &str) -> &'a mut Command {
    command
        .env("ANCHOR_LLM_PROVIDER", "openai")
        .env("ANCHOR_LLM_BASE_URL", server.uri())
        .env("ANCHOR_LLM_MODEL", "gpt-5.2")
        .env("ANCHOR_LLM_API_KEY", key)
}

#[test]
fn an_ontology_without_a_model() {
    let dir = store(true);
    let at = || anchor(dir.path());
    let yaml = std::fs::read_to_string(dir.path().join("ontology.yaml")).unwrap();
    assert!(yaml.starts_with("format: anchor.ontology/v1\n"));

    let seen = output(at().args(["inspect", "ontology.yaml", "--json"]));
    assert_eq!((&seen["valid"], &seen["tables"], &seen["relationships"]), (&json!(true), &json!(6), &json!(6)));
    at().args(["inspect", "ontology.yaml"]).assert().success().stdout(contains("Net revenue"));

    let found = output(at().args(["search", "ontology.yaml", "revenue", "--json"]));
    assert_eq!(found[0]["id"], "net_revenue");
    at().args(["context", "ontology.yaml", "What is net revenue?", "--documents", "store"])
        .assert()
        .success()
        .stdout(contains("minus the amount refunded").and(contains("policy.md")));
    at().args(["parse", "store/policy.md"]).assert().success().stdout(contains("Revenue policy"));
    at().args(["diff", "ontology.yaml", "ontology.yaml"]).assert().success().stdout(contains("the same"));
}

#[test]
fn mistakes_say_what_to_do_and_have_their_own_codes() {
    let dir = store(true);
    let at = || anchor(dir.path());
    at().args(["build", "--database", "store/store.db"]).assert().code(1).stderr(contains("--force"));
    at().arg("example").assert().code(1).stderr(contains("already there"));
    at().args(["ask", "ontology.yaml", "Net revenue?"]).assert().code(3).stderr(contains("--model"));
    at().args(["ask", "ontology.yaml", "x", "--model", "gpt-5.2"]).assert().code(3).stderr(contains("OPENAI_API_KEY"));
    at().args(["inspect", "nowhere.yaml"]).assert().code(4).stderr(contains("nowhere.yaml"));
    at().args(["build", "--out", "new.yaml"]).assert().code(1).stderr(contains("Add a database or a document"));
    at().args(["build", "--out", "new.yaml", "--database", "postgresql://me:secret@host/db"])
        .assert()
        .code(1)
        .stderr(contains("DATABASE_URL"));
    at().arg("nonsense").assert().code(2);

    std::fs::write(dir.path().join("other.md"), "Another document, with words of its own.").unwrap();
    at().args(["context", "ontology.yaml", "x", "--documents", "other.md"])
        .assert()
        .code(1)
        .stderr(contains("build it again"));
    let error = at().args(["inspect", "nowhere.yaml", "--json"]).assert().code(4).get_output().stdout.clone();
    assert!(serde_json::from_slice::<Value>(&error).unwrap()["error"].is_string());
}

#[tokio::test(flavor = "multi_thread")]
async fn from_the_files_to_an_answer() {
    let server = provider().await;
    let dir = store(false);
    let at = || anchor(dir.path());
    let build = ["build", "--database", "store/store.db", "--documents", "store/policy.md", "--json"];
    let built = output(with_model(at().args(build), &server, "secret"));
    assert_eq!((&built["mode"], &built["tables"]), (&json!("llm"), &json!(6)));

    let ask = ["ask", "ontology.yaml", "What is net revenue?", "--database", "store/store.db", "--json"];
    let answer = output(with_model(at().args(ask), &server, "secret"));
    assert_eq!(answer["answer"], "Net revenue is 140 euros.");
    assert_eq!(answer["rows"][0][0].as_f64(), Some(140.0));
    let yaml = std::fs::read_to_string(dir.path().join("ontology.yaml")).unwrap();
    assert!(yaml.contains("verified: true") && !yaml.contains("secret"));

    with_model(at().arg("models"), &server, "secret").assert().success().stdout("gpt-5.2\n");
    with_model(at().arg("models"), &server, "wrong").assert().code(1).stderr(contains("refused the key"));
}

/// One message on each line, and the replies by their number.
fn talk(command: &mut Command, messages: &[Value]) -> Vec<Value> {
    let lines: String = messages.iter().map(|m| format!("{m}\n")).collect();
    let output = command.write_stdin(lines).assert().success().get_output().stdout.clone();
    String::from_utf8(output).unwrap().lines().map(|l| serde_json::from_str(l).unwrap()).collect()
}

fn call(id: u32, method: &str, params: Value) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "method": method, "params": params })
}

#[tokio::test(flavor = "multi_thread")]
async fn agents_read_it_through_mcp() {
    let server = provider().await;
    let dir = store(true);
    let question = json!({ "question": "What is net revenue?" });
    let messages = [
        call(1, "initialize", json!({ "protocolVersion": "2025-03-26" })),
        json!({ "jsonrpc": "2.0", "method": "notifications/initialized" }),
        call(2, "tools/list", json!({})),
        call(3, "tools/call", json!({ "name": "get_overview" })),
        call(4, "tools/call", json!({ "name": "get_context", "arguments": question })),
        call(5, "tools/call", json!({ "name": "ask_question", "arguments": question })),
        call(6, "tools/call", json!({ "name": "get_context", "arguments": {} })),
        call(7, "resources/list", json!({})),
    ];
    let serve = ["mcp", "ontology.yaml", "--database", "store/store.db"];
    let replies = talk(with_model(anchor(dir.path()).args(serve), &server, "secret"), &messages);
    assert_eq!(replies.len(), 7, "a notification has no reply");
    assert_eq!(replies[0]["result"]["protocolVersion"], "2025-03-26");
    assert_eq!(replies[1]["result"]["tools"].as_array().unwrap().len(), 3);
    let text = |n: usize| replies[n]["result"]["content"][0]["text"].as_str().unwrap();
    assert!(text(2).contains("This is the whole ontology"));
    assert!(text(3).contains("[official"));
    assert!(text(4).contains("140 euros") && text(4).contains("SQL:"));
    assert_eq!(replies[5]["result"]["isError"], true);
    assert_eq!(replies[6]["error"]["code"], -32601);

    // Without a model an agent can still read everything, and is not offered what cannot be done.
    let replies = talk(anchor(dir.path()).args(["mcp", "ontology.yaml"]), &messages[..6]);
    assert_eq!(replies[1]["result"]["tools"].as_array().unwrap().len(), 2);
    assert_eq!(replies[4]["error"]["code"], -32602);
}
