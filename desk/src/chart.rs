use crate::{ledger, log, now};
use anyhow::{Context, Result, ensure};
use chrono::{Datelike, NaiveDate};
use rand::{Rng, SeedableRng, rngs::StdRng};
use rusqlite::{Connection, TransactionBehavior, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Bar {
    pub date: String,
    pub open: f64,
    pub high: f64,
    pub low: f64,
    pub close: f64,
    pub volume: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub adjusted_close: Option<f64>,
}

pub fn import(
    db: &mut Connection,
    session: &str,
    symbol: &str,
    currency: &str,
    data: Value,
) -> Result<()> {
    import_series(db, session, symbol, currency, data, false)
}

pub fn import_series(
    db: &mut Connection,
    session: &str,
    symbol: &str,
    currency: &str,
    data: Value,
    daily: bool,
) -> Result<()> {
    use rusqlite::OptionalExtension;
    ensure!(
        (1..=24).contains(&symbol.len())
            && symbol
                .bytes()
                .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || b".-".contains(&c)),
        "invalid symbol"
    );
    ensure!(
        currency.len() == 3 && currency.bytes().all(|c| c.is_ascii_uppercase()),
        "expected three-letter currency"
    );
    let mut bars: Vec<Bar> = serde_json::from_value(data)?;
    ensure!(
        (1..=25000).contains(&bars.len()),
        "expected 1 to 25,000 bars"
    );
    bars.sort_by(|a, b| a.date.cmp(&b.date));
    ensure!(
        bars.iter().all(|b| b.adjusted_close.is_some())
            || bars.iter().all(|b| b.adjusted_close.is_none()),
        "Provide adjusted closes for all dates or omit them entirely"
    );
    for (i, b) in bars.iter().enumerate() {
        let day = NaiveDate::parse_from_str(&b.date, "%Y-%m-%d")?;
        ensure!(
            day.to_string() == b.date && (i == 0 || b.date > bars[i - 1].date),
            "invalid or duplicate date"
        );
        ensure!(
            b.low > 0.0
                && b.high < 1.0e10
                && b.adjusted_close.is_none_or(|a| a > 0.0 && a < 1.0e10)
                && b.volume <= 9_007_199_254_740_991
                && b.low <= b.open
                && b.low <= b.close
                && b.high >= b.open
                && b.high >= b.close,
            "invalid OHLCV on {}",
            b.date
        );
    }
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let source = if tx.query_row("SELECT demo FROM mode", [], |r| r.get::<_, bool>(0))? {
        "Synthetic"
    } else if daily {
        let old = tx
            .query_row(
                "SELECT currency,bars FROM series WHERE symbol=?",
                [symbol],
                |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)),
            )
            .optional()?;
        if let Some((ccy, history)) = old {
            ensure!(currency == ccy, "Daily currency changed");
            let prior: Vec<Bar> = serde_json::from_str(&history)?;
            let days: std::collections::HashSet<_> = bars.iter().map(|b| b.date.as_str()).collect();
            ensure!(
                prior.iter().all(|b| days.contains(b.date.as_str())),
                "Incomplete daily history"
            );
            ensure!(
                prior.first().is_none_or(|b| b.adjusted_close.is_none())
                    || bars[0].adjusted_close.is_some(),
                "Missing adjusted closes"
            );
        }
        "EODHD daily"
    } else {
        "Local JSON"
    };
    tx.execute(
        "INSERT OR REPLACE INTO series(symbol,currency,source,bars,imported) VALUES(?,?,?,?,?)",
        params![
            symbol,
            currency,
            source,
            serde_json::to_string(&bars)?,
            now()
        ],
    )?;
    // A daily refresh must not erase a separately dated financial snapshot.
    let previous = tx
        .query_row(
            "SELECT stats, COALESCE(body, '[]') FROM instruments
         LEFT JOIN company_data USING(symbol) WHERE symbol=? AND json_extract(stats,'$.ccy')=?",
            params![symbol, currency],
            |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?)),
        )
        .optional()?;
    let mut meta = json!({});
    if let Some((stats, years)) = previous {
        meta = serde_json::from_str(&stats)?;
        meta["annual"] = serde_json::from_str(&years)?;
        meta["fundamentals_date"] = meta["fundDate"].clone();
    }
    crate::market::index(&tx, symbol, currency, &bars, &meta, source)?;
    log(
        &tx,
        session,
        "imported",
        &format!(
            "{} · {} bars through {}",
            symbol,
            bars.len(),
            bars.last().unwrap().date
        ),
    )?;
    tx.commit()?;
    Ok(())
}

