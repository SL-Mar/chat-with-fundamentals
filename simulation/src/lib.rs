//! Historical scenarios for a single listing. Resample three-session blocks of
//! adjusted close-to-close returns. The short block keeps some local dependence.
use anyhow::{Result, ensure};
use rand::{Rng, SeedableRng, rngs::StdRng};
use serde_json::{Value, json};
pub fn sample(prices: &[f64], days: usize, paths: usize) -> Result<Value> {
    with_levels(prices, days, paths, None)
}

/// First closing barrier reached, with no change to the simulated paths.
/// A strict break confirms, while an equal close at the stop invalidates.
#[derive(Clone, Copy)]
pub struct Levels {
    pub long: bool,
    pub trigger: f64,
    pub stop: f64,
}
impl Levels {
    fn event(&self, close: f64) -> usize {
        if if self.long {
            close <= self.stop
        } else {
            close >= self.stop
        } {
            2
        } else if if self.long {
            close > self.trigger
        } else {
            close < self.trigger
        } {
            1
        } else {
            0
        }
    }
}
pub fn with_levels(
    prices: &[f64],
    days: usize,
    paths: usize,
    levels: Option<Levels>,
) -> Result<Value> {
    distribution(prices, days, paths, levels, &[])
}

/// One path set for all three Research horizons. Changing the visible horizon
/// never changes an earlier result or applies a trading rule to the paths.
pub fn research(prices: &[f64]) -> Result<Value> {
    distribution(prices, 63, 10_000, None, &[5, 21, 63])
}

