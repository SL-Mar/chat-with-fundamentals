//! Price questions use the same closing rules and outward rounding as the review.
//! This path never invokes a model and never sends the private plan to one.
use crate::{
    accounts::{Check, day},
    chat::Ask,
    swing,
    workspace::Workspace,
};
use serde_json::{Value, json};
use std::sync::Arc;

pub fn requested(q: &str) -> bool {
    let q = q.to_lowercase();
    let context = [
        "session",
        "plan",
        "setup",
        "trade",
        "technical",
        "level",
        "direction",
        "breakdown",
        "swing",
        "tendance",
        "trend",
        "séance",
        "seance",
        "scénario",
        "scenario",
        "position",
        "cassure",
        "signal",
        "technique",
        "niveau",
        "breakout",
    ];
    ([
        "invalid",
        "contradict",
        "disprove",
        "break the",
        "negate",
        "cancel",
        "exit",
        "infirm",
        "remettrait en cause",
        "remettre en cause",
        "contredir",
        "annuler",
        "stop",
    ]
    .iter()
    .any(|k| q.contains(k))
        && context.iter().any(|k| q.contains(k)))
        || q.trim() == "invalidation"
}

fn limits(close: f64, high: f64, low: f64, high3: f64, low3: f64) -> Value {
    let scale = if close < 1. { 10000. } else { 100. };
    let up = |x: f64| (x * scale - 1e-8).ceil() / scale;
    let down = |x: f64| (x * scale + 1e-8).floor() / scale;
    json!({"long":{"trigger":up(high),"stop":down(low3)},
        "short":{"trigger":down(low),"stop":up(high3)}})
}
pub fn levels(row: &Value) -> Option<Value> {
    let last = row["bars"].as_array()?.last()?;
    Some(limits(
        row["price"].as_f64()?,
        last["high"].as_f64()?,
        last["low"].as_f64()?,
        row["facts"]["high3"].as_f64()?,
        row["facts"]["low3"].as_f64()?,
    ))
}

fn answer(text: String, source: Value) -> Value {
    let refs = if source.is_null() {
        json!([])
    } else {
        json!([1])
    };
    let docs = if source.is_null() {
        json!([])
    } else {
        json!([source])
    };
    json!({"engine":"rules","text":text,"evidence":docs,"cited":refs,"truncated":false})
}
pub fn standalone(sym: &str, b: &[crate::accounts::Bar]) -> Check<Value> {
    if b.len() < 50 {
        return Err("Load 50 daily bars with highs and lows for this stock.");
    }
    let b = &b[b.len() - 50..];
    if b.iter().any(|x| {
        !day(&x.0)
            || x.2 <= 0.
            || x.6.is_none_or(|l| l <= 0. || l > x.1)
            || x.5.is_none_or(|h| h < x.1 || h > 1e16)
    }) || b
        .windows(2)
        .any(|p| p[0].0 >= p[1].0 || (p[1].1 / p[0].1 - 1.).abs() >= 0.15)
    {
        return Err("Check trading dates, volumes, highs, lows and corporate actions.");
    }
    let t = swing::tape(b)?;
    if t.atr14.is_none_or(|v| v <= 0.) {
        return Err("Insufficient daily range.");
    }
    let prev = swing::tape(&b[..45])?;
    let fast = t.sma20.unwrap();
    let slow = t.sma50.unwrap();
    let slope = fast - prev.sma20.unwrap();
    let side = if t.close > fast && fast > slow && slope > 0. {
        "long"
    } else if t.close < fast && fast < slow && slope < 0. {
        "short"
    } else {
        "mixed"
    };
    let last = &b[49];
    let setup = if side == "mixed" {
        "Mixed"
    } else if side == "long" && t.prior_high20.is_some_and(|h| t.close > h) {
        "Breakout"
    } else if side == "short" && t.prior_low20.is_some_and(|l| t.close < l) {
        "Breakdown"
    } else if if side == "long" {
        last.6.unwrap() <= fast
    } else {
        last.5.unwrap() >= fast
    } {
        "Retest"
    } else if if side == "long" {
        t.week.unwrap() <= 0.
    } else {
        t.week.unwrap() >= 0.
    } {
        "Pullback"
    } else {
        "Continuation"
    };
    let mut result = json!({"date":t.date,"price":t.close,"symbol":sym,"source":"Price history",
        "bars":[{"high":last.5,"low":last.6}],
        "facts":{"side":side,"setup":setup,"fast":fast,"slow":slow,"slope":slope,
            "high3":b[47..].iter().filter_map(|x|x.5).reduce(f64::max),
            "low3":b[47..].iter().filter_map(|x|x.6).reduce(f64::min)}});
    result["levels"] = levels(&result).ok_or("Unable to verify the range.")?;
    Ok(result)
}

fn number(n: &Value) -> String {
    n.as_f64()
        .map(|x| {
            format!("{x:.4}")
                .trim_end_matches('0')
                .trim_end_matches('.')
                .to_string()
        })
        .unwrap_or_else(|| "N/A".into())
}

