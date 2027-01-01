//! An ontology for agents, through the Model Context Protocol. Nothing here changes anything.

use std::io;

use anchor_engine::source::Database;
use anchor_engine::{Error, Index, Locale, Result, Writer, ask, look_up, overview};
use serde_json::{Map, Value, json};
use tokio::io::{AsyncBufReadExt as _, AsyncRead, AsyncWrite, AsyncWriteExt as _, BufReader};

/// Versions of the protocol whose messages are the ones used here.
const PROTOCOLS: [&str; 3] = ["2025-06-18", "2025-03-26", "2024-11-05"];
const WHOLE: usize = 30_000;
const BUDGET: u64 = 8000;
const ROWS: usize = 50;

const INSTRUCTIONS: &str = "\
Anchor is this organization's shared ontology: what its terms mean, how its measures are computed, which tables hold \
them, how they join and which rules apply, each with its source. Every agent of the organization reads the same one.

1. Call get_overview once, before anything else. A small ontology comes whole: then you know everything and need no \
other look-up. A large one comes as a map.
2. With a map, call get_context for each question, in its own words. Name the part of the organization it is about. \
One call per question is usually enough.

How to use what you read:
- Measures marked [official] come from the organization's documents: use their SQL and add only the period or grouping \
you were asked for. Measures marked [suggested] are not official.
- What is listed under ALWAYS APPLIES holds for every figure, also when nobody mentions it. Any other exclusion holds \
only for what it is stated for.
- Where a newer rule changed an older one, the older still holds for what the newer does not mention.
- Definitions outrank what a table or column name seems to say.
- When nothing defines a term, say that it is not defined here. Do not make up a definition.";

pub struct Server {
    pub index: Index,
    pub database: Option<Database>,
    /// Without a model there is no `ask_question`.
    pub writer: Option<Writer>,
}

impl Server {
    /// One message on each line, in both directions, until the agent leaves.
    pub async fn run(&self, input: impl AsyncRead + Unpin, mut output: impl AsyncWrite + Unpin) -> io::Result<()> {
        let mut lines = BufReader::new(input).lines();
        while let Some(line) = lines.next_line().await? {
            if line.trim().is_empty() {
                continue;
            }
            let reply = match serde_json::from_str::<Value>(&line) {
                Ok(Value::Array(batch)) => {
                    let mut replies = Vec::new();
                    for message in &batch {
                        replies.extend(self.reply(message).await);
                    }
                    (!replies.is_empty()).then_some(Value::Array(replies))
                }
                Ok(message) => self.reply(&message).await,
                Err(_) => Some(failure(&Value::Null, -32700, "Not valid JSON")),
            };
            if let Some(reply) = reply {
                output.write_all(format!("{reply}\n").as_bytes()).await?;
                output.flush().await?;
            }
        }
        Ok(())
    }

    /// The reply to a message. Notifications get none.
    async fn reply(&self, message: &Value) -> Option<Value> {
        let id = message.get("id").filter(|id| !id.is_null())?;
        let Some(method) = message["method"].as_str() else {
            return message.get("result").or(message.get("error")).is_none().then(|| failure(id, -32600, "No method"));
        };
        let params = &message["params"];
        let result = match method {
            "initialize" => {
                let asked = params["protocolVersion"].as_str().unwrap_or_default();
                let version = PROTOCOLS.iter().find(|p| **p == asked).unwrap_or(&PROTOCOLS[0]);
                json!({
                    "protocolVersion": version,
                    "capabilities": { "tools": {} },
                    "serverInfo": {
                        "name": "anchor", "title": format!("Anchor: {}", self.index.ontology.name),
                        "version": env!("CARGO_PKG_VERSION"),
                    },
                    "instructions": INSTRUCTIONS,
                })
            }
            "ping" => json!({}),
            "tools/list" => json!({ "tools": self.tools() }),
            "tools/call" => {
                let name = params["name"].as_str().unwrap_or_default();
                let Some(done) = self.call(name, &params["arguments"]).await else {
                    return Some(failure(id, -32602, &format!("There is no tool called {name}")));
                };
                // What went wrong is for the agent to read, as the protocol wants.
                let (text, failed) = match done {
                    Ok(text) => (text, false),
                    Err(e) => (e.message(Locale::En), true),
                };
                json!({ "content": [{ "type": "text", "text": text }], "isError": failed })
            }
            _ => return Some(failure(id, -32601, &format!("{method} is not available"))),
        };
        Some(json!({ "jsonrpc": "2.0", "id": id, "result": result }))
    }

