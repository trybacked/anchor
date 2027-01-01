//! What a build carries from step to step.

use std::cell::{Cell, RefCell};
use std::future::Future;
use std::sync::Arc;

use crate::error::{Error, Kind, Result};
use crate::llm::{Model, Turn, generate};
use crate::locale::Locale;
use futures_util::{StreamExt as _, TryStreamExt as _, stream};
use schemars::JsonSchema;
use serde::de::DeserializeOwned;

use crate::prompts;
use crate::source::Sampling;

/// What the person decides about a build.
#[derive(Debug, Clone)]
pub struct Options {
    pub name: String,
    /// Something the files do not say: the trade, the currency, a habit.
    pub instructions: String,
    /// The language of names and definitions. Nothing follows the files.
    pub language: Option<String>,
    pub sampling: Sampling,
    /// Requests to the model at the same time.
    pub together: usize,
    /// Metrics the model can add on its own for each group of tables.
    pub extra_metrics: usize,
    /// The language of warnings.
    pub locale: Locale,
}

impl Default for Options {
    fn default() -> Self {
        Self {
            name: String::new(),
            instructions: String::new(),
            language: None,
            sampling: Sampling::default(),
            together: 4,
            extra_metrics: 8,
            locale: Locale::default(),
        }
    }
}

/// The steps of a build, in the order people see them.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Step {
    Catalog,
    Documents,
    Domains,
    Reading,
    Definitions,
    Terms,
    Relationships,
    Rules,
    Metrics,
    Checks,
}

impl Step {
    pub const ALL: [Self; 10] = [
        Self::Catalog,
        Self::Documents,
        Self::Domains,
        Self::Reading,
        Self::Definitions,
        Self::Terms,
        Self::Relationships,
        Self::Rules,
        Self::Metrics,
        Self::Checks,
    ];
}

/// How far a step has gone.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Progress {
    pub step: Step,
    pub done: usize,
    pub total: usize,
}

pub(super) struct Context<'a> {
    pub options: &'a Options,
    pub chat: Option<Arc<dyn Model>>,
    pub progress: &'a dyn Fn(Progress),
    warnings: RefCell<Vec<String>>,
    requests: Cell<usize>,
}

/// Whether a request that failed can be done without: the provider had a bad moment. A wrong key has no
/// second chance.
pub(super) fn can_wait(error: &Error) -> bool {
    error.kind() == Kind::Provider && !matches!(error, Error::Provider { status: 401 | 403, .. })
}

impl<'a> Context<'a> {
    pub fn new(options: &'a Options, chat: Option<Arc<dyn Model>>, progress: &'a dyn Fn(Progress)) -> Self {
        Self { options, chat, progress, warnings: RefCell::default(), requests: Cell::new(0) }
    }

    pub fn at(&self, step: Step, done: usize, total: usize) {
        (self.progress)(Progress { step, done, total });
    }

    pub fn warn(&self, it: &str, en: &str) {
        let text = self.options.locale.pick(it, en).to_owned();
        let mut warnings = self.warnings.borrow_mut();
        if !warnings.contains(&text) {
            warnings.push(text);
        }
    }

    /// The language of what is written without a model. What a model starts from is always in English.
    pub fn plain_words(&self) -> Locale {
        if self.chat.is_some() { Locale::En } else { self.options.locale }
    }

    pub fn finish(self) -> (Vec<String>, usize) {
        (self.warnings.into_inner(), self.requests.get())
    }

    pub fn has_model(&self) -> bool {
        self.chat.is_some()
    }

    /// One question with an answer of a known shape.
    pub async fn ask<T: DeserializeOwned + JsonSchema>(
        &self,
        task: &'static str,
        system: &str,
        prompt: String,
    ) -> Result<T> {
        let chat = self.chat.as_ref().ok_or(Error::MissingKey)?;
        let system = prompts::system(system, self.options.language.as_deref(), &self.options.instructions);
        self.requests.set(self.requests.get() + 1);
        generate(chat.as_ref(), task, system, vec![Turn::person(prompt)]).await
    }

    /// Does the same work on everything, a few at a time, and gives the results in order.
    pub async fn each<T, R, F: Future<Output = Result<R>>>(
        &self,
        step: Step,
        items: impl IntoIterator<Item = T>,
        work: impl Fn(T) -> F,
    ) -> Result<Vec<R>> {
        let items: Vec<T> = items.into_iter().collect();
        let total = items.len();
        self.at(step, 0, total);
        let done = Cell::new(0);
        let jobs = items.into_iter().map(|item| {
            let job = work(item);
            async {
                let result = job.await?;
                done.set(done.get() + 1);
                self.at(step, done.get(), total);
                Ok(result)
            }
        });
        stream::iter(jobs).buffered(self.options.together.max(1)).try_collect().await
    }
}
