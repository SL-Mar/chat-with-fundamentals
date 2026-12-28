//! Chat market questions. A planner can propose one typed read.
//! Only a reviewed request can call EODHD. Numbers come from the tool.
mod results;
mod transport;
pub(crate) mod yields;
use crate::{
    accounts::{Check, symbol},
    chat, credential, views,
};
use chrono::{Days, NaiveDate, Utc};
use reqwest::Client;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

const INVALID: &str = "I couldn't map that to a single market lookup. Specify one exchange or ticker, a metric and a period.";
const FIELDS: &[&str] = &[
    "market_capitalization",
    "adjusted_close",
    "dividend_yield",
    "earnings_share",
    "avgvol_1d",
    "avgvol_200d",
    "refund_1d_p",
    "refund_5d_p",
];
const TOOLS: &[&str] = &[
    "screen",
    "prices",
    "fundamentals",
    "search",
    "news",
    "earnings",
    "splits",
    "dividends",
    "macro",
    "clarify",
];
const GUIDE: &str = r#"You plan one read of the EODHD market database. Return only a single JSON object with fields tool, subject, metric, direction, limit, start, end and filters. Never answer from memory.
Choose exactly one task by setting "tool" to one of these words.
screen ranks securities on one listing venue. Set subject to the exchange code (PA for France, US for the United States, LSE for London), direction desc for largest or asc for smallest. Choose metric market_capitalization for largest companies, refund_1d_p or refund_5d_p for one or five day price change, avgvol_1d or avgvol_200d for volume, adjusted_close for price, earnings_share for EPS or dividend_yield for yield. Optional filters can compare these numeric fields in base units (5% yield is 0.05, 1 billion is 1000000000) or match sector/industry.
search finds a ticker using a company name as subject. Use this when the ticker is unknown.
prices, dividends, splits, news, earnings and fundamentals each require one exchange-qualified ticker as subject, like MC.PA or AAPL.US. Fundamentals returns highlights and valuation. Use ISO dates for start and end only when specifically requested, only for prices, dividends, splits, news or upcoming earnings.
macro takes an ISO3 country (FRA, USA, etc.) as subject and one metric from gdp_current_usd, gdp_per_capita_usd, gdp_growth_annual, inflation_consumer_prices_annual, population_total, unemployment_total_percent.
Set limit to the number requested (1 to 20, default 5). Keep unused strings empty and unused filters empty. No code, URLs, credentials or private details. Use clarify with an English question in subject only when no single tool can meet the constraints. Never omit filters.
Examples
Largest 4 US tech companies
{"tool":"screen","subject":"US","metric":"market_capitalization","direction":"desc","limit":4,"filters":[{"field":"sector","op":"=","value":"Technology"}],"start":"","end":""}
Best two dividend yields on Euronext Paris
{"tool":"screen","subject":"PA","metric":"dividend_yield","direction":"desc","limit":2,"filters":[],"start":"","end":""}
Latest payout from AAPL.US
{"tool":"dividends","subject":"AAPL.US","metric":"","direction":"","limit":1,"filters":[],"start":"","end":""}
GDP growth in Germany
{"tool":"macro","subject":"DEU","metric":"gdp_growth_annual","direction":"","limit":5,"filters":[],"start":"","end":""}
Use only the relevant values from the user's actual question."#;

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Filter {
    field: String,
    op: String,
    value: String,
}

