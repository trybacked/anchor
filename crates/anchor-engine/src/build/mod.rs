//! Databases and documents in, one ontology that holds together out.

mod context;
mod domains;
mod knowledge;
mod metrics;
mod reconcile;
mod schema;
mod semantics;

use std::collections::{HashMap, HashSet};
use std::sync::Arc;

use crate::error::{Error, Kind, Result};
use crate::llm::Model;

pub use context::{Options, Progress, Step};

use crate::documents::Document;
use crate::naming::unique;
use crate::ontology::{BuildMode, Catalog, FORMAT, Generator, ModelRef, Ontology, SourceInfo, SourceKind};
use crate::source::Database;
use context::Context;

/// What a build gives.
#[derive(Debug, Clone)]
pub struct Built {
    pub ontology: Ontology,
    /// What was left out or could not be done, in the language of the person.
    pub warnings: Vec<String>,
    /// Requests made to the model.
    pub requests: usize,
}

/// The model that writes, and what it is called.
#[derive(Clone)]
pub struct Writer {
    pub model: Arc<dyn Model>,
    pub name: ModelRef,
}

/// Builds an ontology from a database, documents or both.
///
/// With a model, definitions are written, documents are read in full and metrics become queries. Without,
/// everything comes from the structure and from plain definitions, and nothing leaves the computer.
pub async fn build(
    database: Option<&Database>,
    mut documents: Vec<Document>,
    writer: Option<Writer>,
    options: &Options,
    progress: &dyn Fn(Progress),
) -> Result<Built> {
    if database.is_none() && documents.is_empty() {
        return Err(Error::said(
            Kind::Invalid,
            "Aggiungi prima un database o un documento.",
            "Add a database or a document first.",
        ));
    }
    let name = writer.as_ref().map(|w| w.name.clone());
    let ctx = Context::new(options, writer.map(|w| w.model), progress);

    ctx.at(Step::Catalog, 0, 1);
    let mut catalog = Catalog::default();
    if let Some(database) = database {
        catalog = database.catalog(options.sampling).await?;
        if catalog.tables.is_empty() {
            return Err(Error::said(
                Kind::Invalid,
                "In questo database non c'è nessuna tabella leggibile.",
                "This database has no table that can be read.",
            ));
        }
        let inferred = schema::inferred_keys(&ctx, database, &catalog).await;
        catalog.foreign_keys.extend(inferred);
        // One order, so that the same structure gives the same ontology everywhere.
        catalog.tables.sort_by(|a, b| a.id.cmp(&b.id));
        catalog.foreign_keys.sort_by(|a, b| a.id.cmp(&b.id));
    }
    ctx.at(Step::Catalog, 1, 1);

    let mut ids = HashSet::new();
    for document in &mut documents {
        document.id = unique(&document.id, &mut ids);
        if document.truncated {
            ctx.warn(
                &format!("{} è molto lungo: ne ho letto solo la prima parte.", document.name),
                &format!("{} is very long: only its first part was read.", document.name),
            );
        }
    }
    ctx.at(Step::Documents, documents.len(), documents.len());

    let domains = domains::find(&ctx, &catalog, &documents).await?;
    let mut knowledge = knowledge::extract(&ctx, &documents, &domains).await?;
    let (table_terms, linked) = semantics::table_terms(&ctx, &catalog, &knowledge, &domains).await?;
    let links = schema::relationships(&catalog, &table_terms, ctx.plain_words());
    let mut terms: Vec<_> = table_terms.into_values().collect();
    let mut taken = terms.iter().map(|t| t.id.clone()).collect();
    terms.extend(semantics::concept_terms(&mut knowledge, &linked, &mut taken));
    let (relationships, leftover) =
        semantics::describe_relationships(&ctx, links, &terms, &catalog, &knowledge).await?;
    let mut rules = semantics::rules(&knowledge, &terms, leftover);
    let names: HashMap<&str, &str> = documents.iter().map(|d| (d.id.as_str(), d.name.as_str())).collect();
    reconcile::in_force(&ctx, &mut rules, &mut terms, &mut knowledge.measures, &names).await?;

    let mut sources = Vec::new();
    if let Some(database) = database {
        sources.push(SourceInfo {
            id: database.id(),
            kind: SourceKind::Database,
            name: database.name().to_owned(),
            dialect: Some(database.dialect().to_owned()),
            media_type: None,
            sha256: None,
            pages: None,
        });
    }
    sources.extend(documents.iter().map(|d| SourceInfo {
        id: d.id.clone(),
        kind: SourceKind::Document,
        name: d.name.clone(),
        dialect: None,
        media_type: Some(d.media_type.to_owned()),
        sha256: Some(d.sha256.clone()),
        pages: d.pages,
    }));
    let draft = Arc::new(Ontology {
        format: FORMAT.to_owned(),
        name: if options.name.is_empty() {
            database.map(|d| d.name().to_owned()).unwrap_or_default()
        } else {
            options.name.clone()
        },
        generated_at: jiff::Timestamp::now().strftime("%Y-%m-%dT%H:%M:%SZ").to_string(),
        generator: Generator {
            engine: env!("CARGO_PKG_VERSION").to_owned(),
            mode: if ctx.has_model() { BuildMode::Llm } else { BuildMode::Deterministic },
            chat: name,
            embedding: None,
        },
        sources,
        domains,
        catalog,
        terms,
        relationships,
        metrics: Vec::new(),
        rules,
    });
    let metrics = metrics::write(&ctx, database, &draft, &knowledge).await?;
    let mut ontology = Arc::unwrap_or_clone(draft);
    ontology.metrics = metrics;
    ontology.check()?;
    ctx.at(Step::Checks, 1, 1);
    let (warnings, requests) = ctx.finish();
    Ok(Built { ontology, warnings, requests })
}
