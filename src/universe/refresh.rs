pub(crate) mod archive;
use super::*;
use crate::{
    accounts::{num, string},
    data, news, swing,
};
use flate2::{Compression, read::GzDecoder, write::GzEncoder};
use serde::de::DeserializeOwned;
use std::{
    collections::{BTreeMap, BTreeSet},
    io::Read,
    time::Duration,
};
use zeroize::Zeroizing;
const API: &str = "https://eodhd.com/api";
const STOP: &str = "Stopped. Completed downloads remain available.";
const PROBLEM: &str = "The provider returned no usable data.";
const REFRESH: [(&str, usize); 4] = [("D", 1), ("H", 5), ("accounts", 10), ("news", 5)];
fn history(end: NaiveDate, years: u32) -> NaiveDate {
    end - Months::new(12 * years)
}
fn due(
    db: &Connection,
    s: &str,
    kind: &str,
    start: NaiveDate,
    end: NaiveDate,
    now: DateTime<Utc>,
) -> Check<bool> {
    if matches!(kind, "D" | "H") {
        let last: Option<(String, String, String)> = sql(db
            .query_row(
                "SELECT requested,finish,checked FROM series_data WHERE symbol=? AND kind=?",
                params![s, kind],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
            )
            .optional())?;
        return Ok(last.is_none_or(|(from, to, checked)| {
            from > start.to_string()
                || to < end.to_string()
                || (kind == "H" && checked < now.format("%Y-%m-%d-%H").to_string())
        }));
    }
    let source = if kind == "news" {
        "news-check"
    } else {
        "accounts"
    };
    let at: Option<String> = sql(db
        .query_row(
            "SELECT asof FROM cache WHERE symbol=? AND source=?",
            params![s, source],
            |r| r.get(0),
        )
        .optional())?;
    Ok(at.is_none_or(|at| at < now.date_naive().to_string()))
}
pub(super) fn preview(
    db: &Connection,
    u: &Universe,
    end: NaiveDate,
    now: DateTime<Utc>,
    rebalance: bool,
) -> Check<Value> {
    let rebuild = if !rebalance {
        0
    } else if u.order == "liquidity" {
        2001
    } else {
        1 + 5 * u.size.div_ceil(100)
    };
    let start = history(end, u.years);
    let list = members(db, &u.id)?;
    let mut units = rebuild;
    let mut counts = json!({});
    for (kind, cost) in REFRESH {
        let mut count = 0;
        if rebalance {
            count = u.size;
        } else {
            for (s, _) in &list {
                count += usize::from(due(db, s, kind, start, end, now)?);
            }
        }
        let calls = if kind == "H" && u.years == 20 { 2 } else { 1 };
        counts[kind] = json!(count);
        units += count * cost * calls;
    }
    Ok(
        json!({"id":u.id,"units":units,"from":start.to_string(),"end":end.to_string(),"rebalance":rebalance,"listingUnits":rebuild,"counts":counts}),
    )
}
struct Job {
    c: Client,
    progress: Progress,
    key: Zeroizing<String>,
    left: usize,
    #[cfg(test)]
    fixture: Option<std::collections::VecDeque<(String, Value)>>,
}
impl Job {
    async fn get(&mut self, route: &str, args: &[(&str, String)], units: usize) -> Check<Value> {
        {
            let mut p = self.progress.lock().await;
            if p["cancel"] == true {
                return Err(STOP);
            }
            self.left = self
                .left
                .checked_sub(units)
                .ok_or("The approved data budget was reached.")?;
            p["calls"] = json!(p["calls"].as_u64().unwrap_or_default() + units as u64);
        }
        #[cfg(test)]
        if let Some(queue) = &mut self.fixture {
            let (path, body) = queue.pop_front().expect("unexpected provider call");
            assert_eq!(route, path);
            return Ok(body);
        }
        let req = self
            .c
            .get(format!("{API}/{route}"))
            .query(args)
            .query(&[("api_token", self.key.as_str()), ("fmt", "json")])
            .timeout(Duration::from_secs(40));
        let v = data::receive(req, 30_000_000).await?;
        if v.to_string().contains(self.key.as_str()) {
            return Err("Provider response withheld.");
        }
        Ok(v)
    }
    async fn universe(&mut self, u: &Universe, end: NaiveDate) -> Check<Vec<Member>> {
        let ex = u.exchange()?;
        let stocks = self
            .get(&format!("exchange-symbol-list/{ex}"), &[], 1)
            .await?;
        let allowed: BTreeSet<_> = stocks
            .as_array()
            .ok_or(PROBLEM)?
            .iter()
            .filter(|s| {
                matches!(
                    s["Type"].as_str(),
                    Some("Common Stock" | "ETF" | "ETC" | "Preferred Stock")
                )
            })
            .filter_map(|s| s["Code"].as_str())
            .map(str::to_ascii_uppercase)
            .collect();
        if allowed.is_empty() {
            return Err(PROBLEM);
        }
        let mut ranked: BTreeMap<String, (f64, String)> = BTreeMap::new();
        if u.order == "liquidity" {
            let sessions = (0..60)
                .map(|d| end - Days::new(d))
                .filter(|&d| brief::trading(&u.area, d))
                .take(20);
            for (i, d) in sessions.enumerate() {
                self.progress.lock().await["phase"] =
                    json!(format!("Liquidity · day {} of 20", i + 1));
                let bulk = self
                    .get(
                        &format!("eod-bulk-last-day/{ex}"),
                        &[("date", d.to_string())],
                        100,
                    )
                    .await?;
                let mut seen = BTreeSet::new();
                for b in bulk.as_array().ok_or(PROBLEM)? {
                    let code = string(&b["code"]).to_ascii_uppercase();
                    if b["date"] != d.to_string()
                        || !allowed.contains(&code)
                        || !seen.insert(code.clone())
                    {
                        continue;
                    }
                    if let (Some(p), Some(v)) = (num(&b["close"]), num(&b["volume"]))
                        && p > 0.
                        && v > 0.
                    {
                        ranked.entry(code).or_default().0 += p * v / 20.;
                    }
                }
                if seen.is_empty() {
                    return Err(
                        "A full liquidity session is unavailable. Kept the previous membership.",
                    );
                }
            }
        } else {
            for offset in (0..u.size).step_by(100) {
                let args = [
                    (
                        "filters",
                        json!([
                            ["exchange", "=", ex.to_lowercase()],
                            ["market_capitalization", ">", 0]
                        ])
                        .to_string(),
                    ),
                    ("sort", "market_capitalization.desc".into()),
                    ("offset", offset.to_string()),
                    ("limit", "100".into()),
                ];
                let reply = self.get("screener", &args, 5).await?;
                let rows = reply["data"].as_array().ok_or(PROBLEM)?;
                for b in rows {
                    let code = string(&b["code"]).to_ascii_uppercase();
                    if allowed.contains(&code)
                        && string(&b["exchange"]).eq_ignore_ascii_case(ex)
                        && let Some(cap) = num(&b["market_capitalization"]).filter(|n| *n > 0.)
                    {
                        ranked.insert(code, (cap, string(&b["sector"])));
                    }
                }
                if rows.len() < 100 {
                    break;
                }
            }
        }
        let mut rows: Vec<_> = ranked.into_iter().collect();
        rows.sort_by(|a, b| b.1.0.total_cmp(&a.1.0).then(a.0.cmp(&b.0)));
        let selected: Vec<_> = rows
            .into_iter()
            .map(|(code, (_, sector))| (format!("{code}.{ex}"), sector))
            .filter(|(s, _)| symbol(s))
            .take(u.size)
            .collect();
        if selected.is_empty() {
            return Err(PROBLEM);
        }
        Ok(selected)
    }
}
pub(super) fn read<T: DeserializeOwned>(db: &Connection, s: &str, kind: &str) -> Check<Vec<T>> {
    read_series(db, s, kind, None)
}