fn swing_example(db: &mut Connection) -> Result<()> {
    for (symbol, base, wave) in [
        ("SWING-DEMO.US", 70., 0.),
        ("HARBOR-DEMO.US", 105., 0.22),
        ("LINDEN-DEMO.PA", 54., -0.18),
    ] {
        practice_series(db, symbol, base, wave)?;
    }
    // Short, invented histories for both sides of the daily trend review.
    // Keep them outside the established 200-session swing screen.
    for (symbol, drift) in [
        ("RIDGE-DEMO.US", 0.19),
        ("BROOK-DEMO.US", -0.15),
        ("INDEX-DEMO.US", 0.04),
        ("CIME-DEMO.PA", 0.15),
        ("VALLON-DEMO.PA", -0.19),
        ("INDEX-DEMO.PA", -0.04),
    ] {
        trend_example(db, symbol, drift)?;
    }
    Ok(())
}

fn trend_example(db: &mut Connection, symbol: &str, drift: f64) -> Result<()> {
    if db.query_row(
        "SELECT EXISTS(SELECT 1 FROM series WHERE symbol=?)",
        [symbol],
        |r| r.get::<_, bool>(0),
    )? {
        return Ok(());
    }
    let end = NaiveDate::from_ymd_opt(2026, 12, 24).unwrap();
    let days: Vec<_> = (0..210)
        .map(|d| end - chrono::Duration::days(d))
        .filter(|d| d.weekday().number_from_monday() <= 5)
        .take(126)
        .collect();
    let cents = |v: f64| (100. * v).round() / 100.;
    let mut previous = 120.;
    let mut bars = vec![];
    for (i, date) in days.iter().rev().enumerate() {
        let x = i as f64;
        let wave = 1.65 * ((x - 125.) / 5.).sin() + 0.75 * (x * 1.63).sin();
        let open = cents(previous + 0.55 * (x * 3.8).cos());
        let breakout = *date == end && drift.abs() > 0.18;
        let close =
            cents(120. + drift * x + drift.signum() * (wave + if breakout { 1.15 } else { 0. }));
        let volume = if breakout {
            3_260_000
        } else {
            (1_850_000. + 620_000. * (x / 3.2).cos()) as u64
        };
        bars.push(Bar {
            date: date.to_string(),
            open,
            close,
            high: cents(open.max(close) + 0.8 + 0.34 * x.sin()),
            low: cents(open.min(close) - 0.8 - 0.32 * x.cos()),
            volume,
            adjusted_close: None,
        });
        previous = close;
    }
    import(
        db,
        "desk",
        symbol,
        if symbol.ends_with(".PA") {
            "EUR"
        } else {
            "USD"
        },
        json!(bars),
    )
}
fn practice_series(db: &mut Connection, symbol: &str, base: f64, wave: f64) -> Result<()> {
    // Older simulation archives have 180 bars. Append an independent instrument.
    let present: bool = db.query_row(
        "SELECT EXISTS(SELECT 1 FROM series WHERE symbol=?)",
        [symbol],
        |row| row.get(0),
    )?;
    if present {
        return Ok(());
    }
    let end = NaiveDate::from_ymd_opt(2026, 12, 24).unwrap();
    let dates: Vec<_> = (0..850)
        .map(|d| end - chrono::Duration::days(d))
        .filter(|d| d.weekday().number_from_monday() <= 5)
        .take(520)
        .collect();
    let cents = |n: f64| (n * 100.0).round() / 100.0;
    let mut bars = vec![];
    for (i, d) in dates.iter().rev().enumerate() {
        let x = i as f64;
        let close = base
            + (0.08 + wave * 0.025) * x
            + (2.6 + wave * 1.5) * ((x - 519.0) / (7.0 + wave * 4.0) + wave).sin()
            + 0.55 * (x / 1.5).sin();
        let open = close - 0.8 * (x / 2.0).cos();
        bars.push(Bar {
            date: d.to_string(),
            open: cents(open),
            close: cents(close),
            high: cents(open.max(close) + 0.75),
            low: cents(open.min(close) - 0.65),
            volume: 1_300_000 + ((x / 4.0).cos().abs() * 500_000.) as u64,
            adjusted_close: None,
        });
    }
    import(
        db,
        "desk",
        symbol,
        if symbol.ends_with(".PA") {
            "EUR"
        } else {
            "USD"
        },
        json!(bars),
    )
}

