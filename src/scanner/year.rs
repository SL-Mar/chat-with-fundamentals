//! A 52-week high uses daily highs, not the separate 20-session closing extreme.
use crate::{accounts::Check, brief, views};
use chrono::{Datelike, Days, NaiveDate, Weekday};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::collections::BTreeMap;

pub(super) const FIELD: &str = "below52wHighPct";
const HELP: &str = "Use “3 longs within 3% of their 52W high”. Edit additional filters in the preview. The 20-session close is a separate field.";

// Direct, bounded request. Never let a model replace 52 weeks with the short window.
pub(super) fn plan(question: &str) -> Check<Option<Value>> {
    let q = question
        .to_ascii_lowercase()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .replace(['‑', '–', '-'], " ")
        .replace('%', " percent ")
        .replace("weeks", "week")
        .replace("52 week", "52w")
        .replace("52week", "52w")
        .replace("52 w", "52w");
    let nearby = [
        "20 day high",
        "20 session high",
        "20d high",
        "20 closing high",
    ]
    .iter()
    .any(|x| q.contains(x))
        && q.contains("within");
    if !nearby
        && !q.contains("52w")
        && !q.contains("52 week")
        && !q.contains("year")
        && !q.contains("annual")
        && !q.contains("week high")
    {
        return Ok(None);
    }
    if question.split_whitespace().any(|w| {
        w.starts_with(['-', '−'])
            && w.trim_start_matches(['-', '−'])
                .trim_end_matches('%')
                .parse::<f64>()
                .is_ok()
    }) {
        return Err(HELP);
    }
    let text = q
        .trim()
        .trim_end_matches(['.', '?'])
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    let normalized = text
        .trim_start_matches("show me ")
        .trim_start_matches("show ")
        .trim_start_matches("find ")
        .trim_start_matches("pick ")
        .trim_start_matches("top ")
        .replace("no more than", "within")
        .replace("at most", "within")
        .replace("below", "of")
        .replace("off", "of")
        .replace("of their", "of")
        .replace("of the", "of");
    let normalized = normalized
        .replace("20 day high", "20d high")
        .replace("20 session high", "20d high")
        .replace("20 closing high", "20d high");
    let volume = normalized.ends_with("highest volume ratio first");
    let normalized = normalized
        .trim_end_matches("highest volume ratio first")
        .trim_end_matches([',', ' ']);
    let parts = normalized.split_whitespace().collect::<Vec<_>>();
    let [
        number,
        side,
        "within",
        threshold,
        "percent",
        "of",
        horizon @ ("52w" | "20d"),
        "high" | "highs",
    ] = parts.as_slice()
    else {
        return Err(HELP);
    };
    let field = if *horizon == "52w" {
        FIELD
    } else {
        "belowHighPct"
    };
    let sort = if volume { "volumeRatio" } else { field };
    let count = match *number {
        "one" | "1" => 1,
        "two" | "2" => 2,
        "three" | "3" => 3,
        "four" | "4" => 4,
        "five" | "5" => 5,
        _ => return Err(HELP),
    };
    let side = match *side {
        "long" | "longs" => "long",
        "short" | "shorts" => "short",
        _ => return Err(HELP),
    };
    let distance = threshold
        .parse::<f64>()
        .ok()
        .filter(|v| (0.0..=100.0).contains(v))
        .ok_or(HELP)?;
    Ok(Some(
        json!({"supported":true,"count":count,"side":side,"sort":sort,"descending":volume,
        "filters":[{"field":field,"op":"lte","value":distance}]}),
    ))
}

// Historical lookback only. The live cash schedule stays bounded to 2026 and 2027.
// See the NYSE and Euronext calendars in docs/WORKFLOWS.md.
pub(super) fn session(area: &str, d: NaiveDate) -> bool {
    if d.year() != 2025 {
        return brief::trading(area, d);
    }
    if matches!(d.weekday(), Weekday::Sat | Weekday::Sun) {
        return false;
    }
    let md = 100 * d.month() + d.day();
    match area {
        "us" => !matches!(
            md,
            101 | 109 | 120 | 217 | 418 | 526 | 619 | 704 | 901 | 1127 | 1225
        ),
        "it" => !matches!(md, 101 | 418 | 421 | 501 | 815 | 1224 | 1225 | 1226 | 1231),
        _ => !matches!(md, 101 | 418 | 421 | 501 | 1225 | 1226),
    }
}
type Prices = BTreeMap<String, (f64, f64)>;
fn from_cache(db: &Connection, symbol: &str, start: &str, end: &str) -> Option<Prices> {
    let data = views::cached(db, "prices", symbol)?;
    let mut prices = Prices::new();
    for bar in data["value"]["bars"].as_array()?.iter().rev() {
        let d = bar[0].as_str()?;
        if d < start {
            break;
        }
        if d <= end {
            prices.insert(d.to_owned(), (bar[1].as_f64()?, bar[5].as_f64()?));
        }
    }
    Some(prices)
}
fn from_archive(db: &Connection, symbol: &str, start: &str, end: &str) -> Option<Prices> {
    let code = symbol.rsplit_once('.')?.0;
    let mut query=db.prepare_cached("SELECT date,close,high FROM bars WHERE code=? AND date BETWEEN ? AND ? AND flag IS NULL AND volume>0 AND close>0").ok()?;
    query
        .query_map(params![code, start, end], |r| {
            Ok((r.get(0)?, (r.get(1)?, r.get(2)?)))
        })
        .ok()?
        .collect::<rusqlite::Result<Prices>>()
        .ok()
}