fn read_series<T: DeserializeOwned>(
    db: &Connection,
    s: &str,
    kind: &str,
    through: Option<&str>,
) -> Check<Vec<T>> {
    let bytes: Option<Vec<u8>> = sql(db
        .query_row(
            "SELECT data FROM series_data WHERE symbol=?1 AND kind=?2
             AND (?3 IS NULL OR finish>=?3)",
            params![s, kind, through],
            |r| r.get(0),
        )
        .optional())?;
    let Some(bytes) = bytes else {
        return Ok(vec![]);
    };
    // Decode in blocks. Feeding serde_json a gzip stream one byte at a time
    // makes reading years of hourly prices across both markets very costly.
    const LIMIT: u64 = 32_000_000;
    let mut buffer = Vec::new();
    GzDecoder::new(bytes.as_slice())
        .take(LIMIT + 1)
        .read_to_end(&mut buffer)
        .map_err(|_| IO)?;
    if buffer.len() as u64 > LIMIT {
        return Err(IO);
    }
    serde_json::from_slice(&buffer).map_err(|_| IO)
}
fn save<T: Serialize>(
    db: &Connection,
    s: &str,
    kind: &str,
    from: NaiveDate,
    rows: &[T],
    bounds: (&str, &str),
) -> Check<()> {
    let mut writer = GzEncoder::new(Vec::new(), Compression::fast());
    serde_json::to_writer(&mut writer, rows).map_err(|_| IO)?;
    let blob = writer.finish().map_err(|_| IO)?;
    // Keep enough of the hourly tail to validate the completed cash session.
    let tail =
        json!(&rows[rows.len().saturating_sub(if kind == "D" { 23 } else { 48 })..]).to_string();
    let hour = Utc::now().format("%Y-%m-%d-%H").to_string();
    sql(db.execute(
        "INSERT INTO series_data VALUES(?,?,?,?,?,?,?,?,?)
         ON CONFLICT(symbol,kind) DO UPDATE SET start=excluded.start,finish=excluded.finish,requested=min(requested,excluded.requested),checked=excluded.checked,n=excluded.n,tail=excluded.tail,data=excluded.data",
        params![
            s,
            kind,
            bounds.0,
            bounds.1,
            from.to_string(),
            hour,
            rows.len() as i64,
            tail,
            blob
        ],
    ))?;
    Ok(())
}
fn prices(b: &Value) -> Option<(f64, f64, f64, f64, f64)> {
    let (p, v, o, h, l) = (
        num(&b["close"])?,
        num(&b["volume"])?,
        num(&b["open"])?,
        num(&b["high"])?,
        num(&b["low"])?,
    );
    (p > 0. && o > 0. && l > 0. && v >= 0. && h >= p.max(o) && l <= p.min(o))
        .then_some((p, v, o, h, l))
}
fn daily(
    db: &mut Connection,
    s: &str,
    start: NaiveDate,
    end: NaiveDate,
    values: &Value,
) -> Check<()> {
    let mut rows: BTreeMap<_, _> = read::<Bar>(db, s, "D")?
        .into_iter()
        .map(|b| (b.0.clone(), b))
        .collect();
    let mut received = false;
    for r in values.as_array().ok_or(PROBLEM)? {
        if let Some(day) = r["date"].as_str().and_then(|d| d.parse::<NaiveDate>().ok())
            && day <= end
            && day >= start
            && let Some((p, v, o, h, l)) = prices(r)
        {
            received = true;
            rows.insert(
                day.to_string(),
                Bar(
                    day.to_string(),
                    p,
                    v,
                    num(&r["adjusted_close"]).filter(|a| *a > 0.),
                    Some(o),
                    Some(h),
                    Some(l),
                ),
            );
        }
    }
    if !received {
        return Err(PROBLEM);
    }
    let rows: Vec<_> = rows.into_values().collect();
    if let Ok(tape) = swing::tape(&rows) {
        views::write_snapshot(
            db,
            "prices",
            s,
            &json!({"tape":tape,"bars":rows,"review":crate::invalidation::standalone(s,&rows).unwrap_or_default()}),
        )?;
    }
    save(
        db,
        s,
        "D",
        start,
        &rows,
        (&rows[0].0, &rows.last().unwrap().0),
    )
}
fn hourly(
    db: &Connection,
    s: &str,
    start: NaiveDate,
    values: &Value,
    now: DateTime<Utc>,
) -> Check<()> {
    let mut rows: BTreeMap<_, _> = read::<Value>(db, s, "H")?
        .into_iter()
        .filter_map(|b| Some((b[0].as_i64()?, b)))
        .collect();
    let mut received = false;
    for b in values.as_array().ok_or(PROBLEM)? {
        if let Some(t) = b["timestamp"].as_i64()
            && t <= now.timestamp() - 3600
            && t >= start.and_hms_opt(0, 0, 0).unwrap().and_utc().timestamp()
            && let Some((p, v, o, h, l)) = prices(b)
        {
            rows.insert(t, json!([t, p, v, null, o, h, l]));
            received = true;
        }
    }
    if !received {
        return Err(PROBLEM);
    }
    let zone = if s.ends_with(".US") { New_York } else { Paris };
    let date = |t: i64| {
        DateTime::from_timestamp(t, 0)
            .map(|d| d.with_timezone(&zone).date_naive().to_string())
            .ok_or(PROBLEM)
    };
    let first = date(*rows.keys().next().unwrap())?;
    let last = date(*rows.keys().next_back().unwrap())?;
    let rows: Vec<_> = rows.into_values().collect();
    save(db, s, "H", start, &rows, (&first, &last))
}

