use crate::accounts::{self, Check, num, string, symbol};
use chrono::{Days, Utc};
use reqwest::{Client, RequestBuilder};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::time::Duration;
use zeroize::Zeroizing;

const API: &str = "https://eodhd.com/api";
pub async fn receive(req: RequestBuilder, max: usize) -> Check<Value> {
    let mut res = req
        .send()
        .await
        .map_err(|_| "Service unavailable or timed out.")?;
    match res.status().as_u16() {
        200 => (),
        401 | 403 => return Err("Access denied. Check the key and your subscription."),
        402 | 429 => return Err("Insufficient quota or service access."),
        _ => return Err("Request rejected. Check the symbol, model and data coverage."),
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = res.chunk().await.map_err(|_| "Response interrupted.")? {
        if bytes.len() + chunk.len() > max {
            return Err("Response too large.");
        }
        bytes.extend(chunk);
    }
    serde_json::from_slice(&bytes).map_err(|_| "Unexpected response format.")
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    pub action: String,
    pub target: String,
    pub key: String,
    pub units: u16,
    pub confirmed: bool,
}
pub fn validate(r: &Request) -> Check<()> {
    if !r.confirmed {
        return Err("Confirmation required.");
    }
    let units = match r.action.as_str() {
        "prices" => 1,
        "news" => 5,
        "spy_hour" if r.target == "SPY.US" => 5,
        "accounts" | "etf" => 10,
        "sector" => 5,
        _ => return Err("Unknown source."),
    };
    if units != r.units {
        return Err("The request exceeds or differs from the confirmed quota.");
    }
    if r.action == "sector" {
        if !matches!(
            r.target.as_str(),
            "Technology"
                | "Healthcare"
                | "Financial Services"
                | "Consumer Cyclical"
                | "Consumer Defensive"
                | "Energy"
                | "Utilities"
                | "Industrials"
                | "Basic Materials"
                | "Communication Services"
                | "Real Estate"
        ) {
            return Err("Unknown sector.");
        }
    } else if !symbol(&r.target) {
        return Err("Use a symbol such as AAPL.US or MC.PA.");
    }
    if r.key == "demo"
        && (r.target != "AAPL.US" || !matches!(r.action.as_str(), "accounts" | "prices"))
    {
        return Err("The demo uses AAPL.US.");
    }
    if r.key.starts_with("sk-")
        || !(3..=160).contains(&r.key.len())
        || !r
            .key
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_-.".contains(&c))
    {
        return Err("Invalid EODHD key.");
    }
    if r.key.len() > 7 && r.target.contains(&r.key) {
        return Err("Keep the API key out of the symbol field.");
    }
    Ok(())
}
pub fn discovery(v: &Value, etf: bool) -> Check<Value> {
    let mut rows: Vec<(String, String, f64)> = vec![];
    if etf {
        let obj = v
            .pointer("/ETF_Data/Holdings")
            .or_else(|| v.get("Holdings"))
            .unwrap_or(v);
        if let Some(items) = obj.as_object() {
            for (k, item) in items {
                let ticker = if symbol(k) {
                    k.clone()
                } else {
                    format!("{}.{}", string(&item["Code"]), string(&item["Exchange"]))
                };
                if symbol(&ticker) {
                    rows.push((
                        ticker,
                        string(&item["Name"]),
                        num(&item["Assets_%"]).unwrap_or(0.),
                    ));
                }
            }
        }
    } else if let Some(items) = v["data"].as_array() {
        for item in items {
            let ticker = format!("{}.US", string(&item["code"]).to_ascii_uppercase());
            if symbol(&ticker) {
                rows.push((
                    ticker,
                    string(&item["name"]),
                    num(&item["market_capitalization"]).unwrap_or(0.),
                ));
            }
        }
    }
    rows.sort_by(|a, b| b.2.total_cmp(&a.2).then(a.0.cmp(&b.0)));
    let mut seen = BTreeSet::new();
    rows.retain(|row| seen.insert(row.0.clone()));
    rows.truncate(50);
    if rows.is_empty() {
        return Err("No supported symbols in this selection.");
    }
    Ok(json!(rows))
}
pub async fn load(client: &Client, mut r: Request) -> Check<Value> {
    if !r.confirmed {
        return Err("Confirmation required.");
    }
    if r.key.is_empty() {
        r.key = crate::credential::local()
            .ok_or("Connect EODHD to load this data.")?
            .to_string();
    }
    let valid = validate(&r);
    let secret = Zeroizing::new(std::mem::take(&mut r.key));
    valid?;
    let name = &r.target;
    let req = match r.action.as_str() {
        "news" => client
            .get(format!("{API}/news"))
            .query(&[("s", name.as_str()), ("limit", "15")]),
        "spy_hour" => {
            let end = Utc::now()
                .date_naive()
                .and_hms_opt(0, 0, 0)
                .unwrap()
                .and_utc()
                .timestamp()
                - 1;
            client.get(format!("{API}/intraday/SPY.US")).query(&[
                ("from", (end - 540 * 86400).to_string()),
                ("to", end.to_string()),
                ("interval", "5m".into()),
            ])
        }
        "accounts" => client.get(format!("{API}/v1.1/fundamentals/{name}")),
        "prices" => {
            let now = Utc::now().date_naive();
            client.get(format!("{API}/eod/{name}")).query(&[
                ("from", (now - Days::new(1000)).to_string()),
                ("to", (now - Days::new(1)).to_string()),
                ("period", "d".into()),
                ("order", "a".into()),
            ])
        }
        "etf" => client
            .get(format!("{API}/v1.1/fundamentals/{name}"))
            .query(&[("filter", "ETF_Data::Holdings")]),
        "sector" => {
            let op = if name.contains(' ') { "match" } else { "=" };
            let filters = json!([["exchange", "=", "us"], ["sector", op, name]]).to_string();
            client.get(format!("{API}/screener")).query(&[
                ("filters", filters.as_str()),
                ("limit", "50"),
                ("sort", "market_capitalization.desc"),
            ])
        }
        _ => return Err("Unknown source."),
    };
    let res = receive(
        req.timeout(Duration::from_secs(30))
            .query(&[("api_token", secret.as_str()), ("fmt", "json")]),
        if r.action == "spy_hour" {
            24_000_000
        } else {
            12_000_000
        },
    )
    .await?;
    let out = match r.action.as_str() {
        "news" => json!(crate::news::clean(
            &res,
            &Utc::now().date_naive().to_string()
        )),
        "spy_hour" => {
            if res.to_string().contains(secret.as_str()) {
                return Err("Response hidden to protect the API key.");
            }
            let mut bars = res;
            let list = bars.as_array_mut().ok_or("Expected an intraday series.")?;
            list.retain(|b| {
                ["timestamp", "open", "high", "low", "close", "volume"]
                    .iter()
                    .all(|k| b[k].is_number())
            });
            return tokio::task::spawn_blocking(move || crate::hourly::study("download", bars))
                .await
                .map_err(|_| "Study interrupted.")?;
        }
        "accounts" => json!(accounts::profile(name, &res)?),
        "prices" => {
            let rows = accounts::bars(&res)?;
            json!({"tape":crate::swing::tape(&rows)?,"bars":rows,
              "review":crate::invalidation::standalone(&r.target,&rows).unwrap_or_else(|e|json!({"problem":e}))})
        }
        _ => discovery(&res, r.action == "etf")?,
    };
    if secret.len() >= 8 && out.to_string().contains(secret.as_str()) {
        return Err("Response hidden to protect the API key.");
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hourly_requires_exact_consent_and_symbol() {
        let mut req = Request {
            action: "spy_hour".into(),
            target: "SPY.US".into(),
            units: 5,
            key: "fixture".into(),
            confirmed: true,
        };
        assert!(validate(&req).is_ok());
        req.confirmed = false;
        assert!(validate(&req).is_err());
        req.confirmed = true;
        req.units = 1;
        assert!(validate(&req).is_err());
        req.units = 5;
        req.target = "QQQ.US".into();
        assert!(validate(&req).is_err());
    }
}
