//! Single-writer price updates for CWF and QuantCoder. No membership, account or news calls.
use super::*;
use ring::digest::{Context, SHA256};
use rusqlite::OpenFlags;

const INVALID: &str = "Use --price-archive preview|confirm|scheduled|freeze us|fr|both. Scheduled needs a daily credit ceiling. Freeze needs a new file path.";
const CHANGED: &str = "Prices, members or trading dates changed. Review a new estimate.";
const CALENDAR: &str = "No validated trading calendar for this date.";
const ONE_PASS: usize = 1600 * 6;
const LAG: i64 = 185 * 60;
const RETRY: i64 = 4 * 3600;

#[derive(Debug)]
struct Task {
    market: String,
    symbol: String,
    kind: &'static str,
    end: NaiveDate,
    start: NaiveDate,
    units: usize,
}

struct Plan {
    summary: Value,
    tasks: Vec<Task>,
}
fn session(area: &str, end: NaiveDate) -> Check<(i64, Vec<i64>)> {
    // Noon UTC always falls on the same calendar date in Paris and New York.
    let day = crate::pulse::session(area, end.and_hms_opt(12, 0, 0).ok_or(CALENDAR)?.and_utc());
    let open = day["start"].as_i64().ok_or(CALENDAR)?;
    let close = day["close"].as_i64().ok_or(CALENDAR)?;
    // EODHD hourly stamps in our archive begin at 10:00 Paris and 09:30 New York.
    // The Paris short session ends with the 14:00 stamp.
    let first = open + if area == "fr" { 3600 } else { 0 };
    let last = if area == "fr" && close - open < 6 * 3600 {
        close + 300
    } else {
        close - 1
    };
    Ok((close, (first..=last).step_by(3600).collect()))
}

fn covered(db: &Connection, s: &str, kind: &str, end: &str, times: &[i64]) -> Check<(bool, bool)> {
    let meta: Option<(String, String)> = sql(db
        .query_row(
            "SELECT finish,tail FROM series_data WHERE symbol=? AND kind=?",
            params![s, kind],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional())?;
    let Some((finish, tail)) = meta else {
        return Ok((false, true));
    };
    if finish.as_str() < end {
        return Ok((false, false));
    }
    let mut bars: Vec<Value> = serde_json::from_str(&tail).unwrap_or_default();
    let outside = if kind == "D" {
        bars.first()
            .and_then(|b| b[0].as_str())
            .is_none_or(|d| d > end)
    } else {
        bars.first()
            .and_then(|b| b[0].as_i64())
            .is_none_or(|t| t > times[0])
    };
    if outside {
        bars = read(db, s, kind)?;
    }
    Ok((complete_session(&bars, kind, end, times), false))
}

fn complete_session(bars: &[Value], kind: &str, end: &str, times: &[i64]) -> bool {
    let valid = |b: &Value| {
        let price = |i: usize| b[i].as_f64().filter(|n| n.is_finite() && *n > 0.);
        let (Some(c), Some(o), Some(h), Some(l)) = (price(1), price(4), price(5), price(6)) else {
            return false;
        };
        b[2].as_f64().is_some_and(|v| v > 0.) && h >= c.max(o) && l <= c.min(o)
    };
    if kind == "D" {
        bars.iter()
            .rev()
            .any(|b| b[0].as_str() == Some(end) && valid(b))
    } else {
        times.iter().all(|stamp| {
            bars.binary_search_by_key(stamp, |b| b[0].as_i64().unwrap_or_default())
                .ok()
                .is_some_and(|i| valid(&bars[i]))
        })
    }
}
fn markets(id: &str) -> Check<&'static [&'static str]> {
    match id {
        "fr" => Ok(&["fr"]),
        "us" => Ok(&["us"]),
        "both" => Ok(&["fr", "us"]),
        _ => Err(INVALID),
    }
}
fn plan(db: &Connection, id: &str, now: DateTime<Utc>) -> Check<Plan> {
    let tx = sql(db.unchecked_transaction())?;
    let mut tasks = vec![];
    let mut parts = vec![];
    let mut hash = Context::new(&SHA256);
    for &area in markets(id)? {
        let u = Universe::fetch(&tx, area)?;
        let names = members(&tx, area)?;
        let suffix = u.exchange()?;
        if names.len() > u.size
            || u.area != area
            || u.years != 10
            || u.size != if area == "us" { 1000 } else { 600 }
            || names
                .iter()
                .any(|(s, _)| !symbol(s) || s.rsplit_once('.').map(|x| x.1) != Some(suffix))
        {
            return Err(BAD);
        }
        let end = last_close(area, now)?;
        let day = end.to_string();
        let (cutoff, times) = session(area, end)?;
        let mut counts = json!({});
        let mut cost = 0;
        for (kind, units) in [("D", 1), ("H", 5)] {
            let mut missing = 0;
            let mut complete = 0;
            for (s, _) in &names {
                let (done, absent) = covered(&tx, s, kind, &day, &times)?;
                hash.update(format!("{area}/{end}/{s}/{kind}/{done}/{absent}\n").as_bytes());
                if done {
                    complete += 1;
                    continue;
                }
                if absent {
                    missing += 1
                }
                tasks.push(Task {
                    market: area.into(),
                    symbol: s.clone(),
                    kind,
                    end,
                    start: history(end, u.years),
                    units,
                });
                cost += units;
            }
            counts[kind] = json!({"complete":complete,"absent":missing,"staleOrIncomplete":names.len()-complete-missing});
        }
        let checked:Option<String>=sql(tx.query_row("SELECT max(s.checked) FROM series_data s JOIN members m USING(symbol) WHERE m.universe=? AND s.kind IN ('D','H')",[area],|r|r.get(0)))?;
        parts.push(json!({"market":area,"target":day,"close":cutoff,"scheduledAfter":cutoff+LAG,
            "members":names.len(),"expected":u.size,"membershipComplete":names.len()==u.size,
            "coverage":counts,"units":cost,"lastCheckHourUTC":checked,"complete":names.len()==u.size&&cost==0}));
    }
    sql(tx.commit())?;
    let units: usize = tasks.iter().map(|t| t.units).sum();
    let key = hash
        .finish()
        .as_ref()
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect::<String>();
    Ok(Plan {
        summary: json!({"schema":1,"id":id,"quote":key,"units":units,"requests":tasks.len(),"markets":parts}),
        tasks,
    })
}