fn metrics(s: &str, raw: &Value) -> Check<Value> {
    if let Ok(p) = crate::accounts::profile(s, raw) {
        return Ok(json!(p));
    }
    let general = &raw["General"];
    if general["Code"] != s.split('.').next().unwrap_or("") {
        return Err(PROBLEM);
    }
    let mut snapshot = Map::new();
    for (part, keys) in [
        (
            "Highlights",
            &[
                "MarketCapitalization",
                "PERatio",
                "DividendYield",
                "ProfitMargin",
                "EarningsShare",
            ][..],
        ),
        (
            "ETF_Data",
            &[
                "TotalAssets",
                "NetExpenseRatio",
                "Yield",
                "Average_Mkt_Cap_Mil",
            ][..],
        ),
        ("Technicals", &["Beta", "52WeekHigh", "52WeekLow"][..]),
    ] {
        for &key in keys {
            if let Some(v) = num(&raw[part][key]) {
                snapshot.insert(key.to_owned(), json!(v));
            }
        }
    }
    if snapshot.is_empty() {
        return Err(PROBLEM);
    }
    Ok(
        json!({"symbol":s,"name":string(&general["Name"]),"sector":string(&general["Sector"]),"country":string(&general["CountryName"]),
        "quote":string(&general["CurrencyCode"]),"currency":string(&general["CurrencyCode"]),"updated":string(&general["UpdatedAt"]),"snapshot":snapshot,"quarterly":[],"yearly":[]}),
    )
}
use serde_json::Map;
async fn download(
    job: &mut Job,
    db: &mut Connection,
    s: &str,
    kind: &str,
    start: NaiveDate,
    end: NaiveDate,
    today: NaiveDate,
) -> Check<()> {
    // Refresh a full daily history for consistent dividend and split adjustments.
    match kind {
        "D" => {
            let rows = job
                .get(
                    &format!("eod/{s}"),
                    &[
                        ("from", start.to_string()),
                        ("to", end.to_string()),
                        ("period", "d".into()),
                        ("order", "a".into()),
                    ],
                    1,
                )
                .await?;
            daily(db, s, start, end, &rows)
        }
        "H" => {
            let prior: Option<(String, String)> = sql(db
                .query_row(
                    "SELECT requested,finish FROM series_data WHERE symbol=? AND kind='H'",
                    [s],
                    |r| Ok((r.get(0)?, r.get(1)?)),
                )
                .optional())?;
            let first = prior
                .and_then(|(old, last)| {
                    if old <= start.to_string() {
                        last.parse::<NaiveDate>().ok().map(|d| d - Days::new(1))
                    } else {
                        None
                    }
                })
                .unwrap_or(start);
            let mut from = first.and_hms_opt(0, 0, 0).unwrap().and_utc().timestamp();
            let now = Utc::now();
            let mut combined = vec![];
            while from < now.timestamp() {
                let to = now.timestamp().min(from + 7199 * 86400);
                let mut raw = job
                    .get(
                        &format!("intraday/{s}"),
                        &[
                            ("from", from.to_string()),
                            ("to", to.to_string()),
                            ("interval", "1h".into()),
                        ],
                        5,
                    )
                    .await?;
                combined.append(raw.as_array_mut().ok_or(PROBLEM)?);
                from = to + 1;
            }
            hourly(db, s, start, &Value::Array(combined), now)
        }
        "accounts" => {
            let raw = job.get(&format!("v1.1/fundamentals/{s}"), &[], 10).await?;
            views::write_snapshot(db, kind, s, &metrics(s, &raw)?)
        }
        "news" => {
            let raw = job
                .get(
                    "news",
                    &[
                        ("s", s.into()),
                        ("from", (today - Days::new(6)).to_string()),
                        ("to", today.to_string()),
                        ("limit", "30".into()),
                    ],
                    5,
                )
                .await?;
            if !raw.is_array() {
                return Err(PROBLEM);
            }
            views::write_snapshot(db, "news", s, &json!(news::clean(&raw, &today.to_string())))
        }
        _ => Err(BAD),
    }
}
pub(super) async fn update(
    c: Client,
    progress: Progress,
    key: Zeroizing<String>,
    tasks: Vec<Update>,
    now: DateTime<Utc>,
) -> Check<()> {
    let mut db = database()?;
    let count = tasks.len();
    let mut job = Job {
        c,
        progress: progress.clone(),
        key,
        left: 0,
        #[cfg(test)]
        fixture: None,
    };
    for (i, task) in tasks.into_iter().enumerate() {
        let units = task.quote["units"].as_u64().ok_or(BAD)? as usize;
        if units == 0 {
            continue;
        }
        job.left = units;
        {
            let mut p = progress.lock().await;
            p["active"] = json!(task.universe.id);
            p["index"] = json!(i + 1);
            p["lists"] = json!(count);
            p["done"] = json!(0);
            p["total"] = json!(task.universe.size);
        }
        run(&mut db, &mut job, task, now).await?;
    }
    Ok(())
}

