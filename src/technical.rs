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

#[derive(Clone, Copy)]
struct Pivot {
    index: usize,
    price: f64,
    radius: usize,
    low: bool,
}

/// Grade the evidence for a price independently from its distance to today's close.
fn grade(touches: usize, radius: usize, span: usize) -> &'static str {
    if span >= 20
        && (touches >= 4 || (touches >= 3 && radius >= 5) || (touches >= 2 && radius >= 10))
    {
        "Major"
    } else if touches >= 2 || radius >= 5 {
        "Intermediate"
    } else {
        "Minor"
    }
}

pub(crate) fn levels(rows: &[Bar]) -> Check<Value> {
    let rows = &rows[rows.len().saturating_sub(252)..];
    if rows.is_empty() {
        return Ok(json!({"problem":"No prices available."}));
    }
    let start = rows
        .windows(2)
        .rposition(|p| (p[1].1 / p[0].1 - 1.).abs() > 0.40)
        .map_or(0, |i| i + 1);
    let rows = &rows[start..];
    if rows.len() < 5 {
        return Ok(json!({"problem":"Need five valid bars after the last price gap."}));
    }
    let close_only = rows.iter().all(|b| b.5.is_none() && b.6.is_none());
    if !close_only
        && rows
            .iter()
            .any(|b| !matches!((b.5,b.6),(Some(h),Some(l)) if h>=b.1&&b.1>=l&&l>0.))
    {
        return Ok(
            json!({"problem":"Missing or invalid high and low data. Check the price history."}),
        );
    }
    let tape = swing::tape(rows)?;
    let close = tape.close;
    let recent = &rows[rows.len().saturating_sub(15)..];
    let volatility = tape.atr14.unwrap_or_else(|| {
        recent
            .windows(2)
            .map(|p| {
                let b = &p[1];
                b.5.unwrap_or(b.1).max(p[0].1) - b.6.unwrap_or(b.1).min(p[0].1)
            })
            .sum::<f64>()
            / (recent.len() - 1) as f64
    });
    let tolerance = (0.30 * volatility).max(0.002 * close);
    let mut points = vec![];
    for low in [true, false] {
        let at = |i: usize| {
            if low {
                rows[i].6.unwrap_or(rows[i].1)
            } else {
                rows[i].5.unwrap_or(rows[i].1)
            }
        };
        for i in 2..rows.len() - 2 {
            let price = at(i);
            // Allow identical wick prices, using the last bar of a plateau.
            let beats = |v: f64| if low { price < v } else { price > v };
            let radius = [10, 5, 2].into_iter().find(|&r| {
                i >= r
                    && i + r < rows.len()
                    && (i - r..i).all(|j| at(j) == price || beats(at(j)))
                    && (i - r..i).any(|j| beats(at(j)))
                    && (i + 1..=i + r).all(|j| beats(at(j)))
            });
            if let Some(radius) = radius {
                points.push(Pivot {
                    index: i,
                    price,
                    radius,
                    low,
                })
            }
        }
    }
    // One pivot belongs to one cluster. The strongest, most recent pivot
    // anchors each cluster, preventing long chains of adjacent prices.
    points.sort_by_key(|p| (p.radius, p.index));
    let mut found = vec![];
    while let Some(seed) = points.pop() {
        let mut group = vec![seed];
        points.retain(|p| {
            if (p.price - seed.price).abs() <= tolerance {
                group.push(*p);
                false
            } else {
                true
            }
        });
        let mut hits: Vec<Pivot> = vec![];
        for p in group {
            if hits.iter().all(|h| h.index.abs_diff(p.index) >= 5) {
                hits.push(p);
            }
        }
        hits.sort_by_key(|p| p.index);
        let price = hits.iter().map(|p| p.price).sum::<f64>() / hits.len() as f64;
        if (price - close).abs() < close * 1e-10 {
            continue;
        }
        let support = price < close;
        let span = hits.last().unwrap().index - hits[0].index;
        let dates: Vec<_> = hits.iter().map(|p| &rows[p.index].0).collect();
        let kind = if support { "support" } else { "resistance" };
        let strength = grade(hits.len(), seed.radius, span);
        let flipped = hits.iter().all(|p| p.low != support);
        found.push(
            json!({"kind":kind,"price":price,"strength":strength,"dates":dates,"span":span,
            "radius":seed.radius,"flipped":flipped}),
        );
    }
    found.sort_by(|a, b| {
        let gap = |v: &Value| (v["price"].as_f64().unwrap() - close).abs();
        gap(a).total_cmp(&gap(b))
    });
    let nearest = |kind: &str| found.iter().find(|v| v["kind"] == kind);
    Ok(
        json!({"support":nearest("support"),"resistance":nearest("resistance"),"levels":found,
        "n":rows.len(),"tolerance":tolerance,"closeOnly":close_only,"trimmed":start>0}),
    )
}

