use crate::{
    accounts::{Bar, Check, day, symbol},
    screen::{self, Pick, Rules, Stock},
    swing,
};
use chrono::{DateTime, Datelike, Days, NaiveDate, Timelike, Utc, Weekday};
use chrono_tz::{America::New_York, Europe::Paris};
use rusqlite::{Connection, OpenFlags, params};
use serde_json::{Value, json};
use std::{
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    time::Instant,
};

const NO_DATA: &str = "Archive de marché locale absente ou inaccessible.";
const CLOSED_US: &str = "2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25 2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24";
const CLOSED_FR: &str =
    "2026-01-01 2026-04-03 2026-04-06 2026-05-01 2026-12-25 2027-01-01 2027-03-26 2027-03-29";
const FED: &str = "2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09 2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15";
const ECB: &str = "2026-02-05 2026-03-19 2026-04-30 2026-06-11 2026-07-23 2026-09-10 2026-10-29 2026-12-17 2027-02-04 2027-03-18 2027-04-29 2027-06-10 2027-07-22 2027-09-09";
pub fn trading(area: &str, d: NaiveDate) -> bool {
    (2026..=2027).contains(&d.year())
        && !matches!(d.weekday(), Weekday::Sat | Weekday::Sun)
        && !(if area == "fr" { CLOSED_FR } else { CLOSED_US }).contains(&d.to_string())
}
pub fn slot(now: DateTime<Utc>) -> Option<String> {
    let p = now.with_timezone(&Paris);
    let minutes = p.hour() * 60 + p.minute();
    let (area, label) = match minutes {
        570..=574 => ("fr", "0930"),
        930..=934 => ("us", "1530"),
        _ => return None,
    };
    trading(area, p.date_naive()).then(|| format!("{}-{label}", p.date_naive()))
}
fn calendar(area: &str, d: NaiveDate) -> (String, Vec<String>) {
    let mut notes = vec![];
    if !trading(area, d) {
        notes.push("Marché fermé ou calendrier non vérifié".into())
    }
    let mut start = d;
    for _ in 0..10 {
        start = start - Days::new(1);
        if trading(area, start) {
            break;
        }
    }
    let mut n = 0;
    for i in 0..14 {
        let date = d + Days::new(i);
        if date.to_string().as_str() > "2027-09-30" {
            notes.push("Calendrier monétaire à vérifier".into());
            break;
        }
        if FED.contains(&date.to_string()) {
            notes.push(format!("Décision Fed le {date}"))
        }
        if area == "fr" && ECB.contains(&date.to_string()) {
            notes.push(format!("Décision BCE le {date}"))
        }
        if trading(area, date) {
            n += 1;
        }
        if n == 5 {
            break;
        }
    }
    (start.to_string(), notes)
}
fn home() -> PathBuf {
    env::var_os("HOME")
        .or_else(|| env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_default()
}
pub fn root() -> PathBuf {
    env::var_os("CWF_HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| home().join(".local/share/cwf"))
}
fn read(path: &Path) -> Check<Value> {
    if fs::metadata(path).map_err(|_| NO_DATA)?.len() > 4_000_000 {
        return Err(NO_DATA);
    }
    serde_json::from_slice(&fs::read(path).map_err(|_| NO_DATA)?).map_err(|_| NO_DATA)
}
fn location() -> PathBuf {
    env::var_os("CWF_MARKETS")
        .map(PathBuf::from)
        .unwrap_or_else(|| root().join("markets.json"))
}
fn db(area: &str) -> Check<Connection> {
    if !matches!(area, "us" | "fr") {
        return Err(NO_DATA);
    }
    let config = read(&location())?;
    let raw = config[area].as_str().ok_or(NO_DATA)?;
    let path = raw
        .strip_prefix("~/")
        .map(|s| home().join(s))
        .unwrap_or_else(|| PathBuf::from(raw));
    let c = Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
    )
    .map_err(|_| NO_DATA)?;
    c.execute_batch("PRAGMA query_only=ON; PRAGMA trusted_schema=OFF; BEGIN;")
        .map_err(|_| NO_DATA)?;
    Ok(c)
}
fn venue(area: &str) -> (&'static str, &'static str) {
    if area == "fr" {
        ("PA", "CAC")
    } else {
        ("US", "SPY")
    }
}
fn read_bar(row: &rusqlite::Row, off: usize) -> rusqlite::Result<Bar> {
    Ok(Bar(
        row.get(off)?,
        row.get(off + 1)?,
        row.get(off + 2)?,
        None,
        row.get(off + 3)?,
        row.get(off + 4)?,
        row.get(off + 5)?,
    ))
}
pub fn chart(ticker: &str) -> Check<Value> {
    if !symbol(ticker) {
        return Err("Symbole invalide.");
    }
    let (code, market) = ticker.rsplit_once('.').unwrap();
    let area = match market {
        "PA" => "fr",
        "US" => "us",
        _ => return Err(NO_DATA),
    };
    let conn = db(area)?;
    let mut stmt=conn.prepare("SELECT date,close,volume,open,high,low FROM bars WHERE code=? AND close>0 AND volume>0 AND date<? AND flag IS NULL ORDER BY date DESC LIMIT 750").map_err(|_|NO_DATA)?;
    let mut rows: Vec<_> = stmt
        .query_map(params![code, Utc::now().date_naive().to_string()], |r| {
            read_bar(r, 0)
        })
        .map_err(|_| NO_DATA)?
        .collect::<Result<_, _>>()
        .map_err(|_| NO_DATA)?;
    rows.reverse();
    let tape = swing::tape(&rows)?;
    Ok(json!({"bars":rows,"tape":tape,"source":"lake"}))
}
// Optional handover from a running Quant desk. Import only symbols, never its
// account, notes, holdings or journal. All prices are checked against the lake.
fn original(area: &str, asof: &str) -> Option<(Vec<String>, Vec<String>)> {
    let cfg = read(&location()).ok()?;
    let folder = PathBuf::from(cfg["boards"].as_str()?);
    let p = read(&folder.join("evaluation.json")).ok()?;
    let id = p["id"].as_str()?;
    if !day(id) {
        return None;
    }
    let board = read(&folder.join(id).join(format!("{area}.json"))).ok()?;
    if board["through"] != asof || board["mode"] != "simulated" {
        return None;
    }
    let extract = |k: &str| {
        board["insights"][k]
            .as_array()?
            .iter()
            .take(5)
            .map(|p| p["symbol"].as_str().map(str::to_string))
            .collect::<Option<Vec<_>>>()
    };
    Some((extract("picks")?, extract("shorts")?))
}
fn rows(
    c: &Connection,
    cutoff: &str,
    area: &str,
) -> rusqlite::Result<(Vec<String>, BTreeStock, usize)> {
    let mut dates: Vec<String> = c
        .prepare("SELECT date FROM sessions WHERE date<=? ORDER BY date DESC LIMIT 22")?
        .query_map([cutoff], |r| r.get(0))?
        .collect::<Result<_, _>>()?;
    dates.reverse();
    if dates.len() < 22 {
        return Err(rusqlite::Error::QueryReturnedNoRows);
    }
    let end = &dates[21];
    let start = &dates[0];
    let (suffix, proxy) = venue(area);
    let mut all = BTreeStock::new();
    let mut count = 0;
    let mut members=c.prepare("SELECT u.code, COALESCE(s.sector,'') FROM universe u LEFT JOIN sector s ON s.code=u.code WHERE u.month=? ORDER BY u.rank LIMIT 1500")?;
    let mut tickers = members
        .query_map([&end[..7]], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
        })?
        .collect::<Result<Vec<_>, _>>()?;
    tickers.retain(|(code, _)| code != proxy);
    tickers.push((proxy.to_string(), String::new()));
    let mut stmt=c.prepare("SELECT b.date,b.close,b.volume,b.open,b.high,b.low,b.flag,coalesce(d.amount,0.0),s.ratio FROM bars b LEFT JOIN dividends d ON d.code=b.code AND d.date=b.date LEFT JOIN splits s ON s.code=b.code AND s.date=b.date WHERE b.code=? AND b.date BETWEEN ? AND ? ORDER BY b.date")?;
    for (code, sector) in tickers {
        if code != proxy {
            count += 1;
        }
        let ticker = format!("{code}.{suffix}");
        if !symbol(&ticker) {
            continue;
        }
        let mut cur = stmt.query(params![code, start, end])?;
        let mut bars: Vec<Bar> = Vec::new();
        while let Some(row) = cur.next()? {
            let Ok(mut b) = read_bar(row, 0) else { break };
            let flag: Option<String> = row.get(6)?;
            if b.1 <= 0.
                || b.2 <= 0.
                || flag.is_some()
                || row.get::<_, Option<f64>>(8)?.is_some()
                || dates.get(bars.len()) != Some(&b.0)
            {
                break;
            }
            let div: f64 = row.get(7)?;
            b.3 = Some(if let Some(prev) = bars.last() {
                prev.mark() * (b.1 + div) / prev.1
            } else {
                b.1
            });
            bars.push(b);
        }
        if bars.len() == 22 {
            all.insert(
                ticker.clone(),
                Stock {
                    symbol: ticker,
                    sector,
                    bars,
                },
            );
        }
    }
    Ok((dates, all, count))
}
type BTreeStock = std::collections::BTreeMap<String, Stock>;
pub fn sentiment(
    trend: Option<(f64, f64)>,
    up: usize,
    above: usize,
    n: usize,
    total: usize,
) -> (&'static str, Option<i32>) {
    if n == 0 || n * 10 < total * 9 || trend.is_none() {
        return ("Indisponible", None);
    }
    let direction = |x: f64| {
        if x > 0. {
            1
        } else if x < 0. {
            -1
        } else {
            0
        }
    };
    let (day, week) = trend.unwrap();
    let score = 25
        * (direction(day)
            + direction(week)
            + direction(up as f64 / n as f64 - 0.5)
            + direction(above as f64 / n as f64 - 0.5));
    (
        if score >= 50 {
            "Haussier"
        } else if score <= -50 {
            "Baissier"
        } else {
            "Partagé"
        },
        Some(score),
    )
}
pub fn market(area: &str, date: NaiveDate) -> Check<Value> {
    let (cutoff, mut notes) = calendar(area, date);
    let c = db(area)?;
    let (days, mut all, total) = rows(&c, &cutoff, area).map_err(|_| NO_DATA)?;
    let asof = days.last().ok_or(NO_DATA)?;
    if asof != &cutoff {
        notes.push(format!("Données anciennes. Clôture attendue le {cutoff}"))
    }
    let (suffix, proxy) = venue(area);
    let benchmark = format!("{proxy}.{suffix}");
    let trend = all.remove(&benchmark).map(|s| {
        let b = s.bars;
        (
            b[21].mark() / b[20].mark() - 1.,
            b[21].mark() / b[16].mark() - 1.,
        )
    });
    let mut up = 0;
    let mut above = 0;
    let mut candidates: Vec<Pick> = vec![];
    let rules = Rules::default();
    let dates: Vec<_> = days.iter().map(String::as_str).collect();
    for s in all.values() {
        let bars = &s.bars;
        if bars[21].mark() > bars[20].mark() {
            up += 1
        }
        if bars[21].mark() > bars[2..].iter().map(Bar::mark).sum::<f64>() / 20. {
            above += 1
        }
        if let Ok(p) = screen::ranked(s, &dates, &rules) {
            candidates.push(p)
        }
    }
    let (tone, score) = sentiment(trend, up, above, all.len(), total);
    if score.is_none() {
        notes.push("Couverture ou indice insuffisant".into())
    }
    let original = original(area, asof);
    let mut baskets = vec![];
    for long in [true, false] {
        let source = original.as_ref().map(|(l, s)| if long { l } else { s });
        let picks = if let Some(names) = source {
            candidates
                .iter()
                .filter(|x| names.contains(&x.symbol))
                .cloned()
                .collect::<Vec<_>>()
        } else {
            candidates.clone()
        };
        let mut basket = screen::basket(&picks, &rules, trend, long);
        if let Some(names) = source {
            basket
                .picks
                .sort_by_key(|p| names.iter().position(|v| v == &p.symbol))
        }
        basket.flags.extend(notes.clone());
        baskets.push(basket)
    }
    let paths: std::collections::BTreeMap<_, _> = baskets
        .iter()
        .flat_map(|b| b.picks.iter())
        .filter_map(|p| {
            all.get(&p.symbol).map(|s| {
                (
                    p.symbol.clone(),
                    s.bars.iter().map(|b| b.1).collect::<Vec<_>>(),
                )
            })
        })
        .collect();
    Ok(
        json!({"area":area,"date":asof,"expected":cutoff,"benchmark":benchmark,"trend":trend,"tone":tone,"score":score,"paths":paths,
        "up":up,"above":above,"coverage":all.len(),"total":total,"eligible":candidates.len(),"original":original.is_some(),
        "open":trading(area,date),"notes":notes,"baskets":baskets}),
    )
}
pub fn build(now: DateTime<Utc>) -> Value {
    let t = Instant::now();
    let p = now.with_timezone(&Paris);
    let report = |area: &str| {
        market(area, p.date_naive()).unwrap_or_else(|e| json!({"error":e,"area":area}))
    };
    let fr = report("fr");
    let us = report("us");
    json!({"fr":fr,"us":us,"paris":p.format("%F %H:%M").to_string(),"ny":now.with_timezone(&New_York).format("%F %H:%M").to_string(),
        "slot":slot(now),"elapsed_ms":t.elapsed().as_millis()})
}
pub fn save(now: DateTime<Utc>) -> Check<Option<PathBuf>> {
    let Some(stamp) = slot(now) else {
        return Ok(None);
    };
    let dir = root().join("briefs");
    let path = dir.join(format!("{stamp}.json"));
    if path.exists() {
        return Ok(None);
    }
    let v = build(now);
    let main = if stamp.ends_with("0930") { "fr" } else { "us" };
    if v[main]["date"].is_null() {
        return Err(NO_DATA);
    }
    let mut builder = fs::DirBuilder::new();
    builder.recursive(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    builder.create(&dir).map_err(|_| NO_DATA)?;
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let temp = dir.join(format!(
        ".{stamp}-{}-{}.tmp",
        std::process::id(),
        rand::random::<u64>()
    ));
    let mut f = options.open(&temp).map_err(|_| NO_DATA)?;
    f.write_all(v.to_string().as_bytes())
        .and_then(|_| f.sync_all())
        .map_err(|_| NO_DATA)?;
    let result = fs::hard_link(&temp, &path);
    let _ = fs::remove_file(&temp);
    match result {
        Ok(()) => Ok(Some(path)),
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => Ok(None),
        Err(_) => Err(NO_DATA),
    }
}
pub fn latest() -> Value {
    let dir = root().join("briefs");
    let mut entries: Vec<_> = fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|e| e.file_name().to_str().map(str::to_string))
        .filter(|s| {
            s.len() == 20
                && (s.ends_with("-0930.json") || s.ends_with("-1530.json"))
                && s.get(..10)
                    .is_some_and(|date| NaiveDate::parse_from_str(date, "%Y-%m-%d").is_ok())
        })
        .collect();
    entries.sort();
    entries.reverse();
    entries.truncate(20);
    json!(entries)
}
pub fn view(name: &str) -> Check<Value> {
    if !latest().as_array().unwrap().iter().any(|e| e == name) {
        return Err(NO_DATA);
    }
    read(&root().join("briefs").join(name))
}
