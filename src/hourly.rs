//! Reproducible, walk-forward intraday experiment. No live quotes or orders.
//! A bar timestamp identifies its start. Inputs end at the prediction boundary.
//! Test labels belong entirely to the following hour of the same regular session.
use crate::{accounts::Check, brief};
use chrono::{DateTime, Datelike, Days, NaiveDate, Timelike, Utc, Weekday};
use chrono_tz::America::New_York;
use rand::{Rng, SeedableRng, rngs::StdRng};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::Path;

const BAD: &str = "Expected SPY.US five-minute bars in EODHD JSON format. Check timestamps, duplicates, volume and prices.";
const IO: &str = "Unable to read or save the private SPY study.";
const MIN: usize = 60;
const WINDOW: usize = 120;
const WIDTH: usize = 7;
const LABELS: [&str; 5] = ["10:30", "11:30", "12:30", "13:30", "14:30"];
const CLOSED_2025: &str = "2025-01-01 2025-01-09 2025-01-20 2025-02-17 2025-04-18 2025-05-26 2025-06-19 2025-07-04 2025-09-01 2025-11-27 2025-12-25";
const SHORT: &str = "2025-07-03 2025-11-28 2025-12-24 2026-11-27 2026-12-24 2027-11-26";

#[derive(Deserialize, Serialize, Clone, Copy)]
struct Bar {
    timestamp: i64,
    open: f64,
    high: f64,
    low: f64,
    close: f64,
    volume: f64,
}
impl Bar {
    fn valid(self) -> bool {
        self.low > 0.
            && self.low <= self.open.min(self.close)
            && self.high >= self.open.max(self.close)
            && self.high < 1e8
            && self.volume > 0.
            && self.volume < 1e15
    }
}
type Hours = BTreeMap<NaiveDate, [Option<Bar>; 72]>;
#[derive(Clone, Copy)]
struct Observation {
    date: NaiveDate,
    slot: usize,
    x: [f64; WIDTH],
    y: f64,
    start: f64,
}
fn session(d: NaiveDate) -> bool {
    if d.year() == 2025 {
        !matches!(d.weekday(), Weekday::Sat | Weekday::Sun) && !CLOSED_2025.contains(&d.to_string())
    } else {
        brief::trading("us", d)
    }
}
fn parse(raw: &[Bar], today: NaiveDate) -> Check<Hours> {
    if raw.len() > 120_000 || raw.is_empty() {
        return Err(BAD);
    }
    let mut days = Hours::new();
    for b in raw {
        let t = DateTime::<Utc>::from_timestamp(b.timestamp, 0)
            .ok_or(BAD)?
            .with_timezone(&New_York);
        let date = t.date_naive();
        let m = t.hour() * 60 + t.minute();
        if date >= today
            || !session(date)
            || !(570..930).contains(&m)
            || (m >= 780 && SHORT.contains(&date.to_string()))
        {
            continue;
        }
        if b.timestamp % 300 != 0 || !b.valid() {
            return Err(BAD);
        }
        let cell = &mut days.entry(date).or_insert([None; 72])[(m as usize - 570) / 5];
        if cell.replace(*b).is_some() {
            return Err(BAD);
        }
    }
    Ok(days)
}

fn observation(date: NaiveDate, slot: usize, bars: &[Option<Bar>]) -> Option<Observation> {
    let hour = bars[slot * 12..(slot + 1) * 12]
        .iter()
        .copied()
        .collect::<Option<Vec<_>>>()?;
    let future = bars[(slot + 1) * 12..(slot + 2) * 12]
        .iter()
        .copied()
        .collect::<Option<Vec<_>>>()?;
    let start = hour[11].close;
    let ret = |a: f64, b: f64| 10_000. * (b / a - 1.);
    let high = hour.iter().map(|b| b.high).reduce(f64::max)?;
    let low = hour.iter().map(|b| b.low).reduce(f64::min)?;
    let range = ret(low, high);
    let pos = if high > low {
        (start - low) / (high - low)
    } else {
        0.5
    };
    let variation = hour.iter().map(|b| ret(b.open, b.close).abs()).sum::<f64>() / 12.;
    let flow = hour[9..].iter().map(|b| b.volume).sum::<f64>()
        / hour.iter().map(|b| b.volume).sum::<f64>();
    let x = [
        ret(hour[11].open, start),
        ret(hour[9].open, start),
        ret(hour[0].open, start),
        range,
        pos,
        variation,
        flow,
    ];
    let y = ret(start, future[11].close);
    if x.iter().any(|v| !v.is_finite()) || !y.is_finite() {
        return None;
    }
    Some(Observation {
        date,
        slot,
        x,
        y,
        start,
    })
}

