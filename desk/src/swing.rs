use crate::{book, chart::Bar, log, market, now, research};
use anyhow::{Context, Result, bail, ensure};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::io::Read;

pub fn journal(db: &Connection, s: &str) -> Result<Value> {
    let mut q = db.prepare(
        "SELECT id,at,symbol,kind FROM research WHERE session=? ORDER BY id DESC LIMIT 150",
    )?;
    let list=q.query_map([s],|r|Ok(json!({"id":r.get::<_,i64>(0)?,"time":r.get::<_,String>(1)?,"symbol":r.get::<_,String>(2)?,"kind":r.get::<_,String>(3)?})))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(json!(list))
}

pub fn save(
    db: &mut Connection,
    s: &str,
    symbol: &str,
    kind: &str,
    mut body: Value,
) -> Result<Value> {
    let tx = db.transaction()?;
    let at = now();
    body["at"] = json!(at);
    body["symbol"] = json!(symbol);
    body["kind"] = json!(kind);
    tx.execute(
        "INSERT INTO research(session,at,symbol,kind,body) VALUES(?,?,?,?,?)",
        params![s, at, symbol, kind, body.to_string()],
    )?;
    let id = tx.last_insert_rowid();
    body["id"] = json!(id);
    log(&tx, s, "saved", &format!("{kind} #{id} · {symbol}"))?;
    tx.commit()?;
    Ok(body)
}
fn simulate(raw: &[Bar], rule: &str, holding: usize, bps: f64) -> Result<Value> {
    let bars = market::adjusted(raw);
    ensure!(
        bars.len() >= 212,
        "This test needs 212 bars including 200 for the moving average"
    );
    ensure!(
        matches!(rule, "Pullback" | "Breakout"),
        "Choose Pullback or Breakout"
    );
    ensure!(
        (1..=60).contains(&holding) && (0.0..=200.0).contains(&bps),
        "Check holding period and one-way costs"
    );
    let mut trades = vec![];
    let (mut value, mut peak, mut worst, mut wins) = (1.0, 1.0_f64, 0.0_f64, 0);
    let mut i = 199;
    let mut skipped = 0;
    let rate = bps / 10000.0;
    while i + 1 < bars.len() {
        let seen = &bars[..=i];
        let signal = &bars[i];
        let liquid = raw[..=i]
            .iter()
            .rev()
            .take(20)
            .map(|p| p.volume as f64 * p.close)
            .sum::<f64>()
            / 20.0;
        if market::setup(seen) != rule || liquid < 1e7 || signal.volume == 0 {
            i += 1;
            continue;
        }
        let atr = market::atr(seen).unwrap();
        let stop = signal.close - 1.5 * atr;
        let target = signal.close + 3.0 * atr;
        let entry = bars[i + 1].open;
        if stop <= 0.0
            || entry <= stop
            || entry >= target
            || (target - entry) / (entry - stop) < 1.5
            || bars[i + 1].volume == 0
        {
            skipped += 1;
            i += 1;
            continue;
        }
        let mut exit = None;
        for (j, b) in bars.iter().enumerate().skip(i + 1).take(holding) {
            let hit = if b.open <= stop {
                Some((b.open, "Gap below stop"))
            } else if b.open >= target {
                Some((b.open, "Gap above target"))
            } else if b.low <= stop {
                Some((
                    stop,
                    if b.high >= target {
                        "Both touched, stop first"
                    } else {
                        "Stop"
                    },
                ))
            } else if b.high >= target {
                Some((target, "Target"))
            } else if j == i + holding {
                Some((b.close, "Time"))
            } else {
                None
            };
            if let Some((price, reason)) = hit {
                exit = Some((j, price, reason));
                break;
            }
        }
        let Some((end, price, reason)) = exit else {
            break;
        };
        let gain = price * (1.0 - rate) / (entry * (1.0 + rate)) - 1.0;
        value *= 1.0 + gain;
        peak = peak.max(value);
        worst = worst.min(value / peak - 1.0);
        if gain > 0.0 {
            wins += 1
        }
        trades.push(json!({"signal":signal.date,"entryDay":bars[i+1].date,"exitDay":bars[end].date,"entry":entry,"exit":price,"reason":reason,"pct":gain*100.0,"equity":value}));
        i = end;
    }
    let hold =
        (bars.last().unwrap().close * (1. - rate) / (bars[200].open * (1. + rate)) - 1.) * 100.;
    Ok(
        json!({"rule":rule,"days":holding,"bps":bps,"first":bars[200].date,"last":bars.last().unwrap().date,
        "trades":trades,"skipped":skipped,"wins":wins,"hold":hold,"net":(value-1.0)*100.0,"dd":worst*100.0,
        "adjusted":bars.iter().all(|b|b.adjusted_close.is_some())}),
    )
}
pub fn snapshot(db: &Connection, s: &str, demo: bool) -> Result<Value> {
    let mut x = crate::state(db, s, demo)?;
    x["book"] = book::state(db, s)?;
    x["reports"] = journal(db, s)?;
    x["ai"] = research::options(demo);
    x["feed"] = market::feed(db)?;
    Ok(x)
}
pub fn action(db: &mut Connection, s: &str, demo: bool, p: &Value) -> Result<Value> {
    let op = p["op"].as_str().context("Missing operation")?;
    let sym = book::text(p, "symbol", 24)?;
    match op {
        "sync" => market::sync(db, s),
        "market" => market::universe(db),
        "simulate" => crate::sim::simulate(db, p),
        "fundamentals" => {
            let quote = market::one(db, sym)?;
            let raw: Option<String> = db
                .query_row("SELECT body FROM company_data WHERE symbol=?", [sym], |r| {
                    r.get(0)
                })
                .optional()?;
            Ok(
                json!({"quote":quote,"annual":serde_json::from_str::<Value>(raw.as_deref().unwrap_or("[]"))?}),
            )
        }
        "ideas" => crate::ideas::scan(db, s, demo, p),
        "trend_bars" => crate::ideas::trend_bars(db, p),
        "drafts" | "save_plans" => book::group(db, s, p),
        "candles" => crate::ideas::candles(db, s, demo, p),
        "report" => {
            let id = p["id"].as_i64().context("Select a report")?;
            let raw: String = db.query_row(
                "SELECT body FROM research WHERE id=? AND session=?",
                params![id, s],
                |r| r.get(0),
            )?;
            Ok(serde_json::from_str(&raw)?)
        }
        "inspect" => {
            let v = market::one(db, sym)?;
            let raw: Option<String> = db
                .query_row("SELECT body FROM catalysts WHERE symbol=?", [sym], |r| {
                    r.get(0)
                })
                .optional()?;
            let events = serde_json::from_str::<Value>(raw.as_deref().unwrap_or("{}"))?;
            Ok(json!({"quote":v,"events":events}))
        }
        "brief" => {
            let stock = market::one(db, sym)?;
            let watch = book::state(db, s)?["watch"][sym].clone();
            let events =
                action(db, s, demo, &json!({"op":"inspect","symbol":sym}))?["events"].clone();
            save(
                db,
                s,
                sym,
                "Daily brief",
                json!({"stock":stock,"watch":watch,"events":events}),
            )
        }
        "test" => {
            let bars = market::bars(db, sym)?;
            ensure!(
                p["days"].is_null() || p["days"].is_u64(),
                "Enter a whole number of sessions"
            );
            let mut test = simulate(
                &bars,
                book::text(p, "rule", 15)?,
                p["days"].as_u64().unwrap_or(10) as usize,
                p["bps"].as_f64().unwrap_or(10.0),
            )?;
            test["status"] = market::one(db, sym)?["status"].clone();
            save(db, s, sym, "Backtest", test)
        }
        "ask" | "events" => research::request(db, s, demo, p),
        "book" => book::state(db, s),
        "watchlist" => Ok(book::state(db, s)?["watch"].clone()),
        "reports" => journal(db, s),
        _ => book::action(db, s, p),
    }
}
pub fn cli(db: &mut Connection, s: &str, demo: bool, args: &[&str]) -> Result<bool> {
    let p = match args {
        ["sync"] => json!({"op":"sync"}),
        ["scan", ..] => {
            let m = market::universe(db)?;
            let wanted = args.get(1).copied().unwrap_or("setups").to_lowercase();
            let mut rows: Vec<_> = m["rows"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|x| {
                    let trend = x["trend"].as_str().unwrap_or("");
                    (x["status"] == "Current" || x["status"] == "Demo")
                        && x["symbol"] != "SPY.US"
                        && (wanted == "all"
                            || (x["turnover"].as_f64().unwrap_or(0.0) >= 1e7
                                && ((wanted == "setups"
                                    && matches!(trend, "Pullback" | "Breakout"))
                                    || trend.to_lowercase() == wanted)))
                })
                .collect();
            rows.sort_by(|a, b| {
                b["strength"]
                    .as_f64()
                    .unwrap_or(-1e9)
                    .total_cmp(&a["strength"].as_f64().unwrap_or(-1e9))
            });
            output_line!(
                "{} matched · strongest 30 by 63-session change · daily research",
                rows.len()
            );
            for r in rows.iter().take(30) {
                output_line!(
                    "{:<12} {:<12} {:>9.2} {:<4} {:>6}  {:>10}",
                    r["symbol"].as_str().unwrap(),
                    r["trend"].as_str().unwrap(),
                    r["price"].as_f64().unwrap(),
                    r["ccy"].as_str().unwrap(),
                    r["strength"]
                        .as_f64()
                        .map(|n| format!("{n:+.1}%"))
                        .unwrap_or_default(),
                    r["date"].as_str().unwrap()
                );
            }
            return Ok(true);
        }
        ["inspect", sym] | ["watch", sym] | ["unwatch", sym] | ["brief", sym] => {
            if args[0] == "watch" && !book::state(db, s)?["watch"][sym.to_uppercase()].is_null() {
                output_line!("Already watching {sym}");
                return Ok(true);
            }
            json!({"op":args[0],"symbol":sym.to_uppercase()})
        }
        ["book"] | ["watchlist"] | ["reports"] => json!({"op":args[0]}),
        ["report", id] => json!({"op":"report","id":id.parse::<i64>()?}),
        ["size", sym, entry, stop, target, ..] if args.len() <= 6 => {
            let mut r = json!({"op":"size","symbol":sym.to_uppercase(),"entry":entry.parse::<f64>()?,"stop":stop.parse::<f64>()?,"target":target.parse::<f64>()?});
            if let Some(fx) = args.get(5) {
                r["fx"] = json!(fx.parse::<f64>()?);
            }
            r
        }
        ["test", sym, rule] => {
            json!({"op":"test","symbol":sym.to_uppercase(),"rule":if rule.eq_ignore_ascii_case("breakout"){"Breakout"}else if rule.eq_ignore_ascii_case("pullback"){"Pullback"}else{bail!("Choose pullback or breakout")}})
        }
        ["ask", sym, question @ ..] => {
            json!({"op":"ask","symbol":sym.to_uppercase(),"provider":"local","question":question.join(" ")})
        }
        ["action"] => {
            let mut body = String::new();
            std::io::stdin().take(16384).read_to_string(&mut body)?;
            serde_json::from_str(&body)?
        }
        _ => return Ok(false),
    };
    output_line!(
        "{}",
        serde_json::to_string_pretty(&action(db, s, demo, &p)?)?
    );
    Ok(true)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn history() -> Vec<Bar> {
        (0..221)
            .map(|i| {
                let p = 100.0 + i as f64 * 0.1;
                Bar {
                    date: i.to_string(),
                    open: p,
                    high: p + 1.,
                    low: p - 1.,
                    close: p,
                    adjusted_close: None,
                    volume: 500000,
                }
            })
            .collect()
    }
    #[test]
    fn next_open_and_double_touch() {
        let mut x = history();
        x[200].low = 110.;
        x[200].high = 130.;
        let t = simulate(&x, "Pullback", 10, 10.).unwrap();
        assert_eq!(t["trades"][0]["entryDay"], "200");
        assert_eq!(t["trades"][0]["reason"], "Both touched, stop first");
        x[200].open = 122.;
        assert!(
            simulate(&x, "Pullback", 10, 10.).unwrap()["skipped"]
                .as_u64()
                .unwrap()
                > 0
        )
    }
    #[test]
    fn split_aware() {
        let mut x = history();
        for b in &mut x {
            b.adjusted_close = Some(b.close)
        }
        x[10].close *= 2.;
        x[10].high *= 2.;
        x[10].open *= 2.;
        x[10].low *= 2.;
        let adjusted = market::adjusted(&x);
        assert_eq!(adjusted[10].close, 101.);
        assert_eq!(adjusted[10].low, 100.);
    }
}
