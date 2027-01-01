//! `anchor`: results on the standard output, everything else on the standard error.

mod args;
mod commands;
mod mcp;
mod ui;

use anchor_engine::{Error, ErrorKind, Locale};
use clap::Parser as _;

use crate::ui::{RED, Ui, paint};

fn main() {
    let cli = args::Cli::parse();
    let ui = Ui { json: cli.json };
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build();
    let done = runtime.map_err(Error::from).and_then(|r| r.block_on(commands::run(cli.command, &ui)));
    if let Err(error) = done {
        let message = match error {
            Error::MissingModel => "No model is named: use --model or ANCHOR_LLM_MODEL.".to_owned(),
            Error::MissingKey => "No key: set OPENAI_API_KEY, ANTHROPIC_API_KEY or ANCHOR_LLM_API_KEY.".to_owned(),
            _ => error.message(Locale::En),
        };
        if ui.json {
            println!("{}", serde_json::json!({ "error": message }));
        } else {
            anstream::eprintln!("{} {message}", paint(RED, "✘"));
        }
        std::process::exit(code(&error));
    }
}

/// 2 is for wrong arguments, as clap does.
fn code(error: &Error) -> i32 {
    match error.kind() {
        ErrorKind::Invalid | ErrorKind::Provider | ErrorKind::Internal => 1,
        ErrorKind::Setup => 3,
        ErrorKind::NotFound => 4,
    }
}
