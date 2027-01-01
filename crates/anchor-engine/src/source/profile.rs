//! How a column is filled, and whether what it holds is personal.

use std::sync::LazyLock;

use indexmap::IndexMap;
use regex::Regex;

use crate::ontology::{Column, ColumnProfile};

fn pattern(text: &str) -> Regex {
    Regex::new(text).unwrap_or_else(|e| unreachable!("{e}"))
}

/// Names of columns whose values are never sampled, kept or sent.
static SENSITIVE: LazyLock<Regex> = LazyLock::new(|| {
    pattern(
        r"(?i)(passw|secret|token|api_?key|private_?key|credential|ssn|social_?sec|tax_?id|fiscal_?code|codice_?fiscale|partita_?iva|vat_?number|passport|iban|swift|card_?num|credit_?card|cvv|cvc|e_?mail|phone|mobile|telefono|cellulare|birth|nascita|dob$|street|address|indirizzo|zip_?code|postal|ip_?addr)",
    )
});
static EMAIL: LazyLock<Regex> = LazyLock::new(|| pattern(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$"));
static IBAN: LazyLock<Regex> = LazyLock::new(|| pattern(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$"));
static PHONE: LazyLock<Regex> = LazyLock::new(|| pattern(r"^(?:\+|00)?[0-9(][0-9 ().-]{6,18}[0-9]$"));
static CARD: LazyLock<Regex> = LazyLock::new(|| pattern(r"^(?:[0-9]{4}[ -]?){3}[0-9]{1,7}$"));
/// Dates and plain numbers are made of the same characters as phone numbers.
static DATE: LazyLock<Regex> =
    LazyLock::new(|| pattern(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ].*)?$|^[0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{2,4}$"));
static NUMBER: LazyLock<Regex> = LazyLock::new(|| pattern(r"^-?[0-9]+(?:[.,][0-9]+)?$"));
/// Types whose values cannot be the contact of somebody, whatever they look like.
static NOT_TEXT: LazyLock<Regex> = LazyLock::new(|| {
    pattern(
        r"(?i)int|serial|numeric|decimal|number|real|double|float|money|date|time|interval|bool|uuid|json|bytea|blob|binary",
    )
});

fn is_phone(value: &str) -> bool {
    let digits = value.chars().filter(char::is_ascii_digit).count();
    PHONE.is_match(value) && !DATE.is_match(value) && !NUMBER.is_match(value) && (8..=15).contains(&digits)
}

fn is_card(value: &str) -> bool {
    let digits: Vec<u32> = value.chars().rev().filter_map(|c| c.to_digit(10)).collect();
    let sum: u32 = digits
        .iter()
        .enumerate()
        .map(|(n, d)| match (n % 2, d) {
            (1, d) if *d > 4 => d * 2 - 9,
            (1, d) => d * 2,
            (_, d) => *d,
        })
        .sum();
    CARD.is_match(value) && sum.is_multiple_of(10)
}

/// Whether the name of a column, or most of its values, look like personal data.
fn is_sensitive(column: &Column, values: &[&str]) -> bool {
    if SENSITIVE.is_match(&column.name) {
        return true;
    }
    if !column.kind.is_empty() && NOT_TEXT.is_match(&column.kind) {
        return false;
    }
    let sample: Vec<&str> = values.iter().map(|v| v.trim()).filter(|v| !v.is_empty()).take(200).collect();
    if sample.len() < 3 {
        return false;
    }
    let checks: [fn(&str) -> bool; 4] = [|v| EMAIL.is_match(v), |v| IBAN.is_match(v), is_phone, is_card];
    checks.iter().any(|check| sample.iter().filter(|v| check(v)).count() * 10 >= sample.len() * 8)
}

const EXAMPLE_CHARS: usize = 60;
/// Up to this many different values, all of them are kept: a list of codes is only of use complete.
const ENUMERATED: i64 = 12;

/// What the statistics of the database say already.
#[derive(Debug, Clone, Copy, Default)]
pub(super) struct Known {
    pub null_fraction: Option<f64>,
    pub distinct: Option<i64>,
}

/// Describes a column from the values seen. `complete` means that they are all there are.
pub(super) fn fill(column: &mut Column, values: &[Option<String>], complete: bool, examples: usize, known: Known) {
    let present: Vec<&str> = values.iter().filter_map(|v| v.as_deref()).collect();
    column.sensitive = column.sensitive || is_sensitive(column, &present);
    let null_fraction = known.null_fraction.or_else(|| {
        (!values.is_empty()).then(|| {
            let share = 1.0 - present.len() as f64 / values.len() as f64;
            (share * 10_000.0).round() / 10_000.0
        })
    });
    let mut counts: IndexMap<&str, usize> = IndexMap::new();
    for value in present {
        *counts.entry(value).or_default() += 1;
    }
    let distinct = known.distinct.or_else(|| complete.then_some(counts.len() as i64));
    let mut kept = Vec::new();
    if examples > 0 && !column.sensitive {
        let most = match distinct {
            Some(n) if n <= ENUMERATED => examples.max(usize::try_from(n).unwrap_or(0)),
            _ => examples,
        };
        counts.sort_by(|_, a, _, b| b.cmp(a));
        kept = counts
            .keys()
            .filter(|v| v.chars().count() <= EXAMPLE_CHARS && !v.contains('\n'))
            .take(most)
            .map(|v| (*v).to_owned())
            .collect();
    }
    let profile = ColumnProfile { null_fraction, distinct, examples: kept };
    column.profile = (profile != ColumnProfile::default()).then_some(profile);
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use super::*;

    fn filled(name: &str, kind: &str, values: &[&str]) -> Column {
        let mut column = Column {
            name: name.into(),
            kind: kind.into(),
            nullable: true,
            description: String::new(),
            sensitive: false,
            profile: None,
        };
        let values: Vec<_> = values.iter().map(|v| Some((*v).to_owned())).collect();
        fill(&mut column, &values, true, 5, Known::default());
        column
    }

    #[test]
    fn personal_data_is_recognised_by_name_or_by_value() {
        assert!(filled("email", "text", &["a"]).sensitive);
        assert!(filled("codice_fiscale", "text", &["a"]).sensitive);
        let contact = filled("contact", "text", &["a@b.it", "c@d.com", "e@f.org"]);
        assert!(contact.sensitive && contact.profile.unwrap().examples.is_empty());
        assert!(filled("ref", "text", &["+39 0965 123456", "0965 12 34 56", "(0965) 123-456"]).sensitive);
        assert!(!filled("day", "text", &["2026-01-02", "2026-01-03", "2026-01-04"]).sensitive);
        assert!(!filled("order", "text", &["12345678", "12345679", "12345680"]).sensitive);
        assert!(!filled("status", "text", &["open", "closed", "open"]).sensitive);
    }

    #[test]
    fn a_short_list_of_codes_is_kept_whole_and_the_usual_ones_first() {
        let codes = filled("state", "text", &["a", "b", "c", "d", "e", "f", "g", "b"]);
        assert_eq!(codes.profile.unwrap().examples, ["b", "a", "c", "d", "e", "f", "g"]);
    }
}
