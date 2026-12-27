//! Simulated closing-price distributions. No execution, sizing or ranking changes.
use crate::accounts::{Bar, Check, day, symbol};
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Scenario {
    symbol: String,
    days: usize,
    bars: Vec<Bar>,
    #[serde(default)]
    levels: Option<Barriers>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Barriers {
    trigger: f64,
    stop: f64,
    side: String,
}

pub fn simulate(r: Scenario) -> Check<Value> {
    let n = r.bars.len();
    if !symbol(&r.symbol) || !(2..=5).contains(&r.days) || !(64..=253).contains(&n) {
        return Err("Use 64 to 253 closes and a horizon of 2 to 5 sessions.");
    }
    let bars = &r.bars;
    let adjusted = bars.iter().all(|b| b.3.is_some());
    if bars.iter().any(|b| {
        !day(&b.0)
            || b.2 <= 0.
            || !(1e-8..1e12).contains(&b.1)
            || b.3.is_some_and(|x| !(1e-8..1e12).contains(&x))
            || b.3.is_some() != adjusted
    }) || bars.windows(2).any(|p| p[0].0 >= p[1].0)
    {
        return Err("Check the dates and adjusted price coverage.");
    }
    let last = &bars[n - 1];
    let factor = last.1 / last.mark();
    let mut prices: Vec<_> = bars.iter().map(|b| b.mark() * factor).collect();
    prices[n - 1] = last.1;
    let shock = prices.windows(2).any(|p| (p[1] / p[0] - 1.).abs() >= 0.15);
    let levels = match r.levels {
        None => None,
        Some(l) if matches!(l.side.as_str(), "long" | "short") => Some(cwf_simulation::Levels {
            long: l.side == "long",
            trigger: l.trigger,
            stop: l.stop,
        }),
        _ => return Err("Unknown direction."),
    };
    let mut res = cwf_simulation::with_levels(&prices, r.days, 10_000, levels)
        .map_err(|_| "Large price discontinuity. Check corporate actions.")?;
    res["first"] = json!(bars[0].0);
    res["date"] = json!(last.0);
    res["symbol"] = json!(r.symbol);
    res["adjusted"] = json!(adjusted);
    res["shock"] = json!(shock);
    Ok(res)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn series(days: usize) -> Scenario {
        Scenario {
            symbol: "FIXTURE.US".into(),
            days,
            levels: None,
            bars: (0..80)
                .map(|i| {
                    Bar(
                        (chrono::NaiveDate::from_ymd_opt(2024, 1, 1).unwrap()
                            + chrono::Days::new(i))
                        .to_string(),
                        50. + i as f64 / 10.,
                        10000.,
                        Some(25. + i as f64 / 20.),
                        None,
                        None,
                        None,
                    )
                })
                .collect(),
        }
    }
    #[test]
    fn seeded_paths_rebased_and_consistent() {
        let v = simulate(series(5)).unwrap();
        assert_eq!(v, simulate(series(5)).unwrap());
        assert_eq!(v["paths"], 10000);
        assert_eq!(v["above"], 100.);
        assert_eq!(v["loss"], 0.);
        assert_eq!(v["spot"], 57.9);
        let short = simulate(series(2)).unwrap();
        assert_eq!(v["band"][1], short["band"][1]);
    }
    #[test]
    fn invalid_history_and_horizon_are_rejected() {
        let mut v = series(3);
        v.bars[2].3 = None;
        assert!(simulate(v).is_err());
        let mut v = series(2);
        v.bars[2].0 = v.bars[1].0.clone();
        assert!(simulate(v).is_err());
        assert!(simulate(series(6)).is_err());
        let mut v = series(2);
        v.bars.truncate(63);
        assert!(simulate(v).is_err());
    }
}