#[derive(Debug, Default, Clone, Deserialize, Serialize)]
#[serde(default, deny_unknown_fields)]
struct Query {
    tool: String,
    subject: String,
    metric: String,
    direction: String,
    limit: usize,
    start: String,
    end: String,
    filters: Vec<Filter>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    pub(crate) ticket: Option<u32>,
    #[serde(default)]
    model: String,
    #[serde(default)]
    question: String,
    #[serde(default)]
    focus: String,
    #[serde(default)]
    area: String,
    query: Option<Query>,
    #[serde(default)]
    hosted: bool,
    #[serde(default)]
    confirmed: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Confirm {
    query: Query,
    confirmed: bool,
    units: u32,
}
struct Call {
    name: &'static str,
    args: Value,
    units: u32,
    title: String,
    scope: String,
}
fn schema() -> Value {
    let string = json!({"type":"string"});
    json!({"type":"object","additionalProperties":false,
        "properties":{"tool":{"type":"string","enum":TOOLS},"subject":string,
            "metric":string,"direction":{"type":"string","enum":["","asc","desc"]},
            "limit":{"type":"integer","minimum":1,"maximum":20},"start":string,"end":string,
            "filters":{"type":"array","maxItems":5,"items":{"type":"object","additionalProperties":false,
                 "properties":{"field":string,"op":{"type":"string","enum":["=","<",">","<=",">="]},"value":string},
                 "required":["field","op","value"]}}},
        "required":["tool","subject","metric","direction","limit","start","end","filters"]})
}

fn bounded_text(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 72
        && s.chars()
            .all(|ch| ch.is_alphanumeric() || " .'&,-".contains(ch))
        && !views::coder::sensitive(s)
}

fn window(q: &Query) -> Check<(String, String)> {
    let today = Utc::now().date_naive();
    let date = |s: &str, d| {
        if s.is_empty() {
            Ok(d)
        } else {
            NaiveDate::parse_from_str(s, "%Y-%m-%d").map_err(|_| INVALID)
        }
    };
    let future = q.tool == "earnings";
    let span = match q.tool.as_str() {
        "news" => 30,
        "dividends" | "splits" => 730,
        "earnings" => 90,
        _ => 60,
    };
    let end = date(
        &q.end,
        if future {
            today + Days::new(span)
        } else {
            today
        },
    )?;
    let start = date(
        &q.start,
        if future {
            today
        } else {
            end.checked_sub_days(Days::new(span)).ok_or(INVALID)?
        },
    )?;
    if end < start
        || end - start > chrono::Duration::days(if future { 180 } else { 3660 })
        || start < NaiveDate::from_ymd_opt(1900, 1, 1).unwrap()
        || end > today + Days::new(if future { 366 } else { 0 })
    {
        return Err(
            "Choose a valid date range. Use up to 180 days for earnings or ten years of history.",
        );
    }
    Ok((start.to_string(), end.to_string()))
}

impl Query {
    fn build(&self) -> Check<Call> {
        let s = &self.subject;
        let tool = self.tool.as_str();
        let k = self.limit;
        if !(1..=20).contains(&k)
            || self.filters.len() > 5
            || views::coder::sensitive(s)
            || (tool != "screen" && (!self.filters.is_empty() || !self.direction.is_empty()))
            || (!matches!(tool, "screen" | "macro") && !self.metric.is_empty())
            || (matches!(tool, "screen" | "search" | "macro" | "fundamentals")
                && (!self.start.is_empty() || !self.end.is_empty()))
        {
            return Err(INVALID);
        }
        let mut scope = s.clone();
        let (name, units, title, args) = match tool {
            "screen" => {
                if !(2..=8).contains(&s.len())
                    || !s.bytes().all(|b| b.is_ascii_uppercase())
                    || !FIELDS.contains(&self.metric.as_str())
                    || !matches!(self.direction.as_str(), "desc" | "asc")
                {
                    return Err(INVALID);
                }
                let mut filters = vec![json!(["exchange", "=", s.to_ascii_lowercase()])];
                if self.metric == "market_capitalization" {
                    filters.push(json!(["market_capitalization", ">", 0]));
                }
                for f in &self.filters {
                    let val = f.value.trim();
                    if matches!(f.field.as_str(), "sector" | "industry")
                        && f.op == "="
                        && bounded_text(val)
                    {
                        filters.push(json!([
                            f.field,
                            if val.contains(' ') { "match" } else { "=" },
                            val
                        ]));
                    } else if FIELDS.contains(&f.field.as_str())
                        && matches!(f.op.as_str(), "=" | "<" | ">" | "<=" | ">=")
                    {
                        let number = val
                            .parse::<f64>()
                            .ok()
                            .filter(|v| v.is_finite() && v.abs() < 1e18)
                            .ok_or(INVALID)?;
                        filters.push(json!([f.field, f.op, number]));
                    } else {
                        return Err(INVALID);
                    }
                }
                let mut limit = k;
                scope = match s.as_str() {
                    "PA" => "Paris (.PA) listings, regardless of headquarters".into(),
                    "US" => "US exchange listings".into(),
                    _ => format!("{s} listings"),
                };
                if self.metric == "dividend_yield" {
                    // Reserve room in this one read for duplicate or malformed listings.
                    limit = (k * 5).clamp(25, 100);
                    scope = yields::apply(self, &mut filters, &scope)?;
                }
                let title = format!(
                    "{} {k} by {}",
                    if self.direction == "desc" {
                        "Top"
                    } else {
                        "Bottom"
                    },
                    results::label(&self.metric)
                );
                (
                    "stock_screener",
                    5,
                    title,
                    json!({"filters":filters,"sort":format!("{}.{}",self.metric,self.direction),"limit":limit}),
                )
            }
            "search" if bounded_text(s) => (
                "get_stocks_from_search",
                1,
                "Company search".into(),
                json!({"query":s,"limit":k}),
            ),
            "macro"
                if s.len() == 3
                    && s.bytes().all(|c| c.is_ascii_uppercase())
                    && matches!(
                        self.metric.as_str(),
                        "gdp_current_usd"
                            | "gdp_per_capita_usd"
                            | "gdp_growth_annual"
                            | "inflation_consumer_prices_annual"
                            | "population_total"
                            | "unemployment_total_percent"
                    ) =>
            {
                (
                    "get_macro_indicator",
                    10,
                    self.metric.replace('_', " "),
                    json!({"country":s,"indicator":self.metric}),
                )
            }
            _ if !symbol(s) => return Err(INVALID),
            "fundamentals" => (
                "get_fundamentals_data",
                20,
                "Highlights and valuation".into(),
                json!({"ticker":s,"sections":["Highlights","Valuation"],"include_financials":false}),
            ),
            _ => {
                let (start, end) = window(self)?;
                scope = format!("{s} · {start} to {end}");
                let mut args = json!({"start_date":start,"end_date":end,"ticker":s});
                let (name, units, title) = match tool {
                    "prices" => {
                        args["order"] = json!("d");
                        ("get_historical_stock_prices", 1, "Daily prices")
                    }
                    "dividends" => ("get_historical_dividends", 1, "Dividends"),
                    "splits" => ("get_historical_splits", 1, "Share splits"),
                    "news" => {
                        args["limit"] = json!(k);
                        ("get_company_news", 5, "News")
                    }
                    "earnings" => {
                        args.as_object_mut().unwrap().remove("ticker");
                        args["symbols"] = json!([s]);
                        ("get_upcoming_earnings", 1, "Earnings calendar")
                    }
                    _ => return Err(INVALID),
                };
                (name, units, title.into(), args)
            }
        };
        Ok(Call {
            name,
            units,
            title,
            scope,
            args,
        })
    }
    fn preview(&self) -> Check<Value> {
        let c = self.build()?;
        Ok(
            json!({"query":self,"name":c.name,"args":c.args,"units":c.units,"title":c.title,"scope":c.scope}),
        )
    }
}

// An explicit venue in a question takes precedence over the sidebar.
pub(crate) fn venue(text: &str) -> Option<&'static str> {
    let lower = text
        .to_ascii_lowercase()
        .replace("u.s.", "us")
        .replace("united states", "usa");
    let words: Vec<_> = lower.split(|c: char| !c.is_alphabetic()).collect();
    let fr = words.iter().any(|w| {
        matches!(
            *w,
            "french" | "france" | "paris" | "françaises" | "française"
        )
    });
    let us = words.iter().any(|w| matches!(*w, "american" | "usa"))
        || text.split(|c: char| !c.is_alphabetic()).any(|w| w == "US")
        || lower.starts_with("us ")
        || [
            " us stock",
            " us tech",
            " us compan",
            " us market",
            " us cap",
            " us dividend",
            " us equit",
        ]
        .iter()
        .any(|phrase| lower.contains(phrase));
    match (fr, us) {
        (true, false) => Some("fr"),
        (false, true) => Some("us"),
        _ => None,
    }
}

