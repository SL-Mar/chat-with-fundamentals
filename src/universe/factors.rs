//! A model may name fields and thresholds. Only the server selects members,
//! reads local records, evaluates filters, orders ties and returns evidence.
use super::{Check, Connection, Universe, Value, json, sql};
use crate::{
    accounts::{Period, scorecard},
    chat, views,
};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

const METRICS: [&str; 12] = [
    "fScore",
    "MarketCapitalization",
    "PERatio",
    "PriceBookMRQ",
    "DividendYield",
    "ReturnOnEquityTTM",
    "ReturnOnAssetsTTM",
    "ProfitMargin",
    "RevenueTTM",
    "OperatingMarginTTM",
    "DilutedEpsTTM",
    "QuarterlyRevenueGrowthYOY",
];
const UNSUPPORTED: &str = "I couldn’t verify every condition from the saved accounts. Try ranking by market cap, P/E, ROE, dividend yield or Piotroski F-score.";
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Plan {
    metric: String,
    descending: bool,
    limit: usize,
    filters: Vec<Filter>,
}
#[derive(Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Filter {
    field: String,
    op: String,
    value: f64,
}
impl Plan {
    pub(crate) fn validate(&self) -> Check<()> {
        if !METRICS.contains(&self.metric.as_str())
            || !(1..=20).contains(&self.limit)
            || self.filters.len() > 5
            || self.filters.iter().any(|f| {
                !METRICS.contains(&f.field.as_str())
                    || !matches!(f.op.as_str(), "gte" | "lte" | "gt" | "lt" | "eq")
                    || !f.value.is_finite()
                    || f.value.abs() > 1e16
            })
        {
            return Err(UNSUPPORTED);
        }
        Ok(())
    }
}
const SYSTEM: &str = "Translate a financial ranking request to a query on CURRENT local snapshots. No external tools, no symbols, no SQL. Only rank by a supported field and up to five numeric constraints, all AND. Preserve EVERY number and condition. Percentage metrics and thresholds in percentage points, absolute figures in native units, Piotroski F-score from 0 to 9, limit defaults to 5. Return supported=false on any unrepresented requirement, including industry, currency conversion, history, technicals, risk or news. Do not invent filters. Reply with JSON only.";
pub(crate) async fn plan(client: &reqwest::Client, input: Value) -> Check<Value> {
    let question = input["question"]
        .as_str()
        .filter(|s| !s.trim().is_empty() && s.len() <= 600 && !views::coder::sensitive(s))
        .ok_or(UNSUPPORTED)?;
    let model = input["model"].as_str().ok_or(UNSUPPORTED)?;
    chat::verify(client, model).await?;
    let field = json!({"type":"string","enum":METRICS});
    let schema = json!({"type":"object","properties":{
        "supported":{"type":"boolean"},"metric":field,"descending":{"type":"boolean"},"limit":{"type":"integer","minimum":1,"maximum":20},
        "filters":{"type":"array","maxItems":5,"items":{"type":"object","properties":{"field":field,
        "op":{"type":"string","enum":["gt","gte","lt","lte","eq"]},"value":{"type":"number"}},"required":["field","op","value"]}}},
        "required":["supported","metric","descending","limit","filters"]});
    let mut response = views::structured(
        client,
        model,
        SYSTEM,
        &json!({"question":question}),
        schema,
        440,
        true,
    )
    .await?;
    if response.as_object_mut().and_then(|v| v.remove("supported")) != Some(json!(true)) {
        return Err(UNSUPPORTED);
    }
    let mut plan: Plan = serde_json::from_value(response).map_err(|_| UNSUPPORTED)?;
    reconcile(question, &mut plan)?;
    Ok(json!(plan))
}

