//! Auditable end-of-day filters. An LLM can comment on these results but does
//! not supply market numbers, eligibility, sizing or instructions to a broker.
use crate::{book, chart, market};
use anyhow::{Context, Result, ensure};
use chrono::{Duration, Utc};
use rusqlite::Connection;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

fn num(q: &Value, k: &str) -> f64 {
    q[k].as_f64().unwrap_or(0.)
}
fn string<'a>(q: &'a Value, k: &str) -> &'a str {
    q[k].as_str().unwrap_or("")
}
fn listed(v: &Value, key: &str) -> bool {
    v.as_array().is_some_and(|a| a.iter().any(|e| e == key))
}

fn discontinuity(bars: &[chart::Bar]) -> bool {
    bars.iter()
        .rev()
        .take(64)
        .collect::<Vec<_>>()
        .windows(2)
        .any(|w| (w[0].close / w[1].close - 1.).abs() >= 0.15)
}

fn cached_deal(events: &Value) -> bool {
    events["news"].as_array().is_some_and(|list| {
        list.iter().any(|x| {
            let t = string(x, "title").to_lowercase();
            [
                "takeover",
                "to acquire",
                "to be acquired",
                "merger",
                "going private",
                "tender offer",
                "buyout",
            ]
            .iter()
            .any(|w| t.contains(w))
        })
    })
}

pub fn scan(db: &Connection, s: &str, demo: bool, p: &Value) -> Result<Value> {
    let u = market::universe(db)?;
    let held = book::state(db, s)?;
    let open = held["trades"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|t| t["status"] == "Open" || t["status"] == "Planned")
        .map(|t| string(t, "symbol"))
        .collect::<BTreeSet<_>>();
    let limit = p["count"].as_u64().unwrap_or(3);
    let days = p["days"].as_u64().unwrap_or(5);
    ensure!(
        (1..=6).contains(&limit) && (1..=30).contains(&days),
        "Use 1–6 stocks and 1–30 trading sessions"
    );
    let region = string(p, "region");
    let filter = string(p, "sector").to_lowercase();
    ensure!(matches!(region, "US" | "PA" | ""), "Use US or Paris");
    let min_turnover = if demo {
        0.0
    } else {
        p["turnover"].as_f64().unwrap_or(50e6).max(10e6)
    };
    let today = Utc::now().date_naive();
    let through = (today + Duration::days(days as i64 * 2 + 3)).to_string();
    let from = today.to_string();
    let mut events = BTreeMap::<String, Value>::new();
    let mut q = db.prepare("SELECT symbol,body FROM catalysts")?;
    for row in q.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))? {
        let (k, v) = row?;
        events.insert(k, serde_json::from_str(&v)?);
    }
    let mut pool = vec![];
    let mut reasons = BTreeMap::<&str, usize>::new();
    let mut scanned = 0;
    for q in u["rows"].as_array().unwrap() {
        let sym = string(q, "symbol");
        let sector = string(q, "sector");
        if sym == "SPY.US" || (!region.is_empty() && !sym.ends_with(&format!(".{region}"))) {
            continue;
        }
        scanned += 1;
        let price = num(q, "price");
        let vol = 100. * num(q, "atr") / price;
        let event = events.get(sym).unwrap_or(&Value::Null);
        let near = [
            string(&held["watch"][sym], "earnings"),
            string(event, "earnings"),
        ]
        .iter()
        .any(|d| *d >= from.as_str() && *d <= through.as_str());
        let trend = string(q, "trend");
        let rejection = if !matches!(string(q, "status"), "Current" | "Demo") {
            Some("date or quality")
        } else if open.contains(sym) || listed(&p["exclude"], sym) {
            Some("already held or excluded")
        } else if listed(&p["avoid"], sector)
            || (!filter.is_empty() && !sector.to_lowercase().contains(&filter))
        {
            Some("sector filter")
        } else if near {
            Some("earnings window")
        }
        // Public deal announcements are listed and dated in the source notes.
        else if matches!(sym, "BRZE.US" | "ADT.US") || cached_deal(event) {
            Some("deal review")
        } else if !(matches!(trend, "Pullback" | "Breakout")
            || (p["rule"] == "Uptrend" && trend == "Uptrend"))
            || (!string(p, "rule").is_empty() && p["rule"] != trend)
        {
            Some("setup")
        } else if num(q, "turnover") < min_turnover {
            Some("liquidity")
        } else if (!demo
            && (!(0.85..=7.).contains(&vol) || num(q, "strength") <= 0. || num(q, "month") <= 0.))
            || vol <= 0.
        {
            Some("momentum or volatility")
        } else if !demo && discontinuity(&market::adjusted(&market::bars(db, sym)?)) {
            Some("large daily move")
        } else {
            None
        };
        if let Some(reason) = rejection {
            *reasons.entry(reason).or_default() += 1;
            continue;
        }
        let mut row = q.clone();
        let score = num(q, "month") / vol;
        row["rankValue"] = json!(score);
        row["atrPct"] = json!(vol);
        row["earnings"] = json!(if !string(&held["watch"][sym], "earnings").is_empty() {
            string(&held["watch"][sym], "earnings")
        } else {
            string(event, "earnings")
        });
        pool.push(row);
    }
    pool.sort_by(|a, b| {
        num(b, "rankValue")
            .total_cmp(&num(a, "rankValue"))
            .then_with(|| string(a, "symbol").cmp(string(b, "symbol")))
    });
    let mut sectors = BTreeSet::new();
    let count = pool.len();
    let mut picked = vec![];
    for q in pool {
        let sector = string(&q, "sector");
        if !demo && filter.is_empty() && !sectors.insert(sector.to_owned()) {
            continue;
        }
        picked.push(q);
        if picked.len() == limit as usize {
            break;
        }
    }
    Ok(
        json!({"rows":picked,"scanned":scanned,"matched":count,"rejected":reasons,"days":days,"count":limit,"region":region,
        "through":through,"turnover":min_turnover,"us":u["us"],"fr":u["fr"]}),
    )
}