pub fn seed(db: &mut Connection) -> Result<()> {
    ensure!(
        db.query_row("SELECT demo FROM mode", [], |row| row.get::<_, bool>(0))?,
        "Synthetic examples require a demo database"
    );
    if db.query_row("SELECT count(*) FROM series", [], |r| r.get::<_, i64>(0))? != 0 {
        return swing_example(db);
    }
    swing_example(db)?;
    let mut rng = StdRng::seed_from_u64(309);
    let dates: Vec<_> = (0..850)
        .map(|i| NaiveDate::from_ymd_opt(2026, 12, 24).unwrap() - chrono::Duration::days(i))
        .filter(|d| d.weekday().number_from_monday() <= 5)
        .take(520)
        .collect();
    for (symbol, ccy, base) in [("ATLAS.US", "USD", 100.0), ("TIDE.PA", "EUR", 55.0)] {
        let mut bars = vec![];
        let mut close = base;
        for (i, d) in dates.iter().rev().enumerate() {
            let wave = i as f64 / 7.0;
            let open = close + rng.gen_range(-0.45..0.45);
            close = open + rng.gen_range(-1.38..1.45) + 0.4 * wave.sin() + 0.08;
            let high = open.max(close) + rng.gen_range(0.1..0.97);
            let low = open.min(close) - rng.gen_range(0.1..0.97);
            let volume = rng.gen_range(340000..1300000) + ((close - open).abs() * 320000.0) as u64;
            let price = |n: f64| (n * 100.0).round() / 100.0;
            bars.push(Bar {
                date: d.to_string(),
                open: price(open),
                close: price(close),
                high: price(high),
                low: price(low),
                volume,
                adjusted_close: None,
            });
        }
        import(db, "desk", symbol, ccy, serde_json::to_value(bars)?)?;
    }
    for (task, model, input, output, cost) in [
        ("prior", "demo/Analyst", 20000, 3200, 0.072),
        ("screen", "demo/Flash", 7600, 820, 0.000234),
        ("catalysts", "demo/Analyst", 10500, 1300, 0.034),
        ("review", "demo/Analyst", 16500, 2100, 0.054),
    ] {
        let session = if task == "prior" { "previous" } else { "desk" };
        let id = ledger::begin(db, session, task, model)?;
        ledger::receive(
            db,
            id,
            &json!({"id":format!("demo-{id}"),"model":model,"provider":"Simulation",
            "usage":{"prompt_tokens":input,"completion_tokens":output,"cost":cost}}),
            false,
        )?;
    }
    Ok(())
}

pub fn save(
    db: &mut Connection,
    s: &str,
    demo: bool,
    symbol: &str,
    period: usize,
    actor: &str,
) -> Result<i64> {
    ensure!(
        matches!(period, 21 | 63 | 126),
        "choose 21, 63 or 126 trading sessions"
    );
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let (fragment, asof, time) = render(&tx, s, demo, symbol, period)?;
    tx.execute(
        "INSERT INTO artifacts(at,session,symbol,period,asof,fragment) VALUES(?,?,?,?,?,?)",
        params![time, s, symbol, period as i64, asof, fragment],
    )?;
    let id = tx.last_insert_rowid();
    log(
        &tx,
        s,
        "chart",
        &format!("#{id} {symbol} · {period} sessions via {actor} · $0 model cost"),
    )?;
    tx.commit()?;
    Ok(id)
}