    fn tools(&self) -> Vec<Value> {
        let question = json!({ "type": "string", "description": "In plain words" });
        let mut tools = vec![
            tool(
                "get_overview",
                "Start here, once. The whole ontology of this organization if it is small: definitions, measures with \
                 SQL, rules and tables. If it is large, a map of it: the parts there are, the official measures and the \
                 terms defined.",
                json!({}),
                &[],
            ),
            tool(
                "get_context",
                "Everything this organization knows that matters for one question: definitions, measures with SQL, \
                 rules in force, tables and document passages. Not needed when get_overview returned the whole ontology.",
                json!({
                    "question": question,
                    "budget": {
                        "type": "integer", "minimum": 1000, "maximum": 60_000,
                        "description": "Characters, 8000 if missing. Raise it only if the reply says that something was left out."
                    }
                }),
                &["question"],
            ),
        ];
        if self.writer.is_some() {
            tools.push(tool(
                "ask_question",
                "Let Anchor answer a question itself: it writes and runs one read-only query, and returns the answer \
                 with the query and the rows it rests on.",
                json!({ "question": question }),
                &["question"],
            ));
        }
        tools
    }

    async fn call(&self, name: &str, arguments: &Value) -> Option<Result<String>> {
        let question = || {
            let text = arguments["question"].as_str().map(str::trim).filter(|t| !t.is_empty());
            text.ok_or_else(|| Error::Invalid("`question` is missing".into()))
        };
        Some(match name {
            "get_overview" => Ok(overview(&self.index, WHOLE).text),
            "get_context" => question().map(|question| {
                let budget = arguments["budget"].as_u64().unwrap_or(BUDGET).clamp(1000, 60_000);
                let found = look_up(question, &self.index, usize::try_from(budget).unwrap_or(8000));
                let more = "\n\n(Something was left out: ask more precisely or raise budget.)";
                found.text + if found.truncated { more } else { "" }
            }),
            "ask_question" => match (question(), &self.writer) {
                (Ok(question), Some(writer)) => self.ask(question, writer).await,
                (Err(e), _) => Err(e),
                (_, None) => return None,
            },
            _ => return None,
        })
    }

    async fn ask(&self, question: &str, writer: &Writer) -> Result<String> {
        let answer = ask(question, &self.index, writer.model.as_ref(), self.database.as_ref(), None, &|_| ()).await?;
        let mut text = answer.text;
        if let Some(sql) = answer.sql {
            let rows = answer.rows;
            let shown: Vec<Value> = rows
                .rows
                .iter()
                .take(ROWS)
                .map(|row| rows.columns.iter().cloned().zip(row.iter().cloned()).collect::<Map<_, _>>().into())
                .collect();
            let more = if rows.truncated || rows.rows.len() > ROWS { "\n(There are more rows.)" } else { "" };
            text += &format!("\n\nSQL:\n{sql}\n\nROWS:\n{}{more}", Value::Array(shown));
        }
        Ok(text)
    }
}

fn tool(name: &str, description: &str, properties: Value, required: &[&str]) -> Value {
    json!({
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object", "properties": properties, "required": required, "additionalProperties": false
        },
        "annotations": { "readOnlyHint": true, "destructiveHint": false, "openWorldHint": false },
    })
}

fn failure(id: &Value, code: i32, message: &str) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "error": { "code": code, "message": message } })
}