struct Ridge {
    mean: [f64; WIDTH],
    std: [f64; WIDTH],
    coeff: [f64; WIDTH],
    intercept: f64,
}
impl Ridge {
    // One fit per day. All samples, including the scaler, precede the test date.
    fn fit(rows: &[Observation]) -> Self {
        let n = rows.len() as f64;
        let intercept = rows.iter().map(|r| r.y).sum::<f64>() / n;
        let mean = std::array::from_fn(|j| rows.iter().map(|r| r.x[j]).sum::<f64>() / n);
        let std = std::array::from_fn(|j| {
            (rows.iter().map(|r| (r.x[j] - mean[j]).powi(2)).sum::<f64>() / n)
                .sqrt()
                .max(1e-8)
        });
        let mut a = [[0.; WIDTH]; WIDTH];
        let mut b = [0.; WIDTH];
        for r in rows {
            let z: [f64; WIDTH] = std::array::from_fn(|j| (r.x[j] - mean[j]) / std[j]);
            for (i, row) in a.iter_mut().enumerate() {
                b[i] += z[i] * (r.y - intercept);
                for (j, cell) in row.iter_mut().enumerate() {
                    *cell += z[i] * z[j];
                }
            }
        }
        // Positive ridge penalty keeps every pivot positive even on flat bars.
        for (i, row) in a.iter_mut().enumerate() {
            row[i] += 0.1 * n;
        }
        for k in 0..WIDTH {
            let pivot = a[k];
            for i in k + 1..WIDTH {
                let ratio = a[i][k] / pivot[k];
                for (v, w) in a[i].iter_mut().zip(pivot) {
                    *v -= ratio * w
                }
                b[i] -= ratio * b[k];
            }
        }
        let mut coeff = [0.; WIDTH];
        for j in (0..WIDTH).rev() {
            let v = a[j].iter().zip(coeff).map(|(x, y)| x * y).sum::<f64>();
            coeff[j] = (b[j] - v) / a[j][j];
        }
        Self {
            mean,
            std,
            coeff,
            intercept,
        }
    }
    fn predict(&self, r: &Observation) -> f64 {
        self.intercept
            + (0..WIDTH)
                .map(|j| (r.x[j] - self.mean[j]) / self.std[j] * self.coeff[j])
                .sum::<f64>()
    }
}