// Treat unrequested or missing thresholds as a failed translation. No query
// is executed here. The user sees the interpreted plan before saving a view.
fn reconcile(question: &str, plan: &mut Plan) -> Check<()> {
    plan.validate()?;
    let text = question
        .to_lowercase()
        .replace(['?', '!', ','], " ")
        .replace('%', " percent ");
    let words: Vec<_> = text
        .split_whitespace()
        .map(|w| w.trim_end_matches('.'))
        .collect();
    if words.iter().any(|w| {
        matches!(
            *w,
            "next"
                | "future"
                | "expected"
                | "predicted"
                | "forecast"
                | "forecasts"
                | "projected"
                | "sector"
                | "industry"
                | "technology"
                | "yesterday"
                | "tomorrow"
                | "except"
                | "exclude"
                | "excluding"
                | "without"
                | "not"
                | "or"
        )
    }) {
        return Err(UNSUPPORTED);
    }
    let mut thresholds: Vec<_> = plan.filters.iter().collect();
    let mut limit = None;
    let numbers = [
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    ];
    for (i, word) in words.iter().enumerate() {
        let cleaned = word.trim_start_matches(['>', '<', '=', '≥', '≤']);
        let Some(n) = cleaned
            .parse::<f64>()
            .ok()
            .or_else(|| numbers.iter().position(|v| *v == cleaned).map(|i| i as f64))
        else {
            continue;
        };
        let factor = match words.get(i + 1).copied() {
            Some("million") => 1e6,
            Some("billion") => 1e9,
            Some("trillion") => 1e12,
            _ => 1.,
        };
        let prev = if i == 0 { "" } else { words[i - 1] };
        let prefix = word.strip_suffix(cleaned).unwrap_or_default();
        let relation = if prefix.is_empty() { prev } else { prefix };
        let op = match relation {
            ">=" | "≥" | "least" => Some("gte"),
            "<=" | "≤" | "most" => Some("lte"),
            "<" | "below" | "under" => Some("lt"),
            ">" | "above" | "over" => Some("gt"),
            "=" | "equals" => Some("eq"),
            "than" if i >= 2 && matches!(words[i - 2], "more" | "greater" | "higher") => Some("gt"),
            "than" if i >= 2 && matches!(words[i - 2], "less" | "lower") => Some("lt"),
            _ => None,
        };
        let follows_count = matches!(
            prev,
            "top" | "bottom" | "list" | "select" | "first" | "show"
        ) || matches!(
            words.get(i + 1).copied(),
            Some(
                "names"
                    | "companies"
                    | "stocks"
                    | "largest"
                    | "highest"
                    | "smallest"
                    | "lowest"
                    | "best"
                    | "worst"
            )
        );
        if !follows_count
            && let Some(j) = thresholds
                .iter()
                .position(|t| (t.value - n * factor).abs() < 1e-8 && op.is_none_or(|v| t.op == v))
        {
            thresholds.remove(j);
        } else if (follows_count || i == 0 || matches!(prev, "the" | "me"))
            && (1.0..=20.).contains(&n)
            && n.fract() == 0.0
            && factor == 1.0
            && limit.is_none()
        {
            limit = Some(n as usize);
        } else {
            return Err(UNSUPPORTED);
        }
    }
    if !thresholds.is_empty() {
        return Err(UNSUPPORTED);
    }
    plan.limit = limit.unwrap_or(5);
    if text.contains("lowest to highest")
        || text.contains("ascending")
        || text.contains("low to high")
    {
        plan.descending = false;
    }
    if text.contains("highest to lowest")
        || text.contains("descending")
        || text.contains("high to low")
    {
        plan.descending = true;
    }
    plan.validate()
}

pub(super) fn detail(db: &Connection, symbol: &str) -> Check<Value> {
    const MISSING: &str = "No saved annual statements for this symbol. Check its Universe or open the company accounts first.";
    if !crate::accounts::symbol(symbol) {
        return Err(MISSING);
    }
    let raw: String = db
        .query_row(
            "SELECT body FROM cache WHERE source='accounts' AND symbol=?",
            [symbol],
            |row| row.get(0),
        )
        .map_err(|_| MISSING)?;
    let profile: Value = serde_json::from_str(&raw).map_err(|_| MISSING)?;
    if profile["symbol"] != symbol {
        return Err(MISSING);
    }
    let years: Vec<Period> =
        serde_json::from_value(profile["yearly"].clone()).map_err(|_| MISSING)?;
    Ok(json!({"symbol":symbol,"card":scorecard(&years)}))
}

