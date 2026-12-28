use super::{Call, Query, yields};
use crate::accounts::{Check, num, string, symbol};
use chrono::Utc;
use serde_json::{Value, json};
use std::collections::BTreeSet;

const EMPTY: &str = "No verifiable rows for this question. Check the symbol, filters and dates.";
pub(super) fn label(key: &str) -> &'static str {
    match key {
        "market_capitalization" => "market cap",
        "adjusted_close" => "adjusted close",
        "dividend_yield" => "dividend yield",
        "earnings_share" => "earnings per share",
        "avgvol_1d" => "daily volume",
        "avgvol_200d" => "200-day average volume",
        "refund_1d_p" => "one-day return",
        "refund_5d_p" => "five-day return",
        _ => "value",
    }
}

fn table(columns: &[&str], rows: Vec<Value>, note: &str) -> Check<Value> {
    if rows.is_empty() {
        return Err(EMPTY);
    }
    Ok(json!({"columns":columns,"rows":rows,"note":note}))
}
fn text(row: &Value, keys: &[&str]) -> String {
    keys.iter()
        .map(|k| string(&row[k]))
        .find(|v| !v.is_empty())
        .unwrap_or_default()
}
fn matches_filters(row: &Value, q: &Query) -> bool {
    q.filters.iter().all(|f| {
        let v = &row[&f.field];
        if matches!(f.field.as_str(), "sector" | "industry") {
            return string(v).eq_ignore_ascii_case(f.value.trim());
        }
        let (Some(a), Ok(b)) = (num(v), f.value.trim().parse::<f64>()) else {
            return false;
        };
        match f.op.as_str() {
            "=" => a == b,
            "<" => a < b,
            ">" => a > b,
            "<=" => a <= b,
            ">=" => a >= b,
            _ => false,
        }
    })
}
fn screen(q: &Query, data: &[Value]) -> Check<Value> {
    let mut ranked = Vec::new();
    let mut currencies = BTreeSet::new();
    let money = matches!(
        q.metric.as_str(),
        "market_capitalization" | "adjusted_close" | "earnings_share"
    );
    let yield_rank = q.metric == "dividend_yield";
    let mut invalid_yields = 0;
    for row in data {
        let on_exchange = if yield_rank && q.subject == "US" {
            yields::us_listing(row)
        } else {
            string(&row["exchange"]).eq_ignore_ascii_case(&q.subject)
        };
        if !on_exchange || !matches_filters(row, q) {
            continue;
        }
        let ticker = format!(
            "{}.{}",
            string(&row["code"]).to_ascii_uppercase(),
            q.subject
        );
        if !symbol(&ticker) {
            continue;
        }
        let number = num(&row[&q.metric]);
        if yield_rank && !number.is_some_and(yields::eligible) {
            invalid_yields += 1;
            continue;
        }
        let Some(n) = number else {
            continue;
        };
        if q.metric == "market_capitalization" && n <= 0. {
            continue;
        }
        if money {
            let c = text(row, &["currency_symbol", "currency", "currency_code"]).to_uppercase();
            currencies.insert(match c.as_str() {
                "€" => "EUR".into(),
                "$" if q.subject == "US" => "USD".into(),
                _ => c,
            });
        }
        let figure = if yield_rank { n * 100. } else { n };
        ranked.push((figure, ticker, row));
    }
    if currencies.len() > 1 {
        return Err(
            "The screener returned mixed or incomplete currencies. Choose a single-currency listing venue.",
        );
    }
    ranked.sort_by(|a, b| {
        let cmp = a.0.total_cmp(&b.0);
        (if q.direction == "asc" {
            cmp
        } else {
            cmp.reverse()
        })
        .then_with(|| a.1.cmp(&b.1))
    });
    let unit = if money {
        currencies.into_iter().next().unwrap_or_default()
    } else if q.metric == "dividend_yield" || q.metric.ends_with("_p") {
        "%".into()
    } else {
        "shares".into()
    };
    let mut seen = BTreeSet::new();
    let mut rows = vec![];
    for (n, ticker, row) in ranked {
        if !seen.insert(ticker.clone()) {
            continue;
        }
        rows.push(json!({"ticker":ticker,"cells":[string(&row["name"]),n,string(&row["sector"])]}));
        if rows.len() == q.limit {
            break;
        }
    }
    let mut note = if yield_rank {
        if rows.is_empty() {
            return Err(
                "No listings met the dividend yield screen. Check the venue and filters. CWF skips missing and out-of-range yields.",
            );
        }
        String::from(
            "CWF excludes extreme yields, including some genuine payouts. Dividend payments have not been independently checked.",
        )
    } else {
        String::from(
            "Latest provider snapshot, ranked by listing. The request time is not a market close.",
        )
    };
    if invalid_yields > 0 {
        note.push_str(&format!(
            " CWF skipped {invalid_yields} missing or out-of-range yield values."
        ));
    }
    if rows.len() < q.limit {
        note.push_str(" Fewer matching listings than requested.");
    }
    if money && unit.is_empty() {
        note.push_str(" Currency not supplied. Values are in provider units.");
    }
    let mut out = table(&["Company", label(&q.metric), "Sector"], rows, &note)?;
    out["unit"] = json!(unit);
    Ok(out)
}

