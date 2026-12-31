mod personal;
use crate::{
    accounts::{Bar, Check, day, symbol},
    screen::{self, Pick, Rules, Stock},
    swing,
};
use chrono::{DateTime, Datelike, Days, NaiveDate, Timelike, Utc, Weekday};
use chrono_tz::{America::New_York, Europe::Paris};
pub(crate) use personal::{personal_selection, selection_through};
use rusqlite::{Connection, OpenFlags, params};
use serde_json::{Value, json};
use std::{
    env, fs,
    io::Write,
    path::{Path, PathBuf},
    time::Instant,
};

const NO_DATA: &str = "Local market data is missing or inaccessible.";
const CLOSED_US: &str = "2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25 2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24";
const CLOSED_FR: &str =
    "2026-01-01 2026-04-03 2026-04-06 2026-05-01 2026-12-25 2027-01-01 2027-03-26 2027-03-29";
const FED: &str = "2026-01-28 2026-03-18 2026-04-29 2026-06-17 2026-07-29 2026-09-16 2026-10-28 2026-12-09 2027-01-27 2027-03-17 2027-04-28 2027-06-09 2027-07-28 2027-09-15";
const ECB: &str = "2026-02-05 2026-03-19 2026-04-30 2026-06-11 2026-07-23 2026-09-10 2026-10-29 2026-12-17 2027-02-04 2027-03-18 2027-04-29 2027-06-10 2027-07-22 2027-09-09";
pub fn trading(area: &str, d: NaiveDate) -> bool {
    if area == "it" && matches!((d.month(), d.day()), (12, 24 | 31)) {
        return false;
    }
    (2026..=2027).contains(&d.year())
        && !matches!(d.weekday(), Weekday::Sat | Weekday::Sun)
        && !(if area == "us" { CLOSED_US } else { CLOSED_FR }).contains(&d.to_string())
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
        notes.push("Market closed or calendar unverified".into())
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
            notes.push("Check the central bank calendar".into());
            break;
        }
        if FED.contains(&date.to_string()) {
            notes.push(format!("Fed decision on {date}"))
        }
        if area == "fr" && ECB.contains(&date.to_string()) {
            notes.push(format!("ECB decision on {date}"))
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
pub(crate) fn market_path(area: &str) -> Check<PathBuf> {
    if !matches!(area, "us" | "fr") {
        return Err(NO_DATA);
    }
    let config = read(&location())?;
    let raw = config[area].as_str().ok_or(NO_DATA)?;
    let path = raw
        .strip_prefix("~/")
        .map(|s| home().join(s))
        .unwrap_or_else(|| PathBuf::from(raw));
    Ok(path)
}
pub(crate) fn db(area: &str) -> Check<Connection> {
    let c = Connection::open_with_flags(
        market_path(area)?,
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
/// Read the archive clock without running the scanner or loading the shortlist.
/// An interactive status check follows the latest completed cash session.
pub(crate) fn archive_clock(area: &str, now: DateTime<Utc>) -> Check<Value> {
    let expected = crate::universe::last_close(area, now)?.to_string();
    let last = db(area)
        .ok()
        .and_then(|c| {
            c.query_row(
                "SELECT date FROM sessions WHERE date<=? ORDER BY date DESC LIMIT 1",
                [&expected],
                |row| row.get::<_, String>(0),
            )
            .ok()
        })
        .filter(|d| day(d));
    Ok(json!({"expected":expected,"date":last}))
}
pub fn chart(ticker: &str) -> Check<Value> {
    if !symbol(ticker) {
        return Err("Invalid symbol.");
    }
    let (code, market) = ticker.rsplit_once('.').unwrap();
    let area = match market {
        "PA" => "fr",
        "US" => "us",
        _ => return Err(NO_DATA),
    };
    let cutoff = crate::universe::last_close(area, Utc::now())?.to_string();
    let conn = db(area)?;
    let mut stmt=conn.prepare("SELECT date,close,volume,open,high,low FROM bars WHERE code=? AND close>0 AND volume>0 AND date<=? AND flag IS NULL ORDER BY date DESC LIMIT 750").map_err(|_|NO_DATA)?;
    let mut rows: Vec<_> = stmt
        .query_map(params![code, cutoff], |r| read_bar(r, 0))
        .map_err(|_| NO_DATA)?
        .collect::<Result<_, _>>()
        .map_err(|_| NO_DATA)?;
    rows.reverse();
    let tape = swing::tape(&rows)?;
    Ok(json!({"bars":rows,"tape":tape,"source":"lake",
        "review":crate::invalidation::standalone(ticker,&rows).unwrap_or_else(|e|json!({"problem":e}))}))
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
    audit: &mut std::collections::BTreeMap<String, Value>,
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
            if code != proxy {
                audit.insert(ticker, json!({"reason":"Unsupported symbol"}));
            }
            continue;
        }
        let mut cur = stmt.query(params![code, start, end])?;
        let mut bars: Vec<Bar> = Vec::new();
        let mut failure = "Missing or invalid session";
        while let Some(row) = cur.next()? {
            let Ok(mut b) = read_bar(row, 0) else { break };
            let flag: Option<String> = row.get(6)?;
            if !b.1.is_finite() || !b.2.is_finite() || b.1 <= 0. || b.2 <= 0. {
                failure = "Invalid close or volume";
                break;
            }
            if flag.is_some() {
                failure = "Flagged market data";
                break;
            }
            if row.get::<_, Option<f64>>(8)?.is_some() {
                failure = "Split in ranking window";
                break;
            }
            if dates.get(bars.len()) != Some(&b.0) {
                break;
            }
            let div: f64 = row.get(7)?;
            b.3 = Some(if let Some(prev) = bars.last() {
                prev.mark() * (b.1 + div) / prev.1
            } else {
                b.1
            });
            if !b.mark().is_finite() || b.mark() <= 0. {
                failure = "Invalid adjusted price";
                break;
            }
            bars.push(b);
        }
        if bars.len() != 22 && code != proxy {
            audit.insert(ticker.clone(),json!({"sector":sector,"reason":failure,"bars":bars.len(),"at":dates.get(bars.len())}));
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
type Audit = std::collections::BTreeMap<String, Value>;
type Shortlist = (Vec<String>, Vec<String>);
pub fn sentiment(
    trend: Option<(f64, f64)>,
    up: usize,
    above: usize,
    n: usize,
    total: usize,
) -> (&'static str, Option<i32>) {
    if n == 0 || n * 10 < total * 9 || trend.is_none() {
        return ("Unavailable", None);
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
            "Bullish"
        } else if score <= -50 {
            "Bearish"
        } else {
            "Mixed"
        },
        Some(score),
    )
}
// Fixed membership and timestamp for all lookbacks. Keep this independent
// of the top-five liquidity and sector caps, just like market breadth.
fn heatmap(all: &BTreeStock) -> Value {
    let mut sectors = std::collections::BTreeMap::<&str, Vec<Value>>::new();
    for s in all.values() {
        let sector = match s.sector.trim() {
            "" | "NA" | "Unknown" => "Unclassified",
            name => name,
        };
        let prices = &s.bars;
        let change = |i: usize| prices[21].mark() / prices[21 - i].mark() - 1.;
        sectors
            .entry(sector)
            .or_default()
            .push(json!({"symbol":s.symbol,"returns":[change(1),change(5),change(21)]}));
    }
    let groups = sectors
        .into_iter()
        .map(|(name, members)| {
            let mean = [0, 1, 2].map(|i| {
                members
                    .iter()
                    .map(|s| s["returns"][i].as_f64().unwrap_or_default())
                    .sum::<f64>()
                    / members.len() as f64
            });
            json!({"sector":name,"mean":mean,"members":members})
        })
        .collect::<Vec<_>>();
    json!(groups)
}

fn rates(c: &Connection, area: &str, asof: &str) -> Vec<Value> {
    let series: &[(&str, &str)] = if area == "fr" {
        &[("FR10Y.GBOND", "France 10Y")]
    } else {
        &[("US10Y.GBOND", "US 10Y"), ("US3M.GBOND", "US 3M")]
    };
    rate_series(c, asof, series)
}

pub(crate) fn station_rates() -> Check<Value> {
    let asof = crate::universe::last_close("us", chrono::Utc::now())?.to_string();
    let names = [
        ("US3M.GBOND", "US 3M"),
        ("US2Y.GBOND", "US 2Y"),
        ("US5Y.GBOND", "US 5Y"),
        ("US10Y.GBOND", "US 10Y"),
        ("US30Y.GBOND", "US 30Y"),
    ];
    // The optional legacy rates database is separate from the stock archive.
    let rates = db("us")
        .map(|c| rate_series(&c, &asof, &names))
        .unwrap_or_default();
    Ok(json!({"source":"EODHD archive","target":asof,"rates":rates}))
}
fn rate_series(c: &Connection, asof: &str, series: &[(&str, &str)]) -> Vec<Value> {
    let Ok(mut sql) = c.prepare(
        "SELECT date,value FROM series WHERE name=? AND date<=? ORDER BY date DESC LIMIT 22",
    ) else {
        return vec![];
    };
    series
        .iter()
        .filter_map(|(name, title)| {
            let mut data = sql
                .query_map(params![name, asof], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, f64>(1)?))
                })
                .ok()?
                .collect::<Result<Vec<_>, _>>()
                .ok()?;
            if data
                .iter()
                .any(|(date, v)| !day(date) || !v.is_finite() || v.abs() > 100.)
            {
                return None;
            }
            data.reverse();
            let (date, value) = data.last()?;
            let delta = data
                .len()
                .checked_sub(6)
                .map(|i| (value - data[i].1) * 100.);
            Some(json!({"name":title,"date":date,"value":value,"delta":delta,
            "history":data.iter().map(|p|p.1).collect::<Vec<_>>() }))
        })
        .collect()
}

