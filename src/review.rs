//! Forward-only paper review. The only source of membership and ordering is a
//! briefing actually saved at the primary market slot. The ranking is never rerun.
use crate::{
    accounts::{Check, symbol},
    brief,
};
use chrono::{Days, NaiveDate};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

const BAD: &str = "Review unavailable. Check the calendar and saved briefings.";
#[derive(Default)]
struct Sample {
    values: Vec<Value>,
    pending: usize,
    excluded: usize,
}
impl Sample {
    fn summary(&self, area: &str, side: &str, original: bool) -> Value {
        let n = self.values.len();
        let mean = |key: &str| {
            (n > 0).then(|| {
                self.values
                    .iter()
                    .map(|x| x[key].as_f64().unwrap())
                    .sum::<f64>()
                    / n as f64
            })
        };
        let leading = mean("leaders");
        let all = mean("all");
        json!({"area":area,"side":side,"original":original,"count":n,"pending":self.pending,"excluded":self.excluded,
            "all":all,"leaders":leading,"difference":leading.zip(all).map(|(a,b)|a-b),
            "positive":self.values.iter().filter(|x|x["all"].as_f64().unwrap()>0.).count(),
            "details":self.values})
    }
}

// Include the last close known before publication for a revision check.
// Start at the close of the briefing day, never at yesterday's price.
fn window(area: &str, day: NaiveDate, horizon: usize) -> Option<Vec<String>> {
    if !brief::trading(area, day) {
        return None;
    }
    let prior = (1..=10)
        .map(|n| day - Days::new(n))
        .find(|d| brief::trading(area, *d))?;
    let dates: Vec<_> = std::iter::once(prior)
        .chain(
            (0..15)
                .map(|i| day + Days::new(i))
                .filter(|d| brief::trading(area, *d))
                .take(horizon + 1),
        )
        .map(|d| d.to_string())
        .collect();
    (dates.len() == horizon + 2).then_some(dates)
}

