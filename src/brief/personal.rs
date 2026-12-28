//! Rank explicitly chosen symbols from the View cache. A missing or stale
//! member is never replaced with an archive member or a different listing.
use super::{Audit, BTreeStock, pick_baskets, prior_ranks, score, trading};
use crate::{
    accounts::{Bar, Check},
    screen::{self, Rules, Stock},
};
use chrono::{Days, NaiveDate};
use serde_json::{Value, json};

fn dates_ending_at(area: &str, end: NaiveDate) -> Vec<String> {
    let mut dates: Vec<_> = (0..60)
        .filter_map(|n| end.checked_sub_days(Days::new(n)))
        .filter(|&d| trading(area, d))
        .take(23)
        .map(|d| d.to_string())
        .collect();
    dates.reverse();
    dates
}

fn window(stocks: &[Stock], days: &[String], audit: &mut Audit) -> BTreeStock {
    let mut all = BTreeStock::new();
    for s in stocks {
        let bars: Vec<Bar> = s
            .bars
            .iter()
            .filter(|b| b.0 >= days[0] && b.0 <= days[21])
            .cloned()
            .collect();
        let problem = if s.bars.is_empty() {
            Some(("Load daily prices", None))
        } else if bars.len() != 22 || bars.iter().zip(days).any(|(b, d)| &b.0 != d) {
            let gap = days.iter().find(|d| !bars.iter().any(|b| &b.0 == *d));
            Some(("Missing or misaligned session", gap))
        } else {
            bars.iter()
                .find(|b| {
                    b.1 <= 0.
                        || b.2 <= 0.
                        || b.1 * b.2 > 1e24
                        || !b.3.is_some_and(|x| x > 0. && x.is_finite())
                })
                .map(|b| {
                    (
                        "Missing adjusted close or invalid price or volume",
                        Some(&b.0),
                    )
                })
        };
        if let Some((reason, at)) = problem {
            audit.insert(
                s.symbol.clone(),
                json!({"reason":reason, "bars":bars.len(), "at":at, "sector":s.sector}),
            );
            continue;
        }
        all.insert(
            s.symbol.clone(),
            Stock {
                symbol: s.symbol.clone(),
                sector: s.sector.clone(),
                bars,
            },
        );
    }
    all
}

pub(crate) fn personal_selection(
    area: &str,
    now: chrono::DateTime<chrono::Utc>,
    rules: Rules,
    stocks: &[Stock],
) -> Check<Value> {
    selection_through(area, crate::universe::last_close(area, now)?, rules, stocks)
}