pub fn explain(a: &Ask, workspace: Option<Arc<Workspace>>) -> Check<Value> {
    if !a.confirmed || a.profiles.len() != 1 {
        return Err("Select a single stock to check its invalidation level.");
    }
    let p = &a.profiles[0];
    let sym = &p.symbol;
    let Some(tape) = a.tapes.get(sym) else {
        return Ok(answer(
            format!(
                "No prices available for {sym}. Load daily bars to calculate an invalidation level."
            ),
            Value::Null,
        ));
    };
    let mut row = None;
    #[cfg(unix)]
    if let Some(ws) = workspace
        && a.local_chart
        && (sym.ends_with(".US") || sym.ends_with(".PA"))
    {
        let data=ws.dialog(json!({"op":"trend_detail","area":if sym.ends_with(".PA"){"fr"}else{"us"},"symbol":sym}))?;
        let r = &data["rows"][0];
        if r["symbol"] != *sym {
            return Err("Trend review unavailable. Refresh this stock.");
        }
        if let Some(problem) = r["problem"].as_str() {
            let rule = "A long setup uses the lowest low of the last three sessions. A short setup uses the highest high. Only a closing price can invalidate the setup.";
            let anomaly = &r["anomaly"];
            if let Some(change) = anomaly["change"].as_f64() {
                let pct = format!("{:+.2}", 100. * change);
                let when = anomaly["date"].as_str().unwrap_or("N/A");
                let text = format!(
                    "Five-session invalidation · level on hold.\n[1] {sym} moved {pct}% on {when}, from {} to {} {}. The last 50 sessions include a move of at least 15%. Check the price and corporate actions before using a level.\n{rule}",
                    number(&anomaly["before"]),
                    number(&anomaly["after"]),
                    p.quote
                );
                return Ok(answer(
                    text,
                    json!({"ref":1,"ticker":sym,"source":r["source"],"as_of":r["date"],"observation":anomaly}),
                ));
            }
            let cause = match problem {
                "Check prices or volume" => "incomplete price or volume data",
                "Split in raw prices" => "split in raw prices",
                "Need 50 daily bars" => "fewer than 50 sessions",
                "Missing or unexpected session" => "missing or unexpected trading session",
                "No recent price range" => "no recent price range",
                "Unverified exchange calendar" => "unverified calendar",
                "No local daily bars" => "no local history",
                _ => problem,
            };
            return Ok(answer(
                format!(
                    "Invalidation on hold for {sym}. Price check for {} · {cause}. Review the data under Trends.\n\n{rule}",
                    tape.date
                ),
                Value::Null,
            ));
        }
        row = Some(r.clone())
    }
    let row = match row {
        Some(r) => r,
        None => standalone(sym, &a.bars)?,
    };
    if row["date"] != tape.date
        || row["price"]
            .as_f64()
            .is_none_or(|v| (v - tape.close).abs() > 1e-6 * tape.close)
    {
        return Err(
            "The latest close differs from the trend review. Refresh prices before comparing levels.",
        );
    }
    let f = &row["facts"];
    let plan = &row["plan"];
    let review = &row["review"];
    let ccy = match sym.rsplit_once('.') {
        Some((_, "US")) => "USD",
        Some((_, "PA")) => "EUR",
        _ => &p.quote,
    };
    let mut evidence = json!({"ref":1,"ticker":sym,"date":tape.date,"close":tape.close,
        "currency":ccy,"source":row["source"],"sma20":f["fast"],"sma50":f["slow"],
        "change_sma20":f["slope"],"low3":f["low3"],"high3":f["high3"]});
    let lead = format!(
        "[1] {sym} · Close on {} · {} {ccy}",
        tape.date,
        number(&row["price"])
    );
    let reason = format!(
        "SMA 20 at {}, SMA 50 at {}. The 20-day average changed by {} {ccy} over five sessions.",
        number(&f["fast"]),
        number(&f["slow"]),
        number(&f["slope"])
    );
    let levels = levels(&row).ok_or("Daily high and low unavailable.")?;
    let mut text = String::new();
    if let Some(side) = plan["side"].as_str() {
        let end = plan["dates"]
            .as_array()
            .and_then(|d| d.last())
            .and_then(Value::as_str)
            .unwrap_or("N/A");
        evidence["horizon"] = plan["days"].clone();
        evidence["until"] = json!(end);
        evidence["trigger"] = plan["trigger"].clone();
        evidence["level"] = review["level"].clone();
        evidence["state"] = review["state"].clone();
        let state = review["state"].as_str().unwrap_or("");
        let condition = if side == "long" {
            "at or below"
        } else {
            "at or above"
        };
        let days = plan["days"].as_u64().unwrap_or(0);
        text = format!("Saved {side} setup for {days} sessions through {end}. ");
        text.push_str(&match state {
            "Watching" | "Confirmed" => format!(
                "A close {condition} {} {ccy} invalidates the setup. {}",
                number(&review["level"]),
                if state == "Confirmed" {
                    "The signal has been confirmed."
                } else {
                    "Confirmation is pending."
                }
            ),
            "Invalidated" => format!(
                "The setup was invalidated at {} {ccy}.",
                number(&review["level"])
            ),
            s if s.starts_with("Check") => {
                "Check the price history. The level remains unchanged.".into()
            }
            _ => "The tracking period has ended. Review the outcome before defining another setup."
                .into(),
        });
    } else {
        let side = f["side"].as_str().unwrap_or("");
        let explain = |s: &str| {
            let (direction, op, cmp, extreme) = if s == "long" {
                ("Bullish", "above", "at or below", "minimum")
            } else {
                ("Bearish", "below", "at or above", "maximum")
            };
            format!(
                "{direction} · A close strictly {op} {} {ccy} confirms the setup. Invalidation requires a close {cmp} {} {ccy} (the {extreme} of the last three sessions).",
                number(&levels[s]["trigger"]),
                number(&levels[s]["stop"])
            )
        };
        evidence["levels"] = levels.clone();
        let q = a.question.to_lowercase().replace('-', " ");
        let horizon = if [
            "deux séances",
            "2 séances",
            "2 session",
            "two session",
            "two day",
            "2 day",
        ]
        .iter()
        .any(|k| q.contains(k))
        {
            2
        } else if [
            "trois séances",
            "3 séances",
            "3 session",
            "three session",
            "three day",
            "3 day",
        ]
        .iter()
        .any(|k| q.contains(k))
        {
            3
        } else if [
            "quatre séances",
            "4 séances",
            "4 session",
            "four session",
            "four day",
            "4 day",
        ]
        .iter()
        .any(|k| q.contains(k))
        {
            4
        } else {
            5
        };
        if matches!(side, "long" | "short") {
            text.push_str(&format!(
                "Trend setup for the next {horizon} sessions.\n{}",
                explain(side)
            ));
        } else {
            text.push_str(&format!("Mixed trend. The directional criteria are unmet. Two conditional setups for the next {horizon} sessions.\n{}\n{}",explain("long"),explain("short")));
        }
        text.push_str(
            "\nThe period includes time waiting for confirmation. Only closing prices count.",
        );
    }
    Ok(answer(format!("{text}\n\n{lead}\n{reason}"), evidence))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::accounts::Bar;
    fn question(step: f64) -> Ask {
        let bars = (0..50)
            .map(|i| {
                let close = 100. + step * (i as f64);
                let d = chrono::NaiveDate::from_ymd_opt(2026, 1, 1).unwrap() + chrono::Days::new(i);
                Bar(
                    d.to_string(),
                    close,
                    100000.,
                    None,
                    Some(close),
                    Some(close + 0.123),
                    Some(close - 0.123),
                )
            })
            .collect::<Vec<_>>();
        let t = swing::tape(&bars).unwrap();
        serde_json::from_value(json!({
            "model":"","question":"Quel scénario pourrait invalider cette tendance à cinq séances ?",
            "profiles":[{"symbol":"FIXTURE.PA","name":"","country":"","sector":"","currency":"EUR","quote":"EUR","updated":"","snapshot":{},"yearly":[],"quarterly":[]}],
            "tapes":{"FIXTURE.PA":t},"bars":bars,"frequency":"yearly","confirmed":true,"history":[]
        })).unwrap()
    }
    #[test]
    fn closing_levels_without_accounts_or_model() {
        for (step, side, trigger, stop) in
            [(1., "long", 149.13, 146.87), (-1., "short", 50.87, 53.13)]
        {
            let a = question(step);
            assert!(requested(&a.question));
            assert!(crate::chat::evidence(&a).is_ok());
            let v = explain(&a, None).unwrap();
            assert_eq!(v["engine"], "rules");
            assert_eq!(v["cited"], json!([1]));
            assert_eq!(
                v["evidence"][0]["levels"][side],
                json!({"trigger":trigger,"stop":stop})
            );
            assert!(v["text"].as_str().unwrap().contains("next 5 sessions"));
        }
        let mut english = question(1.);
        english.question = "What would invalidate this trend over the next three sessions?".into();
        assert!(requested(&english.question));
        assert!(
            explain(&english, None).unwrap()["text"]
                .as_str()
                .unwrap()
                .contains("next 3 sessions")
        );
        let mixed = explain(&question(0.), None).unwrap();
        assert!(mixed["text"].as_str().unwrap().contains("Mixed trend"));
        assert!(!requested("Are margins increasing?"));
    }
    #[test]
    fn refuse_bad_inputs_and_stale_charts() {
        let mut a = question(1.);
        a.bars[49].1 = 500.;
        assert!(explain(&a, None).is_err());
        let mut a = question(1.);
        a.tapes.get_mut("FIXTURE.PA").unwrap().close += 1.;
        assert!(explain(&a, None).is_err());
        a.bars.truncate(49);
        assert!(explain(&a, None).is_err());
    }
}
