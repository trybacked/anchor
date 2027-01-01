use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anchor_engine::source::{Database, Postgres, Sampling};
use anchor_engine::{
    Access, Difference, Document, EXTENSIONS, Error, ErrorKind, Index, Kind, Ontology, Options, Origin, Provider,
    Result, Writer, ask, build, diff, look_up, passages,
};
use serde_json::{Value, json};

use crate::args::{self, Command};
use crate::mcp;
use crate::ui::{BOLD, DIM, GREEN, RED, Ui, YELLOW, paint};

const POLICY: &str = include_str!("../../../examples/store/policy.md");
const STORE: &str = include_str!("../../../examples/store/sqlite.sql");

pub async fn run(command: Command, ui: &Ui) -> Result<()> {
    match command {
        Command::Build(args) => make(args, ui).await,
        Command::Inspect { ontology } => inspect(&ontology, ui),
        Command::Search { ontology, query, limit } => search(&ontology, &query, limit, ui),
        Command::Context { ontology, question, documents, budget } => {
            context(&ontology, &question, &documents.documents, budget, ui)
        }
        Command::Ask { ontology, question, database, documents, model, language } => {
            let index = index(&ontology, &documents.documents)?;
            let writer = writer(&model)?.ok_or(Error::MissingModel)?;
            let database = database_of(&database)?;
            let answer =
                ask(&question, &index, writer.model.as_ref(), database.as_ref(), language.as_deref(), &|_| ()).await?;
            let value = json!({
                "answer": answer.text, "terms": answer.terms, "sql": answer.sql,
                "columns": answer.rows.columns, "rows": answer.rows.rows, "truncated": answer.rows.truncated,
            });
            ui.result(&value, || {
                anstream::println!("{}", answer.text);
                if let Some(sql) = &answer.sql {
                    anstream::println!("\n{}", paint(DIM, sql));
                }
                if answer.rows.rows.len() > 1 {
                    anstream::println!("\n{}", table(&answer.rows.columns, &answer.rows.rows));
                }
            })
        }
        Command::Diff { older, newer } => compare(&older, &newer, ui),
        Command::Parse { file } => parse(&file, ui),
        Command::Models { provider } => models(provider, ui).await,
        Command::Mcp { ontology, database, documents, model } => {
            let server = mcp::Server {
                index: index(&ontology, &documents.documents)?,
                database: database_of(&database)?,
                writer: writer(&model)?,
            };
            Ok(server.run(tokio::io::stdin(), tokio::io::stdout()).await?)
        }
        Command::Example { folder } => example(&folder, ui),
    }
}

// --- What commands start from --------------------------------------------------------------------------

fn environment() -> HashMap<String, String> {
    std::env::vars().collect()
}

/// The model to use, if one was named. Without a name there is none: nothing is sent by surprise.
fn writer(choice: &args::ModelChoice) -> Result<Option<Writer>> {
    let env = environment();
    let named = choice.model.clone().or_else(|| env.get("ANCHOR_LLM_MODEL").cloned());
    let Some(model) = named.filter(|m| !m.trim().is_empty()) else { return Ok(None) };
    Access::from_env(&env, choice.provider, Some(&model))?.model(model.trim()).map(Some)
}

fn database_of(file: &args::DatabaseFile) -> Result<Option<Database>> {
    if let Some(address) = &file.database {
        if address.contains("://") && !address.starts_with("sqlite:///") {
            return Err(Error::Invalid(
                "An address can hold a password, and arguments can be read by others: set DATABASE_URL.".into(),
            ));
        }
        return Database::open(address).map(Some);
    }
    let env = environment();
    let Some(address) = env.get("DATABASE_URL").filter(|a| !a.trim().is_empty()) else { return Ok(None) };
    if file.any_certificate { Postgres::new(address, true).map(Database::Postgres) } else { Database::open(address) }
        .map(Some)
}

/// Every document in these files and folders, in order of path. What starts with a dot is left alone.
fn documents(paths: &[PathBuf]) -> Result<Vec<Document>> {
    fn walk(folder: &Path, found: &mut Vec<PathBuf>) -> Result<()> {
        for entry in std::fs::read_dir(folder)? {
            let path = entry?.path();
            let readable = || {
                let extension = path.extension().unwrap_or_default().to_string_lossy().to_lowercase();
                EXTENSIONS.contains(&extension.as_str())
            };
            if path.file_name().is_some_and(|name| name.to_string_lossy().starts_with('.')) {
                continue;
            }
            if path.is_dir() {
                walk(&path, found)?;
            } else if readable() {
                found.push(path);
            }
        }
        Ok(())
    }
    let mut files = Vec::new();
    for path in paths {
        if path.is_dir() {
            let mut found = Vec::new();
            walk(path, &mut found)?;
            found.sort();
            files.extend(found);
        } else if path.is_file() {
            files.push(path.clone());
        } else {
            return Err(Error::said(
                ErrorKind::NotFound,
                format!("Non c'è nessun file in {}", path.display()),
                format!("There is no file in {}", path.display()),
            ));
        }
    }
    files.iter().map(|f| Document::open(f)).collect()
}

