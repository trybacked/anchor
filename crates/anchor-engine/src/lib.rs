//! The Anchor engine: what the data of an organization means.
//!
//! It reads a database and the documents that explain it, and builds an ontology: terms, relationships,
//! metrics and rules, each with the words that prove it. Agents and people then all start from the same
//! definitions.
//!
//! ```no_run
//! # async fn run() -> anchor_engine::Result<()> {
//! use anchor_engine::{Access, Document, Index, Options, ask, build, passages, source::Database};
//!
//! let database = Database::open("store.db")?;
//! let documents = vec![Document::open("policy.pdf".as_ref())?];
//! let writer = Access::from_env(&std::env::vars().collect(), None, Some("claude-…"))?.model("claude-…")?;
//!
//! let built = build(Some(&database), documents.clone(), Some(writer.clone()), &Options::default(), &|_| ()).await?;
//! std::fs::write("ontology.yaml", built.ontology.to_yaml()?)?;
//!
//! let index = Index::new(built.ontology.into(), passages(&documents));
//! let answer = ask("What is net revenue?", &index, writer.model.as_ref(), Some(&database), None, &|_| ()).await?;
//! println!("{}", answer.text);
//! # Ok(()) }
//! ```

mod ask;
mod build;
mod diff;
mod documents;
mod error;
mod llm;
mod locale;
mod naming;
mod ontology;
mod prompts;
mod render;
mod search;
pub mod source;
mod yaml;

pub use ask::{Answer, Asking, ask};
pub use build::{Built, Options, Progress, Step, Writer, build};
pub use diff::{Changed, Difference, diff};
pub use documents::{Document, EXTENSIONS, Passage, Section, passages};
pub use error::{Error, Kind as ErrorKind, Result};
pub use llm::{Access, Model, Provider, Request, Speaker, Turn};
pub use locale::Locale;
pub use naming::match_key;
pub use ontology::*;
pub use search::{Found, Hit, Index, Kind, Overview, look_up, overview};