pub fn candles(db: &mut Connection, s: &str, demo: bool, p: &Value) -> Result<Value> {
    let sym = book::text(p, "symbol", 24)?;
    let period = p["period"].as_u64().unwrap_or(63) as usize;
    ensure!(
        matches!(period, 0 | 21 | 63 | 126),
        "Choose 21, 63 or 126 sessions"
    );
    let bars = market::adjusted(&market::bars(db, sym)?);
    ensure!(bars.len() >= period, "Insufficient history");
    let q = market::one(db, sym)?;
    ensure!(
        q["date"] == bars.last().context("Missing data")?.date,
        "Prices changed. Ask again."
    );
    let period = if period == 0 { bars.len() } else { period };
    let id = if p["archive"] == true {
        Some(chart::save(db, s, demo, sym, period, "chat")?)
    } else {
        None
    };
    Ok(json!({"chart":id,"quote":q,"bars":&bars[bars.len()-period..]}))
}

// One snapshot for the desk, including names with fewer than 126 bars. Use
// the chart's adjustment convention and the same exchange close cutoffs.
pub fn trend_bars(db: &mut Connection, p: &Value) -> Result<Value> {
    let symbols = p["symbols"].as_array().context("Missing symbols")?;
    ensure!(symbols.len() <= 64, "Too many trend charts");
    let tx = db.transaction()?;
    let mut stocks = json!({});
    for symbol in symbols {
        let sym = symbol.as_str().context("Invalid symbol")?;
        ensure!(sym.len() <= 32, "Invalid symbol");
        if !tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM instruments WHERE symbol=?)",
            [sym],
            |r| r.get::<_, bool>(0),
        )? {
            continue;
        }
        let q = market::one(&tx, sym)?;
        let raw = market::bars(&tx, sym)?;
        let bars = market::adjusted(&raw[raw.len().saturating_sub(126)..]);
        stocks[sym] = json!({"quote":q,"bars":bars});
    }
    let now = Utc::now();
    Ok(
        json!({"stocks":stocks, "us":market::expected(true, now), "fr":market::expected(false, now)}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn booking_is_atomic_and_respects_combined_risk() {
        let mut db = crate::open_db(":memory:", true).unwrap();
        chart::seed(&mut db).unwrap();
        let mut req = json!({"op":"drafts","items":[
            {"symbol":"ATLAS.US","entry":100,"stop":90,"target":124,"fx":1.0},
            {"symbol":"TIDE.PA","entry":100,"stop":90,"target":124,"fx":1.0}]});
        let mut cfg = book::state(&db, "x").unwrap()["prefs"].clone();
        cfg["op"] = json!("prefs");
        cfg["heat"] = json!(0.5);
        book::action(&mut db, "x", &cfg).unwrap();
        let r = book::group(&mut db, "x", &req).unwrap();
        assert_eq!(r["plans"][0]["qty"], 6);
        assert!(num(&r, "risk") <= 125.);
        req["items"] = r["plans"].clone();
        req["op"] = json!("save_plans");
        req["items"][0]["idea"] = json!("first");
        assert!(book::group(&mut db, "x", &req).is_err());
        req["checked"] = json!(true);
        assert!(book::group(&mut db, "x", &req).is_err());
        assert_eq!(book::state(&db, "x").unwrap()["totals"]["planned"], 0);
        req["items"][1]["idea"] = json!("second");
        assert_eq!(
            book::group(&mut db, "x", &req).unwrap()["ids"]
                .as_array()
                .unwrap()
                .len(),
            2
        );
        assert!(book::group(&mut db, "x", &req).is_err());
        assert_eq!(book::state(&db, "x").unwrap()["totals"]["planned"], 2);
    }
    #[test]
    fn dated_earnings_and_deal_filters() {
        let mut db = crate::open_db(":memory:", true).unwrap();
        chart::seed(&mut db).unwrap();
        let p = json!({"count":6});
        assert!(
            scan(&db, "x", true, &p).unwrap()["rows"]
                .as_array()
                .unwrap()
                .iter()
                .any(|q| q["symbol"] == "SWING-DEMO.US")
        );
        book::action(&mut db,"x",&json!({"op":"watch","symbol":"SWING-DEMO.US","earnings":Utc::now().date_naive().to_string()})).unwrap();
        assert!(
            !scan(&db, "x", true, &p).unwrap()["rows"]
                .as_array()
                .unwrap()
                .iter()
                .any(|q| q["symbol"] == "SWING-DEMO.US")
        );
        assert!(cached_deal(
            &json!({"news":[{"title":"Company to be acquired"}]})
        ));
    }
}