fn load(path: &Path) -> Result<Ontology> {
    let text = std::fs::read_to_string(path).map_err(|e| {
        Error::said(
            ErrorKind::NotFound,
            format!("Non riesco a leggere {}: {e}", path.display()),
            format!("{} cannot be read: {e}", path.display()),
        )
    })?;
    Ontology::from_yaml(&text)
}

/// An ontology ready to be searched, also in the documents it came from when they are at hand.
fn index(path: &Path, files: &[PathBuf]) -> Result<Index> {
    let ontology = load(path)?;
    let mut known = Vec::new();
    for mut document in documents(files)? {
        // The same bytes are the same document, whatever it is called now.
        let source = ontology.sources.iter().find(|s| s.sha256.as_ref() == Some(&document.sha256));
        let source = source.ok_or_else(|| {
            Error::said(
                ErrorKind::Invalid,
                format!("L'ontologia non viene da {}: costruiscila di nuovo.", document.name),
                format!("The ontology was not made from {}: build it again.", document.name),
            )
        })?;
        document.id.clone_from(&source.id);
        known.push(document);
    }
    Ok(Index::new(Arc::new(ontology), passages(&known)))
}

// --- Commands --------------------------------------------------------------------------------------------

async fn make(args: args::Build, ui: &Ui) -> Result<()> {
    if args.out.exists() && !args.force {
        return Err(Error::Invalid(format!("{} is already there. Add --force to write over it.", args.out.display())));
    }
    let writer = if args.structure_only { None } else { writer(&args.model)? };
    if writer.is_none() && !args.structure_only {
        ui.warn("No model is named: only the structure and plain definitions are used. Choose one with --model.");
    }
    let database = database_of(&args.database)?;
    let sampling = if args.no_samples { Sampling { examples: 0, ..Sampling::default() } } else { Sampling::default() };
    let options = Options {
        name: args.name,
        instructions: args.instructions,
        language: args.language,
        sampling,
        ..Options::default()
    };
    let files = documents(&args.documents.documents)?;
    let built = build(database.as_ref(), files, writer, &options, &|p| ui.progress(p)).await?;
    let yaml = built.ontology.to_yaml()?;
    std::fs::write(&args.out, &yaml)?;
    for warning in &built.warnings {
        ui.warn(warning);
    }
    let o = &built.ontology;
    let value = json!({
        "output": args.out, "digest": Ontology::digest(&yaml), "mode": o.generator.mode, "requests": built.requests,
        "tables": o.catalog.tables.len(), "terms": o.terms.len(), "relationships": o.relationships.len(),
        "metrics": o.metrics.len(), "rules": o.rules.len(), "warnings": built.warnings,
    });
    ui.result(&value, || {
        anstream::println!(
            "{} {}: {} terms, {} measures, {} rules, {} tables",
            paint(GREEN, "✔"),
            paint(BOLD, args.out.display()),
            o.terms.len(),
            o.metrics.len(),
            o.rules.len(),
            o.catalog.tables.len()
        );
    })
}

fn inspect(path: &Path, ui: &Ui) -> Result<()> {
    let o = load(path)?;
    o.check()?;
    let value = json!({
        "format": o.format, "name": o.name, "generated_at": o.generated_at, "generator": o.generator,
        "sources": o.sources.iter().map(|s| &s.name).collect::<Vec<_>>(),
        "domains": o.domains.iter().map(|d| &d.name).collect::<Vec<_>>(),
        "tables": o.catalog.tables.len(), "foreign_keys": o.catalog.foreign_keys.len(),
        "terms": o.terms.iter().map(|t| json!({ "id": t.id, "name": t.name })).collect::<Vec<_>>(),
        "relationships": o.relationships.len(),
        "metrics": o.metrics.iter().map(|m| json!({ "id": m.id, "name": m.name, "verified": m.verified })).collect::<Vec<_>>(),
        "rules": o.rules.len(), "valid": true,
    });
    ui.result(&value, || {
        anstream::println!("{}  {}\n", paint(BOLD, &o.name), paint(DIM, &o.generated_at));
        for t in &o.terms {
            anstream::println!("  {}  {}", t.name, paint(DIM, &t.description));
        }
        if !o.metrics.is_empty() {
            anstream::println!("\n{}", paint(BOLD, "Measures"));
        }
        for m in &o.metrics {
            let official = if m.origin == Origin::Document { "official" } else { "suggested" };
            let tried = if m.verified { ", query tried" } else { "" };
            anstream::println!("  {}  {}", m.name, paint(DIM, format!("{official}{tried}")));
        }
        if !o.rules.is_empty() {
            anstream::println!("\n{}", paint(BOLD, "Rules"));
        }
        for r in &o.rules {
            let gone =
                if r.superseded_by.is_some() { paint(YELLOW, "  (changed by a newer one)") } else { String::new() };
            anstream::println!("  {}{gone}", r.statement);
        }
        anstream::println!(
            "\n{} {} tables, {} relationships",
            paint(GREEN, "✔"),
            o.catalog.tables.len(),
            o.relationships.len()
        );
    })
}