#[derive(Default)]
struct Score {
    n: usize,
    model: f64,
    zero: f64,
    drift: f64,
    continuation: f64,
    wins: usize,
}
impl Score {
    fn add(&mut self, r: &Observation, estimate: f64, drift: f64) {
        self.n += 1;
        self.model += (estimate - r.y).abs();
        self.zero += r.y.abs();
        self.drift += (drift - r.y).abs();
        self.continuation += (r.x[2] - r.y).abs();
        self.wins += usize::from((estimate - r.y).abs() < r.y.abs());
    }
    fn stats(&self) -> Value {
        if self.n == 0 {
            return Value::Null;
        }
        let n = self.n as f64;
        json!({"n":self.n,"mae":self.model/n,"unchanged":self.zero/n,"drift":self.drift/n,
          "momentum":self.continuation/n,"improvement":(self.zero-self.model)/n,"closer":self.wins as f64/n})
    }
}
fn run(raw: &[Bar], today: NaiveDate) -> Check<Value> {
    let days = parse(raw, today)?;
    let mut training = std::collections::VecDeque::new();
    let mut metrics = Score::default();
    let mut slots: [Score; 5] = Default::default();
    let mut recent = vec![];
    let mut daily = vec![];
    let mut skipped = 0;
    let mut windows = 0;
    for (date, bars) in &days {
        let count = if SHORT.contains(&date.to_string()) {
            2
        } else {
            5
        };
        let samples = (0..count)
            .filter_map(|s| observation(*date, s, bars))
            .collect::<Vec<_>>();
        skipped += count - samples.len();
        if samples.is_empty() {
            continue;
        }
        windows += 1;
        if training.len() >= MIN {
            let past: Vec<Observation> = training.iter().flatten().copied().collect();
            let fit = Ridge::fit(&past);
            let mut score = Score::default();
            for r in &samples {
                let estimate = fit.predict(r);
                if !estimate.is_finite() {
                    return Err(BAD);
                }
                metrics.add(r, estimate, fit.intercept);
                slots[r.slot].add(r, estimate, fit.intercept);
                score.add(r, estimate, fit.intercept);
                recent.push(json!({"date":r.date.to_string(),"time":LABELS[r.slot],"spot":r.start,
                   "prediction":estimate,"actual":r.y,"trainedThrough":past.last().unwrap().date.to_string()}));
            }
            daily.push(json!({"date":date.to_string(),"stats":score.stats()}));
        }
        training.push_back(samples);
        if training.len() > WINDOW {
            training.pop_front();
        }
    }
    if daily.is_empty() {
        return Err(
            "Use at least 61 regular SPY trading days with complete five-minute windows. This replay covers 2025 to 2027.",
        );
    }
    let start = days.keys().next().unwrap();
    let end = days.keys().next_back().unwrap();
    let expected = (0..=(*end - *start).num_days())
        .filter(|&n| session(*start + Days::new(n as u64)))
        .count();
    let by_hour = slots
        .iter()
        .zip(LABELS)
        .map(|(s, label)| json!({"time":label,"stats":s.stats()}))
        .collect::<Vec<_>>();
    Ok(
        json!({"start":start.to_string(),"end":end.to_string(),"trainingDays":MIN,"sessions":windows,
        "maxDays":WINDOW,"missingDays":expected.saturating_sub(windows),"skipped":skipped,
        "scores":metrics.stats(),"byHour":by_hour,"recent":recent.iter().rev().take(15).collect::<Vec<_>>(),
        "days":daily}),
    )
}

fn fixture(today: NaiveDate) -> Vec<Bar> {
    use chrono::TimeZone;
    let mut rng = StdRng::seed_from_u64(72);
    let mut prices = vec![];
    let mut last: f64 = 100.;
    for i in (1..=240).rev() {
        let d = today - Days::new(i);
        if !session(d) {
            continue;
        }
        let t = New_York
            .from_local_datetime(&d.and_hms_opt(9, 30, 0).unwrap())
            .single()
            .unwrap()
            .timestamp();
        for j in 0..if SHORT.contains(&d.to_string()) {
            42
        } else {
            78
        } {
            let close = last * (1. + rng.gen_range(-0.0015..0.0015));
            prices.push(Bar {
                timestamp: t + j * 300,
                open: last,
                high: last.max(close) + 0.01,
                low: last.min(close) - 0.01,
                close,
                volume: rng.gen_range(10_000..90_000) as f64,
            });
            last = close;
        }
    }
    prices
}

