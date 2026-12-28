//! A descriptive chart. Fit only the N earlier shared closes, then project
//! the latest close using the same fixed hedge and scale.
use crate::accounts::{Check, day};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;

type Close = (String, f64, Option<f64>);
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    days: usize,
    legs: [Vec<Close>; 2],
}

fn mean(a: &[f64]) -> f64 {
    a.iter().sum::<f64>() / a.len() as f64
}
fn center(a: &[f64]) -> Vec<f64> {
    let m = mean(a);
    a.iter().map(|x| x - m).collect()
}
fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}
fn variation(a: &[f64], centered: &[f64]) -> Option<f64> {
    let v = (dot(centered, centered) / a.len() as f64).sqrt();
    let scale = a.iter().map(|v| v.abs()).fold(1., f64::max);
    (v > 1e-10 * scale).then_some(v)
}
fn band(values: &[f64]) -> Value {
    let n = values.len() - 1;
    let base = &values[..n];
    let mid = mean(base);
    let dev = variation(base, &center(base));
    let z = dev.map(|s| (values[n] - mid) / s);
    let mut previous = 0;
    let mut crossings = 0;
    for x in values {
        let d = x - mid;
        if d.abs() <= 1e-10 * mid.abs().max(1.) {
            continue;
        }
        let sign = if d > 0. { 1 } else { -1 };
        if previous != 0 && previous != sign {
            crossings += 1
        }
        previous = sign;
    }
    json!({"values":values,"mean":mid,"sd":dev,"z":z,"crossings":crossings})
}
pub fn study(req: Request) -> Check<Value> {
    let n = req.days;
    if !matches!(n, 20 | 60 | 120 | 252) {
        return Err("Choose a supported pair lookback.");
    }
    let index = |data: Vec<Close>| -> Check<BTreeMap<String, (f64, Option<f64>)>> {
        if data.len() > 1000 {
            return Err("Too many pair observations.");
        }
        let mut out = BTreeMap::new();
        let valid = |v: &f64| (1e-9..=1e12).contains(v);
        for (d, raw, adj) in data {
            if !day(&d)
                || !valid(&raw)
                || adj.as_ref().is_some_and(|x| !valid(x))
                || out.insert(d, (raw, adj)).is_some()
            {
                return Err("Check for duplicate dates or invalid pair prices.");
            }
        }
        Ok(out)
    };
    let [a, b] = req.legs;
    let (a, b) = (index(a)?, index(b)?);
    let mut dates: Vec<_> = a
        .keys()
        .rev()
        .filter(|d| b.contains_key(*d))
        .take(n + 1)
        .collect();
    dates.reverse();
    if dates.len() <= n {
        return Ok(json!({"available":dates.len()}));
    }
    // Never splice raw and adjusted prices within one study.
    let adjusted = dates.iter().all(|d| a[*d].1.is_some() && b[*d].1.is_some());
    let series = |data: &BTreeMap<String, (f64, Option<f64>)>| -> Vec<f64> {
        dates
            .iter()
            .map(|d| {
                let (raw, adj) = data[*d];
                if adjusted { adj.unwrap_or(raw) } else { raw }
            })
            .collect()
    };
    let (x, y) = (series(&a), series(&b));
    let (dx, dy) = (center(&x[..n]), center(&y[..n]));
    let beta = variation(&y[..n], &dy).map(|_| dot(&dx, &dy) / dot(&dy, &dy));
    let spread = beta.map(|h| band(&x.iter().zip(&y).map(|(u, v)| u - h * v).collect::<Vec<_>>()));
    let ratio = band(&x.iter().zip(&y).map(|(u, v)| u / v).collect::<Vec<_>>());
    let returns = |v: &[f64]| v.windows(2).map(|r| r[1] / r[0] - 1.).collect::<Vec<_>>();
    let (rx, ry) = (returns(&x), returns(&y));
    let (sx, sy) = (center(&rx), center(&ry));
    let corr = variation(&rx, &sx)
        .zip(variation(&ry, &sy))
        .map(|(u, v)| (dot(&sx, &sy) / (n as f64 * u * v)).clamp(-1., 1.));
    Ok(
        json!({"dates":dates,"adjusted":adjusted,"spread":spread,"ratio":ratio,
        "beta":beta,"correlation":corr,"a":x,"b":y,
        "uneven":a.keys().last()!=b.keys().last()}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn request() -> Request {
        let mut legs = [vec![], vec![]];
        for i in 1..=21 {
            let date = format!("2025-01-{i:02}");
            let b = i as f64;
            let residual = if i == 21 {
                3.
            } else if [0, 1].contains(&(i % 4)) {
                1.
            } else {
                -1.
            };
            legs[0].push((date.clone(), 10. + 2. * b + residual, None));
            legs[1].push((date, b, None));
        }
        Request { days: 20, legs }
    }
    #[test]
    fn hedge_and_bands_exclude_last_and_ignore_unmatched_dates() {
        let mut q = request();
        q.legs[0].push(("2025-01-22".into(), 9999., None));
        q.legs[0].reverse();
        q.legs[1][12].2 = Some(999.);
        let r = study(q).unwrap();
        assert_eq!(r["beta"], 2.);
        assert_eq!(r["spread"]["mean"], 10.);
        assert_eq!(r["spread"]["sd"], 1.);
        assert_eq!(r["spread"]["z"], 3.);
        assert_eq!(r["spread"]["crossings"], 10);
        assert_eq!(r["dates"][20], "2025-01-21");
        assert_eq!(r["adjusted"], false);
        assert_eq!(r["uneven"], true);
    }
    #[test]
    fn no_false_signal_on_flat_duplicate_or_missing_data() {
        let mut q = request();
        for row in &mut q.legs[1] {
            row.1 = 12.;
        }
        let r = study(q).unwrap();
        assert!(r["spread"].is_null() && r["correlation"].is_null());
        let mut q = request();
        q.legs[0].remove(0);
        assert_eq!(study(q).unwrap()["available"], 20);
        let mut q = request();
        q.legs[0].push(q.legs[1][0].clone());
        assert!(study(q).is_err());
        let mut q = request();
        for leg in &mut q.legs {
            for row in leg {
                row.2 = Some(1.);
            }
        }
        let r = study(q).unwrap();
        assert_eq!(r["adjusted"], true);
        assert!(r["ratio"]["z"].is_null());
    }
}