fn fundamentals(data: &Value) -> Check<Value> {
    let mut rows = vec![];
    for group in ["Highlights", "Valuation"] {
        if let Some(fields) = data[group].as_object() {
            for (key, value) in fields {
                if let Some(n) = num(value) {
                    rows.push(json!({"cells":[key,n,group]}));
                }
            }
        }
    }
    let general = &data["General"];
    table(
        &["Field", "Value", "Source"],
        rows,
        &format!(
            "{} · {} · Raw EODHD units. Ratios and yields are unscaled. Updated {}.",
            string(&general["Name"]),
            string(&general["CurrencyCode"]),
            general["UpdatedAt"].as_str().unwrap_or("date unavailable")
        ),
    )
}
fn clean(v: &Value) -> Value {
    if v.is_number() {
        v.clone()
    } else if v.is_string() {
        json!(string(v))
    } else {
        Value::Null
    }
}

pub(super) fn format(q: &Query, call: &Call, raw: &Value) -> Check<Value> {
    let data = raw.get("data").unwrap_or(raw);
    let mut out = match q.tool.as_str() {
        "fundamentals" => fundamentals(data)?,
        "screen" => screen(q, data.as_array().ok_or(EMPTY)?)?,
        tool => {
            let list = data
                .get("earnings")
                .unwrap_or(data)
                .as_array()
                .ok_or(EMPTY)?;
            let (columns, fields): (&[&str], &[&str]) = match tool {
                "prices" => (
                    &["Session", "Close", "Volume", "High", "Low"],
                    &["date", "close", "volume", "high", "low"],
                ),
                "dividends" => (
                    &["Ex-date", "Dividend", "Currency", "Payment"],
                    &["date", "value", "currency", "paymentDate"],
                ),
                "splits" => (&["Date", "Split"], &["date", "split"]),
                "news" => (&["Published", "Headline"], &["date", "title"]),
                "search" => (
                    &["Company", "Type", "Currency"],
                    &["Name", "Type", "Currency"],
                ),
                "macro" => (&["Observation", "Value"], &["Date", "Value"]),
                "earnings" => (
                    &["Report date", "Quarter end", "EPS estimate", "Currency"],
                    &["report_date", "date", "estimate", "currency"],
                ),
                _ => return Err(EMPTY),
            };
            let mut rows = Vec::new();
            for record in list {
                let mut row = json!({});
                if tool == "search" {
                    let t = format!(
                        "{}.{}",
                        string(&record["Code"]),
                        string(&record["Exchange"])
                    )
                    .to_ascii_uppercase();
                    if !symbol(&t) {
                        continue;
                    }
                    row["ticker"] = json!(t);
                }
                if tool == "earnings" && !string(&record["code"]).eq_ignore_ascii_case(&q.subject) {
                    continue;
                }
                let cells = fields.iter().map(|k| clean(&record[k])).collect::<Vec<_>>();
                if cells[0].as_str().unwrap_or("").is_empty()
                    || (!matches!(tool, "earnings" | "search") && cells[1].is_null())
                {
                    continue;
                }
                if !matches!(tool, "search" | "macro") {
                    let date = cells[0].as_str().unwrap_or("").get(..10).unwrap_or("");
                    if date < call.args["start_date"].as_str().unwrap_or("")
                        || date > call.args["end_date"].as_str().unwrap_or("")
                    {
                        continue;
                    }
                }
                row["cells"] = json!(cells);
                rows.push(row);
            }
            if tool != "search" {
                rows.sort_by(|a, b| {
                    let cmp = a["cells"][0].as_str().cmp(&b["cells"][0].as_str());
                    if tool == "earnings" {
                        cmp
                    } else {
                        cmp.reverse()
                    }
                });
            }
            rows.truncate(q.limit);
            table(columns, rows, "")?
        }
    };
    out["name"] = json!(call.name);
    let count = out["rows"].as_array().map_or(0, Vec::len);
    out["title"] = if q.metric == "dividend_yield" && count < q.limit {
        json!(format!("Dividend yield · {count} of {} requested", q.limit))
    } else {
        json!(call.title)
    };
    out["scope"] = json!(call.scope);
    out["retrieved"] = json!(Utc::now().format("%Y-%m-%d %H:%M UTC").to_string());
    Ok(out)
}
