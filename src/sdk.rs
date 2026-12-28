//! CWF chart SDK. Only typed time series enter the compiler, never executable
//! source. New study operations must also be registered in the View schema.
use crate::accounts::{Check, day};
use chrono::{Datelike, NaiveDate};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Comparison {
    pub days: usize,
    pub legs: [Vec<(String, f64)>; 2],
}
fn series(rows: Vec<(String, f64)>) -> Check<BTreeMap<String, f64>> {
    if rows.len() > 1000 {
        return Err("Use up to 1,000 daily closes per series.");
    }
    let mut out = BTreeMap::new();
    for (date, close) in rows {
        if !day(&date) || !(1e-10..=1e12).contains(&close) || out.insert(date, close).is_some() {
            return Err("Missing or repeated date, or invalid daily close.");
        }
    }
    Ok(out)
}
pub fn compare(program: Comparison, today: NaiveDate) -> Check<Value> {
    let [a, b] = program.legs;
    let (a, b) = (series(a)?, series(b)?);
    let common: Vec<_> = a.keys().filter(|d| b.contains_key(*d)).collect();
    let n = common.len();
    let index = match program.days {
        0 => {
            let first = NaiveDate::from_ymd_opt(today.year(), 1, 1).ok_or("Invalid year.")?;
            let start = common.partition_point(|d| d.as_str() < first.to_string().as_str());
            if start == 0
                || start >= n
                || common[start - 1].as_str() < (first - chrono::Days::new(10)).to_string().as_str()
            {
                return Err(
                    "YTD needs a common year-end close and a close this year. Load both daily histories.",
                );
            }
            start - 1
        }
        21 | 63 | 126 | 252 => n
            .checked_sub(program.days + 1)
            .ok_or("Not enough shared daily closes. Choose a shorter period.")?,
        _ => return Err("Unknown comparison period."),
    };
    let dates = &common[index..];
    let x = a[dates[0]];
    let y = b[dates[0]];
    let points: Vec<_> = dates
        .iter()
        .map(|d| json!([d, 100. * a[*d] / x, 100. * b[*d] / y]))
        .collect();
    Ok(json!({"points":points,"base":[x,y],"uneven":a.keys().last()!=b.keys().last()}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn year_to_date_uses_shared_prior_close_and_no_fill() {
        let req = Comparison {
            days: 0,
            legs: [
                vec![
                    ("2024-12-30".into(), 20.),
                    ("2024-12-31".into(), 30.),
                    ("2025-01-03".into(), 22.),
                ],
                vec![
                    ("2024-12-30".into(), 10.),
                    ("2025-01-02".into(), 7.),
                    ("2025-01-03".into(), 9.),
                ],
            ],
        };
        let result = compare(req, NaiveDate::from_ymd_opt(2025, 5, 1).unwrap()).unwrap();
        assert_eq!(
            result["points"],
            json!([["2024-12-30", 100., 100.], ["2025-01-03", 110., 90.]])
        );
    }
    #[test]
    fn refuses_false_ytd_when_a_history_starts_late() {
        let x = vec![("2025-01-02".into(), 5.)];
        assert!(
            compare(
                Comparison {
                    days: 0,
                    legs: [x.clone(), x]
                },
                NaiveDate::from_ymd_opt(2025, 5, 1).unwrap()
            )
            .is_err()
        )
    }
}
