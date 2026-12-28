//! Daily-bar research only. Eligibility uses membership of the signal month.
//! Size at the decision close, then cross the next open for both entry and exit.
use super::{BAD, saved, year};
use crate::{
    accounts::{Check, day},
    brief, universe,
};
use chrono::{NaiveDate, Utc};
use rusqlite::{Connection, params};
use serde_json::{Value, json};

const ABSENT: &str = "No dated market archive for this list. Today's constituents cannot establish historical membership.";
const MISSING: &str = "A held position lacks a valid bar or has an unresolved split. Replay stopped without dropping the position.";
const GAP: &str =
    "The archive is missing a trading session or that month's constituents. Replay stopped.";
const CAPITAL: f64 = 100_000.;
const PER_NAME: f64 = 3000.;

fn dates(db: &Connection, end: &str) -> Check<Vec<String>> {
    let mut stmt = db
        .prepare("SELECT date FROM sessions WHERE date<=? ORDER BY date")
        .map_err(|_| ABSENT)?;
    let v = stmt
        .query_map([end], |r| r.get::<_, String>(0))
        .map_err(|_| ABSENT)?
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| ABSENT)?;
    if v.iter().any(|d| !day(d)) || v.windows(2).any(|p| p[1] <= p[0]) {
        return Err(GAP);
    }
    Ok(v)
}
fn count(db: &Connection, date: &str) -> Check<usize> {
    let (n, distinct): (u32, u32) = db
        .query_row(
            "SELECT count(*),count(DISTINCT code) FROM universe WHERE month=?",
            [&date[..7]],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .map_err(|_| ABSENT)?;
    if n != distinct || n > 1500 {
        return Err(GAP);
    }
    Ok(n as usize)
}

#[derive(Clone, Copy)]
struct Bar {
    open: f64,
    close: f64,
    dividend: f64,
}
fn market(db: &Connection, symbol: &str, date: &str) -> Check<Bar> {
    let code = symbol.rsplit_once('.').ok_or(BAD)?.0;
    let mut stmt = db
        .prepare_cached(
            "SELECT b.open,b.close,coalesce(d.amount,0.0) FROM bars b
        LEFT JOIN dividends d ON d.code=b.code AND d.date=b.date
        WHERE b.code=? AND b.date=? AND b.close>0 AND b.open>0 AND b.volume>0 AND b.flag IS NULL AND
        b.high>=max(b.open,b.close) AND b.low>0 AND b.low<=min(b.open,b.close) AND
        NOT EXISTS (SELECT 1 FROM splits s WHERE s.code=b.code AND s.date=b.date)",
        )
        .map_err(|_| MISSING)?;
    let b = stmt
        .query_row(params![code, date], |r| {
            Ok(Bar {
                open: r.get(0)?,
                close: r.get(1)?,
                dividend: r.get(2)?,
            })
        })
        .map_err(|_| MISSING)?;
    if !b.open.is_finite() || !b.close.is_finite() || !b.dividend.is_finite() || b.dividend < 0. {
        return Err(MISSING);
    }
    Ok(b)
}

struct Book {
    cash: f64,
    fees: f64,
    peak: f64,
    drawdown: f64,
    curve: Vec<Value>,
    ledger: Vec<Value>,
}
impl Book {
    fn new(start: &str) -> Self {
        Self {
            cash: CAPITAL,
            fees: 0.,
            peak: CAPITAL,
            drawdown: 0.,
            curve: vec![json!([start, CAPITAL])],
            ledger: vec![],
        }
    }
    fn mark(&mut self, day: &str, value: f64) -> Check<()> {
        if !value.is_finite() || value <= 0. {
            return Err("Nonpositive portfolio equity. Replay stopped.");
        }
        self.peak = self.peak.max(value);
        self.drawdown = self.drawdown.min(value / self.peak - 1.);
        let point = json!([day, value]);
        if self.curve.last().is_some_and(|x| x[0] == day) {
            self.curve.pop();
        }
        self.curve.push(point);
        Ok(())
    }
    fn trade(&mut self, symbol: &str, day: &str, shares: i64, open: f64, rate: f64) {
        let cost = open * shares as f64;
        let fee = cost.abs() * rate;
        self.cash -= cost + fee;
        self.fees += fee;
        self.ledger.push(json!({"date":day,"symbol":symbol,"quantity":shares,"price":open,"fee":fee,"cash":self.cash}));
    }
}

struct Holding {
    symbol: String,
    shares: i64,
}
fn basket(report: &Value, plan: &Value) -> Check<Vec<Holding>> {
    let result = saved::run(report, plan)?;
    let mut targets = vec![];
    for pick in result["picks"].as_array().ok_or(BAD)? {
        let symbol = pick["symbol"].as_str().ok_or(BAD)?;
        let row = &report["audit"]["rows"][symbol];
        let reference = row["price"].as_f64().filter(|p| *p > 0.).ok_or(BAD)?;
        let size = (PER_NAME / reference)
            .floor()
            .min(row["sizeLimit"].as_u64().ok_or(BAD)? as f64) as i64;
        if size < 1 {
            return Err(BAD);
        }
        targets.push(Holding {
            symbol: symbol.into(),
            shares: if row["side"] == "long" { size } else { -size },
        });
    }
    Ok(targets)
}

fn cycle(
    book: &mut Book,
    targets: &[Holding],
    days: &[String],
    fee: f64,
    mut quote: impl FnMut(&str, &str) -> Check<Bar>,
) -> Check<()> {
    for (i, day) in days.iter().enumerate() {
        let mut holdings = 0.;
        let exit = i + 1 == days.len();
        for t in targets {
            let bar = quote(&t.symbol, day)?;
            // Ex-date cash belongs only to positions held before today's open.
            if i > 0 {
                book.cash += t.shares as f64 * bar.dividend;
            }
            if i == 0 {
                book.trade(&t.symbol, day, t.shares, bar.open, fee);
            }
            if exit {
                book.trade(&t.symbol, day, -t.shares, bar.open, fee);
            } else {
                holdings += t.shares as f64 * bar.close;
            }
        }
        // The last open can also be the next basket's entry. Mark once per close.
        if !exit {
            book.mark(day, book.cash + holdings)?;
        }
    }
    Ok(())
}

pub(super) fn analyze(
    area: &str,
    id: &str,
    days: usize,
    plan: &Value,
    input: &Value,
) -> Check<Value> {
    if id != area || !matches!(area, "us" | "fr") {
        return Err(ABSENT);
    }
    let db = brief::db(area).map_err(|_| ABSENT)?;
    let expected = universe::last_close(area, Utc::now())?.to_string();
    let sessions = dates(&db, &expected)?;
    let holding = input["holding"]
        .as_u64()
        .filter(|h| matches!(h, 2 | 3 | 5))
        .ok_or(BAD)? as usize;
    let bps = input["bps"]
        .as_f64()
        .filter(|x| (0.0..=100.).contains(x))
        .ok_or(BAD)?;
    execute(&db, area, &sessions, days, plan, holding, bps)
}

fn execute(
    db: &Connection,
    area: &str,
    dates: &[String],
    days: usize,
    plan: &Value,
    holding: usize,
    bps: f64,
) -> Check<Value> {
    let eligible = (21..dates.len())
        .find(|&i| count(db, &dates[i]).is_ok_and(|n| n > 0))
        .ok_or(ABSENT)?;
    let anchor = eligible.max(dates.len().saturating_sub(127));
    let first = anchor + (holding - (anchor - eligible) % holding) % holding;
    let rounds = dates.len().saturating_sub(first + 2) / holding;
    if rounds == 0 {
        return Err("Need a full signal window, next open and exit open with dated membership.");
    }
    let last = first + rounds * holding + 1;
    let parse = |s: &str| s.parse::<NaiveDate>().map_err(|_| GAP);
    for two in dates[first - 21..=last].windows(2) {
        let start = parse(&two[0])?;
        let end = parse(&two[1])?;
        if end.signed_duration_since(start).num_days() > 12
            || !year::session(area, start)
            || !year::session(area, end)
            || start
                .iter_days()
                .skip(1)
                .take_while(|d| *d < end)
                .any(|d| year::session(area, d))
        {
            return Err(GAP);
        }
    }
    let mut book = Book::new(&dates[first]);
    let mut outcomes = vec![];
    let mut min_size = usize::MAX;
    let mut max_size = 0;
    let mut trades = 0;
    let mut positive = 0;
    for i in (first..last - 1).step_by(holding) {
        let signal = &dates[i];
        let count = count(db, signal)?;
        if count == 0 {
            return Err(GAP);
        }
        min_size = min_size.min(count);
        max_size = max_size.max(count);
        let mut report = brief::replay_signal(db, area, signal, days)?;
        year::historical(db, &mut report, plan)?;
        let targets = basket(&report, plan)?;
        let start = book.cash;
        let mut blocked = None;
        let result = cycle(
            &mut book,
            &targets,
            &dates[i + 1..=i + holding + 1],
            bps / 10000.,
            |s, d| {
                market(db,s,d).inspect_err(|_|{
                    let code=s.rsplit_once('.').map(|x|x.0).unwrap_or_default();
                    let reason=db.query_row("SELECT CASE WHEN EXISTS(SELECT 1 FROM splits WHERE code=?1 AND date=?2) THEN 'Split during holding period' WHEN NOT EXISTS(SELECT 1 FROM bars WHERE code=?1 AND date=?2) THEN 'Missing bar' WHEN EXISTS(SELECT 1 FROM bars WHERE code=?1 AND date=?2 AND flag IS NOT NULL) THEN 'Flagged bar' ELSE 'Unverified open, close or dividend' END",params![code,d],|r|r.get::<_,String>(0)).unwrap_or_else(|_|"Unavailable bar".into());
                    blocked=Some(json!({"blocked":reason,"date":d,"symbol":s,"signal":signal}));
                })
            },
        );
        if let Some(reason) = blocked {
            return Ok(reason);
        }
        result?;
        let pnl = book.cash - start;
        if !targets.is_empty() {
            trades += 1;
            positive += usize::from(pnl > 0.);
        }
        outcomes.push(json!({"signal":signal,"entry":dates[i+1],"exit":dates[i+holding+1],"members":count,"aligned":report["coverage"],"picks":targets.len(),"pnl":pnl,"yearHigh":report["yearHigh"]}));
    }
    book.mark(&dates[last], book.cash)?;
    Ok(
        json!({"initial":CAPITAL,"final":book.cash,"fees":book.fees,"maxDrawdown":book.drawdown,
        "holding":holding,"bps":bps,"active":trades,"positive":positive,"minMembers":min_size,"maxMembers":max_size,
        "rounds":outcomes,"curve":book.curve,"ledger":book.ledger,"area":area}),
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn dated_membership_excludes_future_winners_and_halts_on_unpriced_exits() {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE sessions(date TEXT PRIMARY KEY);
         CREATE TABLE universe(month TEXT,code TEXT,rank INTEGER);
         CREATE TABLE sector(code TEXT,sector TEXT);
         CREATE TABLE bars(code TEXT,date TEXT,close REAL,volume INTEGER,open REAL,high REAL,low REAL,flag TEXT, PRIMARY KEY(code,date));
         CREATE TABLE splits(code TEXT,date TEXT,ratio REAL);
         CREATE TABLE dividends(code TEXT,date TEXT,amount REAL);").unwrap();
        let dates: Vec<_> = NaiveDate::from_ymd_opt(2026, 1, 2)
            .unwrap()
            .iter_days()
            .filter(|d| year::session("us", *d))
            .take(46)
            .map(|d| d.to_string())
            .collect();
        for (i, d) in dates.iter().enumerate() {
            db.execute("INSERT INTO sessions VALUES(?)", [d]).unwrap();
            for (name, step) in [("RISING", 0.15), ("LATER", 0.3)] {
                let px = 30. + i as f64 * step;
                db.execute(
                    "INSERT INTO bars VALUES(?1,?2,?3,1000000,?3-0.1,?3+0.3,?3-0.3,NULL)",
                    params![name, d, px],
                )
                .unwrap();
            }
        }
        db.execute_batch("INSERT INTO universe VALUES('2026-01','RISING',1),('2026-02','RISING',1),('2026-03','LATER',1)").unwrap();
        let plan = json!({"supported":true,"side":"long","count":1,"sort":"momentumPct","descending":true,"filters":[]});
        let run = || execute(&db, "us", &dates, 21, &plan, 5, 5.).unwrap();
        let original = run();
        assert_eq!(original["ledger"][0]["symbol"], "RISING.US", "{original}");
        assert_eq!(original["ledger"][0]["date"], dates[22]);
        assert_eq!(original["ledger"][1]["date"], dates[27]);
        db.execute("UPDATE bars SET close=high WHERE date=?", [&dates[23]])
            .unwrap();
        assert_eq!(original["ledger"][0], run()["ledger"][0]);
        db.execute("INSERT INTO splits VALUES('RISING',?,2)", [&dates[24]])
            .unwrap();
        let blocked = run();
        assert_eq!(blocked["date"], dates[24]);
        assert!(blocked.get("curve").is_none());
        db.execute("DELETE FROM splits", []).unwrap();
        db.execute(
            "DELETE FROM bars WHERE code='RISING' AND date=?",
            [&dates[27]],
        )
        .unwrap();
        let blocked = run();
        assert_eq!(blocked["blocked"], "Missing bar");
        assert_eq!(blocked["symbol"], "RISING.US");
        assert_eq!(blocked["date"], dates[27]);
        assert!(blocked.get("final").is_none());
        let mut gap = dates.clone();
        gap.remove(18);
        assert_eq!(execute(&db, "us", &gap, 21, &plan, 5, 5.), Err(GAP));
        db.execute("DELETE FROM universe", []).unwrap();
        assert_eq!(execute(&db, "us", &dates, 21, &plan, 5, 5.), Err(ABSENT));
    }

    // Independent oracle: QuantConnect.Common 2.5.18356 EquityFillModel with
    // MarketOnOpenOrder and SecurityPortfolioModel.ProcessFill, NY regular hours.
    // Synthetic fixture. Isolate execution by giving both engines the same quantities.
    #[test]
    fn quantconnect_open_fill_and_daily_equity_parity() {
        let opens = [20., 21., 18., 19., 26., 23., 22., 25., 24., 26., 30., 27.];
        let closes = [21., 19., 20., 20., 22., 25., 25., 26., 25., 28., 30., 31.];
        let expected = [
            100148.50, 99848.50, 99998.50, 99998.50, 100298.50, 100446.775, 100085.455, 99965.455,
            100085.455, 99725.455, 99485.455, 99843.835,
        ];
        let dates: Vec<_> = NaiveDate::from_ymd_opt(2026, 2, 24)
            .unwrap()
            .iter_days()
            .filter(|d| brief::trading("us", *d))
            .take(12)
            .map(|d| d.to_string())
            .collect();
        let mut b = Book::new("2026-02-23");
        for (offset, shares) in [(0, 150), (6, -120)] {
            let targets = [Holding {
                symbol: "CWF.US".into(),
                shares,
            }];
            let mut i = offset;
            cycle(
                &mut b,
                &targets,
                &dates[offset..offset + 6],
                0.0005,
                |_, _| {
                    let bar = Bar {
                        open: opens[i],
                        close: closes[i],
                        dividend: 0.,
                    };
                    i += 1;
                    Ok(bar)
                },
            )
            .unwrap();
            b.mark(&dates[offset + 5], b.cash).unwrap();
        }
        assert_eq!(b.curve.len(), 13);
        for (k, v) in expected.iter().enumerate() {
            assert!((b.curve[k + 1][1].as_f64().unwrap() - v).abs() < 1e-8);
        }
        let mut position = 0;
        for (k, (qty, cash, held)) in [
            (150, 96998.50, 150),
            (-150, 100446.775, 0),
            (-120, 103085.455, -120),
            (120, 99843.835, 0),
        ]
        .into_iter()
        .enumerate()
        {
            let fill = &b.ledger[k];
            assert_eq!(fill["quantity"], qty);
            assert!((fill["cash"].as_f64().unwrap() - cash).abs() < 1e-8);
            position += fill["quantity"].as_i64().unwrap();
            assert_eq!(position, held);
        }
        assert!((b.fees - 6.165).abs() < 1e-8);
    }

    #[test]
    fn ex_dates_credit_longs_debit_shorts_and_missing_marks_stop() {
        let dates = ["a", "b", "c"].map(String::from);
        for shares in [-10, 10] {
            let mut book = Book::new("prior");
            let basket = [Holding {
                symbol: "CWF.PA".into(),
                shares,
            }];
            cycle(&mut book, &basket, &dates, 0., |_, _| {
                Ok(Bar {
                    open: 10.,
                    close: 10.,
                    dividend: 0.5,
                })
            })
            .unwrap();
            assert_eq!(book.cash, CAPITAL + shares as f64);
            assert_eq!(
                cycle(&mut book, &basket, &dates, 0., |_, _| Err(MISSING)),
                Err(MISSING)
            );
        }
    }
}