fn metric(profile: &Value, field: &str, card: &Value) -> Option<f64> {
    if field == "fScore" {
        return card["value"].as_f64();
    }
    let x = profile["snapshot"][field].as_f64()?;
    match field {
        "DividendYield" if !crate::market::yields::eligible(x) => None,
        "DividendYield"
        | "ReturnOnEquityTTM"
        | "ReturnOnAssetsTTM"
        | "ProfitMargin"
        | "OperatingMarginTTM"
        | "QuarterlyRevenueGrowthYOY" => Some(x * 100.),
        "MarketCapitalization" | "PriceBookMRQ" | "PERatio" if x <= 0. => None,
        _ => Some(x),
    }
    .filter(|n| n.is_finite())
}

pub(super) fn query(db: &Connection, id: &str, plan: Plan) -> Check<Value> {
    plan.validate()?;
    let u = Universe::fetch(db, id)?;
    let mut fields = vec![plan.metric.as_str()];
    for f in &plan.filters {
        if !fields.contains(&f.field.as_str()) {
            fields.push(&f.field);
        }
    }
    let mut stmt=sql(db.prepare("SELECT m.symbol,c.asof,c.body FROM members m LEFT JOIN cache c ON c.symbol=m.symbol AND c.source='accounts' WHERE m.universe=? ORDER BY m.symbol"))?;
    let mut rows = sql(stmt.query([id]))?;
    let mut ranked = Vec::new();
    let (mut total, mut usable, mut saved) = (0, 0, 0);
    let mut missing = Vec::new();
    while let Some(row) = sql(rows.next())? {
        total += 1;
        let s: String = sql(row.get(0))?;
        let (Ok(asof), Ok(raw)) = (row.get::<_, String>(1), row.get::<_, String>(2)) else {
            continue;
        };
        let Ok(profile) = serde_json::from_str::<Value>(&raw) else {
            continue;
        };
        if profile["symbol"] != s || !crate::accounts::day(&asof) {
            continue;
        }
        saved += 1;
        let card = if fields.contains(&"fScore") {
            let years: Vec<Period> =
                serde_json::from_value(profile["yearly"].clone()).unwrap_or_default();
            scorecard(&years)
        } else {
            Value::Null
        };
        let values: BTreeMap<_, _> = fields
            .iter()
            .filter_map(|&k| metric(&profile, k, &card).map(|v| (k, v)))
            .collect();
        if values.len() != fields.len() {
            if !card.is_null() && card["value"].is_null() && missing.len() < 5 {
                missing.push(json!({"symbol":s,"card":card}));
            }
            continue;
        }
        usable += 1;
        if !plan.filters.iter().all(|f| {
            let x = values[f.field.as_str()];
            match f.op.as_str() {
                "gt" => x > f.value,
                "lt" => x < f.value,
                "gte" => x >= f.value,
                "lte" => x <= f.value,
                _ => x == f.value,
            }
        }) {
            continue;
        }
        let score = values[plan.metric.as_str()];
        ranked.push((score,json!({"symbol":s,"asof":asof,"company":profile["name"],"quote":profile["quote"],"currency":profile["currency"],"values":values,"card":card})));
    }
    // Stable sort preserves alphabetical order of ties.
    ranked.sort_by(|a, b| {
        if plan.descending {
            b.0.total_cmp(&a.0)
        } else {
            a.0.total_cmp(&b.0)
        }
    });
    let count = ranked.len();
    let result: Vec<_> = ranked
        .into_iter()
        .take(plan.limit)
        .map(|(_, r)| r)
        .collect();
    Ok(
        json!({"universe":u,"plan":plan,"members":total,"saved":saved,"usable":usable,"matched":count,"rows":result,"fields":fields,"missing":missing}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ranking_requires_all_numbers_and_explicit_order() {
        let mut p:Plan=serde_json::from_value(json!({"metric":"PriceBookMRQ","descending":true,"limit":5,"filters":[{"field":"DividendYield","op":"gt","value":4.}]})).unwrap();
        reconcile(
            "3 names with a dividend yield above 4% ranked by price to book from lowest to highest",
            &mut p,
        )
        .unwrap();
        assert_eq!(p.limit, 3);
        assert!(!p.descending);
        assert!(reconcile("3 names ranked by price to book", &mut p).is_err());
        assert!(
            reconcile(
                "3 names with a dividend yield below 4% ranked by price to book",
                &mut p
            )
            .is_err()
        );
        assert!(reconcile("3 names with yield above 4% and P/E below 12", &mut p).is_err());
        assert!(reconcile("Select three technology stocks with yield above 4%", &mut p).is_err());
    }
}
