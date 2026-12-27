use chrono::{NaiveDate, Utc};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

pub type Check<T> = Result<T, &'static str>;
pub type Figures = BTreeMap<String, f64>;
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Period {
    pub date: String,
    pub filed: Option<String>,
    pub fields: Figures,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Profile {
    pub symbol: String,
    pub name: String,
    pub sector: String,
    pub country: String,
    pub currency: String,
    pub quote: String,
    pub updated: String,
    pub snapshot: Figures,
    pub yearly: Vec<Period>,
    pub quarterly: Vec<Period>,
}
// Date, raw close, volume, adjusted close, open, high, low.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Bar(
    pub String,
    pub f64,
    pub f64,
    pub Option<f64>,
    pub Option<f64>,
    pub Option<f64>,
    pub Option<f64>,
);
impl Bar {
    pub fn mark(&self) -> f64 {
        self.3.unwrap_or(self.1)
    }
}
pub fn day(x: &str) -> bool {
    x.len() == 10
        && NaiveDate::parse_from_str(x, "%Y-%m-%d").is_ok_and(|d| d <= Utc::now().date_naive())
}
pub fn symbol(x: &str) -> bool {
    let Some((code, exchange)) = x.rsplit_once('.') else {
        return false;
    };
    (1..=24).contains(&code.len())
        && (1..=8).contains(&exchange.len())
        && code.starts_with(|c: char| c.is_ascii_alphanumeric())
        && code
            .bytes()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || b"-_".contains(&c))
        && exchange
            .bytes()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit())
}
pub fn string(v: &Value) -> String {
    v.as_str()
        .unwrap_or("")
        .trim()
        .chars()
        .filter(|c| !c.is_control())
        .take(100)
        .collect()
}
pub fn num(v: &Value) -> Option<f64> {
    v.as_f64()
        .or_else(|| v.as_str()?.trim().parse().ok())
        .filter(|x| x.is_finite() && x.abs() < 1e24)
}
fn positive(v: &Value) -> Option<f64> {
    num(v).filter(|x| *x > 0.)
}
fn set(m: &mut Figures, k: &str, v: Option<f64>) {
    if let Some(x) = v.filter(|x| x.is_finite()) {
        m.insert(k.to_owned(), x);
    }
}
fn ratio(m: &Figures, a: &str, b: &str) -> Option<f64> {
    let d = *m.get(b)?;
    if d <= 0. {
        return None;
    }
    Some(*m.get(a)? / d)
}

