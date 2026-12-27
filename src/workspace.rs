//! Private data never enters the checkout. The optional workspace points to
//! an existing journal and keeps the identifiers of the original "desk" session.
use crate::{
    accounts::{Check, day, symbol},
    brief, swing,
};
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};
use serde::Deserialize;
use serde_json::{Value, json};
use std::path::PathBuf;
use std::time::Duration;

const UNAVAILABLE: &str = "Local journal unavailable. Check your research directory.";
const CONFLICT: &str = "The journal has changed. Refresh and retry.";
const INVALID: &str = "Invalid setup. Check your levels and limits.";

pub struct Workspace {
    path: PathBuf,
    #[cfg(unix)]
    worker: cwf_desk::Worker,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Scenario {
    id: String,
    ticker: String,
    date: String,
    values: swing::Plan,
    note: String,
    status: String,
}

fn valid_id(id: &str) -> bool {
    id.len() == 36
        && id.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                b == b'-'
            } else {
                b.is_ascii_hexdigit()
            }
        })
}

fn scenario(input: &Value) -> Check<Value> {
    let v: Scenario = serde_json::from_value(input.clone()).map_err(|_| INVALID)?;
    if !valid_id(&v.id)
        || !symbol(&v.ticker)
        || !day(&v.date)
        || v.note.chars().count() > 1200
        || !matches!(v.status.as_str(), "Watching" | "Archived")
    {
        return Err(INVALID);
    }
    let size = swing::size(&v.values)?;
    Ok(
        json!({"id":v.id, "ticker":v.ticker, "values":v.values, "size":size,
        "date":v.date, "note":v.note, "status":v.status}),
    )
}

fn sql<T>(r: rusqlite::Result<T>) -> Check<T> {
    r.map_err(|_| UNAVAILABLE)
}

