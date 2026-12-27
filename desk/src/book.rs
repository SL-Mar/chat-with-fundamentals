use crate::{log, market, now};
use anyhow::{Context, Result, bail, ensure};
use chrono::{NaiveDate, Utc};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde_json::{Value, json};

pub fn init(db: &Connection) -> Result<()> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS limits(session TEXT PRIMARY KEY, prefs TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS trades(id INTEGER PRIMARY KEY, session TEXT, symbol TEXT, status TEXT, body TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS active_trade ON trades(session,symbol) WHERE status IN ('Planned','Open');
        CREATE TABLE IF NOT EXISTS executions(id INTEGER PRIMARY KEY, trade INTEGER, at TEXT, detail TEXT NOT NULL);")?;
    Ok(())
}
fn get(v: &Value, k: &str) -> f64 {
    v[k].as_f64().unwrap_or(0.0)
}
fn round(n: f64) -> f64 {
    (n * 100.).round() / 100.
}
fn limit(v: &Value, k: &str, min: f64, max: f64) -> Result<f64> {
    let x = v[k].as_f64().with_context(|| format!("Enter {k}"))?;
    ensure!(
        (min..=max).contains(&x),
        "{k} must be between {min} and {max}"
    );
    Ok(x)
}
pub fn text<'a>(v: &'a Value, k: &str, max: usize) -> Result<&'a str> {
    let x = v[k].as_str().unwrap_or_default().trim();
    ensure!(
        x.len() <= max && !x.chars().any(|c| c.is_control() && c != '\n'),
        "Invalid {k}"
    );
    Ok(x)
}
fn date(v: &Value, k: &str) -> Result<String> {
    let x = text(v, k, 10)?;
    if x.is_empty() {
        return Ok("".into());
    }
    let d = NaiveDate::parse_from_str(x, "%Y-%m-%d").context("Enter a valid calendar date")?;
    Ok(d.to_string())
}
fn prefs(db: &Connection, s: &str) -> Result<Value> {
    let raw: Option<String> = db
        .query_row("SELECT prefs FROM limits WHERE session=?", [s], |r| {
            r.get(0)
        })
        .optional()?;
    if let Some(raw) = raw {
        return Ok(serde_json::from_str(&raw)?);
    }
    let sim: bool = db.query_row("SELECT demo FROM mode", [], |r| r.get(0))?;
    Ok(
        json!({"equity":if sim{25000}else{0},"risk":0.5,"heat":2.0,"weight":15.0,"fee":0,"minR":1.5,"slip":5}),
    )
}
fn rates(ccy: &str, p: &Value) -> Result<f64> {
    match ccy {
        "EUR" => Ok(1.0),
        "USD" => limit(p, "fx", 0.01, 100.0),
        _ => bail!("Plan in EUR or USD only"),
    }
}

fn remaining_risk(t: &Value) -> f64 {
    let qty = get(t, "qty");
    let gap = (get(t, "entry") - get(t, "stop") * (1.0 - get(t, "slip") / 10000.)).max(0.0);
    gap * get(t, "fx") * qty
        + get(t, "fee")
        + get(t, "entryFee") * qty / get(t, "originalQty").max(1.0)
}
fn trades(db: &Connection, s: &str) -> Result<Vec<Value>> {
    let mut q = db.prepare("SELECT body FROM trades WHERE session=? ORDER BY id DESC")?;
    let mut list = vec![];
    for row in q.query_map([s], |r| r.get::<_, String>(0))? {
        list.push(serde_json::from_str(&row?)?)
    }
    Ok(list)
}
fn totals(list: &[Value]) -> Value {
    let (mut risk, mut capital, mut pnl, mut open, mut planned, mut winners, mut closed) =
        (0., 0., 0., 0, 0, 0, 0);
    let (mut rsum, mut rcount) = (0., 0);
    for t in list {
        pnl += get(t, "realized");
        if t["status"] == "Open" || t["status"] == "Planned" {
            if t["status"] == "Open" {
                open += 1
            } else {
                planned += 1
            }
            risk += remaining_risk(t);
            capital += get(t, "entry") * get(t, "qty") * get(t, "fx")
                + get(t, "entryFee") * get(t, "qty") / get(t, "originalQty").max(1.0);
        } else if t["status"] == "Closed" {
            closed += 1;
            winners += i32::from(get(t, "realized") > 0.);
            if get(t, "initialRisk") > 0.0 && get(t, "entry") > get(&t["plan"], "stop") {
                rsum += get(t, "realized") / get(t, "initialRisk");
                rcount += 1;
            }
        }
    }
    json!({"risk":risk,"capital":capital,"realized":round(pnl),"open":open,"planned":planned,"wins":winners,"closed":closed,
        "avgR":if rcount>0{Some(rsum/rcount as f64)}else{None},"validR":rcount})
}

