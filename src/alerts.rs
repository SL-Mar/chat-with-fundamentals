//! Private, one-shot alerts on confirmed daily closes only. No quote polling.
use crate::{
    accounts::{Check, day, symbol},
    brief, views,
};
use rusqlite::{Connection, params};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeSet;

const IO: &str = "Could not read the local price alerts.";
const INVALID: &str = "Choose a different price above or below the last close.";
const CHANGED: &str = "This alert changed elsewhere. Refresh your chart.";
fn sql<T>(v: rusqlite::Result<T>) -> Check<T> {
    v.map_err(|_| IO)
}
fn init(c: &Connection) -> Check<()> {
    sql(c.execute_batch("CREATE TABLE IF NOT EXISTS price_alerts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, level REAL NOT NULL,
        start TEXT NOT NULL, reference REAL NOT NULL, hit TEXT, close REAL, notified INTEGER DEFAULT 0);
        CREATE UNIQUE INDEX IF NOT EXISTS active_level ON price_alerts(symbol,level) WHERE hit IS NULL;"))
}
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "lowercase", deny_unknown_fields)]
enum Request {
    List,
    Set {
        symbol: String,
        level: f64,
        date: String,
        close: f64,
        replace: Option<i64>,
    },
    Remove {
        id: i64,
    },
}
fn valid(x: f64) -> bool {
    (0.00000001..=1e12).contains(&x)
}
fn rows(c: &Connection) -> Check<Vec<Value>> {
    let mut stmt = sql(c.prepare(
        "SELECT id,symbol,level,start,reference,hit,close FROM price_alerts ORDER BY id DESC",
    ))?;
    let list = sql(stmt.query_map([], |r| {
        Ok(json!({
            "id":r.get::<_,i64>(0)?,"symbol":r.get::<_,String>(1)?,"level":r.get::<_,f64>(2)?,
            "date":r.get::<_,String>(3)?,"reference":r.get::<_,f64>(4)?,
            "hit":r.get::<_,Option<String>>(5)?,"close":r.get::<_,Option<f64>>(6)?
        }))
    }))?;
    sql(list.collect())
}
// In ascending date order, keep the first crossing even if later closes reverse.
fn observe(c: &Connection, t: &str, bars: &Value) -> Check<()> {
    let Some(list) = bars.as_array() else {
        return Ok(());
    };
    let mut q = sql(c.prepare(
        "SELECT id,level,start,reference FROM price_alerts WHERE symbol=? AND hit IS NULL",
    ))?;
    let armed = sql(q.query_map([t], |r| {
        Ok((
            r.get::<_, i64>(0)?,
            r.get::<_, f64>(1)?,
            r.get::<_, String>(2)?,
            r.get::<_, f64>(3)?,
        ))
    }))?;
    for a in armed {
        let (id, level, start, reference) = sql(a)?;
        for row in list {
            let (Some(d), Some(close)) = (row[0].as_str(), row[1].as_f64()) else {
                continue;
            };
            if d > start.as_str()
                && day(d)
                && valid(close)
                && (if level > reference {
                    close >= level
                } else {
                    close <= level
                })
            {
                sql(c.execute(
                    "UPDATE price_alerts SET hit=?,close=? WHERE id=? AND hit IS NULL",
                    params![d, close, id],
                ))?;
                break;
            }
        }
    }
    Ok(())
}
fn prices(c: &Connection, t: &str) -> Value {
    let local = brief::chart(t).unwrap_or_default();
    if let Some(mut item) = views::cached(c, "prices", t)
        && item["value"]["tape"]["date"].as_str() > local["tape"]["date"].as_str()
    {
        return item["value"].take();
    }
    local
}
fn check(c: &Connection) -> Check<()> {
    let symbols = rows(c)?
        .iter()
        .filter(|a| a["hit"].is_null())
        .filter_map(|a| a["symbol"].as_str().map(String::from))
        .collect::<BTreeSet<_>>();
    for t in symbols {
        observe(c, &t, &prices(c, &t)["bars"])?
    }
    Ok(())
}
pub fn imported(t: &str, bars: &Value) -> Check<()> {
    let c = views::db()?;
    init(&c)?;
    observe(&c, t, bars)
}
fn update(c: &mut Connection, req: Request) -> Check<()> {
    let tx = sql(c.transaction_with_behavior(rusqlite::TransactionBehavior::Immediate))?;
    match req {
        Request::List => (),
        Request::Remove { id } => {
            if sql(tx.execute("DELETE FROM price_alerts WHERE id=?", [id]))? != 1 {
                return Err(CHANGED);
            }
        }
        Request::Set {
            symbol: t,
            level,
            date,
            close,
            replace,
        } => {
            if !symbol(&t)
                || !valid(level)
                || !valid(close)
                || !day(&date)
                || (level - close).abs() < 1e-10
            {
                return Err(INVALID);
            }
            if let Some(id) = replace
                && sql(tx.execute(
                    "DELETE FROM price_alerts WHERE id=? AND symbol=? AND hit IS NULL",
                    params![id, t],
                ))? != 1
            {
                return Err(CHANGED);
            }
            if sql(
                tx.query_row("SELECT count(*) FROM price_alerts", [], |row| {
                    row.get::<_, i64>(0)
                }),
            )? >= 80
            {
                return Err("Dismiss a price alert before adding another.");
            }
            if sql(tx.execute(
                "INSERT OR IGNORE INTO price_alerts(symbol,level,start,reference) VALUES (?,?,?,?)",
                params![t, level, date, close],
            ))? != 1
            {
                return Err("This price is already tracked.");
            }
        }
    }
    sql(tx.commit())
}
pub fn request(input: Value) -> Check<Value> {
    let req: Request = serde_json::from_value(input).map_err(|_| INVALID)?;
    let mut c = views::db()?;
    init(&c)?;
    if let Request::Set {
        symbol: t,
        date,
        close,
        ..
    } = &req
    {
        if !symbol(t) {
            return Err(INVALID);
        }
        let p = prices(&c, t);
        if p["tape"]["date"].as_str().is_some_and(|d| {
            d > date.as_str()
                || (d == date
                    && p["tape"]["close"]
                        .as_f64()
                        .is_some_and(|v| (v - close).abs() > 1e-7 * close))
        }) {
            return Err(
                "A different close is available. Refresh this chart before setting an alert.",
            );
        }
    }
    if matches!(req, Request::List) {
        check(&c)?
    } else {
        update(&mut c, req)?
    }
    Ok(json!({"items":rows(&c)?}))
}

