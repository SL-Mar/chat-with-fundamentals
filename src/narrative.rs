//! The briefing writer has no access to the order of picks, trading plans,
//! account data, provider keys, article text or browser-supplied prompts.
use crate::{accounts::Check, chat, data::receive};
use reqwest::Client;
use serde_json::{Value, json};
use std::time::Duration;

pub fn basis(report: &Value) -> Value {
    let mut inputs = Vec::new();
    for (m, market) in [("fr", "France"), ("us", "United States")] {
        let b = &report[m];
        if b["score"].is_null() {
            continue;
        }
        let mut groups = b["heatmap"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|s| {
                let name = s["sector"].as_str()?;
                if name == "Unclassified"
                    || name.len() > 60
                    || !name
                        .chars()
                        .all(|c| c.is_alphabetic() || " +-&/".contains(c))
                {
                    return None;
                }
                Some((name, s["mean"][1].as_f64()?))
            })
            .collect::<Vec<_>>();
        groups.sort_by(|x, y| x.1.total_cmp(&y.1));
        let sign = |f: f64| {
            if f > 0. {
                "rose"
            } else if f < 0. {
                "fell"
            } else {
                "flat"
            }
        };
        let majority = |v: &Value| match (v.as_i64().unwrap_or_default() * 2)
            .cmp(&b["coverage"].as_i64().unwrap_or_default())
        {
            std::cmp::Ordering::Greater => "majority",
            std::cmp::Ordering::Less => "minority",
            _ => "half",
        };
        inputs.push(json!({"market":market, "tone":b["tone"], "benchmarkDay":sign(b["trend"][0].as_f64().unwrap_or_default()),
            "benchmarkWeek":sign(b["trend"][1].as_f64().unwrap_or_default()),"advancing":majority(&b["up"]),"aboveMovingAverage":majority(&b["above"]),
            "strongestSectorWeek":groups.last().map(|x|x.0),"weakestSectorWeek":groups.first().map(|x|x.0),"stale":b["date"]!=b["expected"]}));
    }
    json!(inputs)
}

const GUIDE: &str = "Write a concise market briefing in plain English. Give two short sentences, at most forty words in total. Lead with the main contrast or shared sentiment between available markets, naming each market. Explain what breadth confirms or contradicts, or a notable sector divergence. Respect the supplied tone. Use only these observations at the stated closes. No forecasts, recommendations, invented causes, numbers, dates, markdown, or commentary about missing markets. Respond as JSON with one string field named summary.";

fn parse(v: &Value) -> Check<String> {
    let error = "No verified local commentary. Showing the measured signals.";
    if v["done"] != true || v["done_reason"] == "length" {
        return Err(error);
    }
    let text: Value =
        serde_json::from_str(v["message"]["content"].as_str().ok_or(error)?).map_err(|_| error)?;
    let s = text["summary"]
        .as_str()
        .ok_or(error)?
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    if !(20..=360).contains(&s.len())
        || s.contains(['<', '>', '%', '$', '{', '}', '#', '*'])
        || s.chars().any(|c| c.is_numeric())
        || s.to_lowercase().contains("http")
        || s.to_lowercase()
            .split(|c: char| !c.is_alphabetic())
            .any(|w| {
                matches!(
                    w,
                    "buy"
                        | "sell"
                        | "guaranteed"
                        | "recommend"
                        | "target"
                        | "should"
                        | "must"
                        | "tomorrow"
                )
            })
    {
        return Err(error);
    }
    Ok(s)
}
pub async fn write(c: &Client, model: &str, inputs: &Value) -> Check<String> {
    if inputs.as_array().is_none_or(Vec::is_empty) {
        return Err("Market breadth is unavailable.");
    }
    chat::verify(c, model).await?;
    let payload = json!({"model":model, "messages":[{"role":"system","content":GUIDE},{"role":"user","content":inputs.to_string()}],
        "format":{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"]},
        "stream":false,"think":false,"keep_alive":0,"options":{"temperature":0.0,"seed":3,"num_ctx":2048,"num_predict":150}});
    let result = receive(
        c.post(format!("{}/chat", chat::LOCAL))
            .timeout(Duration::from_secs(
                if std::env::var_os("CWF_CPU_ONLY").is_some() {
                    150
                } else {
                    60
                },
            ))
            .json(&chat::generation(payload)),
        24000,
    )
    .await?;
    parse(&result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_aggregate_signals_reach_writer() {
        let b = json!({"fr":{"score":0,"tone":"Mixed","baskets":"secret","headlines":"secret",
            "heatmap":[{"sector":"Banks","members":["secret"],"mean":[0,0.02]}]},"us":{"error":"secret"}});
        let v = basis(&b);
        assert!(!v.to_string().contains("secret"));
        assert_eq!(v.as_array().unwrap().len(), 1);
        assert_eq!(v[0]["strongestSectorWeek"], "Banks");
    }
    #[test]
    fn limit_untrusted_prose() {
        let reply =
            |s: &str| json!({"done":true,"message":{"content":json!({"summary":s}).to_string()}});
        assert!(parse(&reply("France was mixed as market breadth weakened.")).is_ok());
        for s in [
            "Buy industrials while breadth improves.",
            "<b>France was mixed.</b>",
            "US shares gained 15 percent.",
            "",
        ] {
            assert!(parse(&reply(s)).is_err());
        }
    }
}
