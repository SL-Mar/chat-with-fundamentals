//! Public, delayed market context. Fixed instruments only, no account, holdings,
//! model prompts, or provider credentials leave this process.
use crate::{accounts::Check, brief, chat, views};
use chrono::{DateTime, Datelike, Days, NaiveDate, NaiveDateTime, TimeZone, Utc};
use chrono_tz::{America::New_York, Europe::Paris};
use reqwest::Client;
use serde_json::{Map, Value, json};
use std::time::Duration;

const FR_FUTURE: &str = "https://live.euronext.com/en/ajax/getPricesFutures/index-futures/FCE/DPAR";
const SECTORS: &[&str] = &[
    "XLK", "XLF", "XLE", "XLI", "XLB", "XLV", "XLP", "XLY", "XLC", "XLRE", "XLU",
];
const MARKETS: &[&str] = &[
    "^VIX", "BZ=F", "GC=F", "HG=F", "EURUSD=X", "GBPUSD=X", "JPY=X", "EURCHF=X",
];
const INVALID: &str = "Market overview unavailable.";

pub(crate) fn session(area: &str, now: DateTime<Utc>) -> Value {
    let fr = area == "fr";
    let zone = if fr { Paris } else { New_York };
    let date = now.with_timezone(&zone).date_naive();
    if !(2026..=2027).contains(&date.year()) {
        return Value::Null;
    }
    let time = |d: NaiveDate, h, m| {
        zone.from_local_datetime(&d.and_hms_opt(h, m, 0).unwrap())
            .single()
            .unwrap()
            .timestamp()
    };
    let opening = |d| if fr { time(d, 9, 0) } else { time(d, 9, 30) };
    // End of continuous cash trading. Half days use the local exchange clock.
    let closes = match (area, date.to_string().as_str()) {
        ("fr", "2026-12-24" | "2026-12-31" | "2027-12-24" | "2027-12-31") => time(date, 13, 55),
        ("us", "2026-11-27" | "2026-12-24" | "2027-11-26") => time(date, 13, 0),
        ("fr", _) => time(date, 17, 30),
        _ => time(date, 16, 0),
    };
    let ts = now.timestamp();
    let open = brief::trading(area, date) && (opening(date)..closes).contains(&ts);
    let next = (0..=10)
        .map(|i| date + Days::new(i))
        .find(|&d| brief::trading(area, d) && opening(d) > ts)
        .map(opening);
    let symbol = match (fr, open) {
        (true, true) => "^FCHI",
        (true, false) => "FCE",
        (false, true) => "^GSPC",
        _ => "ES=F",
    };
    json!({"open":open,"symbol":symbol,"start":opening(date),"next":next,"close":closes})
}