async fn run(db: &mut Connection, job: &mut Job, task: Update, now: DateTime<Utc>) -> Check<()> {
    let Update {
        universe: u,
        end,
        quote,
        retry,
    } = task;
    let progress = job.progress.clone();
    if quote["rebalance"] == true {
        progress.lock().await["phase"] = json!("Selecting constituents");
        let names = job.universe(&u, end).await?;
        if names.len() < members(db, &u.id)?.len() {
            return Err("Provider membership is incomplete. Previous list retained.");
        }
        replace(db, &u, &names, &end.to_string())?;
    }
    let mut names = members(db, &u.id)?;
    if let Some(approved) = &retry {
        names.retain(|(s, _)| approved.contains(s));
    }
    let start = history(end, u.years);
    for (kind, _) in REFRESH {
        if retry.is_some() && kind != "D" {
            break;
        }
        let mut errors = 0;
        for (i, (s, _)) in names.iter().enumerate() {
            {
                let mut p = progress.lock().await;
                if p["cancel"] == true {
                    return Err(STOP);
                }
                p["phase"] = json!(match kind {
                    "D" => "Daily bars",
                    "H" => "Hourly bars",
                    "accounts" => "Fundamentals",
                    _ => "News",
                });
                p["done"] = json!(i);
                p["total"] = json!(names.len());
            }
            if !due(db, s, kind, start, end, now)? {
                continue;
            }
            if let Err(e) = download(job, db, s, kind, start, end, now.date_naive()).await {
                if e != PROBLEM && !e.starts_with("Request rejected.") {
                    return Err(e);
                }
                errors += 1;
                let mut p = progress.lock().await;
                p["gaps"] = json!(p["gaps"].as_u64().unwrap_or_default() + 1);
                if errors >= 5 {
                    return Err("Five consecutive coverage gaps. Check access before continuing.");
                }
            } else {
                errors = 0;
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
    }
    progress.lock().await["done"] = json!(names.len());
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn store() -> Connection {
        let db = schema(Connection::open_in_memory().unwrap()).unwrap();
        db.execute_batch("CREATE TABLE cache(source TEXT,symbol TEXT,asof TEXT,body TEXT,PRIMARY KEY(source,symbol));DELETE FROM sets;").unwrap();
        db
    }
    #[tokio::test]
    async fn all_exchanges_preview_and_retry_just_the_missing_close() {
        let mut db = store();
        let now = Utc::now();
        for area in ["us", "fr", "it", "nl", "be"] {
            let id = create(&db, &json!({"area":area,"size":2,"years":10})).unwrap();
            let u = Universe::fetch(&db, &id).unwrap();
            let ex = u.exchange().unwrap();
            let end = last_close(area, now).unwrap();
            let existing = format!("CFIXA.{ex}");
            let missing = format!("CFIXB.{ex}");
            let members = [
                (existing.clone(), String::new()),
                (missing.clone(), String::new()),
            ];
            replace(&mut db, &u, &members, &end.to_string()).unwrap();
            let bars = json!([{"date":end.to_string(),"open":18,"high":20,"low":16,"close":19,"volume":200}]);
            daily(&mut db, &existing, history(end, 10), end, &bars).unwrap();
            let first = coverage(&db, &u, now).unwrap();
            assert_eq!(first["daily"], 1);
            assert_eq!(first["current"], false);
            assert_eq!(first["dailyGaps"][0]["symbol"], missing);
            let (quote, mut jobs) = prepare(&db, &id, now, false, true).unwrap();
            assert_eq!(quote["units"], 1);
            assert_eq!(quote["symbols"], json!([missing]));
            assert!(prepare(&db, &id, now, true, true).is_err());
            let mut job = Job {
                c: Client::new(),
                key: Zeroizing::new(String::new()),
                progress: Arc::new(Mutex::new(json!({"cancel":true}))),
                left: 1,
                fixture: Some([(format!("eod/{missing}"), bars)].into()),
            };
            assert_eq!(
                run(&mut db, &mut job, jobs.pop().unwrap(), now).await,
                Err(STOP)
            );
            assert_eq!(job.left, 1);
            job.progress.lock().await["cancel"] = json!(false);
            let (_, mut tasks) = prepare(&db, &id, now, false, true).unwrap();
            run(&mut db, &mut job, tasks.pop().unwrap(), now)
                .await
                .unwrap();
            assert_eq!(job.left, 0);
            let last = coverage(&db, &u, now).unwrap();
            assert_eq!(last["current"], true);
            assert_eq!(last["hourly"], 0);
            assert_eq!(prepare(&db, &id, now, false, true).unwrap().0["units"], 0);
        }
        let (all, tasks) = prepare(&db, "all", now, false, false).unwrap();
        assert_eq!(all["units"], 200);
        assert_eq!(tasks.len(), 5);
        assert!(prepare(&db, "all", now, false, true).is_err());
    }
    #[test]
    fn hourly_only_complete_and_revisions_deduplicated() {
        let db = schema(Connection::open_in_memory().unwrap()).unwrap();
        let now: DateTime<Utc> = "2026-12-28T14:30:00Z".parse().unwrap();
        let start = history(now.date_naive(), 10);
        let s = "TEST.MI";
        let bar = |offset: i64, p: f64| json!({"timestamp":now.timestamp()-offset,"open":18,"high":20,"low":16,"close":p,"volume":200});
        hourly(
            &db,
            s,
            start,
            &json!([
                bar(3600, 17.),
                bar(8000, 18.),
                bar(3500, 19.),
                bar(4000, 45.)
            ]),
            now,
        )
        .unwrap();
        hourly(&db, s, now.date_naive(), &json!([bar(3600, 19.)]), now).unwrap();
        let rows: Vec<Value> = read(&db, s, "H").unwrap();
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[1][1], 19.);
        assert_eq!(rows[0][0], now.timestamp() - 8000);
        assert!(!due(&db, s, "H", start, now.date_naive(), now).unwrap());
        assert!(due(&db, s, "D", start, now.date_naive(), now).unwrap());
    }
    #[test]
    fn daily_excludes_unfinished_and_invalid_bars() {
        let mut db = store();
        let end: NaiveDate = "2026-12-24".parse().unwrap();
        let bar = |d: &str, p: i32| json!({"date":d,"open":18,"high":20,"low":16,"close":p,"adjusted_close":p,"volume":100});
        daily(
            &mut db,
            "TEST.MI",
            history(end, 10),
            end,
            &json!([
                bar("2026-12-24", 18),
                bar("2026-12-28", 20),
                bar("2026-12-23", 21)
            ]),
        )
        .unwrap();
        let bars: Vec<Bar> = read(&db, "TEST.MI", "D").unwrap();
        assert_eq!(bars.len(), 1);
        assert_eq!(bars[0].0, "2026-12-24");
        assert_eq!(
            views::cached(&db, "prices", "TEST.MI").unwrap()["value"]["bars"][0][0],
            "2026-12-24"
        );
    }
    #[tokio::test]
    async fn market_cap_etf_snapshot_and_cost_share_one_database() {
        let mut db = store();
        let now = Utc::now();
        let today = now.date_naive();
        let end = last_close("it", now).unwrap();
        let start = history(end, 10);
        let id = create(&db, &json!({"area":"it","size":1,"years":10})).unwrap();
        let u = Universe::fetch(&db, &id).unwrap();
        let plan = preview(&db, &u, end, now, true).unwrap();
        assert_eq!(plan["units"], 27);
        let stamp = end.and_hms_opt(9, 0, 0).unwrap().and_utc().timestamp();
        let daily = json!([{"date":end.to_string(),"open":18,"high":20,"low":16,"close":19,"adjusted_close":19,"volume":200}]);
        let intraday =
            json!([{"timestamp":stamp,"open":18,"high":20,"low":16,"close":19,"volume":100}]);
        let mut job=Job{
            c:Client::new(),key:Zeroizing::new(String::new()),progress:Arc::new(Mutex::new(json!({}))),left:27,
            fixture:Some([
              ("exchange-symbol-list/MI".into(),json!([{"Type":"Common Stock","Code":"SECOND"},{"Type":"ETF","Code":"FUND"}])),
              ("screener".into(),json!({"data":[
                {"exchange":"MI","code":"SECOND","market_capitalization":200},
                {"exchange":"MI","code":"FUND","market_capitalization":400},
                {"exchange":"MI","code":"EXCLUDED","market_capitalization":600}]})),
              ("eod/FUND.MI".into(),daily),("intraday/FUND.MI".into(),intraday),
              ("v1.1/fundamentals/FUND.MI".into(),json!({"General":{"Code":"FUND","CurrencyCode":"EUR"},"ETF_Data":{"TotalAssets":900}})),
              ("news".into(),json!([]))
            ].into())
        };
        let names = job.universe(&u, end).await.unwrap();
        assert_eq!(names, vec![("FUND.MI".to_string(), String::new())]);
        replace(&mut db, &u, &names, &end.to_string()).unwrap();
        assert_eq!(catalog(&mut db).unwrap()[0]["current"], false);
        for (kind, _) in REFRESH {
            download(&mut job, &mut db, "FUND.MI", kind, start, end, today)
                .await
                .unwrap();
            if kind == "D" {
                let status = &catalog(&mut db).unwrap()[0];
                assert_eq!(status["current"], true);
                assert_eq!(status["hourly"], 0);
            }
        }
        let status = &catalog(&mut db).unwrap()[0];
        for field in ["daily", "hourly", "fundamentals", "news"] {
            assert_eq!(status[field], 1, "{field}");
        }
        assert_eq!(status["deepDaily"], 0);
        assert_eq!(status["deepHourly"], 0);
        assert_eq!(
            views::cached(&db, "accounts", "FUND.MI").unwrap()["value"]["snapshot"]["TotalAssets"],
            900.
        );
        assert_eq!(
            views::cached(&db, "news-check", "FUND.MI").unwrap()["value"]["count"],
            0
        );
        assert_eq!(job.left, 0);
        assert!(job.fixture.unwrap().is_empty());
        assert_eq!(preview(&db, &u, end, now, false).unwrap()["units"], 0);
    }
    #[tokio::test]
    async fn bulk_liquidity_uses_all_twenty_sessions_and_accepts_etfs() {
        let db = store();
        db.execute_batch("INSERT INTO sets VALUES('fr','FR 600','fr',600,10,'liquidity','')")
            .unwrap();
        let u = Universe::fetch(&db, "fr").unwrap();
        let end: NaiveDate = "2026-12-28".parse().unwrap();
        let mut fixture = std::collections::VecDeque::from([(
            "exchange-symbol-list/PA".into(),
            json!([{"Type":"ETF","Code":"AAA"},{"Type":"Common Stock","Code":"BBB"},{"Type":"Bond","Code":"CCC"}]),
        )]);
        for (i, d) in (0..60)
            .map(|d| end - Days::new(d))
            .filter(|&d| brief::trading("fr", d))
            .take(20)
            .enumerate()
        {
            let row = |code: &str, n: usize| json!({"date":d.to_string(),"code":code,"close":10,"volume":n});
            fixture.push_back((
                "eod-bulk-last-day/PA".into(),
                json!([
                    row("AAA", 10),
                    row("BBB", if i == 0 { 100 } else { 1 }),
                    row("CCC", 999),
                    row("BBB", 999)
                ]),
            ));
        }
        let mut job = Job {
            c: Client::new(),
            key: Zeroizing::new(String::new()),
            progress: Arc::new(Mutex::new(json!({}))),
            left: 2001,
            fixture: Some(fixture),
        };
        let rows = job.universe(&u, end).await.unwrap();
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].0, "AAA.PA");
        assert_eq!(rows[1].0, "BBB.PA");
        assert_eq!(job.left, 0);
    }
    #[tokio::test]
    async fn cancellation_and_cap_stop_before_request() {
        let mut job = Job {
            c: Client::new(),
            key: Zeroizing::new(String::new()),
            progress: Arc::new(Mutex::new(json!({"cancel":true}))),
            left: 0,
            fixture: Some(Default::default()),
        };
        assert_eq!(job.get("never", &[], 1).await.unwrap_err(), STOP);
        job.progress.lock().await["cancel"] = json!(false);
        assert_eq!(
            job.get("never", &[], 1).await.unwrap_err(),
            "The approved data budget was reached."
        );
    }
}