fn measure(prices: &Prices, sessions: &[String], close: f64) -> Option<(String, f64, f64)> {
    if sessions.len() < 240 || prices.get(sessions.last()?)?.0 != close {
        return None;
    }
    let mut highest = 0.0;
    let mut date = String::new();
    for d in sessions {
        let &(price, high) = prices.get(d)?;
        if !price.is_finite() || price <= 0.0 || !high.is_finite() || high < price {
            return None;
        }
        if high >= highest {
            highest = high;
            date = d.clone();
        }
    }
    // Keep an exact 3% boundary inclusive despite binary floating-point noise.
    let pct = (((highest - close) / highest) * 1e10).round() / 1e8;
    Some((date, highest, pct))
}

pub(super) fn attach(db: &Connection, report: &mut Value, plan: &Value) -> Check<()> {
    let area = report["area"].as_str().ok_or(super::BAD)?;
    let archive = brief::db(area).ok();
    evaluate(Some(db), archive.as_ref(), report, plan)
}
pub(super) fn historical(archive: &Connection, report: &mut Value, plan: &Value) -> Check<()> {
    evaluate(None, Some(archive), report, plan)
}
fn evaluate(
    cache: Option<&Connection>,
    archive: Option<&Connection>,
    report: &mut Value,
    plan: &Value,
) -> Check<()> {
    if plan["sort"] != FIELD
        && !plan["filters"]
            .as_array()
            .is_some_and(|fs| fs.iter().any(|f| f["field"] == FIELD))
    {
        return Ok(());
    }
    let area = report["area"].as_str().ok_or(super::BAD)?;
    let end = report["date"].as_str().ok_or(super::BAD)?.to_owned();
    let asof = end.parse::<NaiveDate>().map_err(|_| super::BAD)?;
    let start = (asof - Days::new(363)).to_string();
    let sessions: Vec<_> = (0..364)
        .rev()
        .map(|n| asof - Days::new(n))
        .filter(|&day| session(area, day))
        .map(|d| d.to_string())
        .collect();
    if sessions.len() < 240 {
        return Err("A full 52-week session calendar is required.");
    }
    let mut valid = 0;
    let mut total = 0;
    for (symbol, r) in report["audit"]["rows"].as_object_mut().ok_or(super::BAD)? {
        if r["side"].is_null() || (plan["side"] != "both" && r["side"] != plan["side"]) {
            continue;
        }
        total += 1;
        let close = r["price"].as_f64().ok_or(super::BAD)?;
        let result = cache
            .and_then(|db| from_cache(db, symbol, &start, &end))
            .and_then(|bars| measure(&bars, &sessions, close))
            .or_else(|| {
                from_archive(archive?, symbol, &start, &end)
                    .and_then(|bars| measure(&bars, &sessions, close))
            });
        if let Some((date, high, pct)) = result {
            r[FIELD] = json!(pct);
            r["high52w"] = json!(high);
            r["high52wDate"] = json!(date);
            valid += 1;
        }
    }
    report["yearHigh"] =
        json!({"from":start,"end":end,"sessions":sessions.len(),"usable":valid,"total":total});
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_user_query_is_inclusive_nearest_first() {
        let p = plan("3 longs within 3% of their 52W high")
            .unwrap()
            .unwrap();
        assert_eq!(
            p,
            plan("Three longs within 3 percent of the 52-week high.")
                .unwrap()
                .unwrap()
        );
        assert_eq!(
            p["filters"],
            json!([{"field":FIELD,"op":"lte","value":3.0}])
        );
        assert_eq!(p["sort"], FIELD);
        assert_eq!(p["count"], 3);
        assert_eq!(p["descending"], false);
        assert!(plan("3 longs within 3% of their 52W high with high RSI").is_err());
        assert!(plan("3 longs within -3% of their 52W high").is_err());
        assert_eq!(
            plan("3 longs within 3% of their 20 day high")
                .unwrap()
                .unwrap()["sort"],
            "belowHighPct"
        );
        let base = json!({"side":"long","sizeLimit":12,"price":97.,"momentum":0.14,"week":0.01,"day":0.001,"turnover":6e6,"volRatio":1.1,"gapHigh":0.0,"gapLow":0.07});
        let mut rows = json!({"A.US":base,"B.US":base,"C.US":base,"D.US":base});
        rows["A.US"][FIELD] = json!(3.);
        rows["B.US"][FIELD] = json!(1.);
        rows["C.US"][FIELD] = json!(3.01);
        let report = json!({"audit":{"rules":crate::screen::Rules::default(),"rows":rows}});
        let matches = super::super::pool(&report, &p).unwrap();
        assert_eq!(matches.len(), 2);
        assert_eq!(matches[0]["symbol"], "B.US");
        assert_eq!(matches[1]["symbol"], "A.US");
    }
    #[test]
    fn high_requires_actual_daily_highs_and_every_trading_date() {
        let end = NaiveDate::from_ymd_opt(2026, 12, 24).unwrap();
        let dates: Vec<_> = (0..364)
            .rev()
            .map(|n| end - Days::new(n))
            .filter(|&d| session("us", d))
            .map(|d| d.to_string())
            .collect();
        assert_eq!(dates.len(), 251);
        assert_eq!(dates[0], "2025-12-26");
        let mut prices: Prices = dates.iter().cloned().map(|d| (d, (97., 98.))).collect();
        prices.insert("2025-12-24".into(), (97., 170.));
        prices.insert("2026-12-28".into(), (97., 150.));
        prices.insert(dates[0].clone(), (97., 100.));
        assert_eq!(
            measure(&prices, &dates, 97.),
            Some((dates[0].clone(), 100., 3.))
        );
        assert!(measure(&prices, &dates, 96.).is_none());
        prices.remove(&dates[14]);
        assert!(measure(&prices, &dates, 97.).is_none());
        prices.insert(dates[14].clone(), (97., 0.));
        assert!(measure(&prices, &dates, 97.).is_none());
    }
}