async fn get(c: &Client, url: &str) -> Option<Vec<u8>> {
    let mut res = c
        .get(url)
        .timeout(Duration::from_secs(6))
        .send()
        .await
        .ok()?
        .error_for_status()
        .ok()?;
    let mut bytes = Vec::new();
    while let Some(chunk) = res.chunk().await.ok()? {
        if bytes.len() + chunk.len() > 700_000 {
            return None;
        }
        bytes.extend_from_slice(&chunk);
    }
    Some(bytes)
}
fn quote(record: &Value, symbol: &str, now: i64) -> Option<Value> {
    let m = &record["meta"];
    let kind = if symbol.starts_with('^') {
        "INDEX"
    } else if symbol.ends_with("=F") {
        "FUTURE"
    } else if symbol.ends_with("=X") {
        "CURRENCY"
    } else {
        "ETF"
    };
    if m["symbol"] != symbol || m["instrumentType"] != kind {
        return None;
    }
    let at = m["regularMarketTime"].as_i64()?;
    let price = m["regularMarketPrice"].as_f64()?;
    let base = m["chartPreviousClose"]
        .as_f64()
        .or_else(|| m["previousClose"].as_f64())?;
    if !(now - 7 * 86400..=now + 90).contains(&at) || price <= 0. || base <= 0. {
        return None;
    }
    let series: Vec<_> = record["timestamp"]
        .as_array()
        .into_iter()
        .flatten()
        .zip(
            record["indicators"]["quote"][0]["close"]
                .as_array()
                .into_iter()
                .flatten(),
        )
        .filter_map(|(t, p)| (t.as_i64()? <= at && p.as_f64()? > 0.).then_some(p))
        .take(360)
        .collect();
    let contract = m["shortName"]
        .as_str()
        .filter(|s| kind == "FUTURE" && s.len() <= 65);
    Some(
        json!({"at":at,"price":price,"pct":100.*(price/base-1.),"series":series,"contract":contract,"source":"Yahoo Finance"}),
    )
}
async fn batch(c: &Client, symbols: &[&str], now: i64) -> Map<String, Value> {
    let mut out = Map::new();
    if symbols.is_empty() {
        return out;
    }
    let mut url = reqwest::Url::parse("https://query1.finance.yahoo.com/v7/finance/spark").unwrap();
    url.query_pairs_mut()
        .append_pair("symbols", &symbols.join(","))
        .append_pair("range", "1d")
        .append_pair("interval", "5m");
    let Some(bytes) = get(c, url.as_str()).await else {
        return out;
    };
    let Ok(data) = serde_json::from_slice::<Value>(&bytes) else {
        return out;
    };
    for r in data["spark"]["result"].as_array().into_iter().flatten() {
        if let Some(s) = r["symbol"].as_str().filter(|s| symbols.contains(s))
            && let Some(q) = quote(&r["response"][0], s, now)
        {
            out.insert(s.to_owned(), q);
        }
    }
    out
}
// The first delivery in the Euronext table is the front month. Only accept
// an actual last trade. Do not substitute bid, ask, settlement or the index.
fn fce(raw: &str, now: i64) -> Option<Value> {
    let (left, right) = raw.split_once("id=\"future-prices-table\"")?;
    let left = left.split_whitespace().collect::<Vec<_>>().join(" ");
    let date = left.rsplit_once("Prices -")?.1.split('<').next()?.trim();
    let head = right.split_once("</thead>")?.0;
    let labels: Vec<_> = head
        .split("</th>")
        .take(6)
        .filter_map(|s| s.rsplit('>').next().map(str::trim))
        .collect();
    if labels != ["Delivery", "Bid", "Ask", "Last", "Time", "+/-"] {
        return None;
    }
    let body = right.split_once("<tbody>")?.1.split_once("</tr>")?.0;
    let xml = format!("{}{}", &body[body.find("<tr")?..], "</tr>");
    let doc = roxmltree::Document::parse(&xml).ok()?;
    let cells: Vec<_> = doc
        .root_element()
        .children()
        .filter(|n| n.has_tag_name("td"))
        .map(|n| {
            n.descendants()
                .filter(|c| c.is_text())
                .filter_map(|c| c.text())
                .collect::<String>()
                .trim()
                .to_owned()
        })
        .collect();
    let expiry = cells.first()?;
    NaiveDate::parse_from_str(&format!("01 {expiry}"), "%d %b %Y").ok()?;
    let number = |i: usize| {
        cells
            .get(i)?
            .replace(',', "")
            .parse::<f64>()
            .ok()
            .filter(|x| x.is_finite())
    };
    let price = number(3)?;
    let delta = number(5)?;
    let local =
        NaiveDateTime::parse_from_str(&format!("{} {}", date, cells.get(4)?), "%e %b %Y %H:%M")
            .ok()?;
    let at = Paris.from_local_datetime(&local).single()?.timestamp();
    if price <= 0. || price <= delta || !(now - 7 * 86400..=now + 90).contains(&at) {
        return None;
    }
    Some(
        json!({"at":at,"price":price,"pct":100.*delta/(price-delta),"series":[],"contract":format!("FCE {expiry}"),"source":"Euronext"}),
    )
}
async fn paris_future(c: &Client, needed: bool, now: i64) -> Option<Value> {
    if !needed {
        return None;
    }
    let bytes = get(c, FR_FUTURE).await?;
    fce(std::str::from_utf8(&bytes).ok()?, now)
}

