//! Stable identifiers and readable names, derived from what databases and documents call things.

use std::collections::HashSet;

use unicode_normalization::UnicodeNormalization as _;
use unicode_normalization::char::canonical_combining_class;

/// Lowercase without accents, to match names across sources.
pub(crate) fn fold(text: &str) -> String {
    text.nfkd().filter(|c| canonical_combining_class(*c) == 0).collect::<String>().to_lowercase()
}

/// A space before each capital that follows a letter or a digit: `orderItems` is two words.
fn camel(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 8);
    let mut before = ' ';
    for c in text.chars() {
        if c.is_ascii_uppercase() && (before.is_ascii_lowercase() || before.is_ascii_digit()) {
            out.push(' ');
        }
        out.push(c);
        before = c;
    }
    out
}

/// `order_items` and `orderItems` as lowercase words.
pub(crate) fn words(identifier: &str) -> Vec<String> {
    fold(&camel(identifier))
        .split(|c: char| !c.is_ascii_lowercase() && !c.is_ascii_digit())
        .filter(|w| !w.is_empty())
        .map(str::to_owned)
        .collect()
}

/// `Net revenue (EUR)` becomes `net_revenue_eur`.
pub(crate) fn slug(text: &str, fallback: &str) -> String {
    let slug = words(text).join("_");
    if slug.is_empty() { fallback.to_owned() } else { slug }
}

/// The identifier of a sentence: its first words.
pub(crate) fn short_slug(text: &str, fallback: &str) -> String {
    let slug: String = slug(text, "item").chars().take(60).collect();
    let slug = slug.trim_matches('_');
    if slug.is_empty() { fallback.to_owned() } else { slug.to_owned() }
}

/// `base`, or the first `base_N` nobody has. What is returned is taken from then on.
pub(crate) fn unique(base: &str, taken: &mut HashSet<String>) -> String {
    let mut name = base.to_owned();
    let mut n = 2;
    while taken.contains(&name) {
        name = format!("{base}_{n}");
        n += 1;
    }
    taken.insert(name.clone());
    name
}

/// A light English singular, for names and identifiers only.
fn singular(word: &str) -> String {
    let short = word.chars().count() < 4;
    if short || ["ss", "us", "is", "news"].iter().any(|e| word.ends_with(e)) {
        return word.to_owned();
    }
    if let Some(stem) = word.strip_suffix("ies") {
        return format!("{stem}y");
    }
    if ["sses", "shes", "ches", "xes", "zes", "uses"].iter().any(|e| word.ends_with(e)) {
        return word[..word.len() - 2].to_owned();
    }
    word.strip_suffix('s').unwrap_or(word).to_owned()
}

/// `order_items` becomes `Order items`, or `Order item`.
pub(crate) fn humanize(identifier: &str, one: bool) -> String {
    let mut parts = words(identifier);
    let Some(last) = parts.last_mut() else { return identifier.to_owned() };
    if one {
        *last = singular(last);
    }
    let text = parts.join(" ");
    let mut letters = text.chars();
    letters.next().map(|c| c.to_uppercase().collect::<String>() + letters.as_str()).unwrap_or_default()
}

/// The same for `Customers`, `customer` and `CUSTOMER_`.
pub fn match_key(text: &str) -> String {
    words(text).iter().map(|w| singular(w)).collect::<Vec<_>>().join(" ")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_are_the_same_however_they_are_written() {
        assert_eq!(match_key("CUSTOMERS_"), match_key("customer"));
        assert_eq!(words("orderItems2Ship"), ["order", "items2", "ship"]);
        assert_eq!(slug("Net revenue (EUR)", "x"), "net_revenue_eur");
        assert_eq!(slug("Società è qui", "x"), "societa_e_qui");
        assert_eq!(humanize("order_items", true), "Order item");
        assert_eq!(humanize("companies", true), "Company");
        assert_eq!(humanize("status", true), "Status");
        let mut taken = HashSet::new();
        assert_eq!([unique("a", &mut taken), unique("a", &mut taken), unique("a", &mut taken)], ["a", "a_2", "a_3"]);
    }
}