fn validate_venue(input: &Value, explicit: Option<&str>) -> Check<()> {
    if input["tool"] == "screen" {
        let subject = input["subject"]
            .as_str()
            .unwrap_or_default()
            .to_ascii_uppercase();
        if matches!(explicit, Some("us")) && subject != "US"
            || matches!(explicit, Some("fr")) && subject != "PA"
        {
            return Err(
                "The model proposed a different exchange. Specify one listing venue. No lookup was sent.",
            );
        }
    }
    Ok(())
}

pub(crate) fn saved_question(source: &Value) -> Check<Value> {
    let question = source["text"].as_str().ok_or(INVALID)?.trim();
    let query: Query = serde_json::from_value(source["query"].clone()).map_err(|_| INVALID)?;
    query.build()?;
    let body = json!({"text":question,"query":query});
    if question.is_empty()
        || question.chars().count() > 850
        || views::coder::sensitive(question)
        || credential::local().is_some_and(|k| body.to_string().contains(k.as_str()))
        || credential::coder().is_some_and(|k| body.to_string().contains(k.as_str()))
    {
        return Err("Keep credentials out of saved questions.");
    }
    Ok(body)
}

pub(crate) async fn plan(client: &Client, r: Request) -> Check<Value> {
    if let Some(q) = r.query {
        if r.hosted || r.confirmed || !r.question.is_empty() || !r.model.is_empty() {
            return Err(INVALID);
        }
        return q.preview();
    }
    if r.question.trim().is_empty()
        || r.question.chars().count() > 850
        || views::coder::sensitive(&r.question)
        || (!r.focus.is_empty() && !symbol(&r.focus))
        || !matches!(r.area.as_str(), "us" | "fr")
    {
        return Err("Use a short market question without credentials.");
    }
    let explicit = venue(&r.question);
    let input = json!({"question":r.question,"active_market":explicit.unwrap_or(&r.area),"selected_symbol":r.focus,"today":Utc::now().date_naive().to_string()});
    if credential::local().is_some_and(|k| input.to_string().contains(k.as_str()))
        || credential::coder().is_some_and(|k| input.to_string().contains(k.as_str()))
    {
        return Err("Keep credentials out of prompts.");
    }
    let proposed = if r.hosted {
        if !r.confirmed {
            return Ok(json!({"preview":input}));
        }
        views::coder::market_plan(client, &r.model, GUIDE, input, schema()).await?
    } else {
        chat::verify(client, &r.model).await?;
        views::structured(client, &r.model, GUIDE, &input, schema(), 560, false).await?
    };
    validate_venue(&proposed, explicit)?;
    review_proposal(proposed)
}