pub(crate) fn selection_through(
    area: &str,
    today: NaiveDate,
    rules: Rules,
    stocks: &[Stock],
) -> Check<Value> {
    let cutoff = today.to_string();
    let last = stocks
        .iter()
        .flat_map(|s| &s.bars)
        .filter_map(|b| {
            let d = b.0.parse::<NaiveDate>().ok()?;
            (b.0 <= cutoff && trading(area, d)).then_some(d)
        })
        .max();
    let end = last.unwrap_or_else(|| cutoff.parse().unwrap_or(today));
    let recent = dates_ending_at(area, end);
    if recent.len() < 22 {
        return Err("The trading calendar does not cover 22 sessions for this close.");
    }
    let days = &recent[recent.len() - 22..];
    let mut audit = Audit::new();
    let all = window(stocks, days, &mut audit);
    let total = stocks.len();
    let (candidates, _, _) = score(&all, days, &rules, &mut audit);
    let mut notes = Vec::new();
    if all.len() != total {
        notes.push(format!(
            "{} of {total} symbols have matching prices",
            all.len()
        ));
    }
    if days[21] != cutoff {
        notes.push(format!("Stale prices. Expected a close for {cutoff}"));
    }
    let baskets = pick_baskets(&candidates, &rules, None, None, &mut audit, &notes);
    let previous = if recent.len() == 23 && all.len() == total {
        let prior = window(stocks, &recent[..22], &mut Audit::new());
        if prior.len() == total {
            prior_ranks(&recent[..22], &prior, &rules, &days[20], total)
        } else {
            None
        }
    } else {
        None
    };
    let missing: Vec<_> = stocks
        .iter()
        .filter(|s| s.bars.is_empty())
        .map(|s| &s.symbol)
        .collect();
    let unknown_sector = all.values().filter(|s| s.sector.is_empty()).count();
    Ok(json!({
        "personal":true,"area":area,"date":days[21],"expected":cutoff,"missing":missing,"unknownSector":unknown_sector,
        "previous":previous,"total":total,"coverage":all.len(),"eligible":candidates.len(),"baskets":baskets,
        "audit":{"version":"3.0","from":days[0],"last":days[21],"rules":rules,
        "minVolume":screen::MIN_VOLUME,"minChange":screen::MIN_CHANGE,"maxMove":screen::MAX_MOVE,"rows":audit}
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn at() -> NaiveDate {
        NaiveDate::from_ymd_opt(2026, 12, 28).unwrap()
    }
    fn stock(name: &str, drift: f64) -> Stock {
        let dates = dates_ending_at("us", at() - Days::new(4));
        let bars = dates
            .into_iter()
            .enumerate()
            .map(|(i, date)| {
                let close = 100. + drift * (i as f64);
                Bar(date, close, 200_000., Some(close), None, None, None)
            })
            .collect();
        Stock {
            symbol: name.to_owned(),
            sector: String::new(),
            bars,
        }
    }
    fn run(stocks: &[Stock]) -> Value {
        personal_selection(
            "us",
            "2026-12-28T20:59:59Z".parse().unwrap(),
            Rules::default(),
            stocks,
        )
        .unwrap()
    }
    #[test]
    fn personal_list_advances_after_the_close_and_flags_missing_data() {
        let stocks = [stock("ONE.US", 1.)];
        assert_eq!(run(&stocks)["expected"], "2026-12-24");
        let s = personal_selection(
            "us",
            "2026-12-28T21:00:00Z".parse().unwrap(),
            Rules::default(),
            &stocks,
        )
        .unwrap();
        assert_eq!(s["expected"], "2026-12-28");
        assert_eq!(s["date"], "2026-12-24");
    }
    #[test]
    fn list_uses_adjusted_closes_and_the_same_sector_and_liquidity_rules() {
        let mut stocks = vec![
            stock("ONE.US", 1.),
            stock("TWO.US", 2.),
            stock("THREE.US", 3.),
            stock("FALL.US", -1.),
            stock("THIN.US", 4.),
        ];
        for s in &mut stocks[..3] {
            s.sector = "Tech".into()
        }
        for b in &mut stocks[4].bars {
            b.2 = 100.
        }
        stocks[3].bars.last_mut().unwrap().1 = 200.;
        let r = run(&stocks);
        assert_eq!(r["date"], "2026-12-24");
        assert_eq!(r["previous"]["date"], "2026-12-23");
        assert_eq!(r["baskets"][0]["picks"][0]["symbol"], "THREE.US");
        assert_eq!(r["baskets"][1]["picks"][0]["symbol"], "FALL.US");
        assert_eq!(r["audit"]["rows"]["FALL.US"]["price"], 200.);
        assert_eq!(
            r["audit"]["rows"]["THIN.US"]["reason"],
            "Median volume below 50,000"
        );
        assert_eq!(r["audit"]["rows"]["ONE.US"]["reason"], "Sector cap reached");
    }
    #[test]
    fn partial_imports_do_not_mix_dates_or_invent_entries() {
        let mut stocks = vec![
            stock("ONE.US", 1.),
            stock("LAG.US", 2.),
            stock("GAP.US", 3.),
            stock("RAW.US", 4.),
            stock("EMPTY.US", 0.),
        ];
        stocks[1].bars.pop();
        stocks[2].bars.remove(10);
        stocks[3].bars[10].3 = None;
        stocks[4].bars.clear();
        let r = run(&stocks);
        assert_eq!(r["coverage"], 1);
        assert_eq!(r["missing"], json!(["EMPTY.US"]));
        assert_eq!(r["audit"]["rows"]["LAG.US"]["at"], "2026-12-24");
        assert!(r["previous"].is_null());
        assert_eq!(r["baskets"][0]["picks"].as_array().unwrap().len(), 1);
    }
    #[test]
    fn rank_change_uses_only_the_previous_close_and_matching_lookback() {
        let mut stocks = vec![stock("LEAD.US", 1.), stock("JUMP.US", 0.9)];
        stocks[1].bars.last_mut().unwrap().3 = Some(124.);
        let r = run(&stocks);
        assert_eq!(r["previous"]["longs"], json!(["LEAD.US", "JUMP.US"]));
        assert_eq!(r["baskets"][0]["picks"][0]["symbol"], "JUMP.US");
        let mut stale = stock("STALE.US", 0.9);
        stale.bars.pop();
        let s = run(&[stale]);
        assert_eq!(s["date"], "2026-12-23");
        assert_eq!(s["expected"], "2026-12-24");
        assert!(s["previous"].is_null());
    }
}
