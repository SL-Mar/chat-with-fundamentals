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
        .map_err(|_| "Service indisponible ou délai dépassé.")?;
    match res.status().as_u16() {
        200 => (),
        401 | 403 => return Err("Accès refusé. Vérifiez la clé et votre abonnement."),
        402 | 429 => return Err("Quota ou accès au service insuffisant."),
        _ => return Err("Requête refusée. Vérifiez le symbole, le modèle et la couverture."),
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = res.chunk().await.map_err(|_| "Réponse interrompue.")? {
        if bytes.len() + chunk.len() > max {
            return Err("Réponse trop volumineuse.");
        }
        bytes.extend(chunk);
    }
    serde_json::from_slice(&bytes).map_err(|_| "Format de réponse inattendu.")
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
        return Err("Confirmation requise.");
    }
    let units = match r.action.as_str() {
        "prices" => 1,
        "accounts" | "etf" => 10,
        "sector" => 5,
        _ => return Err("Source inconnue."),
    };
    if units != r.units {
        return Err("Le quota confirmé ne correspond pas à la demande.");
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
            return Err("Secteur non reconnu.");
        }
    } else if !symbol(&r.target) {
        return Err("Utilisez le format AAPL.US ou MC.PA.");
    }
    if r.key == "demo"
        && (r.target != "AAPL.US" || !matches!(r.action.as_str(), "accounts" | "prices"))
    {
        return Err("La démonstration utilise AAPL.US.");
    }
    if !(3..=160).contains(&r.key.len())
        || !r
            .key
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_-.".contains(&c))
    {
        return Err("Clé EODHD invalide.");
    }
    if r.key.len() > 7 && r.target.contains(&r.key) {
        return Err("Ne saisissez pas une clé dans le champ symbole.");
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
        return Err("Aucun titre compatible dans cette sélection.");
    }
    Ok(json!(rows))
}
pub async fn load(client: &Client, mut r: Request) -> Check<Value> {
    validate(&r)?;
    let secret = Zeroizing::new(std::mem::take(&mut r.key));
    let name = &r.target;
    let req = match r.action.as_str() {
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
        _ => return Err("Source inconnue."),
    };
    let res = receive(
        req.timeout(Duration::from_secs(30))
            .query(&[("api_token", secret.as_str()), ("fmt", "json")]),
        12_000_000,
    )
    .await?;
    let out = match r.action.as_str() {
        "accounts" => json!(accounts::profile(name, &res)?),
        "prices" => {
            let rows = accounts::bars(&res)?;
            json!({"tape":crate::swing::tape(&rows)?,"bars":rows})
        }
        _ => discovery(&res, r.action == "etf")?,
    };
    if secret.len() >= 8 && out.to_string().contains(secret.as_str()) {
        return Err("Réponse masquée pour protéger la clé.");
    }
    Ok(out)
}