fn risk(title: &str) -> Option<&'static str> {
    let s = title.to_lowercase();
    if [
        "retirement",
        "personal finance",
        "your taxes",
        "credit card",
        "savings account",
        "mortgage calculator",
    ]
    .iter()
    .any(|k| s.contains(k))
    {
        return None;
    }
    for (label, terms) in [
        (
            "Volatility",
            &[
                "volatil",
                "plunge",
                "slump",
                "sell-off",
                "selloff",
                "soar",
                "surge",
                "tumble",
                "whipsaw",
                "stocks slide",
                "stocks fall",
                "rout ",
                "spike",
            ][..],
        ),
        (
            "Uncertainty",
            &[
                "uncertain",
                "risk",
                "threat",
                "tariff",
                "sanction",
                "tension",
                "war ",
                "attack",
                "strike",
                "crisis",
                "shock",
                "geopolit",
                "fears",
                "warning",
                "conflict",
                "ceasefire",
            ][..],
        ),
        (
            "Policy",
            &[
                "inflation",
                "interest rate",
                "federal reserve",
                "fed ",
                "ecb ",
                "central bank",
                "payroll",
                "jobs report",
                "rate cut",
                "rate hike",
            ][..],
        ),
    ] {
        if terms.iter().any(|t| s.contains(t)) {
            return Some(label);
        }
    }
    None
}
fn headlines(raw: &str, now: DateTime<Utc>) -> Vec<Value> {
    let Ok(doc) = roxmltree::Document::parse(raw) else {
        return vec![];
    };
    let date = now.with_timezone(&Paris).date_naive();
    doc.descendants().filter(|n|n.has_tag_name("item")).take(60).filter_map(|n|{
        let text=|tag:&str|n.children().find(|c|c.has_tag_name(tag))?.text().map(str::trim);
        let stamp=text("pubDate")?.replace("GMT","+0000");
        let at=DateTime::parse_from_rfc2822(&stamp).or_else(|_|DateTime::parse_from_str(&stamp,"%a, %d %b %Y %H:%M %z")).ok()?;
        if at.with_timezone(&Paris).date_naive()!=date || at.timestamp()>now.timestamp()+60 {return None;}
        let link=reqwest::Url::parse(text("link")?).ok()?;
        if link.scheme()!="https" || !matches!(link.host_str(),Some("www.cnbc.com"|"www.marketwatch.com")) || !link.username().is_empty() || link.password().is_some() || link.port().is_some(){return None;}
        let title=text("title")?;
        if title.is_empty() || title.len()>520{return None;}
        Some(json!({"title":title,"at":at.timestamp(),"url":link.as_str(),"flag":risk(title),"source":if link.host_str()==Some("www.cnbc.com"){"CNBC"}else{"MarketWatch"}}))
    }).collect()
}
async fn stories(c: &Client, now: DateTime<Utc>, full: bool) -> Vec<Value> {
    if !full {
        return vec![];
    }
    let (a, b, d) = tokio::join!(
        get(c, "https://www.cnbc.com/id/19746125/device/rss/rss.html"),
        get(c, "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
        get(
            c,
            "https://feeds.content.dowjones.io/public/rss/mw_topstories"
        )
    );
    let mut list = Vec::new();
    for raw in [a, b, d].into_iter().flatten() {
        if let Ok(xml) = std::str::from_utf8(&raw) {
            list.extend(headlines(xml, now));
        }
    }
    let mut seen = std::collections::BTreeSet::new();
    list.sort_by_key(|r| (r["flag"].is_null(), std::cmp::Reverse(r["at"].as_i64())));
    list.retain(|r| seen.insert(r["title"].as_str().unwrap_or("").to_lowercase()));
    list.truncate(8);
    list
}
pub(super) async fn snapshot(c: &Client, full: bool, now: DateTime<Utc>) -> Value {
    let fr = session("fr", now);
    let us = session("us", now);
    let ts = now.timestamp();
    let disabled = std::env::var_os("CWF_NO_QUOTES").is_some()
        || std::env::var_os("CWF_NO_PUBLIC_QUOTES").is_some()
        || std::env::var_os("CWF_EXAMPLE").is_some();
    let (mut quotes, stories) = if disabled {
        (Map::new(), vec![])
    } else {
        let mut symbols: Vec<_> = [&fr, &us]
            .into_iter()
            .filter_map(|s| s["symbol"].as_str())
            .filter(|s| *s != "FCE")
            .collect();
        if full {
            if !us.is_null() {
                symbols.push(if us["open"] == true { "^NDX" } else { "NQ=F" });
            }
            symbols.extend_from_slice(MARKETS);
        }
        let (mut first, sectors, fce, news) = tokio::join!(
            batch(c, &symbols, ts),
            batch(c, if full { SECTORS } else { &[] }, ts),
            paris_future(c, fr["symbol"] == "FCE", ts),
            stories(c, now, full)
        );
        first.extend(sectors);
        if let Some(q) = fce {
            first.insert("FCE".into(), q);
        }
        (first, news)
    };
    for (symbol, quote) in &mut quotes {
        let t = quote["at"].as_i64().unwrap_or_default();
        let market = if symbol == "^FCHI" { &fr } else { &us };
        let cash = matches!(symbol.as_str(), "^FCHI" | "^GSPC" | "^NDX")
            || SECTORS.contains(&symbol.as_str());
        let prior = cash && (market["open"] != true || t < market["start"].as_i64().unwrap_or(ts));
        quote["lag"] = json!(if prior {
            "Last close"
        } else if ts - t > 1800 {
            "Last quote"
        } else if ts - t > 180 {
            "Delayed"
        } else {
            "As of"
        });
    }
    json!({"now":ts,"fr":fr,"us":us,"quotes":quotes,"news":stories,"offline":disabled})
}
pub(super) fn facts(data: &Value) -> Value {
    let mut f = Map::new();
    for (area, name) in [("fr", "France"), ("us", "US")] {
        let s = &data[area];
        let q = &data["quotes"][s["symbol"].as_str().unwrap_or("")];
        if matches!(q["lag"].as_str(), Some("Delayed" | "As of")) {
            let Some(v) = q["pct"].as_f64() else { continue };
            f.insert(name.into(),json!({"instrument":if s["open"]==true {"cash index"} else {"index futures"},"direction":if v>0.05{"up"}else if v< -0.05{"down"}else{"flat"},"changePct":(v*100.).round()/100.}));
        }
    }
    if !f.is_empty() {
        for sym in ["^NDX", "NQ=F", "^VIX", "EURUSD=X", "BZ=F", "GC=F"] {
            let q = &data["quotes"][sym];
            if matches!(q["lag"].as_str(), Some("Delayed" | "As of"))
                && let Some(v) = q["pct"].as_f64()
            {
                f.insert(sym.into(), json!((v * 100.).round() / 100.));
            }
        }
        let moves: Vec<_> = SECTORS
            .iter()
            .filter_map(|s| {
                let q = &data["quotes"][*s];
                matches!(q["lag"].as_str(), Some("Delayed" | "As of"))
                    .then(|| q["pct"].as_f64())
                    .flatten()
            })
            .collect();
        if moves.len() == SECTORS.len() {
            f.insert(
                "US sectors advancing out of eleven".into(),
                json!(moves.iter().filter(|x| **x > 0.).count()),
            );
        }
    }
    Value::Object(f)
}
pub(super) async fn write(c: &Client, model: &str, facts: &Value) -> Check<Value> {
    if facts.as_object().is_none_or(|o| o.is_empty()) {
        return Err(INVALID);
    }
    chat::verify(c, model).await?;
    let guide = "Write one factual sentence for each region in English, maximum eighteen words. Start with the index and its stated direction. For France name the CAC and compare with EURUSD=X (euro) or BZ=F (Brent) if supplied. For the US name the S&P and compare with sector breadth, ^VIX (VIX), or Nasdaq if supplied. Say futures only for index futures. State observed moves only. Use while to contrast. Do not infer causes, confidence or sentiment. No predictions, advice, digits or invented facts. If absent return an empty sentence. Example style: The CAC is higher while the euro is lower. The S&P is lower alongside falling technology shares.";
    let schema = json!({"type":"object","properties":{"fr":{"type":"string"},"us":{"type":"string"}},"required":["fr","us"],"additionalProperties":false});
    let v = views::structured(c, model, guide, facts, schema, 200, false).await?;
    let mut out = json!({"model":model});
    for (tag, area) in [("fr", "France"), ("us", "US")] {
        if facts[area].is_null() {
            continue;
        }
        let text = v[tag].as_str().ok_or(INVALID)?.trim();
        let lower = text.to_lowercase();
        if !(12..=195).contains(&text.len())
            || text.split_whitespace().count() > 20
            || !lower.contains(if tag == "fr" { "cac" } else { "s&p" })
            || lower.contains("futures") != (facts[area]["instrument"] == "index futures")
            || [
                "sentiment",
                "investor",
                "confidence",
                "driven",
                "outweigh",
                "due to",
                "because",
                "likely",
                "suggest",
                "reflect",
                "anticipat",
                "expect",
            ]
            .iter()
            .any(|k| lower.contains(k))
            || text.chars().any(|c| c.is_ascii_digit() || c.is_control())
            || text.contains(['<', '>', '#', '*', '/'])
        {
            continue;
        }
        out[tag] = json!(text);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn at(s: &str) -> DateTime<Utc> {
        s.parse().unwrap()
    }
    #[test]
    fn daylight_savings_holidays_short_days_and_weekends() {
        let ts = at("2026-03-16T13:31:00Z");
        assert_eq!(session("us", ts)["open"], true);
        assert_eq!(session("fr", ts)["open"], true);
        let ts = at("2026-12-24T13:01:00Z");
        assert_eq!(session("fr", ts)["symbol"], "FCE");
        assert_eq!(
            session("fr", ts)["next"],
            at("2026-12-28T08:00:00Z").timestamp()
        );
        let ts = at("2026-12-24T18:00:00Z");
        assert_eq!(session("us", ts)["symbol"], "ES=F");
        assert_eq!(
            session("us", ts)["next"],
            at("2026-12-28T14:30:00Z").timestamp()
        );
        let ts = at("2026-12-28T08:00:00Z");
        assert_eq!(session("fr", ts)["symbol"], "^FCHI");
        assert_eq!(session("us", ts)["symbol"], "ES=F");
        assert_eq!(session("fr", at("2026-12-28T16:30:00Z"))["symbol"], "FCE");
        assert_eq!(session("us", at("2026-12-28T14:30:00Z"))["symbol"], "^GSPC");
        assert_eq!(
            session("fr", at("2026-12-27T09:00:00Z"))["next"],
            ts.timestamp()
        );
    }
    #[test]
    fn futures_require_a_trade_and_match_delivery() {
        let html = r#"<h3>Prices
     -    28 Dec 2026</h3><table id="future-prices-table"><thead><tr><th>Delivery</th><th>Bid</th><th>Ask</th><th>Last</th><th>Time</th><th>+/-</th></tr></thead><tbody><tr><td><a>Jan 2027</a></td><td>9</td><td>10</td><td>1,010.00</td><td>15:00</td><td>10</td></tr></tbody>"#;
        let now = at("2026-12-28T14:12:00Z").timestamp();
        let data = fce(html, now).unwrap();
        assert_eq!(data["pct"], 1.);
        assert_eq!(data["at"], now - 720);
        assert!(fce(&html.replace("1,010.00", "-"), now).is_none());
        assert!(fce(html, now - 900).is_none());
    }
    #[test]
    fn no_cross_instrument_or_stale_summary() {
        let m = json!({"meta":{"symbol":"ES=F","instrumentType":"FUTURE","regularMarketTime":100,"regularMarketPrice":100,"previousClose":80}});
        assert_eq!(quote(&m, "ES=F", 101).unwrap()["pct"], 25.);
        assert!(quote(&m, "^GSPC", 101).is_none());
        assert!(quote(&m, "ES=F", 800000).is_none());
        assert_eq!(
            facts(&json!({"us":{"symbol":"ES=F"},"quotes":{"ES=F":{"lag":"Last quote","pct":2}}})),
            json!({})
        );
    }
    #[test]
    fn news_is_today_only_and_source_checked() {
        let xml = "<rss><item><title>Volatility rises</title><link>https://www.cnbc.com/abc</link><pubDate>Mon, 28 Dec 2026 10:00 GMT</pubDate></item></rss>";
        let now = at("2026-12-28T14:12:00Z");
        assert_eq!(headlines(xml, now)[0]["flag"], "Volatility");
        assert!(headlines(&xml.replace("www.cnbc.com", "wrong.org"), now).is_empty());
        assert!(headlines(xml, now + Days::new(1)).is_empty());
    }
    #[tokio::test]
    #[ignore = "explicit public delayed feed smoke, no user account"]
    async fn public_pulse() {
        let now = Utc::now();
        let c = Client::builder()
            .user_agent("ChatWithFundamentals/3")
            .no_proxy()
            .build()
            .unwrap();
        let data = snapshot(&c, true, now).await;
        let fr = paris_future(&c, true, now.timestamp()).await;
        let oth = batch(
            &c,
            &["ES=F", "NQ=F", "^FCHI", "^GSPC", "^NDX"],
            now.timestamp(),
        )
        .await;
        println!(
            "Quote count {}. Current headline count {}. FCE last trade available {}. Alternate contracts and indices {}.",
            data["quotes"].as_object().unwrap().len(),
            data["news"].as_array().unwrap().len(),
            fr.is_some(),
            oth.len()
        );
        assert!(fr.is_some() && oth.len() == 5);
        assert!(data["quotes"].as_object().unwrap().len() >= 20);
    }
}