// The persistent reservation is written before the network operation. A crash
// may consume local headroom but cannot create extra scheduled spending.
fn ledger(db: &Connection) -> Check<()> {
    sql(db.execute_batch(
        "CREATE TABLE IF NOT EXISTS archive_attempts(
      area TEXT NOT NULL,session TEXT NOT NULL,symbol TEXT NOT NULL,kind TEXT NOT NULL,
      at INTEGER NOT NULL,units INTEGER NOT NULL,
      PRIMARY KEY(area,session,symbol,kind,at));
      CREATE INDEX IF NOT EXISTS archive_usage ON archive_attempts(at);",
    ))
}
fn used(db: &Connection, now: DateTime<Utc>) -> Check<usize> {
    let start = now
        .date_naive()
        .and_hms_opt(0, 0, 0)
        .ok_or(CALENDAR)?
        .and_utc()
        .timestamp();
    sql(db.query_row(
        "SELECT coalesce(sum(units),0) FROM archive_attempts WHERE at>=? AND at<?",
        params![start, start + 86400],
        |r| r.get::<_, u32>(0).map(|v| v as usize),
    ))
}
fn eligible(db: &Connection, t: &Task, now: DateTime<Utc>) -> Check<bool> {
    let (cutoff, _) = session(&t.market, t.end)?;
    if now.timestamp() < cutoff + LAG || last_close(&t.market, now)? != t.end {
        return Ok(false);
    }
    let (count,last):(u32,i64)=sql(db.query_row(
        "SELECT count(*),coalesce(max(at),0) FROM archive_attempts WHERE area=? AND session=? AND symbol=? AND kind=?",
        params![t.market,t.end.to_string(),t.symbol,t.kind],|r|Ok((r.get(0)?,r.get(1)?))))?;
    Ok(count < 2 && now.timestamp() - last >= RETRY)
}
fn reserve(db: &Connection, t: &Task, now: DateTime<Utc>) -> Check<()> {
    sql(db.execute(
        "INSERT INTO archive_attempts VALUES(?,?,?,?,?,?)",
        params![
            t.market,
            t.end.to_string(),
            t.symbol,
            t.kind,
            now.timestamp(),
            t.units as i64
        ],
    ))?;
    Ok(())
}
fn readonly() -> Check<Connection> {
    sql(Connection::open_with_flags(
        brief::root().join("views.sqlite"),
        OpenFlags::SQLITE_OPEN_READ_ONLY,
    ))
}
fn preview(id: &str) -> Check<Value> {
    Ok(plan(&readonly()?, id, Utc::now())?.summary)
}