pub fn state(db: &Connection, s: &str) -> Result<Value> {
    let mut q = db.prepare(
        "SELECT symbol,alert,below,earnings,idea FROM watch WHERE session=? ORDER BY symbol",
    )?;
    let mut watches = serde_json::Map::new();
    for row in q.query_map([s],|r|Ok((r.get::<_,String>(0)?,json!({"above":r.get::<_,Option<f64>>(1)?,"below":r.get::<_,Option<f64>>(2)?,"earnings":r.get::<_,String>(3)?,"idea":r.get::<_,String>(4)?}))))?{
        let(k,v)=row?; watches.insert(k,v);
    }
    let mut list = trades(db, s)?;
    for item in &mut list {
        if item["status"] == "Open" || item["status"] == "Planned" {
            item["currentRisk"] = json!(remaining_risk(item))
        }
    }
    Ok(json!({"prefs":prefs(db,s)?,"watch":watches,"totals":totals(&list),"trades":list}))
}

fn size(db: &Connection, s: &str, symbol: &str, p: &Value) -> Result<Value> {
    allocate(db, s, symbol, p, &prefs(db, s)?, 1.0)
}
fn allocate(
    db: &Connection,
    s: &str,
    symbol: &str,
    p: &Value,
    cfg: &Value,
    parts: f64,
) -> Result<Value> {
    let stock = market::one(db, symbol)?;
    let ccy = stock["ccy"].as_str().context("Unknown currency")?;
    let fx = rates(ccy, p)?;
    let entry = limit(p, "entry", 0.0001, 1e8)?;
    let stop = limit(p, "stop", 0.0001, 1e8)?;
    let target = limit(p, "target", 0.0001, 1e8)?;
    ensure!(
        stop < entry && entry < target,
        "For a long trade put the stop below entry and the target above it"
    );
    let equity = get(cfg, "equity");
    ensure!(
        equity > 0.0,
        "Set your trading capital in Risk limits first"
    );
    let mut book = trades(db, s)?;
    if p["op"] == "recheck" || p["op"] == "revise" {
        let at = book
            .iter()
            .position(|t| {
                t["id"] == p["id"]
                    && t["version"] == p["version"]
                    && t["symbol"] == symbol
                    && t["status"] == "Planned"
            })
            .context("Plan changed. Reload the book first")?;
        book.remove(at);
    }
    let sums = totals(&book);
    let fee = get(cfg, "fee");
    let slip = get(cfg, "slip");
    let loss = (entry - stop * (1. - slip / 10000.)) * fx;
    let budget = (equity * get(cfg, "risk") / 100.0)
        .min((equity * get(cfg, "heat") / 100.0 - get(&sums, "risk")) / parts)
        .max(0.0);
    let room = (equity * get(cfg, "weight") / 100.0)
        .min((equity - get(&sums, "capital")) / parts)
        .max(0.0);
    let max_qty = ((budget - 2.0 * fee) / loss)
        .min(((room - fee) / (entry * fx)).min(1e8))
        .floor()
        .max(0.0);
    let qty = if p["shares"].is_null() {
        max_qty
    } else {
        let shares = p["shares"].as_u64().context("Enter whole shares")?;
        ensure!(
            shares > 0 && shares <= 100_000_000,
            "Enter a positive number of shares"
        );
        shares as f64
    };
    let risk = qty * loss + 2.0 * fee;
    let reward = qty * (target * (1. - slip / 10000.) - entry) * fx - 2.0 * fee;
    let rr = if risk > 0.0 { reward / risk } else { 0.0 };
    let reason = if stock["status"] != "Current" && stock["status"] != "Demo" {
        "Verify latest bar and data quality"
    } else if book
        .iter()
        .any(|t| t["symbol"] == symbol && (t["status"] == "Planned" || t["status"] == "Open"))
    {
        "This symbol already has an active trade"
    } else if qty < 1.0 {
        "No room for a whole share"
    } else if qty > max_qty {
        "Quantity exceeds the risk or capital limit"
    } else if rr < get(cfg, "minR") {
        "Below your minimum reward / risk"
    } else {
        ""
    };
    Ok(
        json!({"symbol":symbol,"ccy":ccy,"fx":fx,"entry":entry,"stop":stop,"target":target,
       "budget":budget,"qty":qty as i64,"maxQty":max_qty as i64,"capital":entry*qty*fx+fee,"risk":risk,"reward":reward,"ratio":rr,"block":reason,
       "fee":fee,"slip":slip,"bar":stock["date"],"basis":stock["price"],"trend":stock["trend"]}),
    )
}