fn private_dir() -> std::path::PathBuf {
    brief::root().join("studies")
}
fn snapshot(path: &Path, raw: &[Bar]) -> Check<()> {
    let mut builder = fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        builder.mode(0o700);
    }
    builder.recursive(true).create(path).map_err(|_| IO)?;
    if !path.symlink_metadata().map_err(|_| IO)?.is_dir() {
        return Err(IO);
    }
    let mut opts = fs::OpenOptions::new();
    opts.create_new(true).write(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        opts.mode(0o600);
    }
    let bytes = serde_json::to_vec(raw).map_err(|_| BAD)?;
    let temp = path.join(format!(".spy-{}.tmp", rand::random::<u64>()));
    let mut file = opts.open(&temp).map_err(|_| IO)?;
    file.write_all(&bytes)
        .and_then(|_| file.sync_all())
        .map_err(|_| IO)?;
    fs::rename(temp, path.join("spy-5m.json")).map_err(|_| IO)
}
pub fn study(mode: &str, input: Value) -> Check<Value> {
    let now = Utc::now().with_timezone(&New_York).date_naive();
    let path = private_dir();
    let mut raw: Vec<Bar> = match mode {
        "sample" => fixture(NaiveDate::from_ymd_opt(2026, 12, 25).unwrap()),
        "saved" | "bars" => {
            let file = path.join("spy-5m.json");
            if !file.try_exists().map_err(|_| IO)? {
                return Ok(json!({"empty":true}));
            }
            let meta = file.symlink_metadata().map_err(|_| IO)?;
            if !meta.is_file() || meta.len() > 24_000_000 {
                return Err(IO);
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                if meta.permissions().mode() & 0o077 != 0 {
                    return Err(IO);
                }
            }
            serde_json::from_slice(&fs::read(file).map_err(|_| IO)?).map_err(|_| BAD)?
        }
        "download" | "file" => serde_json::from_value(input).map_err(|_| BAD)?,
        _ => return Err(BAD),
    };
    if mode == "bars" {
        raw.sort_by_key(|b| b.timestamp);
        let bars: Vec<_> = raw
            .iter()
            .filter(|b| b.valid())
            .rev()
            .take(2400)
            .map(|b| json!([b.timestamp, b.close, b.volume, null, b.open, b.high, b.low]))
            .collect();
        return Ok(json!(bars));
    }
    let mut result = run(
        &raw,
        if mode == "sample" {
            NaiveDate::from_ymd_opt(2026, 12, 25).unwrap()
        } else {
            now
        },
    )?;
    if mode == "download" {
        snapshot(&path, &raw)?;
    }
    result["mode"] = json!(mode);
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn cutoff() -> NaiveDate {
        NaiveDate::from_ymd_opt(2026, 12, 25).unwrap()
    }
    #[test]
    fn sample_is_repeatable_and_keeps_days_apart() {
        let bars = fixture(cutoff());
        let r = run(&bars, cutoff()).unwrap();
        assert_eq!(r, run(&bars, cutoff()).unwrap());
        assert_eq!(r["missingDays"], 0);
        assert!(r["scores"]["n"].as_u64().unwrap() > 400);
        for case in r["recent"].as_array().unwrap() {
            assert!(case["trainedThrough"].as_str() < case["date"].as_str());
        }
        let mut reversed = bars;
        reversed.reverse();
        assert_eq!(run(&reversed, cutoff()).unwrap(), r);
        assert_eq!(r["recent"][0]["time"], "11:30");
    }
    #[test]
    fn a_future_move_can_change_the_label_but_not_its_forecast() {
        let mut raw = fixture(cutoff());
        let first = run(&raw, cutoff()).unwrap();
        // Final session is a half day. Change only the 12:25 bar.
        let n = raw.len();
        let b = &mut raw[n - 7];
        b.close *= 1.005;
        b.high = b.high.max(b.close);
        let other = run(&raw, cutoff()).unwrap();
        assert_ne!(first["recent"][0]["actual"], other["recent"][0]["actual"]);
        assert_eq!(
            first["recent"][0]["prediction"],
            other["recent"][0]["prediction"]
        );
        assert_eq!(first["recent"][1], other["recent"][1]);
    }
    #[test]
    fn reject_bad_data_and_skip_only_incomplete_windows() {
        let mut raw = fixture(cutoff());
        assert!(run(&raw[..500], cutoff()).is_err());
        let n = raw.len();
        raw.remove(n - 7);
        assert_eq!(run(&raw, cutoff()).unwrap()["skipped"], 1);
        raw.push(raw[0]);
        assert!(parse(&raw, cutoff()).is_err());
        raw.pop();
        raw[0].timestamp += 1;
        assert!(parse(&raw, cutoff()).is_err());
        raw[0].timestamp -= 1;
        raw[0].low = raw[0].high + 10.;
        assert!(parse(&raw, cutoff()).is_err());
    }
    #[test]
    fn flat_prices_keep_zero_error_and_have_no_wins() {
        let mut raw = fixture(cutoff());
        for b in &mut raw {
            b.open = 100.;
            b.low = 100.;
            b.high = 100.;
            b.close = 100.;
        }
        let result = run(&raw, cutoff()).unwrap();
        assert_eq!(result["scores"]["mae"], 0.);
        assert_eq!(result["scores"]["closer"], 0.);
    }
    #[test]
    fn private_snapshot_stores_bars_only() {
        let tmp = tempfile::tempdir().unwrap();
        let path = tmp.path().join("study");
        let raw = fixture(cutoff());
        snapshot(&path, &raw[..20]).unwrap();
        let file = path.join("spy-5m.json");
        let saved: Vec<Bar> = serde_json::from_slice(&fs::read(&file).unwrap()).unwrap();
        assert_eq!(saved.len(), 20);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(file.metadata().unwrap().permissions().mode() & 0o077, 0);
        }
    }
}