pub fn notify() -> Check<()> {
    let c = views::db()?;
    init(&c)?;
    check(&c)?;
    let mut q = sql(c.prepare("SELECT id FROM price_alerts WHERE hit IS NOT NULL AND notified=0"))?;
    let ids =
        sql(sql(q.query_map([], |r| r.get::<_, i64>(0)))?.collect::<rusqlite::Result<Vec<_>>>())?;
    for id in ids {
        if sql(c.execute(
            "UPDATE price_alerts SET notified=1 WHERE id=? AND notified=0",
            [id],
        ))? == 1
        {
            // The desktop lock screen should not disclose the symbol or threshold.
            let _ = std::process::Command::new("notify-send")
                .args([
                    "--app-name=CWF",
                    "Price alert",
                    "A daily close reached your level. Open CWF to review.",
                ])
                .status();
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn db() -> Connection {
        let c = Connection::open_in_memory().unwrap();
        init(&c).unwrap();
        c
    }
    fn set(level: f64, replace: Option<i64>) -> Request {
        Request::Set {
            symbol: "ABC.US".into(),
            level,
            date: "2025-01-03".into(),
            close: 100.,
            replace,
        }
    }
    #[test]
    fn both_directions_wait_for_new_closes_and_trigger_once() {
        let mut c = db();
        update(&mut c, set(105., None)).unwrap();
        update(&mut c, set(95., None)).unwrap();
        let data = json!([
            ["2025-01-01", 122.],
            ["2025-01-03", 94.],
            ["2025-01-04", 101., 22., null, 102., 110., 90.]
        ]);
        observe(&c, "ABC.US", &data).unwrap();
        assert!(rows(&c).unwrap().iter().all(|v| v["hit"].is_null()));
        let data = json!([
            ["2025-01-06", 105.],
            ["2025-01-07", 95.],
            ["2025-01-08", 110.]
        ]);
        observe(&c, "ABC.US", &data).unwrap();
        observe(&c, "ABC.US", &data).unwrap();
        let a = rows(&c).unwrap();
        assert_eq!(a[1]["hit"], "2025-01-06");
        assert_eq!(a[0]["close"], 95.);
        assert!(update(&mut c, set(99., Some(1))).is_err());
    }
    #[test]
    fn drag_is_atomic_and_ignores_stale_ids() {
        let mut c = db();
        update(&mut c, set(102., None)).unwrap();
        update(&mut c, set(98., None)).unwrap();
        assert!(update(&mut c, set(98., Some(1))).is_err());
        assert_eq!(rows(&c).unwrap().len(), 2);
        update(&mut c, set(105., Some(1))).unwrap();
        assert!(update(&mut c, set(112., Some(1))).is_err());
        assert!(update(&mut c, set(100., None)).is_err());
        update(&mut c, Request::Remove { id: 2 }).unwrap();
        assert_eq!(rows(&c).unwrap()[0]["level"], 105.);
    }
}
