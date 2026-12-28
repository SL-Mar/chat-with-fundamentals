//! Confirmed swing points and headline dates for the visible instrument.
use crate::{
    accounts::{Bar, Check, day, symbol},
    news, swing, views,
};
use serde::Deserialize;
use serde_json::{Value, json};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Chart {
    symbol: String,
    bars: Vec<Bar>,
}

fn levels(rows: &[Bar]) -> Check<Value> {
    let rows = &rows[rows.len().saturating_sub(120)..];
    if rows.len() < 15 {
        return Ok(json!({"problem":"Need at least 15 daily bars."}));
    }
    let tape = swing::tape(rows)?;
    let Some(atr) = tape.atr14 else {
        return Ok(json!({"problem":"Missing daily highs or lows."}));
    };
    if tape.price_gap
        || rows
            .iter()
            .any(|b| !matches!((b.5,b.6),(Some(h),Some(l)) if h>=b.1 && b.1>=l && l>0.))
    {
        return Ok(json!({"problem":"Check gaps and daily ranges before using levels."}));
    }
    let tolerance = (0.35 * atr).max(0.002 * tape.close);
    let zone = |low: bool| -> Option<Value> {
        let price = |bar: &Bar| if low { bar.6.unwrap() } else { bar.5.unwrap() };
        let mut pivots = Vec::new();
        for (i, w) in rows.windows(5).enumerate() {
            let v = price(&w[2]);
            if w.iter()
                .enumerate()
                .all(|(j, b)| j == 2 || if low { price(b) > v } else { price(b) < v })
            {
                pivots.push((i + 2, v));
            }
        }
        let mut best = None;
        let mut distance = f64::INFINITY;
        for &(_, seed) in &pivots {
            let mut hits = vec![];
            let mut sum = 0.;
            for &(i, v) in &pivots {
                if (v - seed).abs() <= tolerance && hits.last().is_none_or(|last| i >= last + 5) {
                    hits.push(i);
                    sum += v;
                }
            }
            if hits.len() < 2 {
                continue;
            }
            let level = sum / hits.len() as f64;
            let gap = if low {
                tape.close - level
            } else {
                level - tape.close
            };
            if gap > 0. && gap < distance {
                distance = gap;
                let dates: Vec<_> = hits.into_iter().map(|i| &rows[i].0).collect();
                best = Some(json!({"price":level,"dates":dates}));
            }
        }
        best
    };
    Ok(json!({"n":rows.len(),"tolerance":tolerance,"support":zone(true),"resistance":zone(false)}))
}

pub fn context(req: Chart) -> Check<Value> {
    let Chart { symbol: t, bars } = req;
    if !symbol(&t)
        || bars.is_empty()
        || bars.len() > 252
        || bars.windows(2).any(|p| p[0].0 >= p[1].0)
        || bars.iter().any(|b| !day(&b.0) || b.1 <= 0.)
    {
        return Err("Check the daily history for this chart.");
    }
    let today = chrono::Utc::now().date_naive().to_string();
    let mut list = news::history(&t, &bars[0].0, &today);
    if let Ok(db) = views::db() {
        for source in ["news-history", "news"] {
            if let Some(record) = views::cached(&db, source, &t) {
                list.extend(record["value"].as_array().into_iter().flatten().cloned());
            }
        }
    }
    let events = news::timeline(list, &bars[0].0, &today);
    Ok(json!({"levels":levels(&bars)?,"events":events}))
}
#[cfg(test)]
mod tests {
    use super::*;
    fn bars() -> Vec<Bar> {
        (1..=25)
            .map(|i| {
                Bar(
                    format!("2025-01-{i:02}"),
                    100.,
                    100.,
                    None,
                    Some(100.),
                    Some(if i % 6 == 1 { 104. } else { 101. }),
                    Some(if i % 6 == 4 { 97. } else { 99. }),
                )
            })
            .collect()
    }
    #[test]
    fn only_repeated_confirmed_swings() {
        let mut b = bars();
        let r = levels(&b).unwrap();
        assert_eq!(r["support"]["price"], 97.);
        assert_eq!(r["resistance"]["price"], 104.);
        assert_eq!(r["resistance"]["dates"].as_array().unwrap().len(), 3);
        for row in &mut b[8..] {
            row.6 = Some(99.);
        }
        assert!(levels(&b).unwrap()["support"].is_null());
        b[19].5 = None;
        assert!(levels(&b).unwrap()["problem"].is_string());
    }
}
