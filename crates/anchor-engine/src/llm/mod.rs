//! Talking to models. Providers only move JSON: what is asked is in `prompts`.

mod anthropic;
mod openai;
mod schema;
mod transport;

use std::collections::HashMap;
use std::sync::Arc;

use async_trait::async_trait;
use schemars::JsonSchema;
use serde::de::DeserializeOwned;

use crate::build::Writer;
use crate::error::{Error, Kind, Result};
use crate::ontology::ModelRef;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Speaker {
    Person,
    Model,
}

#[derive(Debug, Clone)]
pub struct Turn {
    pub speaker: Speaker,
    pub text: String,
}

impl Turn {
    pub fn person(text: impl Into<String>) -> Self {
        Self { speaker: Speaker::Person, text: text.into() }
    }

    pub fn model(text: impl Into<String>) -> Self {
        Self { speaker: Speaker::Model, text: text.into() }
    }
}

/// One request whose answer must be JSON of the given shape.
#[derive(Debug, Clone)]
pub struct Request {
    /// Names the task; also the schema name some providers ask for.
    pub task: &'static str,
    pub system: String,
    pub turns: Vec<Turn>,
    pub schema: serde_json::Value,
}

/// Anything that can answer. Implement it to bring a model of your own.
#[async_trait]
pub trait Model: Send + Sync {
    /// Returns the text of the reply, which should be one JSON object.
    async fn complete(&self, request: &Request) -> Result<String>;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Provider {
    OpenAi,
    Anthropic,
    /// Azure, a gateway or a server of yours that speaks the OpenAI API.
    OpenAiCompatible,
}

impl Provider {
    pub const ALL: [Self; 3] = [Self::OpenAi, Self::Anthropic, Self::OpenAiCompatible];

    pub fn as_str(self) -> &'static str {
        match self {
            Self::OpenAi => "openai",
            Self::Anthropic => "anthropic",
            Self::OpenAiCompatible => "openai-compatible",
        }
    }

    pub fn from_name(name: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|p| p.as_str() == name)
    }

    /// The families that say by themselves whose they are, so that a model name is enough.
    pub fn of_model(model: &str) -> Option<Self> {
        let name = model.to_lowercase();
        let mut letters = name.chars();
        let reasoning = letters.next() == Some('o') && letters.next().is_some_and(|c| c.is_ascii_digit());
        if name.starts_with("claude") {
            Some(Self::Anthropic)
        } else if name.starts_with("gpt-") || name.starts_with("chatgpt-") || reasoning {
            Some(Self::OpenAi)
        } else {
            None
        }
    }

    fn key_variable(self) -> Option<&'static str> {
        match self {
            Self::OpenAi => Some("OPENAI_API_KEY"),
            Self::Anthropic => Some("ANTHROPIC_API_KEY"),
            Self::OpenAiCompatible => None,
        }
    }
}

/// Which provider to use and how to reach it.
#[derive(Clone)]
pub struct Access {
    pub provider: Provider,
    pub key: Option<String>,
    /// The usual address of the provider when missing.
    pub base_url: Option<String>,
}

impl std::fmt::Debug for Access {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Access").field("provider", &self.provider).finish_non_exhaustive()
    }
}

impl Access {
    /// Reads `ANCHOR_LLM_PROVIDER`, `ANCHOR_LLM_API_KEY`, `ANCHOR_LLM_BASE_URL`, `OPENAI_API_KEY` and
    /// `ANTHROPIC_API_KEY`. What is given here wins over the environment.
    pub fn from_env(env: &HashMap<String, String>, provider: Option<Provider>, model: Option<&str>) -> Result<Self> {
        let get = |name: &str| env.get(name).map(|v| v.trim().to_owned()).filter(|v| !v.is_empty());
        let base_url = get("ANCHOR_LLM_BASE_URL").map(|url| url.trim_end_matches('/').to_owned());
        let named = match get("ANCHOR_LLM_PROVIDER") {
            Some(name) => Some(Provider::from_name(&name).ok_or_else(|| {
                let all = Provider::ALL.map(Provider::as_str).join(", ");
                Error::Invalid(format!("ANCHOR_LLM_PROVIDER: {name}? ({all})"))
            })?),
            None => None,
        };
        let provider = provider
            .or(named)
            .or(base_url.is_some().then_some(Provider::OpenAiCompatible))
            .or_else(|| model.and_then(Provider::of_model))
            .or_else(|| {
                let only = |one: &str, other: &str| get(one).is_some() && get(other).is_none();
                if only("ANTHROPIC_API_KEY", "OPENAI_API_KEY") {
                    Some(Provider::Anthropic)
                } else if only("OPENAI_API_KEY", "ANTHROPIC_API_KEY") {
                    Some(Provider::OpenAi)
                } else {
                    None
                }
            })
            .ok_or_else(|| {
                Error::said(
                    Kind::Setup,
                    "Indica il fornitore: openai, anthropic o openai-compatible.",
                    "Say which provider: openai, anthropic or openai-compatible.",
                )
            })?;
        let key = get("ANCHOR_LLM_API_KEY").or_else(|| provider.key_variable().and_then(get));
        Ok(Self { provider, key, base_url })
    }

