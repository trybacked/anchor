//! An answer from the ontology, with the data when there is a database.
//!
//! The way is short and every step is checked. What the question is about is looked up; a model answers
//! from the definitions or writes one query; the query passes the gate and runs with a limit; a query that
//! is refused goes back with the reason; and the model says the answer from the rows that came back.

use std::collections::HashMap;

use crate::error::{Error, Kind, Result};
use crate::llm::{Model, Turn, generate};
use serde::{Deserialize, Serialize};

use crate::naming::match_key;
use crate::prompts::{self, Action, AskAnswer, AskPlan};
use crate::render::{Only, describe};
use crate::search::{Index, look_up, once};
use crate::source::gate::admit;
use crate::source::{Database, Rows};

/// Below this, the whole ontology fits in one request and choosing would only lose something.
const WHOLE: usize = 25;
const ROOM: usize = 16_000;
const MAX_ROWS: usize = 200;
const SHOWN_ROWS: usize = 50;
const SHOWN_CHARS: usize = 8000;
const REPAIRS: usize = 2;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Asking {
    Searching,
    Planning,
    Querying,
    Answering,
}

#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
pub struct Answer {
    pub text: String,
    pub sql: Option<String>,
    pub rows: Rows,
    /// The terms it rests on.
    pub terms: Vec<String>,
}

fn knowledge(question: &str, index: &Index) -> String {
    let found = look_up(question, index, ROOM);
    if index.ontology.terms.len() > WHOLE {
        return found.text;
    }
    let quoted: Vec<String> =
        found.passages.iter().filter_map(|id| index.passage(id)).map(|p| format!("> {}", p.text)).collect();
    let all = describe(&index.ontology, &Only::default());
    if quoted.is_empty() { all } else { format!("{all}\n\n## From the documents\n\n{}", quoted.join("\n\n")) }
}

fn result_text(rows: &Rows) -> String {
    let mut lines = vec![serde_json::Value::from(rows.columns.clone()).to_string()];
    let mut size = lines[0].chars().count();
    for row in rows.rows.iter().take(SHOWN_ROWS) {
        let line = serde_json::Value::from(row.clone()).to_string();
        size += line.chars().count();
        if size > SHOWN_CHARS {
            break;
        }
        lines.push(line);
    }
    let shown = lines.len() - 1;
    if shown < rows.rows.len() || rows.truncated {
        lines.push(format!("(Showing {shown} rows; the full result has more.)"));
    }
    lines.join("\n")
}

/// `language` is the one of the answer, in English: `Italian`. Without it, the one of the question.
pub async fn ask(
    question: &str,
    index: &Index,
    model: &dyn Model,
    database: Option<&Database>,
    language: Option<&str>,
    progress: &dyn Fn(Asking),
) -> Result<Answer> {
    let o = index.ontology.as_ref();
    progress(Asking::Searching);
    let context = knowledge(question, index);
    // Models name a term by its identifier or by its name.
    let ids: HashMap<String, &String> =
        o.terms.iter().flat_map(|t| [(match_key(&t.name), &t.id), (match_key(&t.id), &t.id)]).collect();
    let database = database.filter(|_| !o.catalog.tables.is_empty());
    let task = match database {
        Some(db) => prompts::ASK_PLAN.replace("{dialect}", db.dialect()).replace("{max_rows}", &MAX_ROWS.to_string()),
        None => prompts::ASK_PLAN_NO_DATA.to_owned(),
    };
    let language = Some(language.unwrap_or("the language of the question"));
    let system = prompts::system(&task, language, "");
    let base = format!("{context}\n\nQuestion: {question}");
    let mut prompt = base.clone();

    for _ in 0..=REPAIRS {
        progress(Asking::Planning);
        let plan: AskPlan = generate(model, "AskPlan", system.clone(), vec![Turn::person(prompt)]).await?;
        let cited = once(plan.terms.iter().filter_map(|t| ids.get(&match_key(t)).map(|id| (*id).clone())));
        if plan.action == Action::Answer && !plan.answer.trim().is_empty() {
            return Ok(Answer { text: plan.answer.trim().to_owned(), terms: cited, ..Answer::default() });
        }
        let Some(db) = database.filter(|_| plan.action == Action::Sql) else {
            let what = if database.is_none() {
                "No database is connected: set action to answer and write the answer."
            } else {
                "Write the answer text, or write a query."
            };
            prompt = format!("{base}\n\nYour previous reply was not usable. {what}");
            continue;
        };
        progress(Asking::Querying);
        let run = match admit(&plan.sql, db.dialect(), &o.catalog) {
            Ok(admitted) => db.query(&admitted.sql, MAX_ROWS).await.map(|rows| (admitted, rows)),
            Err(refusal) => Err(refusal),
        };
        let (admitted, rows) = match run {
            Ok(found) => found,
            Err(refusal) => {
                prompt = format!(
                    "{base}\n\nYour previous query was rejected.\nQuery:\n{}\nProblem: {}\nWrite a corrected query, or \
                     answer without data if the ontology cannot support this question.",
                    plan.sql, refusal.0
                );
                continue;
            }
        };
        progress(Asking::Answering);
        let prompt = format!(
            "Question: {question}\n\nQuery:\n{}\n\nResult (first row is the column names):\n{}",
            admitted.sql,
            result_text(&rows)
        );
        let system = prompts::system(prompts::ASK_ANSWER, language, "");
        let last: AskAnswer = generate(model, "AskAnswer", system, vec![Turn::person(prompt)]).await?;
        let owners = admitted.tables.iter().filter_map(|t| o.owner(t)).map(|t| t.id.clone());
        let terms = if cited.is_empty() { once(owners) } else { cited };
        return Ok(Answer { text: last.answer.trim().to_owned(), sql: Some(admitted.sql), rows, terms });
    }
    Err(Error::said(
        Kind::Provider,
        "Non sono riuscito a rispondere con una query valida. Prova a dirlo in un altro modo.",
        "The question could not be answered with a valid query. Try saying it in another way.",
    ))
}