pub fn study(bars: Vec<Bar>) -> Check<Value> {
    if bars.is_empty()
        || bars.len() > 252
        || bars.windows(2).any(|p| p[0].0 >= p[1].0)
        || bars.iter().any(|b| {
            b.1 <= 0.
                || !(day(&b.0)
                    || (b.0.len() == 20 && chrono::DateTime::parse_from_rfc3339(&b.0).is_ok()))
        })
    {
        return Err("Invalid time series for support and resistance.");
    }
    levels(&bars)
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
    fn strength_requires_independent_pivots() {
        assert_eq!(grade(1, 2, 0), "Minor");
        assert_eq!(grade(1, 10, 0), "Intermediate");
        assert_eq!(grade(2, 2, 10), "Intermediate");
        assert_eq!(grade(4, 2, 19), "Intermediate");
        assert_eq!(grade(4, 2, 20), "Major");
        assert_eq!(grade(2, 10, 23), "Major");
        assert_eq!(grade(3, 5, 20), "Major");
    }
    #[test]
    fn multiple_levels_including_plateaus_and_role_changes() {
        let mut b = bars();
        b[4].5 = Some(108.);
        b[5].5 = Some(108.);
        b[15].6 = Some(92.);
        b[23].5 = Some(135.);
        let a = levels(&b).unwrap();
        let list = a["levels"].as_array().unwrap();
        assert!(list.iter().filter(|l| l["kind"] == "resistance").count() >= 2);
        assert!(list.iter().filter(|l| l["kind"] == "support").count() >= 2);
        assert!(list.iter().all(|l| l["price"] != 135.));
        assert!(
            list.iter()
                .any(|l| l["price"] == 108. && l["dates"] == json!(["2025-01-06"]))
        );
        b[24].1 = 110.;
        b[24].5 = Some(111.);
        let moved = levels(&b).unwrap();
        assert!(moved["resistance"].is_null());
        assert_eq!(moved["support"]["price"], 108.);
        assert_eq!(moved["support"]["flipped"], true);
    }
    #[test]
    fn recent_jump_and_missing_prices_never_invent_levels() {
        let mut b = bars();
        b[24].1 = 175.;
        b[24].5 = Some(180.);
        assert!(levels(&b).unwrap()["problem"].is_string());
        assert!(study(vec![]).is_err());
        let mut b = bars();
        for r in &mut b {
            r.5 = None;
            r.6 = None;
        }
        let v = levels(&b).unwrap();
        assert_eq!(v["closeOnly"], true);
        assert_eq!(v["levels"], json!([]));
    }
    #[test]
    fn cluster_repeated_pivots_and_keep_an_isolated_swing() {
        let mut b = bars();
        let r = levels(&b).unwrap();
        assert_eq!(r["support"]["price"], 97.);
        assert_eq!(r["resistance"]["price"], 104.);
        assert_eq!(r["resistance"]["dates"].as_array().unwrap().len(), 3);
        for row in &mut b[8..] {
            row.6 = Some(99.);
        }
        assert_eq!(levels(&b).unwrap()["support"]["strength"], "Minor");
        b[19].5 = None;
        assert!(levels(&b).unwrap()["problem"].is_string());
    }
}
