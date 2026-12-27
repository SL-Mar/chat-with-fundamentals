use crate::{chart::Bar, log, now};
use anyhow::{Context, Result, ensure};
use chrono::{DateTime, Datelike, Duration, NaiveDate, Timelike, Utc};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde::Deserialize;
use serde_json::{Value, json};
use std::process::Command;

pub fn init(db: &Connection) -> Result<()> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS company_data(symbol TEXT PRIMARY KEY,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS instruments(symbol TEXT PRIMARY KEY,stats TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feed(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS research(id INTEGER PRIMARY KEY,session TEXT,at TEXT,symbol TEXT,kind TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS catalysts(symbol TEXT PRIMARY KEY,at TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS watch(session TEXT,symbol TEXT,alert REAL,below REAL,earnings TEXT,idea TEXT,PRIMARY KEY(session,symbol));")?;
    let mut missing=db.prepare("SELECT symbol,currency,bars,source FROM series WHERE symbol NOT IN (SELECT symbol FROM instruments)")?;
    for row in missing.query_map([], |r| {
        Ok((
            r.get::<_, String>(0)?,
            r.get::<_, String>(1)?,
            r.get::<_, String>(2)?,
            r.get::<_, String>(3)?,
        ))
    })? {
        let (symbol, currency, raw, source) = row?;
        index(
            db,
            &symbol,
            &currency,
            &serde_json::from_str::<Vec<Bar>>(&raw)?,
            &json!({}),
            &source,
        )?;
    }
    Ok(())
}

pub fn adjusted(bars: &[Bar]) -> Vec<Bar> {
    if !bars.iter().all(|b| b.adjusted_close.is_some()) {
        return bars.to_vec();
    }
    let anchor = bars
        .last()
        .and_then(|b| b.adjusted_close.map(|a| b.close / a))
        .unwrap_or(1.0);
    bars.iter()
        .map(|b| {
            let factor = b.adjusted_close.map_or(1.0, |v| v / b.close * anchor);
            Bar {
                date: b.date.clone(),
                open: b.open * factor,
                high: b.high * factor,
                low: b.low * factor,
                close: b.close * factor,
                volume: b.volume,
                adjusted_close: b.adjusted_close,
            }
        })
        .collect()
}

fn avg(a: &[Bar], n: usize) -> Option<f64> {
    (a.len() >= n).then(|| a[a.len() - n..].iter().map(|b| b.close).sum::<f64>() / n as f64)
}
pub fn atr(a: &[Bar]) -> Option<f64> {
    (a.len() > 14).then(|| {
        a[a.len() - 15..]
            .windows(2)
            .map(|w| w[1].high.max(w[0].close) - w[1].low.min(w[0].close))
            .sum::<f64>()
            / 14.0
    })
}
pub fn ret(a: &[Bar], n: usize) -> Option<f64> {
    (a.len() > n).then(|| (a.last().unwrap().close / a[a.len() - 1 - n].close - 1.0) * 100.0)
}
fn rsi(a: &[Bar]) -> Option<f64> {
    if a.len() < 15 {
        return None;
    }
    let (mut gain, mut loss) = (0.0, 0.0);
    for (i, pair) in a.windows(2).enumerate() {
        let d = pair[1].close - pair[0].close;
        let old = if i < 14 { 1.0 } else { 13.0 / 14.0 };
        gain = gain * old + d.max(0.0) / 14.0;
        loss = loss * old + (-d).max(0.0) / 14.0;
    }
    Some(if gain + loss == 0.0 {
        50.0
    } else {
        100.0 * gain / (gain + loss)
    })
}
pub fn setup(a: &[Bar]) -> &'static str {
    if a.len() < 200 {
        return "Short history";
    }
    let b = a.last().unwrap();
    let date20 = &a[a.len() - 21..a.len() - 1];
    let resistance = date20.iter().map(|b| b.high).fold(0., f64::max);
    let volume = date20.iter().map(|b| b.volume as f64).sum::<f64>() / 20.0;
    let (fast, slow) = (avg(a, 50).unwrap(), avg(a, 200).unwrap());
    if b.close <= fast || fast <= slow {
        return "Below trend";
    }
    if b.close > resistance && b.volume as f64 >= 1.5 * volume && volume > 0.0 {
        return "Breakout";
    }
    if (b.close / avg(a, 20).unwrap() - 1.0).abs() <= 0.03 {
        return "Pullback";
    }
    "Uptrend"
}
pub fn index(
    db: &Connection,
    symbol: &str,
    currency: &str,
    bars: &[Bar],
    meta: &Value,
    source: &str,
) -> Result<()> {
    let b = bars.last().context("missing bars")?;
    let years = meta["annual"].as_array().cloned().unwrap_or_default();
    db.execute(
        "INSERT OR REPLACE INTO company_data(symbol,body) VALUES(?,?)",
        params![symbol, serde_json::to_string(&years)?],
    )?;
    let a = adjusted(bars);
    let prev = if a.len() > 21 {
        &a[a.len() - 21..a.len() - 1]
    } else {
        &a[..a.len() - 1]
    };
    let v = prev.iter().map(|x| x.volume as f64).sum::<f64>() / prev.len().max(1) as f64;
    let turnover = bars
        .iter()
        .rev()
        .take(20)
        .map(|p| p.volume as f64 * p.close)
        .sum::<f64>()
        / bars.len().min(20) as f64;
    let quality = if bars.iter().any(|b| b.adjusted_close.is_some())
        && bars.iter().any(|b| b.adjusted_close.is_none())
    {
        "Mixed adjustments"
    } else if meta["recent_bad"] == true || b.volume == 0 {
        "Check data"
    } else if bars
        .iter()
        .rev()
        .take(201)
        .collect::<Vec<_>>()
        .windows(2)
        .any(|p| (p[0].close / p[1].close - 1.0).abs() > 0.45 && p[0].adjusted_close.is_none())
    {
        "Check split"
    } else if a
        .iter()
        .rev()
        .take(201)
        .collect::<Vec<_>>()
        .windows(2)
        .any(|p| (p[0].close / p[1].close - 1.).abs() > 0.55)
    {
        "Check move"
    } else {
        ""
    };
    let trend = setup(&a);
    let stats = json!({"symbol":symbol,"ccy":currency,"source":source,"name":meta["name"],"sector":meta["sector"],
        "industry":meta["industry"],"date":b.date,"price":b.close,"volume":b.volume,"turnover":turnover,
        "change":ret(&a,1),"month":ret(&a,21),"strength":ret(&a,63),"ma20":avg(&a,20),"ma50":avg(&a,50),"ma200":avg(&a,200),
        "atr":atr(&a),"rsi":rsi(&a),"rv":if v>0.0{Some(b.volume as f64/v)}else{None},
        "high20":prev.iter().map(|b|b.high).reduce(f64::max),"low20":prev.iter().map(|b|b.low).reduce(f64::min),
        "quality":quality,"trend":trend,"fund":meta["fund"],"fundDate":meta["fundamentals_date"],
        "history":bars.len(),"discarded":meta["invalid"],"adjusted":bars.iter().all(|b|b.adjusted_close.is_some())});
    db.execute(
        "INSERT OR REPLACE INTO instruments VALUES(?,?)",
        params![symbol, stats.to_string()],
    )?;
    Ok(())
}

#[derive(Deserialize)]
struct Quote {
    symbol: String,
    currency: String,
    meta: Value,
    bars: Vec<Bar>,
}

pub fn sync(db: &mut Connection, session: &str) -> Result<Value> {
    ensure!(
        !db.query_row("SELECT demo FROM mode", [], |r| r.get::<_, bool>(0))?,
        "Use the research desk for EODHD"
    );
    let child = Command::new("/usr/bin/python3")
        .args(["-I", "-B", "-c", include_str!("../support/market.py")])
        .output()?;
    ensure!(
        child.status.success(),
        "Local EODHD cache unavailable. Existing data retained."
    );
    let mut rows = std::str::from_utf8(&child.stdout)?.lines();
    let mut info: Value = serde_json::from_str(rows.next().context("missing header")?)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let mut count = 0;
    let mut dates = std::collections::BTreeMap::new();
    tx.execute_batch("CREATE TEMP TABLE current_feed(symbol TEXT PRIMARY KEY);")?;
    for line in rows {
        let q: Quote = serde_json::from_str(line)?;
        ensure!(
            q.symbol.len() <= 24
                && q.symbol
                    .bytes()
                    .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || b".-".contains(&b)),
            "invalid feed symbol"
        );
        let Some(last) = q.bars.last() else { continue };
        *dates.entry(last.date.clone()).or_insert(0) += 1;
        tx.execute("INSERT INTO current_feed VALUES(?)", [&q.symbol])?;
        tx.execute("INSERT OR REPLACE INTO series(symbol,currency,source,bars,imported) VALUES(?,?,'EODHD',?,?)",
                   params![q.symbol,q.currency,serde_json::to_string(&q.bars)?,info["updated"].as_str()])?;
        index(&tx, &q.symbol, &q.currency, &q.bars, &q.meta, "EODHD")?;
        count += 1;
    }
    ensure!(
        count > 0 && count * 10 >= info["symbols"].as_u64().unwrap_or(0) * 9,
        "incomplete market snapshot"
    );
    // Preserve removed names for historical charts, mark them outside the latest universe.
    tx.execute("UPDATE instruments SET stats=json_set(stats,'$.quality','Outside universe') WHERE symbol IN
         (SELECT symbol FROM series WHERE source='EODHD' AND symbol NOT IN (SELECT symbol FROM current_feed))",[])?;
    tx.execute("DROP TABLE temp.current_feed", [])?;
    info["loaded"] = json!(count);
    info["received"] = json!(now());
    info["dates"] = json!(dates);
    tx.execute(
        "INSERT OR REPLACE INTO feed VALUES('snapshot',?)",
        [info.to_string()],
    )?;
    log(
        &tx,
        session,
        "market",
        &format!(
            "EODHD · {count} series · scheduled cache {}",
            info["updated"].as_str().unwrap_or("")
        ),
    )?;
    tx.commit()?;
    Ok(info)
}

pub fn feed(db: &Connection) -> Result<Value> {
    let raw: Option<String> = db
        .query_row("SELECT value FROM feed WHERE key='snapshot'", [], |r| {
            r.get(0)
        })
        .optional()?;
    Ok(serde_json::from_str(raw.as_deref().unwrap_or("{}"))?)
}

fn sunday(year: i32, m: u32, last: bool, second: bool) -> u32 {
    let mut d = if last {
        NaiveDate::from_ymd_opt(year, m + 1, 1)
            .unwrap()
            .pred_opt()
            .unwrap()
    } else {
        NaiveDate::from_ymd_opt(year, m, 1).unwrap()
    };
    while d.weekday() != chrono::Weekday::Sun {
        d = if last { d.pred_opt() } else { d.succ_opt() }.unwrap()
    }
    d.day() + if second { 7 } else { 0 }
}

// Exchange dates for the supported near-term calendar, including half sessions.
pub fn expected(us: bool, t: DateTime<Utc>) -> Option<String> {
    let year = t.year();
    if !(2026..=2027).contains(&year) {
        return None;
    }
    let md = t.month() * 100 + t.day();
    let (summer, half) = if us {
        (
            (300 + sunday(year, 3, false, true)..1100 + sunday(year, 11, false, false))
                .contains(&md),
            matches!((year, md), (2026, 1127 | 1224) | (2027, 1126)),
        )
    } else {
        (
            (300 + sunday(year, 3, true, false)..1000 + sunday(year, 10, true, false))
                .contains(&md),
            matches!(md, 1224 | 1231),
        )
    };
    let close = if us {
        if half { 18 * 60 } else { 21 * 60 }
    } else if half {
        13 * 60 + 5
    } else {
        16 * 60 + 35
    };
    let mut d = t.date_naive();
    if t.hour() * 60 + t.minute() < close - u32::from(summer) * 60 {
        d -= Duration::days(1)
    }
    loop {
        let closed = match (us, d.year()) {
            (true, 2026) => [101, 119, 216, 403, 525, 619, 703, 907, 1126, 1225].as_slice(),
            (true, 2027) => [101, 118, 215, 326, 531, 618, 705, 906, 1125, 1224].as_slice(),
            (false, 2026) => [101, 403, 406, 501, 1225].as_slice(),
            (false, 2027) => [101, 326, 329].as_slice(),
            _ => return None,
        };
        if d.weekday().number_from_monday() <= 5 && !closed.contains(&(d.month() * 100 + d.day())) {
            return Some(d.to_string());
        }
        d -= Duration::days(1)
    }
}

fn stamp(mut item: Value, us: &Option<String>, fr: &Option<String>) -> Value {
    let symbol = item["symbol"].as_str().unwrap_or_default();
    let date = if symbol.ends_with(".US") {
        us
    } else if symbol.ends_with(".PA") {
        fr
    } else {
        &None
    };
    let state = if item["source"] == "Synthetic" {
        "Demo"
    } else if date.is_none() {
        "Check calendar"
    } else if item["date"].as_str() != date.as_deref() {
        "Off date"
    } else if item["quality"] != "" {
        item["quality"].as_str().unwrap_or("Check data")
    } else {
        "Current"
    };
    item["status"] = json!(state);
    item["expected"] = json!(date);
    item
}

pub fn universe(db: &Connection) -> Result<Value> {
    let t = Utc::now();
    let us = expected(true, t);
    let fr = expected(false, t);
    let mut stmt = db.prepare("SELECT stats FROM instruments ORDER BY symbol")?;
    let mut items = vec![];
    for raw in stmt.query_map([], |r| r.get::<_, String>(0))? {
        items.push(stamp(serde_json::from_str(&raw?)?, &us, &fr));
    }
    Ok(json!({"rows":items,"feed":feed(db)?,"us":us,"fr":fr}))
}

pub fn one(db: &Connection, symbol: &str) -> Result<Value> {
    let raw: String = db
        .query_row(
            "SELECT stats FROM instruments WHERE symbol=?",
            [symbol],
            |r| r.get(0),
        )
        .context("Unknown symbol")?;
    let t = Utc::now();
    Ok(stamp(
        serde_json::from_str(&raw)?,
        &expected(true, t),
        &expected(false, t),
    ))
}
pub fn bars(db: &Connection, symbol: &str) -> Result<Vec<Bar>> {
    let raw: String = db.query_row("SELECT bars FROM series WHERE symbol=?", [symbol], |r| {
        r.get(0)
    })?;
    Ok(serde_json::from_str::<Vec<Bar>>(&raw)?)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exchange_dates() {
        for (t, want) in [
            ("2026-12-27T09:00:00Z", "2026-12-24"),
            ("2026-12-28T19:00:00Z", "2026-12-24"),
            ("2026-12-28T21:00:00Z", "2026-12-28"),
            ("2027-01-03T11:00:00Z", "2026-12-31"),
            ("2027-07-06T19:58:00Z", "2027-07-02"),
        ] {
            assert_eq!(expected(true, t.parse().unwrap()).as_deref(), Some(want))
        }
        assert_eq!(
            expected(false, "2027-03-29T19:00:00Z".parse().unwrap()).as_deref(),
            Some("2027-03-25")
        );
    }
}
