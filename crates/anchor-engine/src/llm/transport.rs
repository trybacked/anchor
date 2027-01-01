use std::sync::LazyLock;
use std::time::Duration;

use reqwest::{Client, RequestBuilder, Response, StatusCode};
use serde_json::Value;

use crate::error::{Error, Result};

static CLIENT: LazyLock<Client> = LazyLock::new(|| {
    Client::builder()
        .connect_timeout(Duration::from_secs(15))
        // Long drafts on slow models take minutes.
        .timeout(Duration::from_secs(300))
        .user_agent(concat!("anchor/", env!("CARGO_PKG_VERSION")))
        .build()
        .unwrap_or_default()
});

const RETRIES: u32 = 3;
const LONGEST_WAIT: Duration = Duration::from_secs(20);

pub(super) fn client() -> &'static Client {
    &CLIENT
}

/// Sends a request, retrying when the provider is busy or the network fails.
/// `build` runs once per attempt because uploads cannot be replayed.
pub(super) async fn send(build: impl Fn() -> Result<RequestBuilder>) -> Result<Value> {
    let mut attempt = 0;
    loop {
        attempt += 1;
        let (error, wait) = match build()?.send().await {
            Ok(response) if response.status().is_success() => {
                return response.json().await.map_err(|e| Error::InvalidReply(e.without_url().to_string()));
            }
            Ok(response) => {
                let retry = matches!(response.status(), StatusCode::TOO_MANY_REQUESTS | StatusCode::REQUEST_TIMEOUT)
                    || response.status().is_server_error();
                let asked = asked_wait(&response);
                let error = failure(response).await;
                if !retry {
                    return Err(error);
                }
                (error, asked)
            }
            Err(e) if e.is_builder() => return Err(Error::Invalid(e.without_url().to_string())),
            Err(e) => (Error::Unreachable(e.without_url().to_string()), None),
        };
        if attempt >= RETRIES {
            return Err(error);
        }
        let backoff = Duration::from_millis(600) * 2_u32.pow(attempt - 1);
        tokio::time::sleep(wait.unwrap_or(backoff).min(LONGEST_WAIT)).await;
    }
}

fn asked_wait(response: &Response) -> Option<Duration> {
    let seconds = response.headers().get("retry-after")?.to_str().ok()?.parse().ok()?;
    Some(Duration::from_secs(seconds))
}

async fn failure(response: Response) -> Error {
    let status = response.status().as_u16();
    let body = response.text().await.unwrap_or_default();
    let detail = serde_json::from_str::<Value>(&body)
        .ok()
        .and_then(|v| v["error"]["message"].as_str().map(str::to_owned))
        .unwrap_or(body);
    Error::Provider { status, detail: detail.chars().take(300).collect() }
}