// Keep the rules and the audit identical for archive and personal selections.
// Both sources supply 22 validated, aligned sessions per included stock.
fn score(
    all: &BTreeStock,
    days: &[String],
    rules: &Rules,
    audit: &mut Audit,
) -> (Vec<Pick>, usize, usize) {
    let mut up = 0;
    let mut above = 0;
    let mut candidates: Vec<Pick> = vec![];
    let dates: Vec<_> = days.iter().map(String::as_str).collect();
    for s in all.values() {
        let bars = &s.bars;
        if bars[21].mark() > bars[20].mark() {
            up += 1
        }
        if bars[21].mark() > bars[2..].iter().map(Bar::mark).sum::<f64>() / 20. {
            above += 1
        }
        let ranked = screen::ranked(s, &dates, rules);
        let last = &bars[21];
        let recent = &bars[2..];
        let volume = screen::median(recent.iter().map(|b| b.2).collect());
        let turnover = screen::median(recent.iter().map(|b| b.1 * b.2).collect());
        audit.insert(s.symbol.clone(),json!({"reason":ranked.as_ref().err().copied().unwrap_or("Outside source shortlist"),
          "startDate":bars[21-rules.days].0, "startMark":bars[21-rules.days].mark(),"endMark":last.mark(),
          "day":last.mark()/bars[20].mark()-1., "volRatio":last.2/volume,
          "gapHigh":last.1/recent.iter().map(|b|b.1).fold(0.,f64::max)-1.,
          "gapLow":last.1/recent.iter().map(|b|b.1).fold(f64::INFINITY,f64::min)-1.,
          "bars":22,"sector":s.sector,"price":last.1,"volume":volume,"turnover":turnover,"latest":last.1*last.2,
          "largest":bars[22-(rules.days+1).max(20)..].windows(2).map(|p|(p[1].mark()/p[0].mark()-1.).abs()).fold(0.,f64::max),"momentum":last.mark()/bars[21-rules.days].mark()-1.,"week":last.mark()/bars[16].mark()-1.,"sizeLimit":ranked.as_ref().ok().map(|x|x.shares)}));
        if let Ok(p) = ranked {
            candidates.push(p)
        }
    }
    (candidates, up, above)
}
fn pick_baskets(
    candidates: &[Pick],
    rules: &Rules,
    trend: Option<(f64, f64)>,
    original: Option<&Shortlist>,
    audit: &mut Audit,
    notes: &[String],
) -> Vec<screen::Basket> {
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
            candidates.to_vec()
        };
        let mut basket =
            screen::traced_basket(&picks, rules, trend, long, |pick, position, reason| {
                if let Some(record) = audit.get_mut(&pick.symbol) {
                    record["reason"] = json!(reason);
                    record["order"] = json!(position);
                    record["side"] = json!(if long { "long" } else { "short" });
                }
            });
        if let Some(names) = source {
            basket
                .picks
                .sort_by_key(|p| names.iter().position(|v| v == &p.symbol))
        }
        if let Some(names) = source {
            for (i, t) in names.iter().enumerate() {
                if let Some(row) = audit.get_mut(t) {
                    row["sourceRank"] = json!(i + 1);
                    if row["reason"] == "Outside source shortlist" {
                        row["reason"] = json!("Direction differs from source")
                    }
                }
            }
        }
        for (i, p) in basket.picks.iter().enumerate() {
            if let Some(row) = audit.get_mut(&p.symbol) {
                row["rank"] = json!(i + 1);
                row["paperShares"] = json!(p.shares);
            }
        }
        basket.flags.extend_from_slice(notes);
        baskets.push(basket)
    }
    baskets
}
fn prior_ranks(
    days: &[String],
    all: &BTreeStock,
    rules: &Rules,
    expected: &str,
    total: usize,
) -> Option<Value> {
    if days.len() != 22 || days[21] != expected || all.is_empty() {
        return None;
    }
    let dates: Vec<_> = days.iter().map(String::as_str).collect();
    let pool: Vec<_> = all
        .values()
        .filter_map(|s| screen::ranked(s, &dates, rules).ok())
        .collect();
    let names = |long| {
        screen::basket(&pool, rules, None, long)
            .picks
            .into_iter()
            .map(|p| p.symbol)
            .collect::<Vec<_>>()
    };
    Some(
        json!({"date":expected,"longs":names(true),"shorts":names(false),"coverage":all.len(),"total":total}),
    )
}

