//! Public ECB fixings, requested as one file with no symbols or credentials.
use crate::{
    accounts::{Check, day},
    views,
};
use serde_json::{Value, json};
use std::time::Duration;

const ERROR: &str =
    "No ECB reference rates available. Check the connection or use imported FX prices.";
const URL: &str = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml";

fn parse(xml: &str) -> Check<Value> {
    let doc = roxmltree::Document::parse_with_options(
        xml,
        roxmltree::ParsingOptions {
            nodes_limit: 20000,
            ..Default::default()
        },
    )
    .map_err(|_| ERROR)?;
    let mut rows = json!({});
    for node in doc
        .descendants()
        .filter(|n| n.is_element() && n.tag_name().name() == "Cube")
    {
        let Some(date) = node.attribute("time").filter(|d| day(d)) else {
            continue;
        };
        let mut rates = json!({"EUR":1.0});
        for item in node.children().filter(|n| n.is_element()) {
            let code = item
                .attribute("currency")
                .filter(|s| s.len() == 3 && s.bytes().all(|c| c.is_ascii_uppercase()))
                .ok_or(ERROR)?;
            let value = item
                .attribute("rate")
                .and_then(|v| v.parse::<f64>().ok())
                .filter(|v| (1e-8..1e8).contains(v))
                .ok_or(ERROR)?;
            rates[code] = json!(value);
        }
        if rates["USD"].is_number() {
            rows[date] = rates;
        }
    }
    if rows
        .as_object()
        .is_none_or(|o| o.is_empty() || o.len() > 100)
    {
        return Err(ERROR);
    }
    Ok(rows)
}

pub async fn rates(c: &reqwest::Client, input: Value) -> Check<Value> {
    match input["action"].as_str() {
        Some("read") => Ok(views::cached(&views::db()?, "ecb", "all").unwrap_or(Value::Null)),
        Some("refresh") => {
            let mut r = c
                .get(URL)
                .timeout(Duration::from_secs(18))
                .send()
                .await
                .map_err(|_| ERROR)?;
            if !r.status().is_success() {
                return Err(ERROR);
            }
            let mut xml = vec![];
            while let Some(chunk) = r.chunk().await.map_err(|_| ERROR)? {
                if xml.len() + chunk.len() > 800000 {
                    return Err(ERROR);
                }
                xml.extend_from_slice(&chunk);
            }
            let v = parse(std::str::from_utf8(&xml).map_err(|_| ERROR)?)?;
            views::store("ecb", "all", &v)?;
            Ok(json!({"value":v}))
        }
        _ => Err(ERROR),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_bad_reference_and_keeps_dates_distinct() {
        let src = "<Cube><Cube time='2020-01-03'><Cube currency='USD' rate='1.25'/></Cube></Cube>";
        let v = parse(src).unwrap();
        assert_eq!(v["2020-01-03"]["USD"], 1.25);
        assert!(parse(&src.replace("1.25", "NaN")).is_err());
    }
}