fn search(path: &Path, query: &str, limit: usize, ui: &Ui) -> Result<()> {
    let index = index(path, &[])?;
    let o = &index.ontology;
    let found: Vec<Value> = index
        .search(query, &[Kind::Term, Kind::Metric, Kind::Rule], limit)
        .into_iter()
        .map(|hit| {
            let name = match hit.kind {
                Kind::Term => o.term(&hit.id).map(|t| t.name.as_str()),
                Kind::Metric => o.metric(&hit.id).map(|m| m.name.as_str()),
                Kind::Rule => o.rule(&hit.id).map(|r| r.statement.as_str()),
                Kind::Passage => None,
            };
            json!({ "kind": hit.kind, "id": hit.id, "name": name, "score": (hit.score * 10_000.0).round() / 10_000.0 })
        })
        .collect();
    ui.result(&found, || {
        if found.is_empty() {
            ui.note("Nothing with these words.");
        }
        for hit in &found {
            let text = |key: &str| hit[key].as_str().unwrap_or_default().to_owned();
            anstream::println!("{:<7} {}  {}", paint(DIM, text("kind")), text("name"), paint(DIM, text("id")));
        }
    })
}

fn context(path: &Path, question: &str, files: &[PathBuf], budget: usize, ui: &Ui) -> Result<()> {
    let found = look_up(question, &index(path, files)?, budget);
    let value = json!({
        "text": found.text, "terms": found.terms, "metrics": found.metrics, "rules": found.rules,
        "tables": found.tables, "unknown": found.unknown, "truncated": found.truncated,
    });
    ui.result(&value, || anstream::println!("{}", found.text))
}

fn compare(older: &Path, newer: &Path, ui: &Ui) -> Result<()> {
    let changes = diff(&load(older)?, &load(newer)?);
    ui.result(&changes, || {
        if changes.is_empty() {
            anstream::println!("They say the same.");
        }
        for c in &changes {
            let (style, mark) = match c.what {
                Difference::Added => (GREEN, "+"),
                Difference::Changed => (YELLOW, "~"),
                Difference::Removed => (RED, "-"),
            };
            let kind = match c.kind {
                Kind::Term => "term",
                Kind::Metric => "measure",
                Kind::Rule => "rule",
                Kind::Passage => "text",
            };
            anstream::println!("{} {}  {}", paint(style, mark), c.name, paint(DIM, kind));
        }
    })
}

fn parse(file: &Path, ui: &Ui) -> Result<()> {
    let document = Document::open(file)?;
    let sections: Vec<Value> =
        document.sections.iter().map(|s| json!({ "title": s.title, "page": s.page, "text": s.text })).collect();
    let value = json!({
        "name": document.name, "media_type": document.media_type, "pages": document.pages,
        "truncated": document.truncated, "sections": sections,
    });
    ui.result(&value, || {
        for s in &document.sections {
            if let Some(page) = s.page {
                anstream::println!("{}", paint(DIM, format!("— page {page}")));
            }
            anstream::println!("{}\n", s.text.trim());
        }
    })
}

async fn models(provider: Option<Provider>, ui: &Ui) -> Result<()> {
    let found = Access::from_env(&environment(), provider, None)?.models().await?;
    ui.result(&found, || found.iter().for_each(|id| anstream::println!("{id}")))
}

fn example(folder: &Path, ui: &Ui) -> Result<()> {
    let (database, policy) = (folder.join("store.db"), folder.join("policy.md"));
    if let Some(there) = [&database, &policy].into_iter().find(|p| p.exists()) {
        return Err(Error::Invalid(format!("{} is already there.", there.display())));
    }
    std::fs::create_dir_all(folder)?;
    rusqlite::Connection::open(&database)?.execute_batch(STORE)?;
    std::fs::write(&policy, POLICY)?;
    ui.result(&json!({ "database": database, "documents": [policy] }), || {
        anstream::println!("{} {}", paint(GREEN, "✔"), folder.display());
        anstream::println!("\nNow:\n  anchor build --database {} --documents {}", database.display(), policy.display());
    })
}

/// Columns in line, for a terminal.
fn table(columns: &[String], rows: &[Vec<Value>]) -> String {
    const MOST: usize = 50;
    let cell = |v: &Value| match v {
        Value::Null => "–".to_owned(),
        Value::String(s) => s.replace('\n', " "),
        other => other.to_string(),
    };
    let mut lines: Vec<Vec<String>> = vec![columns.to_vec()];
    lines.extend(rows.iter().take(MOST).map(|r| r.iter().map(cell).collect()));
    let width = |n: usize| lines.iter().filter_map(|l| l.get(n)).map(|c| c.chars().count()).max().unwrap_or(0);
    let widths: Vec<usize> = (0..columns.len()).map(width).collect();
    let mut out: Vec<String> = lines
        .iter()
        .map(|line| {
            let cells = line.iter().zip(&widths).map(|(c, w)| format!("{c:<w$}"));
            cells.collect::<Vec<_>>().join("  ").trim_end().to_owned()
        })
        .collect();
    if rows.len() > MOST {
        out.push(format!("({} more rows)", rows.len() - MOST));
    }
    out.join("\n")
}