    fn address(&self) -> Result<(String, String)> {
        let usual = match self.provider {
            Provider::OpenAi => Some(openai::BASE_URL),
            Provider::Anthropic => Some(anthropic::BASE_URL),
            Provider::OpenAiCompatible => None,
        };
        let address = self.base_url.clone().or(usual.map(str::to_owned)).ok_or_else(|| {
            Error::said(
                Kind::Setup,
                "Con openai-compatible serve ANCHOR_LLM_BASE_URL.",
                "openai-compatible needs ANCHOR_LLM_BASE_URL.",
            )
        })?;
        // A server of yours may need no key. The others always do.
        let key = match (&self.key, self.provider) {
            (Some(key), _) => key.clone(),
            (None, Provider::OpenAiCompatible) => String::new(),
            (None, _) => return Err(Error::MissingKey),
        };
        Ok((address, key))
    }

    /// The model that writes, ready for a build or a question.
    pub fn model(&self, model: &str) -> Result<Writer> {
        if model.trim().is_empty() {
            return Err(Error::MissingModel);
        }
        let (address, key) = self.address()?;
        let chat: Arc<dyn Model> = match self.provider {
            Provider::Anthropic => Arc::new(anthropic::Chat::new(&address, &key, model)),
            Provider::OpenAi | Provider::OpenAiCompatible => Arc::new(openai::Chat::new(&address, &key, model)),
        };
        let name = ModelRef { provider: self.provider.as_str().to_owned(), model: model.to_owned() };
        Ok(Writer { model: chat, name })
    }

    /// The models this key can use. Also the cheapest way to check a key.
    pub async fn models(&self) -> Result<Vec<String>> {
        let (address, key) = self.address()?;
        match self.provider {
            Provider::Anthropic => anthropic::list_models(&address, &key).await,
            Provider::OpenAi | Provider::OpenAiCompatible => openai::list_models(&address, &key).await,
        }
    }
}

const ATTEMPTS: usize = 3;

/// Asks for a `T`, sending a reply that does not fit back with the reason.
pub(crate) async fn generate<T: DeserializeOwned + JsonSchema>(
    model: &dyn Model,
    task: &'static str,
    system: String,
    turns: Vec<Turn>,
) -> Result<T> {
    let mut request = Request { task, system, turns, schema: schema::strict::<T>() };
    let mut problem = String::new();
    for _ in 0..ATTEMPTS {
        let reply = model.complete(&request).await?;
        match schema::parse(&reply) {
            Ok(value) => return Ok(value),
            Err(e) => problem = e.to_string(),
        }
        request.turns.push(Turn::model(if reply.trim().is_empty() { "{}".into() } else { reply }));
        request.turns.push(Turn::person(format!(
            "[system] That reply does not match the required JSON: {problem}. Reply again with one corrected JSON object."
        )));
    }
    Err(Error::InvalidReply(problem))
}

#[cfg(test)]
#[allow(clippy::unwrap_used)]
mod tests {
    use super::*;

    fn env(pairs: &[(&str, &str)]) -> HashMap<String, String> {
        pairs.iter().map(|(k, v)| ((*k).to_owned(), (*v).to_owned())).collect()
    }

    #[test]
    fn the_provider_is_understood_from_what_there_is() {
        let of = |pairs: &[(&str, &str)], model| Access::from_env(&env(pairs), None, model).map(|a| a.provider);
        let both = [("OPENAI_API_KEY", "a"), ("ANTHROPIC_API_KEY", "b")];
        assert_eq!(of(&both, Some("claude-x")).unwrap(), Provider::Anthropic);
        assert_eq!(of(&both, Some("o9-mini")).unwrap(), Provider::OpenAi);
        assert!(of(&both, Some("llama")).is_err(), "two keys and an unknown name: nobody can tell");
        assert_eq!(of(&both[1..], Some("llama")).unwrap(), Provider::Anthropic);
        let local = [("ANCHOR_LLM_BASE_URL", "http://localhost:11434/v1/")];
        let access = Access::from_env(&env(&local), None, None).unwrap();
        assert_eq!(
            (access.provider, access.base_url.as_deref()),
            (Provider::OpenAiCompatible, Some("http://localhost:11434/v1"))
        );
        assert!(access.model("llama").is_ok(), "a local server needs no key");
        assert!(of(&[("ANCHOR_LLM_PROVIDER", "nobody")], None).is_err());
    }

    #[test]
    fn a_key_is_never_printed() {
        let access = Access::from_env(&env(&[("OPENAI_API_KEY", "sk-secret")]), None, None).unwrap();
        assert!(!format!("{access:?}").contains("secret"));
        assert!(matches!(Access { key: None, ..access }.model("gpt-x"), Err(Error::MissingKey)));
    }
}
