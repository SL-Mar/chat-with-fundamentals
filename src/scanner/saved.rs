//! Immutable, versioned scan definitions in the private View database.
use super::{BAD, pool};
use crate::{
    accounts::{Check, symbol},
    views,
};
use rusqlite::{Connection, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

const IO: &str = "Could not read the saved scans.";
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Scan {
    version: u8,
    name: String,
    area: String,
    days: usize,
    universe: String,
    symbols: Vec<String>,
    plan: Value,
}
pub(super) fn validate(p: &Value) -> Check<()> {
    if p["supported"] != true
        || !p["count"].as_u64().is_some_and(|n| (1..=5).contains(&n))
        || p.as_object().is_none_or(|o| o.len() != 6)
        || p["filters"]
            .as_array()
            .is_none_or(|a| a.iter().any(|f| f.as_object().is_none_or(|o| o.len() != 3)))
    {
        return Err(BAD);
    }
    pool(&json!({"audit":{"rows":{}}}), p)?;
    Ok(())
}
impl Scan {
    fn validate(&self) -> Check<()> {
        if self.version != 1
            || self.name.trim().is_empty()
            || self.name.chars().count() > 40
            || self.name.chars().any(|c| c.is_control())
            || views::coder::sensitive(&self.name)
            || !matches!(self.days, 5 | 21)
            || !matches!(self.area.as_str(), "fr" | "us" | "it" | "nl" | "be")
            || self.symbols.len() > 30
            || self.symbols.iter().any(|s| !symbol(s))
            || self.symbols.iter().collect::<BTreeSet<_>>().len() != self.symbols.len()
            || self.universe.is_empty() == self.symbols.is_empty()
            || self.universe.len() > 30
            || !self
                .universe
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || c == b'-')
        {
            return Err(BAD);
        }
        validate(&self.plan)
    }
}
pub(super) fn run(report: &Value, p: &Value) -> Check<Value> {
    validate(p)?;
    let limit = p["count"].as_u64().ok_or(BAD)? as usize;
    let per_sector = report["audit"]["rules"]["sector"].as_u64().ok_or(BAD)? as usize;
    let rows = pool(report, p)?;
    let mut counts = BTreeMap::new();
    let mut picks = Vec::new();
    let mut evidence = vec![p["sort"].clone()];
    for f in p["filters"].as_array().ok_or(BAD)? {
        if !evidence.contains(&f["field"]) {
            evidence.push(f["field"].clone());
        }
    }
    let mut sample = Vec::new();
    for row in &rows {
        let sector = row["sector"].as_str().unwrap_or("").trim().to_lowercase();
        let n = counts
            .entry((sector.clone(), row["side"].as_str()))
            .or_insert(0);
        let excluded = !sector.is_empty() && *n >= per_sector;
        if !excluded && picks.len() < limit {
            *n += 1;
            picks.push(json!({"symbol":row["symbol"],"evidence":evidence}));
        }
        if sample.len() < 30 || picks.last().is_some_and(|r| r["symbol"] == row["symbol"]) {
            let mut item = row.clone();
            item["capped"] = json!(excluded);
            sample.push(item);
        }
    }
    Ok(json!({"picks":picks,"matched":rows.len(),"pool":sample,"plan":p}))
}
fn list(db: &Connection) -> Check<Value> {
    let mut stmt = db
        .prepare("SELECT id,body FROM scans ORDER BY id")
        .map_err(|_| IO)?;
    let mut rows = stmt.query([]).map_err(|_| IO)?;
    let mut items = vec![];
    while let Some(r) = rows.next().map_err(|_| IO)? {
        let id: i64 = r.get(0).map_err(|_| IO)?;
        let text: String = r.get(1).map_err(|_| IO)?;
        let scan: Scan = serde_json::from_str(&text).map_err(|_| IO)?;
        scan.validate()?;
        items.push(json!({"id":id,"scan":scan}));
    }
    Ok(json!({"items":items}))
}
fn library(mut db: Connection, input: Value) -> Check<Value> {
    db.execute_batch("CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT COLLATE NOCASE UNIQUE NOT NULL,body TEXT NOT NULL)").map_err(|_|IO)?;
    let id = input["id"].as_i64().unwrap_or(0);
    match input["action"].as_str() {
        Some("list") => list(&db),
        Some("save") => {
            let mut scan: Scan = serde_json::from_value(input["scan"].clone()).map_err(|_| BAD)?;
            scan.name = scan.name.trim().to_owned();
            scan.validate()?;
            let tx = db.transaction().map_err(|_| IO)?;
            tx.execute(
                "INSERT INTO scans(name,body) VALUES(?,?)",
                params![scan.name, json!(scan).to_string()],
            )
            .map_err(|_| "Choose a unique scan name and check local storage.")?;
            let mut result = list(&tx)?;
            result["saved"] = json!(tx.last_insert_rowid());
            tx.commit().map_err(|_| IO)?;
            Ok(result)
        }
        Some("delete") if id > 0 && input["confirmed"] == true => {
            db.execute("DELETE FROM scans WHERE id=?", [id])
                .map_err(|_| IO)?;
            list(&db)
        }
        Some("run" | "replay") => {
            let s = if id > 0 {
                list(&db)?["items"]
                    .as_array()
                    .ok_or(IO)?
                    .iter()
                    .find(|r| r["id"] == id)
                    .ok_or("This scan no longer exists.")?["scan"]
                    .clone()
            } else {
                input["scan"].clone()
            };
            let scan: Scan = serde_json::from_value(s).map_err(|_| BAD)?;
            scan.validate()?;
            if input["action"] == "replay" {
                if id <= 0 {
                    return Err("Freeze the scan before replaying it.");
                }
                return super::replay::analyze(
                    &scan.area,
                    &scan.universe,
                    scan.days,
                    &scan.plan,
                    &input,
                );
            }
            let mut report =
                crate::universe::rank(&scan.universe, &scan.area, scan.days, &scan.symbols, 5)?;
            super::year::attach(&db, &mut report, &scan.plan)?;
            let result = run(&report, &scan.plan)?;
            Ok(json!({"report":report,"result":result,"scan":scan}))
        }
        _ => Err(BAD),
    }
}
pub(crate) fn request(input: Value) -> Check<Value> {
    library(views::db()?, input)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn plan() -> Value {
        json!({"supported":true,"side":"long","count":3,"sort":"momentumPct","descending":true,
        "filters":[{"field":"belowHighPct","op":"lte","value":3}]})
    }
    #[test]
    fn frozen_rules_are_deterministic_and_use_new_prices() {
        let base = json!({"side":"long","sizeLimit":12,"price":18.0,"momentum":0.14,"week":0.01,"day":0.001,"turnover":6e6,"volRatio":1.1,"gapHigh":-0.01,"gapLow":0.07,"sector":"Tech"});
        let mut rows = json!({"B.US":base,"A.US":base,"C.US":base,"D.US":base});
        rows["D.US"]["sector"] = json!("Health");
        let mut report = json!({"audit":{"rows":rows,"rules":crate::screen::Rules::default()}});
        let p = plan();
        let a = run(&report, &p).unwrap();
        assert_eq!(a, run(&report, &p).unwrap());
        assert_eq!(a["picks"][0]["symbol"], "A.US");
        assert_eq!(a["picks"][2]["symbol"], "D.US");
        report["audit"]["rows"]["A.US"]["gapHigh"] = json!(-0.1);
        assert_eq!(run(&report, &p).unwrap()["picks"][0]["symbol"], "B.US");
    }
    #[test]
    fn immutable_scan_survives_reopen_without_model() {
        let dir = tempfile::tempdir().unwrap();
        let call = |v| library(Connection::open(dir.path().join("test.db")).unwrap(), v);
        let scan = json!({"name":"Near highs","version":1,"area":"us","days":21,"universe":"us","symbols":[],"plan":plan()});
        let save = json!({"action":"save","scan":scan});
        assert_eq!(call(save.clone()).unwrap()["saved"], 1);
        assert!(call(save).is_err());
        assert_eq!(
            call(json!({"action":"list"})).unwrap()["items"][0]["scan"],
            scan
        );
        assert!(call(json!({"action":"delete","id":1})).is_err());
        assert_eq!(
            call(json!({"action":"delete","id":1,"confirmed":true})).unwrap()["items"],
            json!([])
        );
        let mut bad = plan();
        bad["sort"] = json!("unknown");
        assert!(validate(&bad).is_err());
    }
}
