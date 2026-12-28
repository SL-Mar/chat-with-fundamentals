//! EODHD publishes fractional yields and flags scaling errors on some secondary
//! listings. Apply the same CWF eligibility rule before and after the provider's
//! cutoff. Never infer units from the size of an individual observation.
use super::Query;
use crate::accounts::{Check, string};
use serde_json::{Value, json};

const MAX_FRACTION: f64 = 0.15;
const US_VENUES: [&str; 2] = ["NYSE", "NASDAQ"];

pub(super) fn eligible(n: f64) -> bool {
    n > 0.0 && n < MAX_FRACTION
}

pub(super) fn apply(q: &Query, filters: &mut Vec<Value>, scope: &str) -> Check<String> {
    // Refuse a conflicting request before presenting the credit confirmation.
    for f in filters.iter().filter(|f| f[0] == "dividend_yield") {
        let v = f[2].as_f64().ok_or(super::INVALID)?;
        if match f[1].as_str() {
            Some(">" | ">=") => v >= MAX_FRACTION,
            Some("<" | "<=") => v <= 0.0,
            _ => !eligible(v),
        } {
            return Err(
                "That filter falls outside CWF’s dividend yield range. Choose a yield above 0% and below 15%.",
            );
        }
    }
    let venue = if q.subject == "US" {
        filters.push(json!(["sub_exchange", "in", US_VENUES]));
        "NYSE and Nasdaq"
    } else {
        scope
    };
    filters.push(json!(["dividend_yield", ">", 0]));
    filters.push(json!(["dividend_yield", "<", MAX_FRACTION]));
    Ok(format!(
        "{venue} · Reported yield above 0% and below {}%",
        MAX_FRACTION * 100.0
    ))
}