pub fn action(db: &mut Connection, s: &str, p: &Value) -> Result<Value> {
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let out = apply(&tx, s, p)?;
    tx.commit()?;
    Ok(out)
}

fn apply(tx: &Connection, s: &str, p: &Value) -> Result<Value> {
    let op = p["op"].as_str().unwrap_or("");
    let symbol = text(p, "symbol", 24)?;
    let out = match op {
        "prefs" => {
            let mut cfg = json!({});
            for (k, min, max) in [
                ("equity", 1., 1e10),
                ("risk", 0.01, 100.),
                ("heat", 0.01, 100.),
                ("weight", 0.01, 100.),
                ("minR", 0., 100.),
                ("fee", 0., 100000.),
                ("slip", 0., 5000.),
            ] {
                cfg[k] = json!(limit(p, k, min, max)?)
            }
            ensure!(
                get(&cfg, "risk") <= get(&cfg, "heat"),
                "One-trade risk exceeds total risk limit"
            );
            tx.execute(
                "INSERT OR REPLACE INTO limits VALUES(?,?)",
                params![s, cfg.to_string()],
            )?;
            log(tx, s, "limits", "Updated EUR capital and risk limits")?;
            cfg
        }
        "watch" | "unwatch" => {
            if op == "unwatch" {
                tx.execute(
                    "DELETE FROM watch WHERE session=? AND symbol=?",
                    params![s, symbol],
                )?;
            } else {
                market::one(tx, symbol)?;
                let valid = |k: &str| {
                    if p[k].is_null() {
                        Ok(None)
                    } else {
                        limit(p, k, 0.0001, 1e9).map(Some)
                    }
                };
                let (above, below) = (valid("above")?, valid("below")?);
                if let (Some(a), Some(b)) = (above, below) {
                    ensure!(a > b, "The upper alert must exceed the lower alert");
                }
                tx.execute(
                    "INSERT OR REPLACE INTO watch VALUES(?,?,?,?,?,?)",
                    params![
                        s,
                        symbol,
                        above,
                        below,
                        date(p, "earnings")?,
                        text(p, "idea", 1200)?
                    ],
                )?;
            }
            log(tx, s, op, symbol)?;
            json!({"ok":true})
        }
        "size" | "recheck" => size(tx, s, symbol, p)?,
        "plan" | "revise" => {
            let plan = size(tx, s, symbol, p)?;
            ensure!(plan["block"] == "", "{}", plan["block"].as_str().unwrap());
            let thesis = text(p, "idea", 1200)?;
            ensure!(
                !thesis.is_empty(),
                "Record the setup and what would invalidate it"
            );
            ensure!(
                p["checked"] == true,
                "Confirm you checked earnings and corporate actions"
            );
            ensure!(
                plan["qty"] == p["qty"] && plan["bar"] == p["bar"],
                "Inputs changed. Refresh the calculation before saving"
            );
            let (id, created, version, revisions) = if op == "revise" {
                let id = p["id"].as_i64().context("Missing plan number")?;
                let raw: String = tx.query_row(
                    "SELECT body FROM trades WHERE session=? AND id=? AND status='Planned'",
                    params![s, id],
                    |r| r.get(0),
                )?;
                let prev: Value = serde_json::from_str(&raw)?;
                let mut revisions = prev["revisions"].as_array().cloned().unwrap_or_default();
                revisions
                    .push(json!({"plan":prev["plan"],"idea":prev["idea"],"at":prev["checked"]}));
                (
                    id,
                    prev["created"].clone(),
                    prev["version"].as_i64().context("Missing revision")? + 1,
                    revisions,
                )
            } else {
                tx.execute(
                    "INSERT INTO trades(session,symbol,status,body) VALUES(?,?,'Planned','{}')",
                    params![s, symbol],
                )?;
                (tx.last_insert_rowid(), json!(now()), 1, Vec::new())
            };
            let item = json!({"id":id,"version":version,"revisions":revisions,"symbol":symbol,"status":"Planned","created":created,"idea":thesis,"checked":now(),
                "entry":plan["entry"],"stop":plan["stop"],"target":plan["target"],"qty":plan["qty"],"originalQty":plan["qty"],
                "ccy":plan["ccy"],"fx":plan["fx"],"fee":plan["fee"],"slip":plan["slip"],"entryFee":plan["fee"],
                "initialRisk":plan["risk"],"plan":plan,"realized":0,"fills":[]});
            tx.execute(
                "UPDATE trades SET body=? WHERE id=?",
                params![item.to_string(), id],
            )?;
            log(
                tx,
                s,
                if op == "revise" {
                    "plan revised"
                } else {
                    "planned"
                },
                &format!(
                    "#{id} {symbol} · {} shares at {} {}",
                    plan["qty"],
                    plan["entry"],
                    plan["ccy"].as_str().unwrap()
                ),
            )?;
            item
        }
        "fill" | "cancel" | "exit" | "trail" => {
            let id = p["id"].as_i64().context("Missing plan number")?;
            let raw: String = tx
                .query_row(
                    "SELECT body FROM trades WHERE session=? AND id=?",
                    params![s, id],
                    |r| r.get(0),
                )
                .context("Unknown plan")?;
            let mut t: Value = serde_json::from_str(&raw)?;
            ensure!(
                p["version"] == t["version"],
                "This trade changed. Reload before continuing"
            );
            let planned = op == "fill" || op == "cancel";
            ensure!(
                if planned {
                    t["status"] == "Planned"
                } else {
                    t["status"] == "Open"
                },
                "Invalid trade state"
            );
            let reason = text(p, "reason", 1000)?;
            let mut event = json!({"event":op,"reason":reason,"time":now()});
            match op {
                "cancel" => {
                    t["status"] = json!("Cancelled");
                }
                "trail" => {
                    let new = limit(p, "stop", 0.0001, 1e8)?;
                    ensure!(
                        new > get(&t, "stop") && new < get(&t, "target"),
                        "A trailing stop must rise and stay below the target"
                    );
                    event["before"] = t["stop"].clone();
                    event["stop"] = json!(new);
                    t["stop"] = json!(new);
                }
                _ => {
                    let day = date(p, "date")?;
                    ensure!(
                        !day.is_empty()
                            && day <= Utc::now().date_naive().to_string()
                            && t["lastFill"].as_str().is_none_or(|d| d <= day.as_str()),
                        "Check fill date and order"
                    );
                    let price = limit(p, "price", 0.0001, 1e8)?;
                    let qty = p["qty"].as_i64().context("Use whole shares")?;
                    ensure!((1..=100_000_000).contains(&qty), "Invalid quantity");
                    let fx = rates(t["ccy"].as_str().unwrap_or(""), p)?;
                    let fee = limit(p, "fee", 0., 1e6)?;
                    event = json!({"time":now(),"event":op,"qty":qty,"date":day,"price":price,"fx":fx,"fee":fee,"reason":reason});
                    if op == "fill" {
                        t["status"] = json!("Open");
                        t["entry"] = json!(price);
                        t["entryFee"] = json!(fee);
                        t["fx"] = json!(fx);
                        t["qty"] = json!(qty);
                        t["originalQty"] = json!(qty);
                        t["initialRisk"] = json!(remaining_risk(&t));
                        t["opened"] = json!(day);
                        let cfg = prefs(tx, s)?;
                        let reward = (get(&t, "target") * (1.0 - get(&t, "slip") / 10000.0)
                            - price)
                            * fx
                            * qty as f64
                            - fee
                            - get(&t, "fee");
                        let current = totals(
                            &trades(tx, s)?
                                .into_iter()
                                .filter(|x| x["id"] != t["id"])
                                .collect::<Vec<_>>(),
                        );
                        let max_risk = (get(&cfg, "equity") * get(&cfg, "risk") / 100.0).min(
                            get(&cfg, "equity") * get(&cfg, "heat") / 100.0 - get(&current, "risk"),
                        );
                        let max_capital = (get(&cfg, "equity") * get(&cfg, "weight") / 100.0)
                            .min(get(&cfg, "equity") - get(&current, "capital"));
                        t["deviation"] = json!(
                            get(&t, "initialRisk") > max_risk + 0.005
                                || price * fx * qty as f64 + fee > max_capital + 0.005
                                || reward < get(&cfg, "minR") * get(&t, "initialRisk")
                                || price <= get(&t, "stop")
                                || price >= get(&t, "target")
                                || qty > t["plan"]["qty"].as_i64().unwrap_or_default()
                                || get(&t, "initialRisk") > get(&t["plan"], "budget") + 0.005
                        );
                    } else {
                        let prev = t["qty"].as_i64().context("Missing quantity")?;
                        ensure!(qty <= prev, "Exit exceeds remaining shares");
                        let net = (price * fx - get(&t, "entry") * get(&t, "fx")) * qty as f64
                            - fee
                            - get(&t, "entryFee") * qty as f64 / get(&t, "originalQty");
                        t["qty"] = json!(prev - qty);
                        t["realized"] = json!(get(&t, "realized") + net);
                        event["net"] = json!(net);
                        if qty == prev {
                            t["status"] = json!("Closed");
                            t["closed"] = json!(day)
                        }
                    }
                    t["lastFill"] = json!(day);
                }
            }
            t["version"] = json!(t["version"].as_i64().unwrap() + 1);
            t["fills"]
                .as_array_mut()
                .context("Bad trade record")?
                .push(event.clone());
            tx.execute(
                "UPDATE trades SET status=?,body=? WHERE id=?",
                params![t["status"].as_str(), t.to_string(), id],
            )?;
            tx.execute(
                "INSERT INTO executions(trade,at,detail) VALUES(?,?,?)",
                params![id, now(), event.to_string()],
            )?;
            log(
                tx,
                s,
                op,
                &format!(
                    "#{id} {} · {}",
                    t["symbol"].as_str().unwrap(),
                    t["status"].as_str().unwrap()
                ),
            )?;
            t
        }
        _ => bail!("Unknown trading command"),
    };
    Ok(out)
}

