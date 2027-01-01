//! Every failure the engine can report, with a message for people in both languages.

use crate::locale::Locale;

pub type Result<T, E = Error> = std::result::Result<T, E>;

/// Coarse category, for exit codes and to decide what to offer next.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Invalid,
    NotFound,
    Setup,
    Provider,
    Internal,
}

#[derive(Debug, thiserror::Error)]
#[non_exhaustive]
pub enum Error {
    #[error("no API key")]
    MissingKey,
    #[error("no model chosen")]
    MissingModel,
    #[error("the AI provider answered with status {status}: {detail}")]
    Provider { status: u16, detail: String },
    #[error("the AI provider is unreachable: {0}")]
    Unreachable(String),
    #[error("the model declined to answer")]
    Refused,
    #[error("the model reply was not valid: {0}")]
    InvalidReply(String),
    #[error("unsupported file: {0}")]
    UnsupportedFile(String),
    #[error("the file is larger than {limit_mb} MB")]
    FileTooLarge { limit_mb: u64 },
    /// Something the engine explains in its own words.
    #[error("{en}")]
    Said { kind: Kind, it: String, en: String },
    #[error("invalid input: {0}")]
    Invalid(String),
    #[error("database: {0}")]
    Database(#[from] rusqlite::Error),
    #[error("file system: {0}")]
    Io(#[from] std::io::Error),
    #[error("data format: {0}")]
    Json(#[from] serde_json::Error),
}

impl Error {
    pub fn said(kind: Kind, it: impl Into<String>, en: impl Into<String>) -> Self {
        Self::Said { kind, it: it.into(), en: en.into() }
    }

    pub fn kind(&self) -> Kind {
        match self {
            Self::MissingKey | Self::MissingModel => Kind::Setup,
            Self::Provider { .. } | Self::Unreachable(_) | Self::Refused | Self::InvalidReply(_) => Kind::Provider,
            Self::UnsupportedFile(_) | Self::FileTooLarge { .. } | Self::Invalid(_) => Kind::Invalid,
            Self::Said { kind, .. } => *kind,
            Self::Database(_) | Self::Io(_) | Self::Json(_) => Kind::Internal,
        }
    }

    /// The sentence shown to a person.
    pub fn message(&self, locale: Locale) -> String {
        let t = |it: &str, en: &str| locale.pick(it, en).to_owned();
        match self {
            Self::MissingKey => t("Manca la chiave del fornitore AI.", "The key of the AI provider is missing."),
            Self::MissingModel => t("Scegli un modello.", "Choose a model."),
            Self::Provider { status: 401 | 403, .. } => {
                t("Il fornitore AI ha rifiutato la chiave.", "The AI provider refused the key.")
            }
            Self::Provider { status: 429, .. } => t(
                "Il fornitore AI ha raggiunto il limite della tua chiave. Riprova tra poco.",
                "Your key reached the AI provider's limit. Try again shortly.",
            ),
            Self::Provider { status, detail } => {
                format!(
                    "{} {status}: {detail}",
                    t("Il fornitore AI ha risposto con errore", "The AI provider answered with error")
                )
            }
            Self::Unreachable(_) => t(
                "Il fornitore AI non risponde. Controlla la connessione e riprova.",
                "The AI provider is not answering. Check the connection and try again.",
            ),
            Self::Refused => t("Il modello ha rifiutato di rispondere.", "The model declined to answer."),
            Self::InvalidReply(_) => t(
                "Il modello ha dato una risposta che non si può leggere. Riprova o cambia modello.",
                "The model gave a reply that cannot be read. Try again or change model.",
            ),
            Self::UnsupportedFile(name) => {
                format!("{}: {name}", t("Tipo di file non supportato", "Unsupported file type"))
            }
            Self::FileTooLarge { limit_mb } => {
                format!("{} {limit_mb} MB.", t("Il file supera il limite di", "The file is over the limit of"))
            }
            Self::Said { it, en, .. } => t(it, en),
            Self::Invalid(detail) => detail.clone(),
            Self::Database(e) => e.to_string(),
            Self::Io(e) => e.to_string(),
            Self::Json(e) => e.to_string(),
        }
    }
}