impl Workspace {
    pub fn configured() -> Check<Option<Self>> {
        let config = brief::root().join("research.json");
        if !cfg!(unix) || !config.try_exists().map_err(|_| UNAVAILABLE)? {
            return Ok(None);
        }
        let bytes = std::fs::read(config).map_err(|_| UNAVAILABLE)?;
        let value: Value = serde_json::from_slice(&bytes).map_err(|_| UNAVAILABLE)?;
        let root = PathBuf::from(value["home"].as_str().ok_or(UNAVAILABLE)?);
        if !root.is_absolute() {
            return Err(UNAVAILABLE);
        }
        let this = Self::at(root.join("research/desk.sqlite"));
        this.db()?;
        Ok(Some(this))
    }
    fn at(path: PathBuf) -> Self {
        Self {
            path,
            #[cfg(unix)]
            worker: Default::default(),
        }
    }
    fn db(&self) -> Check<Connection> {
        let meta = self.path.symlink_metadata().map_err(|_| UNAVAILABLE)?;
        if !meta.is_file() {
            return Err(UNAVAILABLE);
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            if meta.permissions().mode() & 0o077 != 0 {
                return Err(UNAVAILABLE);
            }
        }
        let db = sql(Connection::open_with_flags(
            &self.path,
            OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        ))?;
        sql(db.busy_timeout(Duration::from_secs(5)))?;
        sql(db.execute_batch("PRAGMA trusted_schema=OFF;"))?;
        let real: bool =
            sql(db.query_row("SELECT demo=0 FROM mode WHERE id=1", [], |row| row.get(0)))?;
        if !real {
            return Err(UNAVAILABLE);
        }
        Ok(db)
    }
    pub fn facts(&self, ticker: &str) -> Option<Value> {
        let row: String = self
            .db()
            .ok()?
            .query_row(
                "SELECT stats FROM instruments WHERE symbol=?",
                [ticker],
                |r| r.get(0),
            )
            .ok()?;
        let source: Value = serde_json::from_str(&row).ok()?;
        let date = source["fundDate"].as_str()?.get(..10)?;
        if !day(date) {
            return None;
        }
        let mut out =
            json!({"name":crate::accounts::string(&source["name"]),"date":date,"metrics":{}});
        for key in [
            "pe",
            "pb",
            "ev_ebitda",
            "profit_margin",
            "operating_margin",
            "roe",
            "revenue_growth",
            "earnings_growth",
            "fcf_yield",
            "pe_forward",
        ] {
            if let Some(v) = crate::accounts::num(&source["fund"][key]) {
                out["metrics"][key] = json!(v);
            }
        }
        Some(out)
    }
    pub fn shipping(&self) -> bool {
        self.path
            .with_file_name("desks")
            .join("shipping.json")
            .is_file()
    }
    #[cfg(unix)]
    pub fn dialog(&self, req: Value) -> Check<Value> {
        self.db()?;
        self.worker
            .request(self.path.to_str().ok_or(UNAVAILABLE)?, req)
            .map_err(|_| "Research interrupted. Check Python and your local archive.")
    }
    pub fn journal(&self, req: Value) -> Check<Value> {
        let mut db = self.db()?;
        let op = req["action"].as_str().unwrap_or("read");
        let tx = sql(db.transaction_with_behavior(if op == "read" {
            rusqlite::TransactionBehavior::Deferred
        } else {
            rusqlite::TransactionBehavior::Immediate
        }))?;
        let exists = |name: &str| {
            sql(tx.query_row(
                "SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type='table' AND name=?)",
                [name],
                |r| r.get::<_, bool>(0),
            ))
        };
        if op != "read" {
            sql(tx.execute_batch("CREATE TABLE IF NOT EXISTS cwf_scenarios(id TEXT PRIMARY KEY, body TEXT NOT NULL, revision INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS sq_watchlist(session TEXT,area TEXT,symbol TEXT,added TEXT,PRIMARY KEY(session,area,symbol));"))?;
        }
        match op {
            "read" => (),
            "save" | "import" => {
                let items = req["plans"]
                    .as_array()
                    .filter(|a| a.len() <= 500 && !a.is_empty())
                    .ok_or(INVALID)?;
                for item in items {
                    let p = scenario(item)?;
                    let key = p["id"].as_str().ok_or(INVALID)?;
                    let old: Option<String> = sql(tx
                        .query_row("SELECT body FROM cwf_scenarios WHERE id=?", [key], |r| {
                            r.get(0)
                        })
                        .optional())?;
                    if let Some(raw) = old {
                        let mut saved: Value =
                            serde_json::from_str(&raw).map_err(|_| UNAVAILABLE)?;
                        if op == "import" {
                            saved["status"] = p["status"].clone()
                        }
                        if saved != p {
                            return Err(CONFLICT);
                        }
                    } else {
                        sql(tx.execute(
                            "INSERT INTO cwf_scenarios VALUES(?,?,1)",
                            params![key, p.to_string()],
                        ))?;
                    }
                }
            }
            "status" => {
                let key = req["id"].as_str().filter(|s| valid_id(s)).ok_or(INVALID)?;
                let rev = req["revision"].as_i64().ok_or(INVALID)?;
                let target = req["status"]
                    .as_str()
                    .filter(|s| matches!(*s, "Watching" | "Archived"))
                    .ok_or(INVALID)?;
                let updated=sql(tx.execute("UPDATE cwf_scenarios SET body=json_set(body,'$.status',?), revision=revision+1 WHERE id=? AND revision=?",params![target,key,rev]))?;
                if updated != 1 {
                    return Err(CONFLICT);
                }
            }
            "watch" => {
                let ticker = req["ticker"]
                    .as_str()
                    .filter(|s| symbol(s))
                    .ok_or(INVALID)?;
                let area = match ticker.rsplit_once('.') {
                    Some((_, "US")) => "us",
                    Some((_, "PA")) => "fr",
                    _ => return Err(INVALID),
                };
                if req["on"].as_bool().ok_or(INVALID)? {
                    sql(tx.execute(
                        "INSERT OR IGNORE INTO sq_watchlist VALUES('desk',?,?,?)",
                        params![area, ticker, chrono::Utc::now().to_rfc3339()],
                    ))?;
                } else {
                    sql(tx.execute(
                        "DELETE FROM sq_watchlist WHERE session='desk' AND area=? AND symbol=?",
                        params![area, ticker],
                    ))?;
                }
            }
            _ => return Err(INVALID),
        }
        let mut plans = Vec::new();
        if exists("cwf_scenarios")? {
            let mut query =
                sql(tx.prepare("SELECT body,revision FROM cwf_scenarios ORDER BY rowid DESC"))?;
            for row in
                sql(query.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i64>(1)?))))?
            {
                let (raw, rev) = sql(row)?;
                let mut p: Value = serde_json::from_str(&raw).map_err(|_| UNAVAILABLE)?;
                p["revision"] = json!(rev);
                plans.push(p);
            }
        }
        let mut watch = Vec::new();
        if exists("sq_watchlist")? {
            let mut query = sql(tx.prepare(
                "SELECT symbol FROM sq_watchlist WHERE session='desk' ORDER BY added DESC",
            ))?;
            for row in sql(query.query_map([], |r| r.get::<_, String>(0)))? {
                watch.push(sql(row)?);
            }
        }
        let mut tracking = Vec::new();
        if exists("sq_trends")? {
            let mut query=sql(tx.prepare("SELECT symbol, body FROM sq_trends WHERE session='desk' AND archived IS NULL ORDER BY id DESC"))?;
            for row in
                sql(query.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))))?
            {
                let (ticker, raw) = sql(row)?;
                let p: Value = serde_json::from_str(&raw).map_err(|_| UNAVAILABLE)?;
                tracking.push(json!({"ticker":ticker,"side":p["side"],"date":p["date"],"end":p["dates"].as_array().and_then(|d|d.last()),"trigger":p["trigger"],"stop":p["stop"]}));
            }
        }
        #[cfg(unix)]
        let portfolio = cwf_desk::portfolio(&tx).map_err(|_| UNAVAILABLE)?;
        #[cfg(not(unix))]
        let portfolio = Value::Null;
        sql(tx.commit())?;
        Ok(json!({"plans":plans, "watch":watch, "tracking":tracking, "portfolio":portfolio}))
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;
    #[test]
    fn private_and_transactional_journal() {
        let d = tempfile::tempdir().unwrap();
        let db_path = d.path().join("desk.sqlite");
        let db = Connection::open(&db_path).unwrap();
        db.execute_batch(
            "CREATE TABLE mode(id,demo);INSERT INTO mode VALUES(1,1);
            CREATE TABLE limits(session,prefs);
            CREATE TABLE trades(session,id,body);
            CREATE TABLE watch(session,symbol,alert,below,earnings,idea);",
        )
        .unwrap();
        let ws = Workspace::at(db_path.clone());
        let mode =
            |n| std::fs::set_permissions(&db_path, std::fs::Permissions::from_mode(n)).unwrap();
        mode(0o600);
        assert!(ws.db().is_err());
        db.execute_batch("UPDATE mode SET demo=0").unwrap();
        mode(0o644);
        assert!(ws.db().is_err());
        mode(0o600);
        let id = "00000000-0000-4000-8000-000000000001";
        let p = json!({"id":id,"ticker":"TEST.US","date":"2026-02-13","status":"Watching","note":"Fixture",
            "values":{"side":"long","entry":100.,"stop":98.,"target":104.,"budget":20.,"ceiling":3000.}});
        let read = || ws.journal(json!({})).unwrap();
        assert_eq!(
            ws.journal(json!({"action":"import","plans":[p,{}]})),
            Err(INVALID)
        );
        assert_eq!(read()["plans"], json!([]));
        for _ in 0..2 {
            let r = ws.journal(json!({"action":"save","plans":[p]})).unwrap();
            assert_eq!(r["plans"].as_array().unwrap().len(), 1);
            assert_eq!(r["plans"][0]["size"]["shares"], 10);
        }
        let status = json!({"action":"status","id":id,"revision":1,"status":"Archived"});
        assert_eq!(
            ws.journal(status.clone()).unwrap()["plans"][0]["revision"],
            2
        );
        assert_eq!(ws.journal(status), Err(CONFLICT));
        assert_eq!(
            ws.journal(json!({"action":"import","plans":[p]})).unwrap()["plans"][0]["status"],
            "Archived"
        );
        assert_eq!(
            ws.journal(json!({"action":"watch","ticker":"TEST.PA","on":true}))
                .unwrap()["watch"],
            json!(["TEST.PA"])
        );
        assert!(
            ws.journal(json!({"action":"watch","ticker":"TEST.*","on":true}))
                .is_err()
        );
    }
}
