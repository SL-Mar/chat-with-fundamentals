//! Headlines only. Never return article bodies, provider request URLs or tokens.
use crate::{
    accounts::{Check, day, symbol},
    brief,
};
use chrono::{Days, NaiveDate};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::io::Read;

pub fn clean(raw: &Value, through: &str) -> Vec<Value> {
    let mut seen = BTreeSet::new();
    let mut out = vec![];
    for v in raw.as_array().into_iter().flatten().take(100) {
        let Some(date) = v["date"].as_str().and_then(|s| s.get(..10)) else {
            continue;
        };
        let Some(title) = v["title"].as_str().map(str::trim) else {
            continue;
        };
        let Some(link) = v["link"].as_str() else {
            continue;
        };
        if !day(date)
            || date > through
            || title.is_empty()
            || title.len() > 600
            || link.len() > 2048
            || link.chars().any(|c| c.is_control())
        {
            continue;
        }
        let Ok(url) = reqwest::Url::parse(link) else {
            continue;
        };
        let Some(host) = url.domain() else { continue };
        if url.scheme() != "https"
            || !url.username().is_empty()
            || url.password().is_some()
            || !host.contains('.')
            || url.port().is_some()
            || url.query_pairs().any(|(key, _)| {
                matches!(
                    key.to_lowercase().as_str(),
                    "token" | "api_token" | "apikey" | "api_key" | "access_token" | "key"
                )
            })
            || !seen.insert(title.to_lowercase())
        {
            continue;
        }
        let tone = v["sentiment"]["polarity"]
            .as_f64()
            .filter(|n| (-1.0..=1.0).contains(n));
        out.push(json!({"date":date,"title":title,"link":url.as_str(),"host":host.trim_start_matches("www."),"tone":tone}));
    }
    out.sort_by(|a, b| b["date"].as_str().cmp(&a["date"].as_str()));
    out.truncate(12);
    out
}
pub fn recent(rows: &Value, through: &str) -> Value {
    let Ok(end) = NaiveDate::parse_from_str(through, "%Y-%m-%d") else {
        return json!([]);
    };
    let start = (end - Days::new(6)).to_string();
    Value::Array(
        rows.as_array()
            .into_iter()
            .flatten()
            .filter(|row| {
                row["date"]
                    .as_str()
                    .is_some_and(|date| day(date) && date >= start.as_str() && date <= through)
            })
            .cloned()
            .collect(),
    )
}
pub fn merge(a: &Value, b: &Value, through: &str) -> Value {
    let mut stories: Vec<_> = [a, b]
        .into_iter()
        .flat_map(|x| recent(x, through).as_array().cloned().unwrap_or_default())
        .collect();
    stories.sort_by(|x, y| y["date"].as_str().cmp(&x["date"].as_str()));
    let mut seen = BTreeSet::new();
    stories.retain(|v| {
        v["title"]
            .as_str()
            .is_some_and(|title| seen.insert(title.trim().to_lowercase()))
    });
    stories.truncate(12);
    Value::Array(stories)
}

