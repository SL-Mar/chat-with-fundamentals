//! Manual, account-funded market archives. The legacy lake is read only.
//! Symbols are shared across lists. No portfolio or quote endpoint starts a job.
pub(crate) mod factors;
mod refresh;
use crate::{
    accounts::{Bar, Check, symbol},
    brief,
    screen::{Rules, Stock},
    views,
};
use chrono::{DateTime, Days, Months, NaiveDate, Utc};
use chrono_tz::{America::New_York, Europe::Paris};
pub(crate) use refresh::archive;
use reqwest::Client;
use rusqlite::{Connection, OptionalExtension, params};
use serde::Serialize;
use serde_json::{Value, json};
use std::sync::Arc;
use tokio::sync::Mutex;

pub type Progress = Arc<Mutex<Value>>;
const BAD: &str = "Check the Universe, market, history and number of listings.";
const IO: &str = "Cannot open the local Universe store.";
fn sql<T>(v: rusqlite::Result<T>) -> Check<T> {
    v.map_err(|_| IO)
}
fn venue(area: &str) -> Check<(&'static str, &'static str)> {
    match area {
        "us" => Ok(("US", "US")),
        "fr" => Ok(("FR", "PA")),
        "it" => Ok(("ITA", "MI")),
        "nl" => Ok(("NLD", "AS")),
        "be" => Ok(("BEL", "BR")),
        _ => Err(BAD),
    }
}
pub(crate) fn last_close(area: &str, now: DateTime<Utc>) -> Check<NaiveDate> {
    let cash = if area == "us" { "us" } else { "fr" };
    let schedule = crate::pulse::session(cash, now);
    let cutoff = schedule["close"]
        .as_i64()
        .ok_or("Exchange calendar needs updating.")?;
    let zone = if area == "us" { New_York } else { Paris };
    let date = now.with_timezone(&zone).date_naive();
    ((if now.timestamp() >= cutoff { 0 } else { 1 })..12)
        .map(|d| date - Days::new(d))
        .find(|&d| brief::trading(area, d))
        .ok_or(BAD)
}
#[derive(Clone, Serialize)]
struct Universe {
    id: String,
    name: String,
    area: String,
    size: usize,
    years: u32,
    order: String,
    formed: String,
}
impl Universe {
    fn fetch(db: &Connection, id: &str) -> Check<Self> {
        let set = sql(db.query_row(
            "SELECT id,name,area,size,years,ordering,formed FROM sets WHERE id=?",
            [id],
            |r| {
                Ok(Self {
                    id: r.get(0)?,
                    name: r.get(1)?,
                    area: r.get(2)?,
                    size: r.get::<_, u32>(3)? as usize,
                    years: r.get(4)?,
                    order: r.get(5)?,
                    formed: r.get(6)?,
                })
            },
        ))?;
        if !(1..=1000).contains(&set.size)
            || !(1..=20).contains(&set.years)
            || !matches!(set.order.as_str(), "liquidity" | "capitalization")
        {
            return Err(BAD);
        }
        set.exchange()?;
        Ok(set)
    }
    fn exchange(&self) -> Check<&'static str> {
        Ok(venue(&self.area)?.1)
    }
}
fn database() -> Check<Connection> {
    schema(views::db()?)
}
fn schema(db: Connection) -> Check<Connection> {
    sql(db.execute_batch("CREATE TABLE IF NOT EXISTS sets(id TEXT PRIMARY KEY,name TEXT,area TEXT,size INTEGER,years INTEGER,ordering TEXT,formed TEXT);
        INSERT OR IGNORE INTO sets VALUES('us','US 1000','us',1000,10,'liquidity',''),('fr','FR 600','fr',600,10,'liquidity','');
        CREATE TABLE IF NOT EXISTS members(universe TEXT,symbol TEXT,position INTEGER,sector TEXT,PRIMARY KEY(universe,symbol));
        CREATE TABLE IF NOT EXISTS series_data(symbol TEXT,kind TEXT,start TEXT,finish TEXT,requested TEXT,checked TEXT,n INTEGER,tail TEXT,data BLOB,PRIMARY KEY(symbol,kind));"))?;
    Ok(db)
}
type Member = (String, String);
fn members(db: &Connection, id: &str) -> Check<Vec<Member>> {
    let mut q =
        sql(db.prepare("SELECT symbol,sector FROM members WHERE universe=? ORDER BY position"))?;
    sql(sql(q.query_map([id], |r| Ok((r.get(0)?, r.get(1)?))))?.collect())
}
fn replace(db: &mut Connection, u: &Universe, names: &[Member], date: &str) -> Check<()> {
    if names.is_empty() || names.len() > u.size {
        return Err("No matching exchange listings.");
    }
    let tx = sql(db.transaction())?;
    sql(tx.execute("DELETE FROM members WHERE universe=?", [&u.id]))?;
    for (i, (s, sector)) in names.iter().enumerate() {
        if !symbol(s) || s.rsplit_once('.').map(|x| x.1) != Some(u.exchange()?) {
            return Err(BAD);
        }
        sql(tx.execute(
            "INSERT INTO members VALUES(?,?,?,?)",
            params![u.id, s, i as i64, sector],
        ))?;
    }
    sql(tx.execute("UPDATE sets SET formed=? WHERE id=?", params![date, u.id]))?;
    sql(tx.commit())
}
// Use the broad bars table, not a smaller historical research shortlist.
fn seed(db: &mut Connection, u: &Universe) -> Check<()> {
    if !u.formed.is_empty() || u.order != "liquidity" {
        return Ok(());
    }
    let Ok(lake) = brief::db(&u.area) else {
        return Ok(());
    };
    let cutoff = last_close(&u.area, Utc::now())?.to_string();
    let Ok(end) = lake.query_row(
        "SELECT max(date) FROM sessions WHERE date<=?",
        [cutoff],
        |r| r.get::<_, String>(0),
    ) else {
        return Ok(());
    };
    let suffix = u.exchange()?;
    let mut q = sql(lake.prepare(
        "SELECT b.code,coalesce(s.sector,''),sum(b.close*b.volume)
        FROM bars b LEFT JOIN sector s ON s.code=b.code WHERE b.date IN
        (SELECT date FROM sessions WHERE date<=? ORDER BY date DESC LIMIT 20)
        AND b.flag IS NULL AND b.volume>0 AND b.close>0 GROUP BY b.code ORDER BY 3 DESC,1",
    ))?;
    let rows = sql(q.query_map([&end], |r| {
        Ok((
            format!("{}.{suffix}", r.get::<_, String>(0)?),
            r.get::<_, String>(1)?,
        ))
    }))?;
    let list = sql(rows.collect::<rusqlite::Result<Vec<_>>>())?
        .into_iter()
        .filter(|(s, _)| symbol(s))
        .take(u.size)
        .collect::<Vec<_>>();
    if !list.is_empty() {
        replace(db, u, &list, &end)?;
    }
    Ok(())
}
fn create(db: &Connection, input: &Value) -> Check<String> {
    let area = input["area"].as_str().ok_or(BAD)?;
    let (label, _) = venue(area)?;
    let size = input["size"]
        .as_u64()
        .filter(|n| (1..=1000).contains(n))
        .ok_or(BAD)?;
    let years = input["years"]
        .as_u64()
        .filter(|n| (1..=20).contains(n))
        .ok_or(BAD)?;
    let id = format!("{area}-{size}-{years}");
    db.execute(
        "INSERT INTO sets VALUES(?,?,?,?,?,'capitalization','')",
        params![
            id,
            format!("{label} {size}"),
            area,
            size as i64,
            years as i64
        ],
    )
    .map_err(|_| "This Universe already exists or could not be saved.")?;
    Ok(id)
}
fn ids(db: &Connection) -> Check<Vec<String>> {
    let mut q = sql(db.prepare("SELECT id FROM sets ORDER BY rowid"))?;
    sql(sql(q.query_map([], |r| r.get(0)))?.collect())
}
fn catalog(db: &mut Connection) -> Check<Value> {
    let ids = ids(db)?;
    let now = Utc::now();
    let mut result = vec![];
    for id in ids {
        let u = Universe::fetch(db, &id)?;
        seed(db, &u)?;
        result.push(coverage(db, &Universe::fetch(db, &id)?, now)?);
    }
    Ok(json!(result))
}
fn coverage(db: &Connection, u: &Universe, now: DateTime<Utc>) -> Check<Value> {
    let expected = last_close(&u.area, now)?;
    let today = now.date_naive().to_string();
    let mut daily_gaps = vec![];
    let mut hourly_gaps = vec![];
    let begin = (expected - Months::new(12 * u.years) + Days::new(8)).to_string();
    let end = expected.to_string();
    let lake = brief::db(&u.area).ok();
    let mut local=lake.as_ref().and_then(|c|c.prepare("SELECT date FROM bars WHERE code=? AND date<=? AND flag IS NULL AND volume>0 AND close>0 ORDER BY date DESC LIMIT 1").ok());
    let mut q = sql(db.prepare(
            "SELECT m.symbol,d.finish,d.start,h.finish,h.start,f.asof,n.asof FROM members m
         LEFT JOIN series_data d ON d.symbol=m.symbol AND d.kind='D'
         LEFT JOIN series_data h ON h.symbol=m.symbol AND h.kind='H'
         LEFT JOIN cache f ON f.symbol=m.symbol AND f.source='accounts'
         LEFT JOIN cache n ON n.symbol=m.symbol AND n.source='news-check' WHERE m.universe=? ORDER BY m.symbol",
        ))?;
    let mut rows = sql(q.query([&u.id]))?;
    let mut counts = [0usize; 9];
    let mut last = String::new();
    let mut histories = 0usize;
    while let Some(r) = sql(rows.next())? {
        let s: String = sql(r.get(0))?;
        let field = |i: usize| r.get::<_, String>(i).unwrap_or_default();
        let mut d = field(1);
        if d < end
            && let Some(l) = local.as_mut()
            && let Some((code, _)) = s.rsplit_once('.')
            && let Ok(day) = l.query_row(params![code, end], |row| row.get::<_, String>(0))
        {
            d = d.max(day);
        }
        if d != end {
            daily_gaps.push(json!({"symbol":s,"date":d}));
        }
        if field(3) < end {
            hourly_gaps.push(json!({"symbol":s,"date":field(3)}));
        }
        histories += usize::from(!d.is_empty());
        last = last.max(d.clone());
        counts[0] += 1;
        for (i, ok) in [
            d == end,
            field(3) >= end,
            !field(5).is_empty(),
            !field(6).is_empty(),
            !field(2).is_empty() && field(2) <= begin,
            !field(4).is_empty() && field(4) <= begin,
            field(5) >= today,
            field(6) >= today,
        ]
        .iter()
        .enumerate()
        {
            counts[i + 1] += usize::from(*ok);
        }
    }
    let [
        total,
        daily,
        hourly,
        fundamentals,
        news,
        deep_daily,
        deep_hourly,
        fundamentals_today,
        news_today,
    ] = counts;
    Ok(
        json!({"spec":u,"expected":end,"latest":last,"histories":histories,"total":total,"daily":daily,"hourly":hourly,
            "dailyGaps":daily_gaps,"hourlyGaps":hourly_gaps,"fundamentalsToday":fundamentals_today,"newsToday":news_today,
            "fundamentals":fundamentals,"news":news,"deepDaily":deep_daily,"deepHourly":deep_hourly,"current":total==u.size&&daily==total}),
    )
}

fn lake_bars(stmt: &mut rusqlite::Statement<'_>, code: &str, end: &str) -> Vec<Bar> {
    let mut bars = vec![];
    if let Ok(rows) = stmt.query_map(params![code, end], |r| {
        let b = Bar(
            r.get(0)?,
            r.get(1)?,
            r.get(2)?,
            None,
            r.get(3)?,
            r.get(4)?,
            r.get(5)?,
        );
        Ok((b, r.get::<_, Option<f64>>(6)?, r.get::<_, Option<f64>>(7)?))
    }) {
        let mut last: Option<Bar> = None;
        for (mut b, div, split) in rows.flatten().collect::<Vec<_>>().into_iter().rev() {
            if split.is_some() {
                bars.clear();
                last = None;
                continue;
            }
            b.3 = Some(
                last.as_ref()
                    .map_or(b.1, |p| p.mark() * (b.1 + div.unwrap_or_default()) / p.1),
            );
            last = Some(b.clone());
            bars.push(b);
        }
    }
    bars
}
pub(super) fn rank(
    id: &str,
    area: &str,
    days: usize,
    symbols: &[String],
    count: usize,
) -> Check<Value> {
    if id.is_empty() && !symbols.is_empty() {
        return views::rank(
            json!({"area":area,"symbols":symbols,"days":days,"count":count,"kind":"longs","interval":"1D","width":"full"}),
        );
    }
    let mut db = database()?;
    let u = Universe::fetch(&db, id)?;
    if area != u.area
        || !matches!(days, 5 | 21)
        || !symbols.is_empty()
        || !(1..=10).contains(&count)
    {
        return Err(BAD);
    }
    seed(&mut db, &u)?;
    let names = members(&db, id)?;
    if names.is_empty() {
        return Err("Update this Universe to download its constituents and daily prices.");
    }
    let date = last_close(area, Utc::now())?;
    let end = date.to_string();
    let lake = brief::db(area).ok();
    let mut stmt=lake.as_ref().and_then(|c|c.prepare(
        "SELECT b.date,b.close,b.volume,b.open,b.high,b.low,d.amount,s.ratio FROM bars b
         LEFT JOIN dividends d ON d.code=b.code AND d.date=b.date LEFT JOIN splits s ON s.code=b.code AND s.date=b.date
         WHERE b.code=? AND b.date<=? AND b.flag IS NULL AND b.volume>0 AND b.close>0 ORDER BY b.date DESC LIMIT 23").ok());
    let mut stocks = Vec::new();
    let mut q = sql(db.prepare("SELECT tail FROM series_data WHERE symbol=? AND kind='D'"))?;
    let mut sector_query = sql(db.prepare(
        "SELECT json_extract(body,'$.sector') FROM cache WHERE source='accounts' AND symbol=?",
    ))?;
    for (s, mut sector) in names {
        let mut bars: Vec<Bar> = q
            .query_row([&s], |r| r.get::<_, String>(0))
            .ok()
            .and_then(|raw| serde_json::from_str(&raw).ok())
            .unwrap_or_default();
        if sector.is_empty() {
            sector = sector_query
                .query_row([&s], |r| r.get(0))
                .unwrap_or_default();
        }
        if bars.last().is_none_or(|b| b.0 < end)
            && let Some(l) = stmt.as_mut()
            && let Some((code, _)) = s.rsplit_once('.')
        {
            let other = lake_bars(l, code, &end);
            if other.last().map(|b| &b.0) > bars.last().map(|b| &b.0) {
                bars = other;
            }
        }
        stocks.push(Stock {
            symbol: s,
            sector,
            bars,
        });
    }
    let rules = Rules {
        longs: count,
        shorts: count,
        days,
        ..Default::default()
    };
    let mut out = brief::selection_through(area, date, rules, &stocks)?;
    out["universe"] = json!(u.name);
    out["target"] = json!(u.size);
    Ok(out)
}

pub(super) fn hour(symbol: &str) -> Check<Value> {
    if !crate::accounts::symbol(symbol) {
        return Err(BAD);
    }
    let db = database()?;
    let mut bars: Vec<Value> = refresh::read(&db, symbol, "H")?;
    if bars.is_empty() {
        return Err("No hourly bars yet. Update the Universe first.");
    }
    bars.reverse();
    bars.truncate(2400);
    bars.reverse();
    Ok(json!({"hourly":bars}))
}
struct Update {
    universe: Universe,
    end: NaiveDate,
    quote: Value,
    retry: Option<std::collections::BTreeSet<String>>,
}

fn prepare(
    db: &Connection,
    id: &str,
    now: DateTime<Utc>,
    rebalance: bool,
    daily_only: bool,
) -> Check<(Value, Vec<Update>)> {
    let all = id == "all";
    if (all && (rebalance || daily_only)) || (rebalance && daily_only) {
        return Err(BAD);
    }
    let mut tasks = vec![];
    let mut total = 0;
    for key in if all { ids(db)? } else { vec![id.to_owned()] } {
        let u = Universe::fetch(db, &key)?;
        let end = last_close(&u.area, now)?;
        let (quote, retry) = if daily_only {
            let status = coverage(db, &u, now)?;
            if status["total"] == 0 {
                return Err("Select constituents with a full update first.");
            }
            let symbols: std::collections::BTreeSet<_> = status["dailyGaps"]
                .as_array()
                .ok_or(IO)?
                .iter()
                .filter_map(|row| row["symbol"].as_str().map(str::to_owned))
                .collect();
            let quote = json!({"id":key,"end":end.to_string(),"from":(end - Months::new(u.years * 12)).to_string(),
                "units":symbols.len(),"counts":{"D":symbols.len(),"H":0,"accounts":0,"news":0},"rebalance":false,
                "dailyOnly":true,"symbols":symbols});
            (quote, Some(symbols))
        } else {
            let select = u.formed.is_empty()
                || rebalance
                || (u.formed != end.to_string() && members(db, &key)?.len() < u.size);
            (refresh::preview(db, &u, end, now, select)?, None)
        };
        total += quote["units"].as_u64().ok_or(IO)?;
        tasks.push(Update {
            universe: u,
            end,
            quote,
            retry,
        });
    }
    let plan = if all {
        let parts: Vec<_> = tasks.iter().map(|t| &t.quote).collect();
        json!({"id":"all","units":total,"lists":parts})
    } else {
        tasks.first().ok_or(BAD)?.quote.clone()
    };
    Ok((plan, tasks))
}

// All desktop windows share the store. A second process may read it during an import.
fn acquire(path: &std::path::Path) -> Check<std::fs::File> {
    let mut options = std::fs::OpenOptions::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let file = options
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
        .map_err(|_| IO)?;
    file.try_lock()
        .map_err(|_| "Another window is updating Universes. Wait for it to finish.")?;
    Ok(file)
}

pub(super) async fn request(
    client: Client,
    state: Progress,
    desktop: bool,
    input: Value,
) -> Check<Value> {
    let action = input["action"].as_str().ok_or(BAD)?;
    let id = input["id"].as_str().unwrap_or_default().to_owned();
    if action == "progress" {
        return Ok(state.lock().await.clone());
    }
    if action == "scorecard" {
        let ticker = input["symbol"].as_str().ok_or(BAD)?.to_owned();
        return tokio::task::spawn_blocking(move || factors::detail(&database()?, &ticker))
            .await
            .map_err(|_| IO)?;
    }
    if action == "factors" {
        let plan = serde_json::from_value(input["plan"].clone()).map_err(|_| BAD)?;
        return tokio::task::spawn_blocking(move || factors::query(&database()?, &id, plan))
            .await
            .map_err(|_| IO)?;
    }
    if action == "list" {
        return tokio::task::spawn_blocking(move || catalog(&mut database()?))
            .await
            .map_err(|_| IO)?;
    }
    if !desktop {
        return Err("Manage Universes on the desktop.");
    }
    if action == "researchScenarios" {
        return tokio::task::spawn_blocking(move || archive::research(input))
            .await
            .map_err(|_| IO)?;
    }
    if action == "stationBars" {
        return tokio::task::spawn_blocking(move || archive::bars(input))
            .await
            .map_err(|_| IO)?;
    }
    if matches!(action, "pricePreview" | "priceStart") {
        return archive::request(client, state, input).await;
    }
    if action == "cancel" {
        let mut p = state.lock().await;
        if p["id"] == id && p["running"] == true {
            p["cancel"] = json!(true);
        }
        return Ok(p.clone());
    }
    if action == "create" {
        return Ok(json!({"id":create(&database()?,&input)?}));
    }
    let mut progress = state.lock().await;
    if progress["running"] == true {
        return Err("A Universe is already updating.");
    }
    let db = database()?;
    let guard = if matches!(action, "start" | "delete") {
        Some(acquire(&brief::root().join("universe-update.lock"))?)
    } else {
        None
    };
    if action == "delete"
        && input["confirmed"] == true
        && Universe::fetch(&db, &id)?.order == "capitalization"
    {
        let tx = sql(db.unchecked_transaction())?;
        sql(tx.execute("DELETE FROM sets WHERE id=?", [&id]))?;
        sql(tx.execute("DELETE FROM members WHERE universe=?", [&id]))?;
        sql(tx.commit())?;
        return Ok(json!({"removed":true}));
    }
    let now = Utc::now();
    let (plan, tasks) = prepare(
        &db,
        &id,
        now,
        input["rebalance"] == true,
        input["dailyOnly"] == true,
    )?;
    drop(db);
    if action == "preview" {
        return Ok(plan);
    }
    if action != "start" || input["confirmed"] != true || input["plan"] != plan {
        return Err("Review the current data cost before updating.");
    }
    if plan["units"] == 0 {
        return Err("No downloads are due.");
    }
    let secret = crate::credential::local().ok_or("Connect EODHD in Settings first.")?;
    *progress = json!({"id":id,"running":true,"done":0,"total":0,"calls":0,"budget":plan["units"],"phase":"Preparing"});
    let job = state.clone();
    tokio::spawn(async move {
        let _guard = guard;
        let res = refresh::update(client, job.clone(), secret, tasks, now).await;
        let mut p = job.lock().await;
        p["running"] = json!(false);
        p["phase"] = json!(res.err().unwrap_or("Update finished"));
    });
    Ok(progress.clone())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn regional_previous_close_respects_holidays_and_half_days() {
        let close =
            |area: &str, ts: &str| last_close(area, ts.parse().unwrap()).unwrap().to_string();
        assert_eq!(close("fr", "2026-12-28T16:29:59Z"), "2026-12-24");
        assert_eq!(close("fr", "2026-12-28T16:30:00Z"), "2026-12-28");
        assert_eq!(close("fr", "2026-12-24T12:54:59Z"), "2026-12-23");
        assert_eq!(close("fr", "2026-12-24T12:55:00Z"), "2026-12-24");
        assert_eq!(close("us", "2026-12-24T17:59:59Z"), "2026-12-23");
        assert_eq!(close("us", "2026-12-28T15:00:00Z"), "2026-12-24");
        assert_eq!(close("us", "2026-12-28T21:00:00Z"), "2026-12-28");
        assert_eq!(close("it", "2026-12-28T15:00:00Z"), "2026-12-23");
    }
    #[test]
    fn builtins_custom_cap_and_cost_ceiling() {
        let db = schema(Connection::open_in_memory().unwrap()).unwrap();
        let date = "2026-12-28".parse().unwrap();
        let now = Utc::now();
        for (area, size, credits) in [("us", 1000, 23001), ("fr", 600, 14601)] {
            let u = Universe::fetch(&db, area).unwrap();
            assert_eq!(u.size, size);
            assert_eq!(u.years, 10);
            assert_eq!(
                refresh::preview(&db, &u, date, now, true).unwrap()["units"],
                credits
            );
        }
        let spec = json!({"area":"it","size":100,"years":10});
        let id = create(&db, &spec).unwrap();
        assert!(create(&db, &spec).is_err());
        assert!(create(&db, &json!({"area":"it","size":1001,"years":1})).is_err());
        let u = Universe::fetch(&db, &id).unwrap();
        assert_eq!(u.name, "ITA 100");
        assert_eq!(u.exchange().unwrap(), "MI");
        assert_eq!(u.order, "capitalization");
        let p = refresh::preview(&db, &u, date, now, true).unwrap();
        assert_eq!(p["from"], "2016-12-28");
        assert_eq!(p["units"], 2106);
    }
    #[test]
    fn wrong_exchange_rolls_back_membership() {
        let mut db = schema(Connection::open_in_memory().unwrap()).unwrap();
        let u = Universe::fetch(&db, "fr").unwrap();
        let rows = [("ALPHA.PA".into(), "Example".into())];
        replace(&mut db, &u, &rows, "2026-12-23").unwrap();
        assert!(replace(&mut db, &u, &[("BETA.US".into(), "".into())], "2026-12-24").is_err());
        assert_eq!(members(&db, "fr").unwrap(), rows);
        assert_eq!(Universe::fetch(&db, "fr").unwrap().formed, "2026-12-23");
    }
}