const INCOME: &[&str] = &[
    "totalRevenue",
    "costOfRevenue",
    "grossProfit",
    "researchDevelopment",
    "sellingGeneralAdministrative",
    "operatingIncome",
    "ebitda",
    "ebit",
    "interestExpense",
    "incomeBeforeTax",
    "incomeTaxExpense",
    "netIncome",
    "dilutedAverageShares",
    "dilutedEPS",
];
const CASH: &[&str] = &[
    "totalCashFromOperatingActivities",
    "capitalExpenditures",
    "freeCashFlow",
    "dividendsPaid",
    "salePurchaseOfStock",
    "totalCashflowsFromInvestingActivities",
    "totalCashFromFinancingActivities",
    "changeInCash",
    "depreciation",
];
const BALANCE: &[&str] = &[
    "totalAssets",
    "totalCurrentAssets",
    "cash",
    "cashAndShortTermInvestments",
    "inventory",
    "netReceivables",
    "totalLiab",
    "totalCurrentLiabilities",
    "longTermDebt",
    "shortTermDebt",
    "shortLongTermDebtTotal",
    "totalStockholderEquity",
    "commonStockSharesOutstanding",
    "retainedEarnings",
    "goodWill",
];
pub const RATIOS: &[&str] = &[
    "grossMargin",
    "operatingMargin",
    "netMargin",
    "fcfMargin",
    "currentRatio",
    "debtEquity",
    "assetTurnover",
    "revenueYoY",
    "incomeYoY",
    "fScore",
];
pub const HIGHLIGHTS: &[&str] = &[
    "MarketCapitalization",
    "PERatio",
    "PEGRatio",
    "DividendYield",
    "RevenueTTM",
    "DilutedEpsTTM",
    "ProfitMargin",
    "OperatingMarginTTM",
    "ReturnOnAssetsTTM",
    "ReturnOnEquityTTM",
    "QuarterlyRevenueGrowthYOY",
    "EBITDA",
    "BookValue",
];
pub const VALUATION: &[&str] = &[
    "TrailingPE",
    "ForwardPE",
    "PriceSalesTTM",
    "PriceBookMRQ",
    "EnterpriseValue",
    "EnterpriseValueRevenue",
    "EnterpriseValueEbitda",
];
pub fn known(k: &str) -> bool {
    [INCOME, BALANCE, CASH, RATIOS, HIGHLIGHTS, VALUATION]
        .iter()
        .any(|a| a.contains(&k))
}
fn score(now: &Figures, prev: &Figures, older: &Figures) -> Option<f64> {
    let base = *prev.get("totalAssets")?;
    let prior = *older.get("totalAssets")?;
    let assets = *now.get("totalAssets")?;
    if base <= 0. || prior <= 0. || assets <= 0. {
        return None;
    }
    let profit = *now.get("netIncome")?;
    let cash = *now.get("totalCashFromOperatingActivities")?;
    let tests = [
        profit > 0.,
        cash > 0.,
        profit / base > *prev.get("netIncome")? / prior,
        cash > profit,
        now.get("longTermDebt")? / (assets + base) < prev.get("longTermDebt")? / (base + prior),
        now.get("currentRatio")? > prev.get("currentRatio")?,
        now.get("commonStockSharesOutstanding")? <= prev.get("commonStockSharesOutstanding")?,
        now.get("grossMargin")? > prev.get("grossMargin")?,
        now.get("totalRevenue")? / base > prev.get("totalRevenue")? / prior,
    ];
    Some(tests.iter().filter(|x| **x).count() as f64)
}
fn periods(fin: &Value, freq: &str) -> Vec<Period> {
    let mut groups = BTreeMap::<String, Period>::new();
    for (name, fields) in [
        ("Income_Statement", INCOME),
        ("Balance_Sheet", BALANCE),
        ("Cash_Flow", CASH),
    ] {
        if let Some(rows) = fin[name][freq].as_object() {
            for (k, v) in rows.iter().rev().take(50) {
                let date = v["date"].as_str().unwrap_or(k);
                if !day(date) {
                    continue;
                }
                let p = groups.entry(date.to_string()).or_insert_with(|| Period {
                    date: date.to_string(),
                    filed: None,
                    fields: Figures::new(),
                });
                let filing = string(&v["filing_date"]);
                if day(&filing)
                    && filing.as_str() >= date
                    && p.filed.as_ref().is_none_or(|f| f < &filing)
                {
                    p.filed = Some(filing)
                }
                for field in fields {
                    set(&mut p.fields, field, num(&v[*field]));
                }
            }
        }
    }
    let mut out: Vec<_> = groups
        .into_values()
        .rev()
        .filter(|x| !x.fields.is_empty())
        .collect();
    for p in &mut out {
        for (key, n, d) in [
            ("grossMargin", "grossProfit", "totalRevenue"),
            ("netMargin", "netIncome", "totalRevenue"),
            ("operatingMargin", "operatingIncome", "totalRevenue"),
            ("fcfMargin", "freeCashFlow", "totalRevenue"),
            (
                "currentRatio",
                "totalCurrentAssets",
                "totalCurrentLiabilities",
            ),
            (
                "debtEquity",
                "shortLongTermDebtTotal",
                "totalStockholderEquity",
            ),
            ("assetTurnover", "totalRevenue", "totalAssets"),
        ] {
            let r = ratio(&p.fields, n, d);
            set(&mut p.fields, key, r);
        }
    }
    for i in 0..out.len() {
        let one = prev_year(&out, i);
        if let Some(j) = one {
            for (label, k) in [("revenueYoY", "totalRevenue"), ("incomeYoY", "netIncome")] {
                if let (Some(a), Some(b)) = (out[i].fields.get(k), out[j].fields.get(k))
                    && *b > 0.
                {
                    let change = a / b - 1.;
                    set(&mut out[i].fields, label, Some(change));
                }
            }
            if freq == "yearly"
                && let Some(l) = prev_year(&out, j)
            {
                let f = score(&out[i].fields, &out[j].fields, &out[l].fields);
                set(&mut out[i].fields, "fScore", f);
            }
        }
    }
    out.truncate(if freq == "yearly" { 8 } else { 12 });
    out
}
fn prev_year(rows: &[Period], i: usize) -> Option<usize> {
    let date = rows[i].date.parse::<NaiveDate>().ok()?;
    (i + 1..rows.len()).find(|&j| {
        rows[j]
            .date
            .parse::<NaiveDate>()
            .is_ok_and(|d| (350..=380).contains(&(date - d).num_days()))
    })
}
pub fn profile(symbol: &str, v: &Value) -> Check<Profile> {
    let g = &v["General"];
    if symbol.split('.').next() != g["Code"].as_str() {
        return Err("The returned symbol does not match your request.");
    }
    let fin = &v["Financials"];
    let yearly = periods(fin, "yearly");
    let quarterly = periods(fin, "quarterly");
    if yearly.is_empty() && quarterly.is_empty() {
        return Err("No financial statements available for this stock.");
    }
    let currencies: BTreeSet<_> = ["Income_Statement", "Cash_Flow", "Balance_Sheet"]
        .iter()
        .map(|s| string(&fin[*s]["currency_symbol"]))
        .filter(|x| !x.is_empty())
        .collect();
    if currencies.len() > 1 {
        return Err("The statements use different currencies. Comparison is unavailable.");
    }
    let mut snapshot = Figures::new();
    for (part, fields) in [("Highlights", HIGHLIGHTS), ("Valuation", VALUATION)] {
        for k in fields {
            set(&mut snapshot, k, num(&v[part][*k]));
        }
    }
    Ok(Profile {
        symbol: symbol.to_owned(),
        name: string(&g["Name"]),
        sector: string(&g["Sector"]),
        country: string(&g["CountryName"]),
        quote: string(&g["CurrencyCode"]),
        currency: currencies
            .into_iter()
            .next()
            .unwrap_or_else(|| "N/A".into()),
        updated: string(&g["UpdatedAt"]),
        snapshot,
        yearly,
        quarterly,
    })
}
pub fn bars(v: &Value) -> Check<Vec<Bar>> {
    let raw = v.as_array().ok_or("Price history unavailable.")?;
    let today = Utc::now().date_naive().to_string();
    let mut rows = Vec::new();
    for r in raw {
        let d = string(&r["date"]);
        if d >= today {
            continue;
        }
        if !day(&d) {
            return Err("Invalid trading date.");
        }
        if let (Some(c), Some(vol)) = (positive(&r["close"]), num(&r["volume"]))
            && vol >= 0.
        {
            rows.push(Bar(
                d,
                c,
                vol,
                positive(&r["adjusted_close"]),
                positive(&r["open"]),
                positive(&r["high"]),
                positive(&r["low"]),
            ));
        }
    }
    rows.sort_by(|a, b| a.0.cmp(&b.0));
    if rows.is_empty() || rows.windows(2).any(|s| s[0].0 == s[1].0) {
        return Err("Empty price history or duplicate dates.");
    }
    if rows.iter().any(|r| r.3.is_none()) {
        for r in &mut rows {
            r.3 = None;
        }
    }
    Ok(rows)
}