pub fn market(area: &str, date: NaiveDate) -> Check<Value> {
    let (cutoff, notes) = calendar(area, date);
    archive_selection(area, date, cutoff, notes, None)
}
pub(crate) fn selection(area: &str, now: DateTime<Utc>, custom: Option<Rules>) -> Check<Value> {
    let date = now.with_timezone(&Paris).date_naive();
    let (_, notes) = calendar(area, date);
    let cutoff = crate::universe::last_close(area, now)?.to_string();
    archive_selection(area, date, cutoff, notes, custom)
}
// Historical scanner signals must use the supplied read transaction only.
pub(crate) fn replay_signal(c: &Connection, area: &str, cutoff: &str, days: usize) -> Check<Value> {
    let mut audit = Audit::new();
    let (dates, mut stocks, total) = rows(c, cutoff, area, &mut audit).map_err(|_| NO_DATA)?;
    if dates.last().map(String::as_str) != Some(cutoff) || total == 0 {
        return Err(NO_DATA);
    }
    let (suffix, proxy) = venue(area);
    stocks.remove(&format!("{proxy}.{suffix}"));
    let rules = Rules {
        days,
        ..Default::default()
    };
    let (candidates, _, _) = score(&stocks, &dates, &rules, &mut audit);
    pick_baskets(&candidates, &rules, None, None, &mut audit, &[]);
    Ok(
        json!({"area":area,"date":cutoff,"coverage":stocks.len(),"total":total,"audit":{"rules":rules,"rows":audit}}),
    )
}