/// Split unreserved risk and buying power equally. Recompute the complete batch
/// inside one write transaction before recording any plans.
pub fn group(db: &mut Connection, s: &str, p: &Value) -> Result<Value> {
    let commit = p["op"] == "save_plans";
    let items = p["items"].as_array().context("Expected draft items")?;
    ensure!((1..=6).contains(&items.len()), "Select one to six symbols");
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let mut cfg = prefs(&tx, s)?;
    if !commit && !p["equity"].is_null() {
        cfg["equity"] = json!(limit(p, "equity", 1., 1e10)?);
    }
    let mut seen = std::collections::BTreeSet::new();
    let mut rows = Vec::new();
    let mut risk = 0.;
    let mut capital = 0.;
    let held = totals(&trades(&tx, s)?);
    for a in items {
        let sym = text(a, "symbol", 24)?;
        ensure!(seen.insert(sym), "Duplicate symbol");
        let mut req = a.clone();
        req["op"] = json!("size");
        req["shares"] = Value::Null;
        let r = allocate(&tx, s, sym, &req, &cfg, items.len() as f64)?;
        if commit {
            ensure!(
                p["checked"] == true
                    && a["bar"] == r["bar"]
                    && a["basis"] == r["basis"]
                    && a["qty"] == r["qty"]
                    && a["risk"] == r["risk"]
                    && a["capital"] == r["capital"]
                    && r["block"] == "",
                "Check the latest prices, earnings, fees and available risk. Recalculate before saving."
            );
        }
        if r["block"] == "" {
            risk += get(&r, "risk");
            capital += get(&r, "capital");
        }
        rows.push(r)
    }
    let mut ids = Vec::new();
    if commit {
        for (i, draft) in rows.iter().enumerate() {
            let mut r = draft.clone();
            r["op"] = json!("plan");
            r["shares"] = r["qty"].clone();
            r["checked"] = json!(true);
            r["idea"] = items[i]["idea"].clone();
            ids.push(apply(&tx, s, &r)?["id"].clone());
        }
    }
    tx.commit()?;
    Ok(json!({"plans":rows,"risk":risk,"capital":capital,"existing":held,"ids":ids,"prefs":cfg}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn recheck_gap_and_share_cap() {
        let mut d = crate::open_db(":memory:", true).unwrap();
        crate::chart::seed(&mut d).unwrap();
        let mut p = json!({"op":"size","symbol":"ATLAS.US","entry":100,"stop":97,"target":106,"fx":1.0,"idea":"Test","checked":true,"shares":10});
        let v = action(&mut d, "desk", &p).unwrap();
        assert_eq!(v["maxQty"], 37);
        p["op"] = json!("plan");
        p["qty"] = v["qty"].clone();
        p["bar"] = v["bar"].clone();
        let t = action(&mut d, "desk", &p).unwrap();
        p["id"] = t["id"].clone();
        p["version"] = t["version"].clone();
        p["op"] = json!("recheck");
        p["entry"] = json!(102.0);
        let x = action(&mut d, "desk", &p).unwrap();
        assert_eq!(x["block"], "Below your minimum reward / risk");
        p["op"] = json!("revise");
        assert!(action(&mut d, "desk", &p).is_err());
        p["entry"] = json!(99.0);
        p["shares"] = json!(80);
        p["qty"] = json!(80);
        assert!(action(&mut d, "desk", &p).is_err());
        p["shares"] = json!(8);
        p["qty"] = json!(8);
        let x = action(&mut d, "desk", &p).unwrap();
        assert_eq!(x["version"], 2);
        assert_eq!(x["revisions"][0]["plan"]["qty"], 10);
        assert!(action(&mut d, "desk", &p).is_err());
        assert_eq!(state(&d, "desk").unwrap()["totals"]["planned"], 1);
    }
    #[test]
    fn lifecycle() {
        let mut d = crate::open_db(":memory:", true).unwrap();
        crate::chart::seed(&mut d).unwrap();
        let mut p =
            json!({"op":"size","symbol":"ATLAS.US","entry":100,"stop":97,"target":106,"fx":1.});
        let sized = action(&mut d, "desk", &p).unwrap();
        assert_eq!(sized["qty"], 37);
        p["entry"] = json!(102);
        assert!(
            action(&mut d, "desk", &p).unwrap()["ratio"]
                .as_f64()
                .unwrap()
                < 1.
        );
        p["entry"] = json!(100);
        p["bar"] = sized["bar"].clone();
        p["qty"] = sized["qty"].clone();
        p["op"] = json!("plan");
        p["idea"] = json!("Trend test");
        p["checked"] = json!(true);
        action(&mut d, "desk", &p).unwrap();
        assert!(action(&mut d, "desk", &p).is_err());
        let mut f = json!({"id":1,"version":1,"op":"fill","qty":10,"date":"2026-01-03","price":101.0,"fx":1.0,"fee":2});
        action(&mut d, "desk", &f).unwrap();
        assert!(action(&mut d, "desk", &f).is_err());
        f["op"] = json!("exit");
        f["version"] = json!(2);
        f["price"] = json!(110);
        f["qty"] = json!(4);
        let x = action(&mut d, "desk", &f).unwrap();
        assert_eq!(x["qty"], 6);
        assert!(action(&mut d, "desk", &f).is_err());
        f["version"] = json!(3);
        f["qty"] = json!(6);
        let x = action(&mut d, "desk", &f).unwrap();
        assert_eq!(get(&x, "realized"), 84.0);
        assert_eq!(x["status"], "Closed");
        assert_eq!(state(&d, "desk").unwrap()["totals"]["open"], 0);
    }
}