pub fn render(
    tx: &Connection,
    s: &str,
    demo: bool,
    symbol: &str,
    period: usize,
) -> Result<(String, String, String)> {
    ensure!(
        matches!(period, 21 | 63 | 126),
        "choose 21, 63 or 126 trading sessions"
    );
    let (currency, source, raw, imported): (String, String, String, String) = tx
        .query_row(
            "SELECT currency,source,bars,imported FROM series WHERE symbol=?",
            [symbol],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )
        .context("no series for that symbol")?;
    let mut bars: Vec<Bar> = serde_json::from_str(&raw)?;
    if bars.len() > 180 {
        bars.drain(0..bars.len() - 180);
    }
    ensure!(
        bars.len() >= period,
        "insufficient history for requested range"
    );
    let asof = bars.last().unwrap().date.clone();
    let time = now();
    let cost = ledger::report(tx, s)?;
    let adjusted = crate::market::adjusted(&bars);
    let bars = if bars.iter().all(|b| b.adjusted_close.is_some()) {
        adjusted
    } else {
        bars
    };
    let source = if bars.iter().all(|b| b.adjusted_close.is_some()) {
        format!("{source} · adjusted")
    } else {
        format!("{source} · unadjusted")
    };
    // The exported snapshot excludes notes, user identifiers and provider generation IDs.
    let receipts:Vec<Value>=cost["calls"].as_array().unwrap().iter().take(6).map(|row|{
        json!({"model":row["model"],"usd":row["usd"],"input":row["input"],"output":row["output"],"id":row["id"]})
    }).collect();
    let payload = json!({"symbol":symbol,"currency":currency,"source":source,"imported":imported,
        "asof":asof,"period":period,"demo":demo,"bars":bars,"time":time,"cost":{
            "run":cost["run"],"day":cost["day"],"month":cost["month"],"pending":cost["pending"],
            "receipts":receipts}});
    let safe = payload
        .to_string()
        .replace('<', "\\u003c")
        .replace('>', "\\u003e")
        .replace('&', "\\u0026");
    let fragment = include_str!("../ui/chart.html").replace("__SNAPSHOT__", &safe);

    Ok((fragment, asof, time))
}

pub fn document(fragment: &str) -> String {
    format!(
        r#"<!doctype html><html lang="en" translate="no" class="notranslate"><head><meta charset="utf-8"><meta name="google" content="notranslate"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><meta name="referrer" content="no-referrer"><title>SLMar Quant · Chart</title><style>body{{margin:0;background:#0e151d}}main{{max-width:1070px;margin:0 auto}}</style></head><body><main>{fragment}</main></body></html>"#
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn simulation_example_upgrades_without_replacing() {
        let mut db = crate::open_db(":memory:", true).unwrap();
        import(
            &mut db,
            "desk",
            "OLD.US",
            "USD",
            json!([{"date":"2026-01-03","open":4,"high":6,"low":3,"close":5,"volume":3000}]),
        )
        .unwrap();
        seed(&mut db).unwrap();
        seed(&mut db).unwrap();
        assert_eq!(crate::market::one(&db, "OLD.US").unwrap()["history"], 1);
        let q = crate::market::one(&db, "SWING-DEMO.US").unwrap();
        assert_eq!(q["history"], 520);
        assert_eq!(q["trend"], "Pullback");
        let mut real = crate::open_db(":memory:", false).unwrap();
        assert!(seed(&mut real).is_err());
    }
    #[test]
    fn immutable_and_separate() {
        let mut db = crate::open_db(":memory:", true).unwrap();
        seed(&mut db).unwrap();
        let id = save(&mut db, "desk", true, "ATLAS.US", 63, "test").unwrap();
        let body = crate::fragment(&db, "desk", id, "test").unwrap();
        assert!(body.contains("ATLAS.US") && !body.contains("__SNAPSHOT__"));
        assert!(!body.contains("demo-3"));
        assert!(crate::fragment(&db, "other", id, "test").is_err());
        assert!(save(&mut db, "desk", true, "TIDE.PA", 9, "test").is_err());
        db.execute("UPDATE series SET bars='[]'", []).unwrap();
        assert_eq!(body, crate::fragment(&db, "desk", id, "test").unwrap());
    }
    #[test]
    fn invalid_input_fails() {
        let mut db = crate::open_db(":memory:", false).unwrap();
        let row = json!({"date":"2026-01-03","open":4,"high":6,"low":3,"close":5,"volume":3000});
        for input in [json!([row, row]), json!([]), json!([{"low":0}])] {
            assert!(import(&mut db, "s", "A.US", "USD", input).is_err())
        }
        assert!(import(&mut db, "s", "<script>", "EUR", json!([row])).is_err());
        import(&mut db, "s", "A.US", "USD", json!([row])).unwrap();
        assert!(save(&mut db, "s", false, "A.US", 21, "test").is_err());
    }
}
