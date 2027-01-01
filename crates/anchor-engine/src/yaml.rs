//! Writes YAML that every reader understands in the same way.
//!
//! Older readers take `2026-01-02` for a date, `no` for false and `12:30` for a number. Here whatever is
//! not plainly a word goes between quotes.

use std::fmt::Write as _;
use std::sync::LazyLock;

use regex::Regex;
use serde_json::Value;

/// `value` must be an object, as documents are, without lists directly inside lists.
pub(crate) fn write(value: &Value) -> String {
    let mut out = String::new();
    block(&mut out, value, 0);
    out
}

fn is_word(text: &str) -> bool {
    static WORD: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^[\p{L}_/(][^\n\r\t:#]*(?::[^\s:#][^\n\r\t:#]*)*$").unwrap_or_else(|e| unreachable!("{e}"))
    });
    const MEANS_SOMETHING: [&str; 9] = ["true", "false", "yes", "no", "on", "off", "null", "y", "n"];
    WORD.is_match(text)
        && !text.ends_with(' ')
        && !text.chars().any(|c| c.is_control() || matches!(c, '\u{85}' | '\u{2028}' | '\u{2029}' | '\u{feff}'))
        && !MEANS_SOMETHING.contains(&text.to_lowercase().as_str())
}

fn scalar(out: &mut String, value: &Value, depth: usize) {
    // Writing to a String cannot fail.
    let _ = match value {
        Value::String(text) if is_word(text) => write!(out, " {text}"),
        Value::String(text) if fits_block(text) => {
            let _ = write!(out, " |-");
            text.lines().try_for_each(|line| {
                if line.is_empty() { writeln!(out).map(drop) } else { write!(out, "\n{:1$}{line}", "", depth * 2) }
            })
        }
        other => write!(out, " {other}"),
    };
    out.push('\n');
}

/// Lines that can be written as they are, one under the other.
fn fits_block(text: &str) -> bool {
    text.contains('\n')
        && !text.contains("\n\n")
        && !text.ends_with('\n')
        && !text.starts_with([' ', '\n'])
        && !text
            .chars()
            .any(|c| c.is_control() && c != '\n' || matches!(c, '\u{85}' | '\u{2028}' | '\u{2029}' | '\u{feff}'))
        && text.lines().all(|l| !l.ends_with(' '))
}

fn block(out: &mut String, value: &Value, depth: usize) {
    let indent = |out: &mut String| out.extend(std::iter::repeat_n(' ', depth * 2));
    match value {
        Value::Object(fields) => {
            for (n, (name, field)) in fields.iter().enumerate() {
                if n > 0 || !out.ends_with("- ") {
                    indent(out);
                }
                let _ = write!(out, "{name}:");
                child(out, field, depth);
            }
        }
        Value::Array(items) => {
            for item in items {
                indent(out);
                out.push('-');
                if matches!(item, Value::Object(f) if !f.is_empty()) {
                    out.push(' ');
                    block(out, item, depth + 1);
                } else {
                    child(out, item, depth);
                }
            }
        }
        other => scalar(out, other, depth),
    }
}

fn child(out: &mut String, value: &Value, depth: usize) {
    match value {
        Value::Object(f) if f.is_empty() => out.push_str(" {}\n"),
        Value::Array(i) if i.is_empty() => out.push_str(" []\n"),
        Value::Object(_) => {
            out.push('\n');
            block(out, value, depth + 1);
        }
        Value::Array(_) => {
            out.push('\n');
            // The dash already sets a list apart.
            block(out, value, depth);
        }
        other => scalar(out, other, depth + 1),
    }
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use serde_json::json;

    use super::*;

    #[test]
    fn what_is_written_is_what_is_read() {
        let value = json!({
            "name": "Net revenue (EUR)", "empty": "", "day": "2026-01-02", "no": "No", "time": "12:30", "n": 3, "f": 0.5,
            "list": ["a", "b: c", "- d", "# e", "è così", "'q'", " lead", "trail ", "a #b", "x:", "1_000", "~", "@x", "%x", "a\tb"],
            "sql": "SELECT 1\n  FROM t\nWHERE a = 'x: y'", "gap": "a\n\nb", "end": "a\n", "odd": "a \nb",
            "deep": [{ "id": "x", "columns": [{ "name": "a" }, {}], "none": [] }, { "id": "y" }], "map": {}, "yes": true, "nothing": null
        });
        let text = write(&value);
        let back: Value = serde_yaml_ng::from_str(&text).unwrap_or_else(|e| panic!("{e}\n{text}"));
        assert_eq!(back, value, "{text}");
        for quoted in ["day: \"2026-01-02\"", "no: \"No\"", "time: \"12:30\""] {
            assert!(text.contains(quoted), "{text}");
        }
        assert!(
            text.contains("name: Net revenue (EUR)\n") && text.contains("sql: |-\n  SELECT 1\n    FROM t\n"),
            "{text}"
        );
    }
}
