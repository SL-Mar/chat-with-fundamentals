use crate::accounts::{Bar, Check, day, symbol};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
use std::time::Instant;

#[derive(Clone, Deserialize, Serialize)]
pub struct Rules {
    pub longs: usize,
    pub shorts: usize,
    pub days: usize,
    pub horizon: usize,
    pub price: f64,
    pub liquidity: f64,
    pub capital: f64,
    pub weight: f64,
    pub sector: usize,
    pub limit: usize,
}
impl Default for Rules {
    fn default() -> Self {
        Self {
            longs: 5,
            shorts: 5,
            days: 21,
            horizon: 5,
            price: 5.,
            liquidity: 5_000_000.,
            capital: 100_000.,
            weight: 3.,
            sector: 2,
            limit: 30,
        }
    }
}
#[derive(Clone, Deserialize)]
pub struct Stock {
    pub symbol: String,
    #[serde(default)]
    pub sector: String,
    pub bars: Vec<Bar>,
}
#[derive(Clone, Deserialize, Serialize, Debug)]
pub struct Pick {
    pub symbol: String,
    pub price: f64,
    pub momentum: f64,
    pub week: f64,
    pub turnover: f64,
    pub shares: u64,
    pub sector: String,
}
#[derive(Serialize, Debug)]
pub struct Basket {
    pub side: String,
    pub picks: Vec<Pick>,
    pub exposure: f64,
    pub flags: Vec<String>,
    pub sized: bool,
}
#[derive(Deserialize, Clone)]
pub struct Entry {
    pub side: String,
    pub at: String,
    pub horizon: usize,
    pub picks: Vec<Pick>,
}
#[derive(Serialize, Debug)]
pub struct Outcome {
    pub status: &'static str,
    pub date: Option<String>,
    pub pnl: Option<f64>,
    pub performance: Option<f64>,
}
#[derive(Deserialize, Clone)]
pub struct Query {
    pub stocks: Vec<Stock>,
    pub rules: Rules,
    pub at: String,
    pub benchmark: String,
    #[serde(default)]
    pub journal: Vec<Entry>,
}
#[derive(Serialize, Debug)]
pub struct ResultSet {
    pub at: String,
    pub cutoff: Option<String>,
    pub members: Vec<String>,
    pub dates: Vec<String>,
    pub reasons: BTreeMap<String, String>,
    pub trend: Option<(f64, f64)>,
    pub baskets: Vec<Basket>,
    pub outcomes: Vec<Outcome>,
    pub micros: u128,
}
pub(crate) fn median(mut v: Vec<f64>) -> f64 {
    v.sort_unstable_by(f64::total_cmp);
    (v[(v.len() - 1) / 2] + v[v.len() / 2]) * 0.5
}
fn turnover(b: &Bar) -> f64 {
    b.1 * b.2
}
fn window<'a>(s: &'a Stock, d: &[&str], n: usize) -> Option<&'a [Bar]> {
    if d.len() < n {
        return None;
    }
    let end = s.bars.partition_point(|b| b.0.as_str() <= d[d.len() - 1]);
    let slice = s.bars.get(end.checked_sub(n)?..end)?;
    slice
        .iter()
        .zip(&d[d.len() - n..])
        .all(|(b, date)| b.0 == *date && b.2 > 0.)
        .then_some(slice)
}
fn change(b: &[Bar], n: usize) -> f64 {
    b[b.len() - 1].mark() / b[b.len() - 1 - n].mark() - 1.
}
fn eligible(s: &Stock, prior: &[&str], r: &Rules) -> Check<f64> {
    if prior.len() < 126 {
        return Err("Requires 126 sessions before this month");
    }
    let start = prior[prior.len() - 126];
    let end = prior[prior.len() - 1];
    let rows: Vec<_> = s
        .bars
        .iter()
        .filter(|b| b.0.as_str() >= start && b.0.as_str() <= end && b.2 > 0.)
        .collect();
    if rows.len() < 100 || rows.last().unwrap().0 != end {
        return Err("Incomplete monthly history");
    }
    if rows.last().unwrap().1 < r.price {
        return Err("Price below monthly floor");
    }
    let m = median(rows.iter().rev().take(63).map(|b| turnover(b)).collect());
    if m < r.liquidity {
        return Err("Insufficient monthly liquidity");
    }
    Ok(m)
}
pub(crate) const MIN_VOLUME: f64 = 50_000.;
pub(crate) const MIN_CHANGE: f64 = 0.00005;
pub(crate) const MAX_MOVE: f64 = 0.40;
pub(crate) fn ranked(s: &Stock, d: &[&str], r: &Rules) -> Check<Pick> {
    let rows = window(s, d, (r.days + 1).max(20)).ok_or("Missing sessions or zero volume")?;
    let b = rows.last().unwrap();
    if b.1 < r.price {
        return Err("Price below minimum");
    }
    if rows
        .windows(2)
        .any(|p| (p[1].mark() / p[0].mark() - 1.).abs() > MAX_MOVE)
    {
        return Err("Check extreme move");
    }
    let w = &rows[rows.len() - 20..];
    let liquid = median(w.iter().map(turnover).collect());
    if median(w.iter().map(|b| b.2).collect()) < MIN_VOLUME {
        return Err("Median volume below 50,000");
    }
    if liquid < r.liquidity || turnover(b) < r.liquidity * 0.2 {
        return Err("Insufficient recent liquidity");
    }
    let mean = w.iter().map(|b| b.2).sum::<f64>() / 20.;
    let momentum = change(rows, r.days);
    if momentum.abs() <= MIN_CHANGE {
        return Err("Neutral momentum");
    }
    Ok(Pick {
        symbol: s.symbol.clone(),
        price: b.1,
        momentum,
        week: change(rows, 5),
        turnover: liquid,
        shares: (0.001 * mean.min(b.2)).floor() as u64,
        sector: s.sector.clone(),
    })
}
pub(crate) fn basket(pool: &[Pick], r: &Rules, trend: Option<(f64, f64)>, long: bool) -> Basket {
    traced_basket(pool, r, trend, long, |_, _, _| {})
}
pub(crate) fn traced_basket(
    pool: &[Pick],
    r: &Rules,
    trend: Option<(f64, f64)>,
    long: bool,
    mut record: impl FnMut(&Pick, usize, &str),
) -> Basket {
    let n = if long { r.longs } else { r.shorts };
    let per = r.capital * (r.weight / 100.).min(0.15 / n as f64);
    let mut rows: Vec<_> = pool
        .iter()
        .filter(|p| (p.momentum > 0.) == long)
        .cloned()
        .collect();
    rows.sort_by(|x, y| {
        (if long {
            y.momentum.total_cmp(&x.momentum)
        } else {
            (x.week >= 0.)
                .cmp(&(y.week >= 0.))
                .then(x.momentum.total_cmp(&y.momentum))
        })
        .then(x.symbol.cmp(&y.symbol))
    });
    let mut picks = Vec::new();
    let mut sectors = BTreeMap::new();
    for (index, mut p) in rows.into_iter().enumerate() {
        if picks.len() >= n {
            record(&p, index + 1, "Below selection cutoff");
            continue;
        }
        if p.shares == 0 || p.price > per {
            record(&p, index + 1, "Volume or exposure cap below one share");
            continue;
        }
        if !p.sector.is_empty() {
            let count = sectors.entry(p.sector.to_lowercase()).or_insert(0);
            if *count >= r.sector {
                record(&p, index + 1, "Sector cap reached");
                continue;
            }
            *count += 1;
        }
        p.shares = p.shares.min((per / p.price).floor() as u64);
        record(&p, index + 1, "Selected");
        picks.push(p);
    }
    let exposure = picks.iter().map(|p| p.shares as f64 * p.price).sum::<f64>();
    let mut flags = Vec::new();
    if picks.len() != n {
        flags.push(format!("{} of {n} stocks", picks.len()))
    }
    if picks.iter().any(|p| p.shares == 0) || exposure > 0.15 * r.capital + 1e-6 {
        flags.push("Size too small or allocation cap exceeded".to_owned())
    }
    if !long && picks.iter().any(|p| p.week >= 0.) {
        flags.push("Five-session rebound".into())
    }
    let sized = flags.is_empty();
    if picks.iter().any(|p| p.sector.is_empty()) {
        flags.push("Missing sector data".into())
    }
    let dir = if long { 1. } else { -1. };
    match trend {
        None => flags.push("Missing benchmark".into()),
        Some((d, w)) if d * dir <= 0. || w * dir <= 0. => {
            flags.push("Market trend opposes setup".into())
        }
        _ => (),
    }
    flags.push(
        if long {
            "Check news and events"
        } else {
            "Check news, borrow and margin"
        }
        .into(),
    );
    Basket {
        side: if long { "long" } else { "short" }.into(),
        picks,
        exposure,
        flags,
        sized,
    }
}
fn pending(msg: &'static str) -> Outcome {
    Outcome {
        status: msg,
        date: None,
        pnl: None,
        performance: None,
    }
}
fn evaluate(e: &Entry, stocks: &[Stock], d: &[&str]) -> Outcome {
    let i = d.partition_point(|day| *day < e.at.as_str());
    if i >= d.len() {
        return pending("Upcoming");
    }
    if d[i] != e.at
        || !(1..=60).contains(&e.horizon)
        || !(1..=5).contains(&e.picks.len())
        || !matches!(e.side.as_str(), "long" | "short")
    {
        return pending("Check price history");
    }
    let k = e.horizon.min(d.len() - i - 1);
    let sign = if e.side == "long" { 1. } else { -1. };
    let mut pnl = 0.;
    let mut ret = 0.;
    for p in &e.picks {
        let Some(s) = stocks.iter().find(|s| s.symbol == p.symbol) else {
            return pending("Stock missing");
        };
        let Some(rows) = window(s, &d[i..=i + k], k + 1) else {
            return pending("Missing prices");
        };
        if p.price != rows[0].1
            || rows
                .windows(2)
                .any(|pair| (pair[1].1 / pair[0].1 - 1.).abs() > MAX_MOVE)
        {
            return pending("Revision or corporate action");
        }
        let delta = sign * (rows[k].1 - p.price);
        pnl += delta * p.shares as f64;
        ret += delta / p.price;
    }
    Outcome {
        date: Some(d[i + k].to_owned()),
        status: if k == e.horizon {
            "Closed"
        } else {
            "In progress"
        },
        pnl: Some(pnl),
        performance: Some(ret / e.picks.len() as f64),
    }
}
pub fn screen(q: &Query) -> Check<ResultSet> {
    let timer = Instant::now();
    let r = &q.rules;
    if r.longs > 5
        || r.shorts > 5
        || r.shorts + r.longs == 0
        || !(5..=126).contains(&r.days)
        || !(1..=60).contains(&r.horizon)
        || !(0.1..=10.).contains(&r.weight)
        || !(1.0..=1e9).contains(&r.capital)
        || !(0.0..=1e12).contains(&r.liquidity)
        || !(0.0..=1e7).contains(&r.price)
        || !(1..=5).contains(&r.sector)
        || !(1..=50).contains(&r.limit)
    {
        return Err("Invalid strategy parameters.");
    }
    if !symbol(&q.benchmark) || q.stocks.is_empty() || q.stocks.len() > 51 || q.journal.len() > 500
    {
        return Err("Invalid selection or history.");
    }
    let mut seen = BTreeSet::new();
    let mut cal = BTreeSet::new();
    let suffix = q.benchmark.rsplit_once('.').unwrap().1;
    for s in &q.stocks {
        if !symbol(&s.symbol)
            || !s.symbol.ends_with(&format!(".{suffix}"))
            || !seen.insert(&s.symbol)
            || s.bars.len() > 1200
            || s.sector.len() > 160
        {
            return Err("Use distinct symbols from one market.");
        }
        let mut last = "";
        for b in &s.bars {
            if b.0.as_str() <= last
                || !day(&b.0)
                || !(1e-9..1e12).contains(&b.1)
                || !(1e-9..1e12).contains(&b.mark())
                || !(0.0..1e14).contains(&b.2)
                || b.3.is_some() != s.bars[0].3.is_some()
            {
                return Err("Invalid prices or calendar.");
            }
            last = &b.0;
            cal.insert(last);
        }
    }
    let dates: Vec<_> = cal.into_iter().collect();
    let idx = if q.at.is_empty() {
        dates.len()
    } else {
        dates.partition_point(|d| *d <= q.at.as_str())
    };
    if idx == 0 {
        return Err("Load prices for this market.");
    }
    let d = &dates[..idx];
    let at = d[idx - 1];
    let prior = &d[..d.partition_point(|x| x[..7] < at[..7])];
    let mut reasons = BTreeMap::new();
    let mut pool = vec![];
    let mut trend = None;
    for s in &q.stocks {
        if s.symbol == q.benchmark {
            trend = window(s, d, 6).map(|w| (change(w, 1), change(w, 5)));
            continue;
        }
        match eligible(s, prior, r) {
            Ok(m) => pool.push((m, s)),
            Err(msg) => {
                reasons.insert(s.symbol.clone(), msg.to_string());
            }
        }
    }
    pool.sort_by(|a, b| b.0.total_cmp(&a.0).then(a.1.symbol.cmp(&b.1.symbol)));
    let mut ranked_names = vec![];
    let mut members = vec![];
    for (i, (_, s)) in pool.into_iter().enumerate() {
        if i >= r.limit {
            reasons.insert(s.symbol.clone(), "Outside rank limit".into());
            continue;
        }
        members.push(s.symbol.clone());
        match ranked(s, d, r) {
            Ok(p) => ranked_names.push(p),
            Err(msg) => {
                reasons.insert(s.symbol.clone(), msg.to_string());
            }
        }
    }
    let mut baskets = vec![];
    if r.longs > 0 {
        baskets.push(basket(&ranked_names, r, trend, true));
    }
    if r.shorts > 0 {
        baskets.push(basket(&ranked_names, r, trend, false));
    }
    let outcomes = q
        .journal
        .iter()
        .map(|e| evaluate(e, &q.stocks, d))
        .collect();
    Ok(ResultSet {
        at: at.into(),
        cutoff: prior.last().map(|s| s.to_string()),
        dates: dates.iter().map(|s| s.to_string()).collect(),
        members,
        trend,
        reasons,
        baskets,
        outcomes,
        micros: timer.elapsed().as_micros(),
    })
}