fn review_proposal(proposed: Value) -> Check<Value> {
    let mut q: Query = serde_json::from_value(proposed).map_err(|_| INVALID)?;
    // Some planners echo today's date for a current snapshot. Never discard
    // a historical date, numeric constraint, or unsupported indicator.
    if matches!(
        q.tool.as_str(),
        "screen" | "search" | "macro" | "fundamentals"
    ) && q.end == Utc::now().date_naive().to_string()
        && q.start.is_empty()
    {
        q.end.clear();
    }
    if matches!(
        (q.tool.as_str(), q.metric.as_str()),
        ("dividends", "dividend_paid" | "dividend" | "dividends")
            | ("prices", "price" | "close" | "volume")
            | ("splits", "split")
            | ("news", "headlines")
    ) {
        q.metric.clear();
    }
    if !matches!(q.tool.as_str(), "search" | "clarify") {
        q.subject.make_ascii_uppercase();
    }
    if q.tool != "screen" && matches!(q.direction.as_str(), "asc" | "desc") {
        q.direction.clear();
    }
    if q.tool == "clarify" {
        return Ok(json!({"clarify":q.subject.chars().take(180).collect::<String>()}));
    }
    q.preview()
}
pub(crate) async fn execute(client: &Client, confirmation: Confirm) -> Check<Value> {
    let q = confirmation.query;
    let call = q.build()?;
    if !confirmation.confirmed || confirmation.units != call.units {
        return Err("Review the EODHD data cost first.");
    }
    let key = credential::local().ok_or("Save your EODHD key in Settings first.")?;
    let data = transport::run(client, key.as_str(), &call).await?;
    results::format(&q, &call, &data)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn france() -> Query {
        Query {
            tool: "screen".into(),
            subject: "PA".into(),
            limit: 5,
            metric: "market_capitalization".into(),
            direction: "desc".into(),
            ..Default::default()
        }
    }
    #[test]
    fn venue_override_blocks_an_unintended_market_before_review() {
        let us = venue("Which five US technology stocks have the highest dividend yield?");
        assert_eq!(us, Some("us"));
        assert!(validate_venue(&json!(france()), us).is_err());
        assert_eq!(venue("Tell us the biggest French caps"), Some("fr"));
        assert_eq!(venue("Compare American and French banks"), None);
        assert!(validate_venue(&json!(france()), Some("fr")).is_ok());
    }
    #[test]
    fn accept_current_snapshot_hints_but_never_turn_historical_into_current() {
        let mut plan = json!(france());
        plan["end"] = json!(Utc::now().date_naive().to_string());
        assert_eq!(
            review_proposal(plan.clone()).unwrap()["name"],
            "stock_screener"
        );
        plan["end"] = json!("2001-02-13");
        assert!(review_proposal(plan).is_err());
        let plan = json!({"tool":"dividends","subject":"mc.pa","direction":"asc","metric":"dividend_paid","limit":1});
        assert_eq!(review_proposal(plan).unwrap()["args"]["ticker"], "MC.PA");
    }
    #[test]
    fn paris_ranks_clean_caps_excludes_non_paris_missing_and_duplicate_rows() {
        let q = france();
        let c = q.build().unwrap();
        assert_eq!((c.name, c.units), ("stock_screener", 5));
        assert_eq!(
            c.args,
            json!({"filters":[["exchange","=","pa"],["market_capitalization",">",0]],"sort":"market_capitalization.desc","limit":5})
        );
        let rows = json!({"data":[
            {"exchange":"US","code":"LARGE","market_capitalization":5000,"currency_symbol":"$"},
            {"exchange":"PA","code":"SMALL","market_capitalization":-1},
            {"exchange":"PA","code":"NONE"},
            {"exchange":"PA","code":"LO","market_capitalization":200,"currency_symbol":"€"},
            {"exchange":"PA","code":"LO","market_capitalization":198,"currency_symbol":"EUR"},
            {"exchange":"pa","code":"HI","market_capitalization":"400","currency_symbol":"EUR"}
        ]});
        let v = results::format(&q, &c, &rows).unwrap();
        assert_eq!(v["rows"].as_array().unwrap().len(), 2);
        assert_eq!(v["rows"][0]["ticker"], "HI.PA");
        assert_eq!(v["rows"][1]["cells"][1], 200.);
        assert_eq!(v["unit"], "EUR");
        let mut mixed = rows;
        mixed["data"][3]["currency_symbol"] = json!("USD");
        assert!(results::format(&q, &c, &mixed).is_err());
    }
    #[test]
    fn bounded_screens_check_filters_locally_and_sort_both_directions() {
        let q = Query {
            subject: "US".into(),
            direction: "asc".into(),
            limit: 1,
            filters: vec![Filter {
                field: "sector".into(),
                op: "=".into(),
                value: "Real Estate".into(),
            }],
            ..france()
        };
        let c = q.build().unwrap();
        assert_eq!(
            c.args["filters"][2],
            json!(["sector", "match", "Real Estate"])
        );
        let out = results::format(
            &q,
            &c,
            &json!([
                {"exchange":"US","code":"SMALL","market_capitalization":10,"sector":"Tech"},
                {"exchange":"US","code":"BIG","market_capitalization":80,"sector":"Real Estate"},
                {"exchange":"US","code":"OK","market_capitalization":20,"sector":"Real Estate"}
            ]),
        )
        .unwrap();
        assert_eq!(out["rows"][0]["ticker"], "OK.US");
        assert_eq!(out["rows"].as_array().unwrap().len(), 1);
    }
    #[test]
    fn all_tool_calls_are_read_only_typed_and_costed() {
        for (name, cost) in [
            ("search", 1),
            ("prices", 1),
            ("splits", 1),
            ("dividends", 1),
            ("news", 5),
            ("earnings", 1),
            ("fundamentals", 20),
            ("macro", 10),
        ] {
            let mut q = Query {
                tool: name.into(),
                subject: "AF.PA".into(),
                limit: 5,
                ..Default::default()
            };
            if name == "macro" {
                q.subject = "FRA".into();
                q.metric = "gdp_growth_annual".into();
            }
            let call = q.build().unwrap();
            assert_eq!(call.units, cost);
            assert!(!call.args.to_string().contains("api_token"));
            if name == "fundamentals" {
                assert_eq!(call.args["include_financials"], false);
            }
        }
        let mut q = france();
        for bad in [
            "exec",
            "tools/call",
            "get_user_info",
            "send_email",
            "url",
            "report",
            "stream",
            "bulk",
        ] {
            q.tool = bad.into();
            assert!(q.build().is_err());
        }
        assert!(serde_json::from_value::<Query>(json!({"api_token":"invalid"})).is_err());
        assert!(
            Query {
                limit: 21,
                ..france()
            }
            .build()
            .is_err()
        );
        assert!(
            Query {
                subject: "https://invalid.invalid".into(),
                ..france()
            }
            .build()
            .is_err()
        );
        assert!(
            Query {
                metric: "made_up".into(),
                ..france()
            }
            .build()
            .is_err()
        );
    }
    #[tokio::test]
    async fn review_never_requires_credentials_and_mismatched_confirmation_is_rejected() {
        let c = Client::new();
        let input: Request = serde_json::from_value(json!({"query":france()})).unwrap();
        let p = plan(&c, input).await.unwrap();
        assert_eq!(p["name"], "stock_screener");
        for (confirmed, units) in [(true, 1), (false, 5)] {
            assert_eq!(
                execute(
                    &c,
                    Confirm {
                        query: france(),
                        confirmed,
                        units
                    }
                )
                .await
                .unwrap_err(),
                "Review the EODHD data cost first."
            );
        }
    }

    #[tokio::test]
    #[ignore = "explicit public demo connectivity check, no user credential"]
    async fn public_demo_mcp_smoke() {
        let client = Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .retry(reqwest::retry::never())
            .build()
            .unwrap();
        let query = Query {
            tool: "prices".into(),
            subject: "AAPL.US".into(),
            limit: 1,
            start: "2025-01-03".into(),
            end: "2025-01-03".into(),
            ..Default::default()
        };
        let call = query.build().unwrap();
        let data = transport::run(&client, "demo", &call).await.unwrap();
        let verified = results::format(&query, &call, &data).unwrap();
        assert_eq!(verified["rows"][0]["cells"][0], "2025-01-03");
        assert!(verified["rows"][0]["cells"][1].is_number());
    }
}