pub(super) fn us_listing(row: &Value) -> bool {
    let exchange = string(&row["exchange"]).to_ascii_uppercase();
    let venue = string(&row["sub_exchange"]).to_ascii_uppercase();
    // The screener commonly returns only the composite US exchange code.
    // In that case the sub_exchange filter is enforced by EODHD.
    (exchange == "US" || US_VENUES.contains(&exchange.as_str()))
        && (venue.is_empty() || US_VENUES.contains(&venue.as_str()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::market::{Filter, results, review_proposal};

    fn technology() -> Query {
        Query {
            tool: "screen".into(),
            subject: "US".into(),
            metric: "dividend_yield".into(),
            direction: "desc".into(),
            limit: 5,
            filters: vec![Filter {
                field: "sector".into(),
                op: "=".into(),
                value: "Technology".into(),
            }],
            ..Default::default()
        }
    }

    #[test]
    fn prefilters_yields_before_provider_limit_and_shows_scope() {
        let q = technology();
        let preview = review_proposal(json!(q)).unwrap();
        assert_eq!(preview["units"], 5);
        assert_eq!(
            preview["args"],
            json!({
                "filters":[["exchange","=","us"],["sector","=","Technology"],
                    ["sub_exchange","in",["NYSE","NASDAQ"]],
                    ["dividend_yield",">",0],["dividend_yield","<",0.15]],
                "sort":"dividend_yield.desc", "limit":25
            })
        );
        assert_eq!(preview["args"], q.build().unwrap().args);
        let scope = preview["scope"].as_str().unwrap();
        assert!(scope.contains("NYSE and Nasdaq") && scope.contains("below 15%"));
    }

    #[test]
    fn excludes_misscaled_yields_then_ranks_distinct_matching_listings() {
        let q = technology();
        let c = q.build().unwrap();
        let mut rows: Vec<_> = [19000., 0.9599, 0.7123, 0.5087, 0.4875].iter().enumerate()
            .map(|(i, v)| json!({"code":format!("OUT{i}"),"exchange":"US","sector":"Technology","dividend_yield":v})).collect();
        let err = results::format(&q, &c, &json!(rows)).unwrap_err();
        assert!(err.contains("No listings met"));
        rows.extend([
            json!({"code":"OTHER","exchange":"PA","sector":"Technology","dividend_yield":0.129}),
            json!({"code":"OTC","exchange":"US","sub_exchange":"OTC","sector":"Technology","dividend_yield":0.119}),
            json!({"code":"BANK","exchange":"US","sector":"Financial Services","dividend_yield":0.1}),
            json!({"code":"A","exchange":"US","sector":"Technology","dividend_yield":0.0034}),
            json!({"code":"B","exchange":"US","sector":"Technology","dividend_yield":"0.05"}),
            json!({"code":"C","exchange":"US","sector":"Technology","dividend_yield":0.02}),
            json!({"code":"D","exchange":"nasdaq","sector":"Technology","dividend_yield":0.03}),
            json!({"code":"E","exchange":"US","sub_exchange":"nyse","sector":"Technology","dividend_yield":0.03}),
            json!({"code":"F","exchange":"US","sector":"Technology","dividend_yield":0.001}),
            json!({"code":"B","exchange":"US","sector":"Technology","dividend_yield":0.04}),
        ]);
        let out = results::format(&q, &c, &json!({"data":rows})).unwrap();
        let symbols: Vec<_> = out["rows"]
            .as_array()
            .unwrap()
            .iter()
            .map(|r| r["ticker"].as_str().unwrap())
            .collect();
        assert_eq!(symbols, ["B.US", "D.US", "E.US", "C.US", "A.US"]);
        assert_eq!(out["unit"], "%");
        assert_eq!(out["rows"][0]["cells"][1], 5.0);
        assert!((out["rows"][4]["cells"][1].as_f64().unwrap() - 0.34).abs() < 1e-8);
        assert!(out["note"].as_str().unwrap().contains("skipped 5"));
    }

    #[test]
    fn handles_yield_boundaries_missing_values_and_short_results_in_paris() {
        let q = Query {
            subject: "PA".into(),
            direction: "asc".into(),
            filters: vec![],
            ..technology()
        };
        let c = q.build().unwrap();
        assert_eq!(c.args["filters"].as_array().unwrap().len(), 3);
        assert!(c.scope.contains("Paris") && !c.scope.contains("Nasdaq"));
        let rows: Vec<_> = [
            json!(null),
            json!("NaN"),
            json!("5%"),
            json!(0),
            json!(-0.02),
            json!(0.15),
            json!(0.12),
            json!(0.02),
        ]
        .iter()
        .enumerate()
        .map(|(i, v)| json!({"exchange":"PA","code":format!("EX{i}"),"dividend_yield":v}))
        .collect();
        let result = results::format(&q, &c, &json!(rows)).unwrap();
        assert_eq!(result["title"], "Dividend yield · 2 of 5 requested");
        assert_eq!(result["rows"][0]["cells"][1], 2.0);
        assert_eq!(result["rows"][1]["cells"][1], 12.0);
    }

    #[test]
    fn refuses_disjoint_yield_filter_before_confirmation_and_preserves_return_units() {
        let mut q = technology();
        for (op, value) in [(">=", "0.15"), (">", "5"), ("<=", "0"), ("=", "-1")] {
            q.filters = vec![Filter {
                field: "dividend_yield".into(),
                op: op.into(),
                value: value.into(),
            }];
            assert!(q.preview().unwrap_err().contains("outside"));
        }
        q.filters[0].value = "0.05".into();
        assert!(q.preview().is_ok());
        q.metric = "refund_1d_p".into();
        q.filters.clear();
        let c = q.build().unwrap();
        assert_eq!(c.args["limit"], 5);
        let out = results::format(
            &q,
            &c,
            &json!([{"exchange":"US","code":"ABC","refund_1d_p":18.2}]),
        )
        .unwrap();
        assert_eq!(out["rows"][0]["cells"][1], 18.2);
    }
}