fn evaluate(
    db: &Connection,
    area: &str,
    side: &str,
    basket: &Value,
    dates: &[String],
) -> Option<Value> {
    let picks = basket["picks"].as_array()?;
    if picks.len() != 5 {
        return None;
    }
    let mut names = BTreeSet::new();
    let mut returns = vec![];
    let mut stmt=db.prepare_cached("SELECT b.date,b.close FROM bars b
        JOIN sessions s ON s.date=b.date
        WHERE b.code=? AND b.date BETWEEN ? AND ? AND b.volume>0 AND b.flag IS NULL
        AND NOT EXISTS (SELECT 1 FROM splits x WHERE x.code=b.code AND x.date=b.date)
        AND NOT EXISTS (SELECT 1 FROM dividends d WHERE d.code=b.code AND d.date=b.date AND d.amount<>0)
        ORDER BY b.date").ok()?;
    let sign = if side == "long" { 1. } else { -1. };
    for p in picks {
        let ticker = p["symbol"].as_str()?;
        let (code, exchange) = ticker.rsplit_once('.')?;
        if !symbol(ticker)
            || exchange != if area == "fr" { "PA" } else { "US" }
            || !names.insert(ticker)
        {
            return None;
        }
        let mut rows = stmt.query(params![code, &dates[0], dates.last()?]).ok()?;
        let mut prices = vec![];
        while let Some(row) = rows.next().ok()? {
            let close: f64 = row.get(1).ok()?;
            if row.get::<_, String>(0).ok()? != *dates.get(prices.len())?
                || !(1e-8..1e12).contains(&close)
            {
                return None;
            }
            prices.push(close);
        }
        if prices.len() != dates.len()
            || (prices[0] - p["price"].as_f64()?).abs() > prices[0] * 1e-7
        {
            return None;
        }
        returns.push(sign * (prices.last()? / prices[1] - 1.));
    }
    Some(
        json!({"at":dates[1],"end":dates.last()?,"leaders":(returns[0]+returns[1])/2.,
        "all":returns.iter().sum::<f64>()/5.,"symbols":picks.iter().map(|p|&p["symbol"]).collect::<Vec<_>>()}),
    )
}

pub fn review(horizon: usize, today: NaiveDate) -> Check<Value> {
    filtered(horizon, today, "all")
}

pub fn filtered(horizon: usize, today: NaiveDate, regime: &str) -> Check<Value> {
    if !matches!(regime, "all" | "bull" | "bear" | "mixed") {
        return Err(BAD);
    }
    if !(2..=5).contains(&horizon) {
        return Err(BAD);
    }
    let mut groups: BTreeMap<(&str, &str, bool), Sample> = BTreeMap::new();
    let mut rejected = 0;
    let mut connections = BTreeMap::new();
    for name in brief::archives(240) {
        let (area, suffix) = if name.ends_with("0930.json") {
            ("fr", "0930")
        } else {
            ("us", "1530")
        };
        let date = NaiveDate::parse_from_str(&name[..10], "%Y-%m-%d").map_err(|_| BAD)?;
        let Ok(report) = brief::archived(&name) else {
            rejected += 1;
            continue;
        };
        let Some(dates) = window(area, date, horizon) else {
            rejected += 1;
            continue;
        };
        let market = &report[area];
        if report["slot"] != format!("{date}-{suffix}")
            || market["area"] != area
            || market["date"] != dates[0]
            || market["expected"] != dates[0]
            || market["open"] != true
            || !market["original"].is_boolean()
        {
            rejected += 1;
            continue;
        }
        let tone = match market["score"].as_i64() {
            Some(n) if n >= 50 => "bull",
            Some(n) if n <= -50 => "bear",
            Some(_) => "mixed",
            _ => "unknown",
        };
        if regime != "all" && regime != tone {
            continue;
        }
        for side in ["long", "short"] {
            let group = groups
                .entry((area, side, market["original"] == true))
                .or_default();
            if dates.last().unwrap() >= &today.to_string() {
                group.pending += 1;
                continue;
            }
            let conn = connections
                .entry(area)
                .or_insert_with(|| brief::db(area).ok());
            let outcome = market["baskets"]
                .as_array()
                .and_then(|b| b.iter().find(|p| p["side"] == side))
                .and_then(|b| evaluate(conn.as_ref()?, area, side, b, &dates));
            if let Some(value) = outcome {
                group.values.push(value)
            } else {
                group.excluded += 1
            }
        }
    }
    let rows = groups
        .into_iter()
        .map(|((area, side, src), g)| g.summary(area, side, src))
        .collect::<Vec<_>>();
    Ok(json!({"horizon":horizon,"rows":rows,"rejected":rejected}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn primary_close_only_and_no_survivor_bias() {
        let day = NaiveDate::from_ymd_opt(2026, 12, 28).unwrap();
        let dates = window("fr", day, 2).unwrap();
        assert_eq!(
            dates,
            ["2026-12-24", "2026-12-28", "2026-12-29", "2026-12-30"]
        );
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch(
            "CREATE TABLE bars(code,date,close,volume,flag);
            CREATE TABLE sessions(date); CREATE TABLE splits(code,date);
            CREATE TABLE dividends(code,date,amount);",
        )
        .unwrap();
        let picks: Vec<_> = (0..5)
            .map(|i| json!({"symbol":format!("A{i}.PA"),"price":90.}))
            .collect();
        let basket = json!({"picks":picks});
        for (i, d) in dates.iter().enumerate() {
            db.execute("INSERT INTO sessions VALUES(?)", [d]).unwrap();
            for j in 0..5 {
                let end = if j < 2 { 110. } else { 95. };
                db.execute(
                    "INSERT INTO bars VALUES(?,?,?,300000,NULL)",
                    params![format!("A{j}"), d, [90., 100., 99., end][i]],
                )
                .unwrap();
            }
        }
        for (side, direction) in [("long", 1.), ("short", -1.)] {
            let r = evaluate(&db, "fr", side, &basket, &dates).unwrap();
            assert!((r["all"].as_f64().unwrap() - direction * 0.01).abs() < 1e-8);
            assert!((r["leaders"].as_f64().unwrap() - direction * 0.1).abs() < 1e-8)
        }
        let mut revised = basket.clone();
        revised["picks"][3]["price"] = json!(100.);
        assert!(evaluate(&db, "fr", "long", &revised, &dates).is_none());
        db.execute("INSERT INTO splits VALUES('A4',?)", [&dates[2]])
            .unwrap();
        assert!(evaluate(&db, "fr", "long", &basket, &dates).is_none());
        db.execute_batch(
            "DELETE FROM splits; DELETE FROM bars WHERE code='A3' AND date='2026-12-29';",
        )
        .unwrap();
        assert!(evaluate(&db, "fr", "long", &basket, &dates).is_none());
    }
}