fn distribution(
    prices: &[f64],
    days: usize,
    paths: usize,
    levels: Option<Levels>,
    checkpoints: &[usize],
) -> Result<Value> {
    ensure!(
        (1..=63).contains(&days) && (1000..=50000).contains(&paths),
        "Use 1–63 sessions and 1,000–50,000 paths"
    );
    ensure!(
        prices.len() >= 64 && prices.iter().all(|n| n.is_finite() && *n > 0.),
        "At least 64 valid closes are required"
    );
    let returns: Vec<f64> = prices.windows(2).map(|p| p[1] / p[0]).collect();
    ensure!(
        returns.iter().all(|x| (x - 1.).abs() < 0.55),
        "Large discontinuity in history. Verify corporate actions."
    );
    let price = *prices.last().unwrap();
    if let Some(l) = levels {
        ensure!(
            l.trigger.is_finite()
                && l.stop.is_finite()
                && l.trigger > 0.
                && l.stop > 0.
                && if l.long {
                    l.stop < price && price <= l.trigger
                } else {
                    l.stop > price && price >= l.trigger
                },
            "Invalid closing levels"
        );
    }
    let mut events = vec![0usize; paths];
    let mut rng = StdRng::seed_from_u64(20261227);
    let mut values = vec![price; paths];
    let mut history = vec![];
    let mut horizons = vec![];
    let mut indexes = vec![0usize; paths];
    for d in 0..days {
        for (i, x) in values.iter_mut().enumerate() {
            if d % 3 == 0 {
                indexes[i] = rng.gen_range(0..returns.len());
            }
            *x *= returns[(indexes[i] + d % 3) % returns.len()];
            if events[i] == 0
                && let Some(l) = levels
            {
                events[i] = l.event(*x);
            }
        }
        ensure!(
            values.iter().all(|v| v.is_finite() && *v > 0.),
            "Invalid simulated prices"
        );
        let mut sorted = values.clone();
        sorted.sort_unstable_by(f64::total_cmp);
        let at = |n: usize| sorted[(paths - 1) * n / 100];
        history.push([at(5), at(25), at(50), at(75), at(95)]);
        if checkpoints.contains(&(d + 1)) {
            let below = sorted.partition_point(|x| *x < price);
            let above = paths - sorted.partition_point(|x| *x <= price);
            horizons.push(
                json!({"days":d+1,"below":below,"above":above,"unchanged":paths-above-below}),
            );
        }
    }
    let losses = values.iter().filter(|v| **v < price).count();
    let above = values.iter().filter(|v| **v > price).count();
    let mut bins = [0usize; 18];
    let end = history.last().unwrap();
    let range = (end[4] - end[0]).max(1e-10);
    for v in values {
        let bin = (((v - end[0]) / range * 16.).floor() + 1.).clamp(0., 17.) as usize;
        bins[bin] += 1;
    }
    let first = levels.map(|_| {
        let mut counts = [0usize; 3];
        for i in events {
            counts[i] += 1;
        }
        json!({"pending":counts[0],"trigger":counts[1],"stop":counts[2]})
    });
    let mut out = json!({"firstEvent":first,"band":history,"above":100.*above as f64/paths as f64,"loss":100.*losses as f64/paths as f64,"bins":bins,
        "spot":price,"periods":returns.len(),"days":days,"paths":paths,"seed":20261227,"block":3});
    if !checkpoints.is_empty() {
        out["horizons"] = json!(horizons);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn research_horizons_match_fixed_seed_runs_and_preserve_ties() {
        let p: Vec<_> = (0..253).map(|i| 100. + (i as f64 / 3.).sin()).collect();
        let report = research(&p).unwrap();
        assert_eq!(report["band"].as_array().unwrap().len(), 63);
        for (i, d) in [5, 21, 63].into_iter().enumerate() {
            let row = &report["horizons"][i];
            assert_eq!(row["days"], d);
            let comparison = sample(&p, d, 10000).unwrap();
            assert_eq!(report["band"][d - 1], comparison["band"][d - 1]);
            assert_eq!(
                comparison["loss"],
                100.0 * row["below"].as_f64().unwrap() / 10000.
            );
            assert_eq!(
                comparison["above"],
                100.0 * row["above"].as_f64().unwrap() / 10000.
            );
            assert_eq!(
                ["below", "unchanged", "above"]
                    .iter()
                    .map(|k| row[k].as_u64().unwrap())
                    .sum::<u64>(),
                10000
            );
        }
        let flat = research(&[10.; 64]).unwrap();
        assert_eq!(flat["horizons"][1]["unchanged"], 10000);
        assert_eq!(flat["horizons"][1]["below"], 0);
    }
    #[test]
    fn stable_and_ordered() {
        let p = (0..253)
            .map(|i| 100. + (i as f64 / 2.).sin())
            .collect::<Vec<_>>();
        let r = sample(&p, 5, 1000).unwrap();
        assert_eq!(r, sample(&p, 5, 1000).unwrap());
        for v in r["band"].as_array().unwrap() {
            assert!(
                v.as_array()
                    .unwrap()
                    .windows(2)
                    .all(|p| p[0].as_f64() <= p[1].as_f64())
            )
        }
        assert_eq!(
            r["bins"]
                .as_array()
                .unwrap()
                .iter()
                .map(|x| x.as_u64().unwrap())
                .sum::<u64>(),
            1000
        )
    }
    #[test]
    fn first_close_respects_direction_ties_and_fixed_seed() {
        let long = Levels {
            long: true,
            trigger: 101.,
            stop: 99.,
        };
        let short = Levels {
            long: false,
            trigger: 99.,
            stop: 101.,
        };
        for (price, up, down) in [
            (102., 1, 2),
            (101., 0, 2),
            (100., 0, 0),
            (99., 2, 0),
            (98., 2, 1),
        ] {
            assert_eq!(long.event(price), up);
            assert_eq!(short.event(price), down);
        }
        let mut prices = [100.; 65];
        for i in (1..64).step_by(2) {
            prices[i] = 103.;
        }
        let a = with_levels(&prices, 5, 1000, Some(long)).unwrap();
        let b = with_levels(&prices, 5, 1000, Some(short)).unwrap();
        assert_eq!(a["band"], sample(&prices, 5, 1000).unwrap()["band"]);
        assert_eq!(a["firstEvent"]["pending"], 0);
        assert_eq!(a["firstEvent"]["trigger"], b["firstEvent"]["stop"]);
        assert_eq!(
            a["firstEvent"]["trigger"].as_u64().unwrap()
                + a["firstEvent"]["stop"].as_u64().unwrap(),
            1000
        );
        assert!(with_levels(&[80.; 64], 5, 1000, Some(long)).is_err());
    }
    #[test]
    fn flat_and_bad_history() {
        let a = [10.; 64];
        let r = sample(&a, 5, 1000).unwrap();
        assert_eq!(r["loss"], 0.);
        assert_eq!(r["band"][4][2], 10.);
        assert!(sample(&a[..63], 3, 1000).is_err());
        assert!(sample(&a, 0, 1000).is_err());
        assert!(sample(&a, 5, 999999).is_err())
    }
}
