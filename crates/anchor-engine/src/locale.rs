use serde::{Deserialize, Serialize};

/// Language of warnings and errors.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Locale {
    It,
    #[default]
    En,
}

impl Locale {
    pub fn pick<'a>(self, it: &'a str, en: &'a str) -> &'a str {
        match self {
            Self::It => it,
            Self::En => en,
        }
    }

    /// Reads tags such as `it`, `it-IT` or `it_IT.UTF-8`. Anything else is English.
    pub fn from_tag(tag: &str) -> Self {
        if tag.to_ascii_lowercase().starts_with("it") { Self::It } else { Self::En }
    }
}