// The shared job uses the original Universe lock, even when called by a second app.
struct Ready {
    _guard: std::fs::File,
    id: String,
    tasks: Vec<Task>,
    max: Option<usize>,
    estimate: usize,
}
fn prepare_job(
    id: &str,
    quote: Option<&Value>,
    max: Option<usize>,
    now: DateTime<Utc>,
) -> Check<Ready> {
    if std::env::var_os("CWF_EXAMPLE").is_some() {
        return Err("External data is disabled in this practice session.");
    }
    if quote.is_none() == max.is_none() || max.is_some_and(|n| !(1..=ONE_PASS * 2).contains(&n)) {
        return Err(INVALID);
    }
    let guard = acquire(&brief::root().join("universe-update.lock"))?;
    let db = readonly()?;
    let mut p = plan(&db, id, now)?;
    if let Some(q) = quote
        && q != &p.summary
    {
        return Err(CHANGED);
    }
    if let Some(limit) = max {
        let conn = database()?;
        ledger(&conn)?;
        let mut budget = limit.saturating_sub(used(&conn, now)?);
        let mut due = vec![];
        for task in p.tasks {
            if task.units <= budget && eligible(&conn, &task, now)? {
                budget -= task.units;
                due.push(task)
            }
        }
        p.tasks = due;
    }
    let estimate = p.tasks.iter().map(|t| t.units).sum();
    Ok(Ready {
        _guard: guard,
        id: id.into(),
        tasks: p.tasks,
        max,
        estimate,
    })
}
async fn execute(client: Client, progress: Progress, r: Ready) -> Check<Value> {
    let mut spent = 0;
    if !r.tasks.is_empty() {
        let mut db = database()?;
        let key = crate::credential::local().ok_or("Connect EODHD in Settings first.")?;
        let mut job = Job {
            c: client,
            progress: progress.clone(),
            key,
            left: r.estimate,
            #[cfg(test)]
            fixture: None,
        };
        let mut errors = 0;
        for (i, t) in r.tasks.iter().enumerate() {
            {
                let mut p = progress.lock().await;
                if p["cancel"] == true {
                    return Err(STOP);
                }
                p["active"] = json!(t.market);
                p["phase"] = json!(if t.kind == "H" {
                    "Hourly bars"
                } else {
                    "Daily bars"
                });
                p["done"] = json!(i);
            }
            let now = Utc::now();
            if last_close(&t.market, now)? != t.end {
                return Err(CHANGED);
            }
            if let Some(limit) = r.max {
                if used(&db, now)? + t.units > limit || !eligible(&db, t, now)? {
                    continue;
                }
                reserve(&db, t, now)?;
            }
            let outcome = download(
                &mut job,
                &mut db,
                &t.symbol,
                t.kind,
                t.start,
                t.end,
                now.date_naive(),
            )
            .await;
            if let Err(e) = outcome {
                if e != PROBLEM {
                    return Err(e);
                }
                errors += 1;
                if errors >= 5 {
                    return Err("Five consecutive coverage gaps. Check access before continuing.");
                }
            } else {
                errors = 0
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        spent = r.estimate - job.left;
    }
    let summary = preview(&r.id)?;
    Ok(json!({"creditsRequested":spent,"remaining":summary}))
}
pub(crate) async fn request(client: Client, state: Progress, input: Value) -> Check<Value> {
    let id = input["id"].as_str().ok_or(BAD)?.to_owned();
    if input["action"] == "pricePreview" {
        return tokio::task::spawn_blocking(move || preview(&id))
            .await
            .map_err(|_| IO)?;
    }
    if input["action"] != "priceStart" || input["confirmed"] != true {
        return Err(CHANGED);
    }
    let mut status = state.lock().await;
    if status["running"] == true {
        return Err("Another Universe update is running.");
    }
    let area = id.clone();
    let ready = tokio::task::spawn_blocking(move || {
        prepare_job(&area, Some(&input["plan"]), None, Utc::now())
    })
    .await
    .map_err(|_| IO)??;
    if ready.estimate == 0 {
        return Err("No price downloads are due. Check membership and coverage.");
    }
    *status = json!({"id":id,"running":true,"total":ready.tasks.len(),"done":0,"phase":"Preparing","calls":0,"budget":ready.estimate});
    let event = state.clone();
    tokio::spawn(async move {
        let outcome = execute(client, event.clone(), ready).await;
        let mut p = event.lock().await;
        p["running"] = json!(false);
        match outcome {
            Ok(result) => {
                p["phase"] = json!("Price requests finished. Review coverage.");
                p["done"] = p["total"].clone();
                p["result"] = result;
            }
            Err(msg) => p["phase"] = json!(msg),
        }
    });
    Ok(status.clone())
}

// Explicit research export. Copy only memberships and price bars in one SQLite
// snapshot. A completed run can pin this private file and never read future changes.
fn freeze(source: &Connection, id: &str, path: &str) -> Check<Value> {
    let areas = markets(id)?;
    let mut options = std::fs::OpenOptions::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let _out = options
        .create_new(true)
        .write(true)
        .open(path)
        .map_err(|_| "Choose a new private snapshot file.")?;
    let mut output = sql(Connection::open_with_flags(
        path,
        OpenFlags::SQLITE_OPEN_READ_WRITE,
    ))?;
    let tx = sql(output.transaction())?;
    sql(tx.execute_batch("CREATE TABLE members(universe TEXT,symbol TEXT,position INTEGER,sector TEXT,PRIMARY KEY(universe,symbol));
        CREATE TABLE series_data(symbol TEXT,kind TEXT,start TEXT,finish TEXT,requested TEXT,checked TEXT,n INTEGER,tail TEXT,data BLOB,PRIMARY KEY(symbol,kind));
        CREATE TABLE manifest(schema INTEGER, frozen_at TEXT, content_sha256 TEXT, members INTEGER, series INTEGER);"))?;
    let read = sql(source.unchecked_transaction())?;
    let mut digest = Context::new(&SHA256);
    let mut total = 0i64;
    let mut series = 0i64;
    let mut query=sql(read.prepare("SELECT kind,start,finish,requested,checked,n,tail,data FROM series_data WHERE symbol=? AND kind IN ('D','H') ORDER BY kind"))?;
    for area in areas {
        let names = members(&read, area)?;
        if names.is_empty() {
            return Err("Select Universe members before freezing data.");
        }
        for (i, (s, sector)) in names.iter().enumerate() {
            sql(tx.execute(
                "INSERT INTO members VALUES(?,?,?,?)",
                params![area, s, i as i64, sector],
            ))?;
            total += 1;
            digest.update(json!([area, s, i, sector]).to_string().as_bytes());
            let mut rows = sql(query.query([s]))?;
            while let Some(row) = sql(rows.next())? {
                let kind: String = sql(row.get(0))?;
                let data: Vec<u8> = sql(row.get(7))?;
                digest.update(kind.as_bytes());
                digest.update(&data);
                let mut params = vec![rusqlite::types::Value::Text(s.clone())];
                for idx in 0..8 {
                    params.push(sql(row.get(idx))?)
                }
                sql(tx.execute(
                    "INSERT INTO series_data VALUES(?,?,?,?,?,?,?,?,?)",
                    rusqlite::params_from_iter(params),
                ))?;
                series += 1;
            }
        }
    }
    if series == 0 {
        return Err("The selected universe has no price bars.");
    }
    let hash = digest
        .finish()
        .as_ref()
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect::<String>();
    let at = Utc::now().to_rfc3339();
    sql(tx.execute(
        "INSERT INTO manifest VALUES(1,?,?,?,?)",
        params![at, hash, total, series],
    ))?;
    sql(tx.commit())?;
    Ok(json!({"schema":1,"frozenAt":at,"members":total,"series":series,"contentSha256":hash}))
}
pub(crate) async fn cli(client: Client, args: Vec<String>) -> Check<Value> {
    let id = args.get(1).ok_or(INVALID)?;
    markets(id)?;
    let ready = match args.first().map(String::as_str) {
        Some("preview") if args.len() == 2 => return preview(id),
        Some("freeze") if args.len() == 3 => return freeze(&readonly()?, id, &args[2]),
        Some("confirm") if args.len() == 2 => {
            let value: Value = serde_json::from_reader(std::io::stdin().lock().take(16384))
                .map_err(|_| CHANGED)?;
            prepare_job(id, Some(&value), None, Utc::now())?
        }
        Some("scheduled") if args.len() == 3 => {
            let max = args[2].parse::<usize>().map_err(|_| INVALID)?;
            prepare_job(id, None, Some(max), Utc::now())?
        }
        _ => return Err(INVALID),
    };
    execute(client, Arc::new(Mutex::new(json!({}))), ready).await
}

pub(crate) fn research(input: Value) -> Check<Value> {
    let id = input["id"]
        .as_str()
        .filter(|s| matches!(*s, "us" | "fr"))
        .ok_or(BAD)?;
    let ticker = input["symbol"].as_str().ok_or(BAD)?;
    if !symbol(ticker) || ticker.rsplit_once('.').map(|x| x.1) != Some(venue(id)?.1) {
        return Err(BAD);
    }
    let target = last_close(id, Utc::now())?.to_string();
    let bars = read(&readonly()?, ticker, "D")?;
    crate::scenarios::research(ticker, bars, &target)
}

// Scan only a completed cash session in a single market. All requests are
// read-only, bounded and stable in membership order. Do not mix stale symbols
// with current breakouts or use the legacy lake as a silent substitute.
pub(crate) fn bars(input: Value) -> Check<Value> {
    let id = input["id"]
        .as_str()
        .filter(|s| matches!(*s, "us" | "fr"))
        .ok_or(BAD)?;
    let now = Utc::now();
    let target = last_close(id, now)?;
    let db = readonly()?;
    let tx = sql(db.unchecked_transaction())?;
    if let Some(s) = input["symbol"].as_str() {
        let u = Universe::fetch(&tx, id)?;
        if !symbol(s) || s.rsplit_once('.').map(|x| x.1) != Some(u.exchange()?) {
            return Err(BAD);
        }
        let mut day: Vec<Value> = read(&tx, s, "D")?;
        let mut hour: Vec<Value> = read(&tx, s, "H")?;
        let iso = target.to_string();
        let stamps = session(id, target)?.1;
        day.retain(|b| b[0].as_str().is_some_and(|d| d <= iso.as_str()));
        hour.retain(|b| b[0].as_i64().is_some_and(|t| t <= *stamps.last().unwrap()));
        let history = crate::views::cached(&tx, "news-history", s).unwrap_or_default();
        return Ok(
            json!({"symbol":s,"through":iso,"history":history["value"],"daily":&day[day.len().saturating_sub(1250)..],
            "hourly":&hour[hour.len().saturating_sub(2400)..],
            "dailyCurrent":covered(&tx,s,"D",&iso,&stamps)?.0,"hourlyCurrent":covered(&tx,s,"H",&iso,&stamps)?.0}),
        );
    }
    let kind = match input["interval"].as_str() {
        Some("1D") => "D",
        Some("1H") => "H",
        _ => return Err(BAD),
    };
    let cursor = input
        .get("offset")
        .map_or(Ok(0), |v| v.as_u64().filter(|n| *n <= 1000).ok_or(BAD))? as usize;
    let names = members(&tx, id)?;
    let start = cursor.min(names.len());
    let stop = (start + 32).min(names.len());
    let day = if let Some(date) = input["day"].as_str() {
        let d = date.parse().map_err(|_| BAD)?;
        if d > target || !brief::trading(id, d) {
            return Err(BAD);
        }
        d
    } else if input["latestSaved"] == true && cursor == 0 {
        // Choose one real session per market and interval. The caller pins
        // that date on subsequent pages and discloses gaps against the target.
        let finish: Option<String> = sql(tx.query_row(
            "SELECT max(finish) FROM series_data JOIN members USING(symbol)
             WHERE universe=? AND kind=? AND finish<=?",
            params![id, kind, target.to_string()],
            |r| r.get(0),
        ))?;
        finish
            .and_then(|s| s.parse().ok())
            .filter(|d| *d <= target && brief::trading(id, *d))
            .unwrap_or(target)
    } else {
        target
    };
    let date = day.to_string();
    let times = session(id, day)?.1;
    let mut list = json!({});
    let mut omitted = vec![];
    for (s, _) in &names[start..stop] {
        // A scan needs the full series even when a short coverage tail exists.
        // Validate and select from the same read, including legacy empty tails.
        let data: Vec<Value> = read_series(&tx, s, kind, Some(&date))?;
        if !complete_session(&data, kind, &date, &times) {
            omitted.push(s);
            continue;
        }
        let last = if kind == "D" {
            data.iter()
                .rposition(|b| b[0].as_str() == Some(date.as_str()))
        } else {
            data.iter()
                .rposition(|b| b[0].as_i64() == times.last().copied())
        };
        let Some(i) = last.filter(|i| *i >= 84) else {
            omitted.push(s);
            continue;
        };
        list[s] = json!(&data[i - 84..=i]);
    }
    Ok(
        json!({"market":id,"date":date,"target":target.to_string(),"interval":input["interval"],
      "members":names.len(),"next":(stop<names.len()).then_some(stop),"omitted":omitted,"rows":list}),
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    fn db() -> Connection {
        let mut db = schema(Connection::open_in_memory().unwrap()).unwrap();
        db.execute_batch("CREATE TABLE cache(source TEXT,symbol TEXT,asof TEXT,body TEXT,PRIMARY KEY(source,symbol));").unwrap();
        for (area, s) in [("us", "TEST.US"), ("fr", "TEST.PA")] {
            let u = Universe::fetch(&db, area).unwrap();
            replace(&mut db, &u, &[(s.to_string(), "".into())], "2026-12-01").unwrap();
        }
        db
    }
    fn utc(s: &str) -> DateTime<Utc> {
        s.parse().unwrap()
    }
    fn bar(t: i64) -> Value {
        json!({"timestamp":t,"open":18,"high":20,"low":16,"close":19,"volume":100})
    }
    #[test]
    fn missing_interior_hour_does_not_count_and_a_repair_costs_only_five() {
        let mut db = db();
        let now = utc("2026-12-31T08:30:00Z");
        let p = plan(&db, "both", now).unwrap();
        assert_eq!(p.summary["units"], 12);
        assert!(p.tasks.iter().all(|t| matches!(t.kind, "H" | "D")));
        assert!(plan(&db, "all", now).is_err());
        let end = last_close("us", now).unwrap();
        let dates = session("us", end).unwrap().1;
        assert_eq!(dates.len(), 7);
        let rows =
            json!([{"date":end.to_string(),"open":18,"high":20,"low":16,"close":19,"volume":100}]);
        daily(&mut db, "TEST.US", end, end, &rows).unwrap();
        let mut raw: Vec<_> = dates.iter().copied().map(bar).collect();
        let missing = raw.remove(2);
        hourly(&db, "TEST.US", end, &json!(raw), now).unwrap();
        let p = plan(&db, "us", now).unwrap();
        assert_eq!(p.summary["units"], 5);
        assert_eq!(
            p.summary["markets"][0]["coverage"]["H"]["staleOrIncomplete"],
            1
        );
        hourly(&db, "TEST.US", end, &json!([missing]), now).unwrap();
        let after = plan(&db, "us", now).unwrap();
        assert_ne!(after.summary["quote"], p.summary["quote"]);
        assert_eq!(after.summary["units"], 0);
        // An undersized universe must still warn on membership even with no price gaps.
        assert_eq!(after.summary["markets"][0]["complete"], false);
        db.execute("UPDATE series_data SET tail='' WHERE kind='H'", [])
            .unwrap();
        assert!(plan(&db, "us", now).unwrap().tasks.is_empty());
    }
    #[test]
    fn holiday_early_close_dst_and_publication_wait() {
        let db = db();
        ledger(&db).unwrap();
        let now = utc("2026-12-31T16:00:00Z");
        let p = plan(&db, "fr", now).unwrap();
        let t = &p.tasks[0];
        let (finish, bars) = session("fr", t.end).unwrap();
        assert_eq!(finish, utc("2026-12-31T12:55:00Z").timestamp());
        assert_eq!(bars.len(), 5);
        assert!(!eligible(&db, t, utc("2026-12-31T15:59:59Z")).unwrap());
        assert!(eligible(&db, t, now).unwrap());
        assert_eq!(
            session("us", "2026-12-24".parse().unwrap())
                .unwrap()
                .1
                .len(),
            4
        );
        assert_eq!(
            session("fr", "2026-12-30".parse().unwrap())
                .unwrap()
                .1
                .len(),
            8
        );
        assert_eq!(
            session("us", "2026-03-16".parse().unwrap()).unwrap().0,
            utc("2026-03-16T20:00:00Z").timestamp()
        );
        assert_eq!(
            last_close("us", utc("2026-12-27T23:59:00Z"))
                .unwrap()
                .to_string(),
            "2026-12-24"
        );
        assert!(plan(&db, "us", utc("2028-03-02T18:00:00Z")).is_err());
        assert!(!eligible(&db, t, utc("2027-01-04T20:50:00Z")).unwrap());
    }
    #[test]
    fn persistent_reservations_cooldown_and_utc_reset() {
        let db = db();
        ledger(&db).unwrap();
        let now = utc("2026-12-31T00:05:00Z");
        let p = plan(&db, "us", now).unwrap();
        let t = &p.tasks[1];
        assert!(eligible(&db, t, now).unwrap());
        reserve(&db, t, now).unwrap();
        assert_eq!(used(&db, now).unwrap(), 5);
        assert_eq!(used(&db, utc("2026-12-30T23:59:00Z")).unwrap(), 0);
        assert!(!eligible(&db, t, utc("2026-12-31T04:04:59Z")).unwrap());
        let retry = utc("2026-12-31T04:05:00Z");
        assert!(eligible(&db, t, retry).unwrap());
        reserve(&db, t, retry).unwrap();
        assert!(!eligible(&db, t, utc("2026-12-31T10:00:00Z")).unwrap());
        assert_eq!(used(&db, retry).unwrap(), 10);
    }
    #[test]
    fn snapshot_is_prices_only_immutable_by_default_and_repeatable() {
        let db = db();
        let now = utc("2026-12-31T08:30:00Z");
        let end = last_close("fr", now).unwrap();
        hourly(
            &db,
            "TEST.PA",
            end,
            &json!([bar(session("fr", end).unwrap().1[0])]),
            now,
        )
        .unwrap();
        let dir = std::env::temp_dir().join(format!("cwf-freeze-{:016x}", rand::random::<u64>()));
        std::fs::create_dir(&dir).unwrap();
        let file = dir.join("prices.sqlite");
        let out = freeze(&db, "fr", file.to_str().unwrap()).unwrap();
        assert_eq!(out["series"], 1);
        assert!(freeze(&db, "fr", file.to_str().unwrap()).is_err());
        let lock = dir.join("price.lock");
        let guard = acquire(&lock).unwrap();
        assert!(acquire(&lock).is_err());
        drop(guard);
        db.execute("DELETE FROM series_data", []).unwrap();
        {
            let read = Connection::open(&file).unwrap();
            assert!(read.prepare("SELECT * FROM cache").is_err());
            assert_eq!(members(&read, "us").unwrap().len(), 0);
            assert_eq!(
                super::read::<Value>(&read, "TEST.PA", "H").unwrap().len(),
                1
            );
        }
        std::fs::remove_file(lock).unwrap();
        std::fs::remove_file(file).unwrap();
        std::fs::remove_dir(dir).unwrap();
    }
}
