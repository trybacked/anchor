use std::path::PathBuf;

use anchor_engine::Provider;
use clap::{Args, Parser, Subcommand};

/// Builds an ontology from a database and its documents, and gives it to people and agents.
///
/// Secrets are read from the environment and never accepted as arguments: DATABASE_URL for PostgreSQL,
/// OPENAI_API_KEY, ANTHROPIC_API_KEY or ANCHOR_LLM_API_KEY for the model.
#[derive(Debug, Parser)]
#[command(name = "anchor", version)]
pub struct Cli {
    /// Results as JSON on the standard output
    #[arg(long, global = true)]
    pub json: bool,
    #[command(subcommand)]
    pub command: Command,
}

#[derive(Debug, Subcommand)]
pub enum Command {
    /// Build an ontology from a database, documents or both
    Build(Build),
    /// Check an ontology and say what is in it
    Inspect { ontology: PathBuf },
    /// Find terms, measures and rules
    Search {
        ontology: PathBuf,
        query: String,
        #[arg(long, default_value_t = 10)]
        limit: usize,
    },
    /// What the ontology knows about a question, as an agent receives it
    Context {
        ontology: PathBuf,
        question: String,
        #[command(flatten)]
        documents: Documents,
        /// How long the text can be, in characters
        #[arg(long, default_value_t = 8000)]
        budget: usize,
    },
    /// Answer a question, from the data when there is a database
    Ask {
        ontology: PathBuf,
        question: String,
        #[command(flatten)]
        database: DatabaseFile,
        #[command(flatten)]
        documents: Documents,
        #[command(flatten)]
        model: ModelChoice,
        /// Language of the answer, in English. Without it, the one of the question
        #[arg(long)]
        language: Option<String>,
    },
    /// What changed between two ontologies
    Diff { older: PathBuf, newer: PathBuf },
    /// The text of a document, as Anchor reads it
    Parse { file: PathBuf },
    /// The models your key can use. Also checks the key
    Models {
        #[arg(long, value_parser = provider)]
        provider: Option<Provider>,
    },
    /// Serve an ontology to agents, on the standard streams
    Mcp {
        ontology: PathBuf,
        #[command(flatten)]
        database: DatabaseFile,
        #[command(flatten)]
        documents: Documents,
        #[command(flatten)]
        model: ModelChoice,
    },
    /// Write a made-up store, with its database and its policy, to try everything
    Example {
        #[arg(default_value = "store")]
        folder: PathBuf,
    },
}

#[derive(Debug, Args)]
pub struct Build {
    #[command(flatten)]
    pub database: DatabaseFile,
    #[command(flatten)]
    pub documents: Documents,
    #[command(flatten)]
    pub model: ModelChoice,
    /// Use no model, even if one is configured: nothing leaves the computer
    #[arg(long)]
    pub structure_only: bool,
    #[arg(long, default_value = "ontology.yaml")]
    pub out: PathBuf,
    /// Write over a file that is already there
    #[arg(long)]
    pub force: bool,
    #[arg(long, default_value = "")]
    pub name: String,
    /// Something the files do not say: the trade, the currency, a habit
    #[arg(long, default_value = "")]
    pub instructions: String,
    /// Language of names and definitions, in English: Italian. Without it, the one of the files
    #[arg(long)]
    pub language: Option<String>,
    /// Keep data values out of the prompts and of the ontology
    #[arg(long)]
    pub no_samples: bool,
}

#[derive(Debug, Args)]
pub struct DatabaseFile {
    /// A SQLite file. For PostgreSQL set DATABASE_URL
    #[arg(long, value_name = "FILE")]
    pub database: Option<String>,
    /// Accept a PostgreSQL server whose certificate nobody vouches for, as inside a company network
    #[arg(long)]
    pub any_certificate: bool,
}

#[derive(Debug, Args)]
pub struct Documents {
    /// Files or folders
    #[arg(long, num_args = 1.., value_name = "PATH")]
    pub documents: Vec<PathBuf>,
}

#[derive(Debug, Args)]
pub struct ModelChoice {
    /// Identifier of the model. Wins over ANCHOR_LLM_MODEL
    #[arg(long)]
    pub model: Option<String>,
    /// openai, anthropic or openai-compatible. Understood from the model when possible
    #[arg(long, value_parser = provider)]
    pub provider: Option<Provider>,
}

fn provider(name: &str) -> Result<Provider, String> {
    Provider::from_name(name).ok_or_else(|| format!("use one of {}", Provider::ALL.map(Provider::as_str).join(", ")))
}
