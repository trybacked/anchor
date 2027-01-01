//! Claude: the Messages API.
//!
//! The shape of the reply goes through `output_config.format`. Current models refuse forced tool
//! calls and sampling parameters, and always think: the token budget has to leave room for it.

use std::sync::atomic::{AtomicBool, Ordering};

use async_trait::async_trait;
use reqwest::RequestBuilder;
use serde_json::{Value, json};

use super::{Model, Request, Speaker, schema, transport};
use crate::error::{Error, Result};

pub(super) const BASE_URL: &str = "https://api.anthropic.com/v1";
const VERSION: &str = "2026-10-21";
const MAX_TOKENS: u32 = 32_000;

pub(super) struct Chat {
    base_url: String,
    key: String,
    model: String,
    /// Cleared once a model refuses `output_config`.
    native_schema: AtomicBool,
}

impl Chat {
    pub fn new(base_url: &str, key: &str, model: &str) -> Self {
        Self { base_url: base_url.into(), key: key.into(), model: model.into(), native_schema: AtomicBool::new(true) }
    }

    fn body(&self, request: &Request, native: bool) -> Value {
        let messages: Vec<_> = request
            .turns
            .iter()
            .map(|turn| {
                let role = if turn.speaker == Speaker::Person { "user" } else { "assistant" };
                json!({ "role": role, "content": [{ "type": "text", "text": turn.text }] })
            })
            .collect();
        let mut body = json!({ "model": self.model, "max_tokens": MAX_TOKENS, "messages": messages });
        if native {
            body["system"] = json!(request.system);
            body["output_config"] = json!({ "format": { "type": "json_schema", "schema": request.schema } });
        } else {
            body["system"] = json!(request.system.clone() + &schema::instructions(&request.schema));
        }
        body
    }
}

fn authorized(request: RequestBuilder, key: &str) -> RequestBuilder {
    request.header("x-api-key", key).header("anthropic-version", VERSION)
}

#[async_trait]
impl Model for Chat {
    async fn complete(&self, request: &Request) -> Result<String> {
        loop {
            let native = self.native_schema.load(Ordering::Relaxed);
            let body = self.body(request, native);
            let url = format!("{}/messages", self.base_url);
            let reply =
                match transport::send(|| Ok(authorized(transport::client().post(&url), &self.key).json(&body))).await {
                    Err(Error::Provider { status: 400, detail })
                        if native && (detail.contains("output_config") || detail.contains("schema")) =>
                    {
                        self.native_schema.store(false, Ordering::Relaxed);
                        continue;
                    }
                    other => other?,
                };
            if reply["stop_reason"] == "refusal" {
                return Err(Error::Refused);
            }
            // Thinking may come first: look for the text by type, never by position.
            let text = reply["content"].as_array().into_iter().flatten().rfind(|b| b["type"] == "text");
            return Ok(text.and_then(|b| b["text"].as_str()).unwrap_or_default().to_owned());
        }
    }
}

pub(super) async fn list_models(base_url: &str, key: &str) -> Result<Vec<String>> {
    let url = format!("{base_url}/models?limit=100");
    let reply = transport::send(|| Ok(authorized(transport::client().get(&url), key))).await?;
    let models = reply["data"].as_array().into_iter().flatten().filter_map(|m| Some(m["id"].as_str()?.to_owned()));
    Ok(models.collect())
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use wiremock::matchers::{body_partial_json, header, path};
    use wiremock::{Mock, MockServer, ResponseTemplate};

    use super::super::Turn;
    use super::*;

    fn request() -> Request {
        Request {
            task: "interview",
            system: "Be brief".into(),
            turns: vec![Turn::person("look")],
            schema: json!({ "type": "object" }),
        }
    }

    #[tokio::test]
    async fn the_answer_is_found_after_the_thinking() {
        let server = MockServer::start().await;
        let reply = json!({ "stop_reason": "end_turn", "content": [{ "type": "thinking", "thinking": "…" }, { "type": "text", "text": "{}" }] });
        Mock::given(path("/messages"))
            .and(header("x-api-key", "key"))
            .and(header("anthropic-version", VERSION))
            .and(body_partial_json(json!({
                "system": "Be brief",
                "output_config": { "format": { "type": "json_schema" } },
                "messages": [{ "role": "user", "content": [
                    { "type": "text", "text": "look" }
                ]}]
            })))
            .respond_with(ResponseTemplate::new(200).set_body_json(reply))
            .mount(&server)
            .await;
        assert_eq!(Chat::new(&server.uri(), "key", "m").complete(&request()).await.unwrap(), "{}");
    }

    #[tokio::test]
    async fn a_refusal_is_not_an_answer() {
        let server = MockServer::start().await;
        let reply = json!({ "stop_reason": "refusal", "content": [] });
        Mock::given(path("/messages"))
            .respond_with(ResponseTemplate::new(200).set_body_json(reply))
            .mount(&server)
            .await;
        assert!(matches!(Chat::new(&server.uri(), "key", "m").complete(&request()).await, Err(Error::Refused)));
    }

    #[tokio::test]
    async fn a_model_without_schemas_gets_instructions_instead() {
        let server = MockServer::start().await;
        let refusal = json!({ "error": { "message": "output_config: not supported" } });
        Mock::given(body_partial_json(json!({ "output_config": {} })))
            .respond_with(ResponseTemplate::new(400).set_body_json(refusal))
            .expect(1)
            .mount(&server)
            .await;
        let reply = json!({ "content": [{ "type": "text", "text": "{}" }] });
        Mock::given(path("/messages"))
            .respond_with(ResponseTemplate::new(200).set_body_json(reply))
            .expect(1)
            .mount(&server)
            .await;
        Chat::new(&server.uri(), "key", "m").complete(&request()).await.unwrap();
    }
}
