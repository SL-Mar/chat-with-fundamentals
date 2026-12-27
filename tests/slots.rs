use chat_with_fundamentals::brief;
use chrono::{Days, NaiveDate, TimeZone, Utc};
use rusqlite::{Connection, params};
use serde_json::json;
use std::{fs, path::Path, process::Command};

fn fixtures(dir: &Path, area: &str) {
    let mut db = Connection::open(dir.join(format!("{area}.sqlite"))).unwrap();
    let tx = db.transaction().unwrap();
    tx.execute_batch("CREATE TABLE sessions(date TEXT PRIMARY KEY);
    CREATE TABLE universe(month TEXT,code TEXT,rank INTEGER);
    CREATE TABLE sector(code TEXT,sector TEXT);
    CREATE TABLE bars(code TEXT,date TEXT,close REAL,volume INTEGER,open REAL,high REAL,low REAL,flag TEXT);
    CREATE TABLE splits(code TEXT,date TEXT,ratio REAL);
    CREATE TABLE dividends(code TEXT,date TEXT,amount REAL);").unwrap();
    let end = NaiveDate::from_ymd_opt(2026, 12, 24).unwrap();
    let dates: Vec<_> = (0..60)
        .map(|d| end - Days::new(d))
        .filter(|&d| brief::trading(area, d))
        .take(22)
        .map(|d| d.to_string())
        .collect();
    for date in &dates {
        tx.execute("INSERT INTO sessions VALUES(?)", [date])
            .unwrap();
    }
    for i in 0..=14 {
        let ticker = if i == 0 {
            if area == "fr" {
                "CAC".to_string()
            } else {
                "SPY".to_string()
            }
        } else {
            format!("MOCK{i}")
        };
        if i != 0 {
            tx.execute(
                "INSERT INTO universe VALUES('2026-12',?,?)",
                params![ticker, i],
            )
            .unwrap();
        }
        tx.execute("INSERT INTO sector VALUES(?,?)", params![ticker, ticker])
            .unwrap();
        for (index, date) in dates.iter().rev().enumerate() {
            let price = 70. + (index as f64) * (if i % 2 == 0 { 0.12 } else { -0.17 });
            tx.execute(
                "INSERT INTO bars VALUES(?,?,?,300000,?,?,?,NULL)",
                params![ticker, date, price, price, price + 1., price - 1.],
            )
            .unwrap();
        }
    }
    tx.execute("UPDATE bars SET volume=100 WHERE code='MOCK14'", [])
        .unwrap();
    tx.commit().unwrap()
}
#[test]
fn scheduled_publications_are_private_and_not_replaced() {
    const CHILD: &str = "CWF_TEST_ISOLATED_SLOT_CHILD";
    if std::env::var_os(CHILD).is_none() {
        let folder = tempfile::tempdir().unwrap();
        let dir = folder.path();
        for area in ["fr", "us"] {
            fixtures(dir, area)
        }
        let config = json!({"fr":dir.join("fr.sqlite"),"us":dir.join("us.sqlite")});
        fs::write(dir.join("markets.json"), config.to_string()).unwrap();
        let result = Command::new(std::env::current_exe().unwrap())
            .env(CHILD, "1")
            .env("CWF_HOME", dir)
            .env_remove("CWF_MARKETS")
            .status()
            .unwrap();
        assert!(result.success());
        return;
    }
    let at = |hour, min| Utc.with_ymd_and_hms(2026, 12, 28, hour, min, 0).unwrap();
    assert!(brief::save(at(8, 29)).unwrap().is_none());
    for (hour, area) in [(8, "fr"), (14, "us")] {
        let path = brief::save(at(hour, 30)).unwrap().unwrap();
        let old = fs::read(&path).unwrap();
        let report = brief::view(path.file_name().unwrap().to_str().unwrap()).unwrap();
        assert_eq!(report[area]["date"], "2026-12-24");
        assert_eq!(report[area]["expected"], "2026-12-24");
        assert_eq!(report[area]["total"], 14);
        assert!(report[area]["score"].is_number());
        assert_eq!(report[area]["original"], false);
        let audit = &report[area]["audit"]["rows"];
        let excluded = if area == "fr" {
            "MOCK14.PA"
        } else {
            "MOCK14.US"
        };
        assert_eq!(audit[excluded]["reason"], "Median volume below 50,000");
        assert_eq!(audit[excluded]["volume"], 100.);
        assert!(audit[excluded]["rank"].is_null());
        assert_eq!(
            audit
                .as_object()
                .unwrap()
                .values()
                .filter(|x| x["reason"] == "Below selection cutoff")
                .count(),
            3
        );
        for b in report[area]["baskets"].as_array().unwrap() {
            assert_eq!(b["picks"].as_array().unwrap().len(), 5);
            for (i, p) in b["picks"].as_array().unwrap().iter().enumerate() {
                let audit = &report[area]["audit"]["rows"][p["symbol"].as_str().unwrap()];
                assert_eq!(audit["rank"], i + 1);
                assert_eq!(audit["reason"], "Selected");
                assert_eq!(audit["side"], b["side"]);
                assert_eq!(audit["volume"], 300000.);
                assert_eq!(audit["turnover"], p["turnover"]);
                assert_eq!(audit["momentum"], p["momentum"]);
            }
        }
        assert!(brief::save(at(hour, 31)).unwrap().is_none());
        assert_eq!(fs::read(&path).unwrap(), old);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o077, 0)
        }
    }
    assert_eq!(brief::latest().as_array().unwrap().len(), 2);
    let review = chat_with_fundamentals::review::review(3, at(14, 32).date_naive()).unwrap();
    let rows = review["rows"].as_array().unwrap();
    assert_eq!(rows.len(), 4);
    assert!(
        rows.iter()
            .all(|r| r["pending"] == 1 && r["count"] == 0 && r["all"].is_null())
    );
    assert_eq!(review["rejected"], 0);
    assert!(brief::view("../markets.json").is_err());
    let stale = brief::market("us", NaiveDate::from_ymd_opt(2026, 12, 29).unwrap()).unwrap();
    assert_ne!(stale["date"], stale["expected"]);
    assert!(!stale["notes"].as_array().unwrap().is_empty())
}
