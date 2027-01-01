//! OpenAI, and everything that speaks its Chat Completions.

use std::sync::atomic::{AtomicU8, Ordering};

use async_trait::async_trait;
use reqwest::RequestBuilder;
use serde_json::{Value, json};

use super::{Model, Request, Speaker, schema, transport};
use crate::error::{Error, Result};

pub(super) const BASE_URL: &str = "https://api.openai.com/v1";

/// How the shape of the reply is requested, from the strictest. Older models refuse the first ones.
const FORMATS: [Format; 3] = [Format::Schema, Format::Object, Format::Prompt];

#[derive(Clone, Copy, PartialEq, Eq)]
enum Format {
    Schema,
    Object,
    Prompt,
}

pub(super) struct Chat {
    base_url: String,
    key: String,
    model: String,
    /// Index into [`FORMATS`], remembered once a model refuses one.
    format: AtomicU8,
}

impl Chat {
    pub fn new(base_url: &str, key: &str, model: &str) -> Self {
        Self { base_url: base_url.into(), key: key.into(), model: model.into(), format: AtomicU8::new(0) }
    }

    fn body(&self, request: &Request, format: Format) -> Value {
        let mut system = request.system.clone();
        if format != Format::Schema {
            system += &schema::instructions(&request.schema);
        }
        let mut messages = vec![json!({ "role": "system", "content": system })];
        for turn in &request.turns {
            let role = if turn.speaker == Speaker::Person { "user" } else { "assistant" };
            messages.push(json!({ "role": role, "content": turn.text }));
        }
        let mut body = json!({ "model": self.model, "messages": messages });
        match format {
            Format::Schema => {
                body["response_format"] = json!({
                    "type": "json_schema",
                    "json_schema": { "name": request.task, "strict": true, "schema": request.schema }
                });
            }
            Format::Object => body["response_format"] = json!({ "type": "json_object" }),
            Format::Prompt => {}
        }
        body
    }
}

/// A server of yours may ask for no key, and then none is sent.
fn authorized(request: RequestBuilder, key: &str) -> RequestBuilder {
    if key.is_empty() { request } else { request.bearer_auth(key) }
}

#[async_trait]
impl Model for Chat {
    async fn complete(&self, request: &Request) -> Result<String> {
        loop {
            let index = self.format.load(Ordering::Relaxed);
            let body = self.body(request, FORMATS[usize::from(index)]);
            let url = format!("{}/chat/completions", self.base_url);
            let reply =
                match transport::send(|| Ok(authorized(transport::client().post(&url), &self.key).json(&body))).await {
                    Err(Error::Provider { status: 400, detail })
                        if usize::from(index) + 1 < FORMATS.len()
                            && (detail.contains("response_format") || detail.contains("json_schema")) =>
                    {
                        self.format.store(index + 1, Ordering::Relaxed);
                        continue;
                    }
                    other => other?,
                };
            let message = &reply["choices"][0]["message"];
            if message["refusal"].is_string() {
                return Err(Error::Refused);
            }
            return Ok(message["content"].as_str().unwrap_or_default().to_owned());
        }
    }
}

/// Models that cannot hold a conversation.
const NOT_CHAT: &[&str] = &[
    "embedding",
    "tts",
    "whisper",
    "dall-e",
    "image",
    "audio",
    "realtime",
    "moderation",
    "transcribe",
    "sora",
    "instruct",
    "davinci",
    "babbage",
    "search",
];

pub(super) async fn list_models(base_url: &str, key: &str) -> Result<Vec<String>> {
    let url = format!("{base_url}/models");
    let reply = transport::send(|| Ok(authorized(transport::client().get(&url), key))).await?;
    let mut models: Vec<(i64, String)> = reply["data"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|m| Some((m["created"].as_i64().unwrap_or(0), m["id"].as_str()?)))
        .filter(|(_, id)| !NOT_CHAT.iter().any(|word| id.contains(word)))
        .map(|(created, id)| (created, id.to_owned()))
        .collect();
    models.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    Ok(models.into_iter().map(|(_, m)| m).collect())
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use wiremock::matchers::{body_partial_json, header, method, path};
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

    fn answer(text: &str) -> ResponseTemplate {
        ResponseTemplate::new(200).set_body_json(json!({ "choices": [{ "message": { "content": text } }] }))
    }

    #[tokio::test]
    async fn the_shape_of_the_reply_is_sent() {
        let server = MockServer::start().await;
        Mock::given(method("POST"))
            .and(path("/chat/completions"))
            .and(header("authorization", "Bearer key"))
            .and(body_partial_json(json!({
                "model": "m",
                "response_format": { "type": "json_schema", "json_schema": { "name": "interview", "strict": true } },
                "messages": [
                    { "role": "system", "content": "Be brief" },
                    { "role": "user", "content": "look" }
                ]
            })))
            .respond_with(answer("{}"))
            .expect(1)
            .mount(&server)
            .await;
        assert_eq!(Chat::new(&server.uri(), "key", "m").complete(&request()).await.unwrap(), "{}");
    }

    #[tokio::test]
    async fn an_older_model_is_asked_in_a_simpler_way_and_remembered() {
        let server = MockServer::start().await;
        let refusal =
            json!({ "error": { "message": "Invalid parameter: response_format json_schema is not supported" } });
        Mock::given(body_partial_json(json!({ "response_format": { "type": "json_schema" } })))
            .respond_with(ResponseTemplate::new(400).set_body_json(refusal))
            .expect(1)
            .mount(&server)
            .await;
        Mock::given(body_partial_json(json!({ "response_format": { "type": "json_object" } })))
            .respond_with(answer("{}"))
            .expect(2)
            .mount(&server)
            .await;
        let chat = Chat::new(&server.uri(), "key", "old");
        chat.complete(&request()).await.unwrap();
        chat.complete(&request()).await.unwrap();
    }

    #[tokio::test]
    async fn a_busy_provider_is_tried_again_and_a_wrong_key_is_not() {
        let server = MockServer::start().await;
        let busy = ResponseTemplate::new(429).insert_header("retry-after", "0");
        Mock::given(method("POST")).respond_with(busy).up_to_n_times(1).expect(1).mount(&server).await;
        Mock::given(method("POST")).respond_with(answer("{}")).expect(1).mount(&server).await;
        Chat::new(&server.uri(), "key", "m").complete(&request()).await.unwrap();

        let server = MockServer::start().await;
        let wrong = json!({ "error": { "message": "Incorrect API key" } });
        Mock::given(method("POST"))
            .respond_with(ResponseTemplate::new(401).set_body_json(wrong))
            .expect(1)
            .mount(&server)
            .await;
        let error = Chat::new(&server.uri(), "key", "m").complete(&request()).await.unwrap_err();
        assert!(matches!(error, Error::Provider { status: 401, detail } if detail == "Incorrect API key"));
    }

    #[tokio::test]
    async fn only_models_that_talk_are_offered_newest_first() {
        let server = MockServer::start().await;
        let models = json!({ "data": [
            { "id": "old-chat", "created": 1 }, { "id": "text-embedding-3", "created": 9 }, { "id": "new-chat", "created": 5 }
        ]});
        Mock::given(path("/models"))
            .respond_with(ResponseTemplate::new(200).set_body_json(models))
            .mount(&server)
            .await;
        assert_eq!(list_models(&server.uri(), "key").await.unwrap(), ["new-chat", "old-chat"]);
    }
}