pub fn timeline(mut list: Vec<Value>, from: &str, through: &str) -> Vec<Value> {
    list.sort_by(|x, y| y["date"].as_str().cmp(&x["date"].as_str()));
    let mut seen = BTreeSet::new();
    list.retain(|v| {
        v["date"]
            .as_str()
            .is_some_and(|d| day(d) && d >= from && d <= through)
            && v["title"]
                .as_str()
                .is_some_and(|s| seen.insert(s.trim().to_lowercase()))
    });
    list.truncate(240);
    list
}
pub fn history(t: &str, from: &str, through: &str) -> Vec<Value> {
    let Some((code, exchange)) = t.rsplit_once('.') else {
        return vec![];
    };
    let area = match exchange {
        "PA" => "fr",
        "US" => "us",
        _ => return vec![],
    };
    let Ok(db) = brief::market_path(area) else {
        return vec![];
    };
    let Some(parent) = db.parent() else {
        return vec![];
    };
    let dir = parent.join("raw");
    let Ok(entries) = std::fs::read_dir(&dir) else {
        return vec![];
    };
    let mut dates: Vec<_> = entries
        .flatten()
        .filter(|e| e.file_type().is_ok_and(|f| f.is_dir()))
        .filter_map(|e| e.file_name().to_str().map(String::from))
        .filter(|s| s.as_str() >= from && s.as_str() <= through && day(s))
        .collect();
    dates.sort_unstable_by(|a, b| b.cmp(a));
    let name = format!(
        "news-{}.json.gz",
        code.to_ascii_lowercase().replace('_', "-")
    );
    let mut out = vec![];
    let mut files = 0;
    for date in dates.into_iter().take(400) {
        let path = dir.join(&date).join(&name);
        if !path
            .symlink_metadata()
            .is_ok_and(|m| m.is_file() && m.len() <= 4_000_000)
        {
            continue;
        }
        let Ok(file) = std::fs::File::open(path) else {
            continue;
        };
        let data = flate2::read::GzDecoder::new(file).take(8_000_000);
        if let Ok(v) = serde_json::from_reader(data) {
            out.extend(clean(&v, &date))
        }
        files += 1;
        if files >= 60 {
            break;
        }
    }
    out
}

pub fn local(ticker: &str, asof: &str) -> Check<Value> {
    if !symbol(ticker) || !day(asof) {
        return Err("Invalid ticker or news cutoff.");
    }
    let (code, exchange) = ticker.rsplit_once('.').unwrap();
    let area = match exchange {
        "PA" => "fr",
        "US" => "us",
        _ => return Ok(json!([])),
    };
    let Ok(db) = brief::market_path(area) else {
        return Ok(json!([]));
    };
    let Some(parent) = db.parent() else {
        return Ok(json!([]));
    };
    let stem = code.to_ascii_lowercase().replace('_', "-");
    let end = NaiveDate::parse_from_str(asof, "%Y-%m-%d").map_err(|_| "Invalid news date.")?;
    for n in 0..7 {
        let date = (end - Days::new(n)).to_string();
        let path = parent
            .join("raw")
            .join(&date)
            .join(format!("news-{stem}.json.gz"));
        let Ok(meta) = path.symlink_metadata() else {
            continue;
        };
        if !meta.is_file() || meta.len() > 4_000_000 {
            continue;
        }
        let Ok(file) = std::fs::File::open(&path) else {
            continue;
        };
        let data = flate2::read::GzDecoder::new(file).take(8_000_000);
        if let Ok(v) = serde_json::from_reader(data) {
            let rows = recent(&json!(clean(&v, &date)), asof);
            if rows[0]["date"].is_string() {
                return Ok(rows);
            }
        }
    }
    Ok(json!([]))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn headline_cache_expires_after_seven_dates() {
        let rows = json!([{"date":"2026-03-09"},{"date":"2026-03-08"},{"date":"2026-03-02"},{"date":"2026-03-01"},{}]);
        assert_eq!(
            recent(&rows, "2026-03-08"),
            json!([{"date":"2026-03-08"},{"date":"2026-03-02"}])
        );
    }
    #[test]
    fn headlines_are_scoped_and_plain_data() {
        let mut v = json!({"date":"2026-03-02 12:00:00","title":"Sample","content":"Private","link":"https://example.com/markets"});
        let mut rows = vec![v.clone(), v.clone()];
        v["date"] = json!("2026-03-03");
        v["title"] = json!("Later");
        rows.push(v.clone());
        v["date"] = json!("2026-03-01");
        v["link"] = json!("javascript:alert(1)");
        rows.push(v.clone());
        v["link"] = json!("https://example.com/?token=private");
        rows.push(v);
        let got = clean(&json!(rows), "2026-03-02");
        assert_eq!(got.len(), 1);
        assert!(got[0].get("content").is_none());
        assert_eq!(got[0]["host"], "example.com");
    }
}
