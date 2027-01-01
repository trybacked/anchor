//! JSON Schema in the subset every provider enforces.

use schemars::JsonSchema;
use schemars::generate::SchemaSettings;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value, json};

/// Validation keywords providers ignore or refuse. serde checks the reply anyway.
const DROPPED: &[&str] =
    &["$schema", "title", "default", "examples", "format", "minimum", "maximum", "minLength", "maxLength"];

pub(crate) fn strict<T: JsonSchema>() -> Value {
    let mut settings = SchemaSettings::draft2020_12();
    settings.inline_subschemas = true;
    restrict(settings.into_generator().into_root_schema_for::<T>().to_value())
}

fn restrict(node: Value) -> Value {
    match node {
        Value::Array(items) => Value::Array(items.into_iter().map(restrict).collect()),
        Value::Object(object) => restrict_object(object),
        other => other,
    }
}

fn restrict_object(object: Map<String, Value>) -> Value {
    // Documented enums come as `oneOf` constants: a plain `enum` says the same.
    if let Some(Value::Array(variants)) = object.get("oneOf") {
        let constants: Vec<_> = variants.iter().filter_map(|v| v.get("const").cloned()).collect();
        if constants.len() == variants.len() {
            return json!({ "type": "string", "enum": constants });
        }
    }
    let mut out = Map::new();
    for (key, value) in object {
        if DROPPED.contains(&key.as_str()) {
            continue;
        }
        let value = match (key.as_str(), value) {
            ("properties", Value::Object(fields)) => {
                Value::Object(fields.into_iter().map(|(name, field)| (name, restrict(field))).collect())
            }
            (_, value) => restrict(value),
        };
        out.insert(if key == "oneOf" { "anyOf".into() } else { key }, value);
    }
    if let Some(Value::Object(fields)) = out.get("properties") {
        let required: Vec<_> = fields.keys().cloned().map(Value::String).collect();
        out.insert("required".into(), Value::Array(required));
        out.insert("additionalProperties".into(), Value::Bool(false));
    }
    Value::Object(out)
}

/// Added to the instructions when a model cannot be held to the schema.
pub(crate) fn instructions(schema: &Value) -> String {
    format!(
        "\n\nReply with exactly one JSON object and nothing else: no prose, no Markdown fences. \
         It must conform to this JSON Schema:\n{schema}"
    )
}

/// Reads a reply that should be one JSON object, tolerating fences and prose around it.
pub(crate) fn parse<T: DeserializeOwned>(reply: &str) -> serde_json::Result<T> {
    serde_json::from_str(reply.trim()).or_else(|error| match (reply.find('{'), reply.rfind('}')) {
        (Some(start), Some(end)) if start < end => serde_json::from_str(&reply[start..=end]),
        _ => Err(error),
    })
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use super::*;
    use crate::prompts::{AskPlan, DocumentFindings, MetricProposals, TableSemantics};

    fn check(node: &Value) {
        match node {
            Value::Object(object) => {
                for key in object.keys() {
                    assert!(
                        !matches!(key.as_str(), "$ref" | "$defs" | "oneOf" | "format"),
                        "unsupported keyword {key}"
                    );
                }
                if let Some(Value::Object(fields)) = object.get("properties") {
                    assert_eq!(object["additionalProperties"], json!(false));
                    assert_eq!(object["required"].as_array().unwrap().len(), fields.len());
                }
                object.values().for_each(check);
            }
            Value::Array(items) => items.iter().for_each(check),
            _ => {}
        }
    }

    #[test]
    fn every_schema_is_strict_everywhere() {
        check(&strict::<DocumentFindings>());
        check(&strict::<TableSemantics>());
        check(&strict::<MetricProposals>());
        check(&strict::<AskPlan>());
    }

    #[test]
    fn replies_may_be_wrapped() {
        let value: Value = parse("Sure!\n```json\n{\"a\": 1}\n```").unwrap();
        assert_eq!(value, json!({ "a": 1 }));
        assert!(parse::<Value>("no json here").is_err());
    }
}