fn archive_selection(
    area: &str,
    date: NaiveDate,
    cutoff: String,
    mut notes: Vec<String>,
    custom: Option<Rules>,
) -> Check<Value> {
    let c = db(area)?;
    let mut audit = std::collections::BTreeMap::new();
    let (days, mut all, total) = rows(&c, &cutoff, area, &mut audit).map_err(|_| NO_DATA)?;
    let asof = days.last().ok_or(NO_DATA)?;
    if asof != &cutoff {
        notes.push(format!("Stale prices. Expected a close for {cutoff}"))
    }
    let (suffix, proxy) = venue(area);
    let benchmark = format!("{proxy}.{suffix}");
    let headlines = crate::news::local(&benchmark, asof).unwrap_or_else(|_| json!([]));
    let trend = all.remove(&benchmark).map(|s| {
        let b = s.bars;
        (
            b[21].mark() / b[20].mark() - 1.,
            b[21].mark() / b[16].mark() - 1.,
        )
    });
    let use_board = custom.is_none();
    let rules = custom.unwrap_or_default();
    let (candidates, up, above) = score(&all, &days, &rules, &mut audit);
    let (tone, score) = sentiment(trend, up, above, all.len(), total);
    if score.is_none() {
        notes.push("Insufficient coverage or missing benchmark".into())
    }
    let original = if use_board {
        original(area, asof)
    } else {
        None
    };
    let baskets = pick_baskets(
        &candidates,
        &rules,
        trend,
        original.as_ref(),
        &mut audit,
        &notes,
    );
    let previous = if use_board {
        None
    } else {
        // Re-run the same View as of the preceding session in this database snapshot.
        let (prior_days, mut prior, count) = rows(&c, &days[20], area, &mut Audit::new())
            .ok()
            .unwrap_or_default();
        prior.remove(&benchmark);
        prior_ranks(&prior_days, &prior, &rules, &days[20], count)
    };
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
    let mut report = json!({"area":area,"date":asof,"expected":cutoff,"benchmark":benchmark,"trend":trend,"tone":tone,"score":score,"paths":paths,
        "up":up,"above":above,"coverage":all.len(),"total":total,"eligible":candidates.len(),"original":original.is_some(),"heatmap":heatmap(&all),"rates":rates(&c,area,asof),
        "headlines":headlines,"audit":{"version":"3.0","from":days[0],"last":asof,"rules":rules,"minVolume":screen::MIN_VOLUME,"minChange":screen::MIN_CHANGE,"maxMove":screen::MAX_MOVE,"rows":audit},
        "open":trading(area,date),"notes":notes,"baskets":baskets});
    if !use_board {
        report["previous"] = json!(previous);
    }
    Ok(report)
}
pub fn build(now: DateTime<Utc>) -> Value {
    let t = Instant::now();
    let p = now.with_timezone(&Paris);
    let report =
        |area: &str| selection(area, now, None).unwrap_or_else(|e| json!({"error":e,"area":area}));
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
pub(crate) fn archives(limit: usize) -> Vec<String> {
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
    entries.truncate(limit);
    entries
}
pub fn latest() -> Value {
    json!(archives(20))
}
pub(crate) fn archived(name: &str) -> Check<Value> {
    let path = root().join("briefs").join(name);
    if !path.symlink_metadata().map_err(|_| NO_DATA)?.is_file() {
        return Err(NO_DATA);
    }
    read(&path)
}
pub fn view(name: &str) -> Check<Value> {
    if !latest().as_array().unwrap().iter().any(|e| e == name) {
        return Err(NO_DATA);
    }
    archived(name)
}
