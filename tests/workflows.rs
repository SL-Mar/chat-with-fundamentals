use axum::{
    body::{Body, to_bytes},
    http::Request,
};
use chat_with_fundamentals::{
    accounts::{self, Bar},
    app, brief, chat, data,
    screen::{self, Entry, Query, Rules, Stock},
    swing::{self, Plan},
};
use chrono::{Days, NaiveDate, TimeZone, Utc};
use serde_json::{Value, json};
use tower::ServiceExt;

fn dates() -> Vec<String> {
    use chrono::{Datelike, Weekday};
    let d = NaiveDate::from_ymd_opt(2024, 1, 1).unwrap();
    (0..365)
        .map(|i| d + Days::new(i))
        .filter(|d| !matches!(d.weekday(), Weekday::Sun | Weekday::Sat))
        .map(|d| d.to_string())
        .collect()
}
fn sample(name: &str, step: f64) -> Stock {
    let bars = dates()
        .into_iter()
        .enumerate()
        .map(|(i, date)| {
            let p = 100. + step * i as f64;
            Bar(
                date,
                p,
                1_000_000.,
                None,
                Some(p - 0.1),
                Some(p + 1.),
                Some(p - 1.),
            )
        })
        .collect();
    Stock {
        symbol: name.into(),
        sector: name.into(),
        bars,
    }
}
fn query() -> Query {
    let mut stocks = vec![sample("SPY.US", 0.05)];
    for i in 1..=8 {
        stocks.push(sample(&format!("POS{i}.US"), i as f64 / 100.));
        stocks.push(sample(&format!("NEG{i}.US"), -(i as f64) / 100.));
    }
    Query {
        stocks,
        rules: Rules::default(),
        at: "2024-11-29".into(),
        benchmark: "SPY.US".into(),
        journal: vec![],
    }
}
#[test]
fn monthly_order_is_not_affected_by_future_data() {
    let mut q = query();
    let a = screen::screen(&q).unwrap();
    for s in &mut q.stocks {
        for b in &mut s.bars {
            if b.0 > q.at {
                b.1 = 5000.;
                b.2 = 500.;
            }
        }
    }
    let b = screen::screen(&q).unwrap();
    assert_eq!(a.members, b.members);
    assert_eq!(json!(a.baskets), json!(b.baskets));
    assert_eq!(a.cutoff.unwrap(), "2024-10-31");
}
#[test]
fn five_each_independent_gates_and_position_caps() {
    let q = query();
    let r = screen::screen(&q).unwrap();
    assert_eq!(r.baskets.len(), 2);
    for side in &r.baskets {
        assert_eq!(side.picks.len(), 5);
        assert!(side.exposure <= 15000.);
        assert!(
            side.picks
                .iter()
                .all(|p| p.shares > 0 && p.price * p.shares as f64 <= 3000. && p.shares <= 1000)
        );
    }
    assert_eq!(r.baskets[0].picks[0].symbol, "POS8.US");
    assert_eq!(r.baskets[1].picks[0].symbol, "NEG8.US");
    assert!(r.baskets[1].flags.iter().any(|f| f.contains("opposes")));
    assert!(!r.baskets[0].flags.iter().any(|f| f.contains("opposes")));
}
#[test]
fn long_only_sector_caps_and_validation() {
    let mut q = query();
    q.rules.shorts = 0;
    for s in &mut q.stocks {
        s.sector = "Tech".into()
    }
    let result = screen::screen(&q).unwrap();
    assert_eq!(result.baskets.len(), 1);
    assert_eq!(result.baskets[0].picks.len(), 2);
    assert!(!result.baskets[0].sized);
    q.rules.longs = 0;
    assert!(screen::screen(&q).is_err());
    q.rules.longs = 6;
    assert!(screen::screen(&q).is_err());
}
#[test]
fn stale_and_low_volume_block_the_stock() {
    let mut q = query();
    q.stocks[1].bars.retain(|b| b.0 != q.at);
    for b in &mut q.stocks[2].bars {
        b.2 = 15_000.
    }
    let result = screen::screen(&q).unwrap();
    for id in ["POS1.US", "NEG1.US"] {
        assert!(result.reasons.contains_key(id))
    }
    q.stocks[1].symbol = "TEST.PA".into();
    assert!(screen::screen(&q).is_err())
}
#[test]
fn no_replay_leak_until_fifth_close_and_missing_bars_block() {
    let mut q = query();
    let r = screen::screen(&q).unwrap();
    let e = Entry {
        at: q.at.clone(),
        side: "short".into(),
        horizon: 5,
        picks: r.baskets[1].picks.clone(),
    };
    q.journal.push(e);
    let first = screen::screen(&q).unwrap();
    assert_eq!(first.outcomes[0].pnl, Some(0.));
    q.at = "2024-12-05".into();
    assert_eq!(
        screen::screen(&q).unwrap().outcomes[0].status,
        "In progress"
    );
    q.at = "2024-12-06".into();
    let closed = screen::screen(&q).unwrap();
    assert_eq!(closed.outcomes[0].status, "Closed");
    assert!(closed.outcomes[0].pnl.unwrap() > 0.);
    q.stocks
        .last_mut()
        .unwrap()
        .bars
        .retain(|r| r.0 != "2024-12-03");
    assert_eq!(screen::screen(&q).unwrap().outcomes[0].pnl, None);
}
#[test]
fn stops_both_directions_and_ceiling() {
    let mut p = Plan {
        side: "long".into(),
        entry: 50.,
        stop: 48.,
        target: 54.,
        budget: 70.,
        ceiling: 1_000.,
    };
    let calc = swing::size(&p).unwrap();
    assert_eq!((calc.shares, calc.risk, calc.multiple), (20, 40., 2.));
    p.side = "short".into();
    assert!(swing::size(&p).is_err());
    p.stop = 52.;
    p.target = 46.;
    p.ceiling = 5000.;
    let calc = swing::size(&p).unwrap();
    assert_eq!((calc.shares, calc.gain), (35, 140.));
    p.budget = 1.;
    assert!(swing::size(&p).is_err())
}
#[test]
fn averages_and_levels_exclude_current_bar_from_prior_channel() {
    let mut s = sample("X.US", 0.);
    let last = s.bars.last_mut().unwrap();
    last.5 = Some(114.);
    last.1 = 110.;
    last.2 *= 2.;
    let t = swing::tape(&s.bars).unwrap();
    assert_eq!(t.prior_high20, Some(101.));
    assert_eq!(t.volume_ratio20, Some(2.));
    assert_eq!(t.sma20, Some(100.5));
    assert!((t.atr14.unwrap() - 41. / 14.).abs() < 1e-8);
}
fn company() -> Value {
    json!({"General":{"Code":"TEST","Name":"Local","CurrencyCode":"USD"},
    "Financials":{"Income_Statement":{"currency_symbol":"USD","yearly":{
        "2023-12-31":{"totalRevenue":"1000000000","netIncome":"0"},
        "2024-12-31":{"totalRevenue":"1200000000","netIncome":"300000000","filing_date":"2025-02-01"}}},
        "Cash_Flow":{"currency_symbol":"USD","yearly":{"2024-12-31":{"freeCashFlow":"100000000"}}}}})
}
#[test]
fn aligned_reports_ratios_and_missing_values() {
    let p = accounts::profile("TEST.US", &company()).unwrap();
    let row = &p.yearly[0];
    assert_eq!(row.fields["netMargin"], 0.25);
    assert!((row.fields["revenueYoY"] - 0.2).abs() < 1e-10);
    assert_eq!(row.filed.as_deref(), Some("2025-02-01"));
    assert!(!row.fields.contains_key("incomeYoY"));
    assert!(!row.fields.contains_key("fScore"));
    let mut bad = company();
    bad["Financials"]["Cash_Flow"]["currency_symbol"] = json!("EUR");
    assert!(accounts::profile("TEST.US", &bad).is_err());
    assert!(accounts::profile("WRONG.US", &company()).is_err());
}
#[test]
fn earnings_periods_do_not_cross_missing_years() {
    let mut v = company();
    let ledger = v["Financials"]["Income_Statement"]["yearly"]
        .as_object_mut()
        .unwrap();
    let old = ledger.remove("2023-12-31").unwrap();
    ledger.insert("2021-12-31".into(), old);
    let p = accounts::profile("TEST.US", &v).unwrap();
    assert!(!p.yearly[0].fields.contains_key("revenueYoY"));
}
#[test]
fn provider_identity_dates_and_full_adjusted_coverage() {
    let mut a = json!([{"date":"2024-02-01","close":20,"volume":100,"adjusted_close":19},{"date":"2024-02-02","close":22,"volume":100}]);
    let b = accounts::bars(&a).unwrap();
    assert!(b.iter().all(|r| r.3.is_none()));
    a[1]["date"] = json!("2024-02-01");
    assert!(accounts::bars(&a).is_err());
    for name in ["../TEST.US", "TEST.US?", "TEST", "TEST.us", "TEST...US"] {
        assert!(!accounts::symbol(name))
    }
}
#[test]
fn spending_requires_the_exact_confirmation() {
    let mut r = data::Request {
        action: "accounts".into(),
        target: "AAPL.US".into(),
        key: "demo".into(),
        units: 10,
        confirmed: true,
    };
    assert!(data::validate(&r).is_ok());
    r.confirmed = false;
    assert!(data::validate(&r).is_err());
    r.confirmed = true;
    r.units = 1;
    assert!(data::validate(&r).is_err());
    r.units = 10;
    r.target = "ANY.US".into();
    assert!(data::validate(&r).is_err());
}
#[test]
fn etf_weights_and_sector_preview() {
    let etf = json!({"B.US":{"Assets_%":"2.2"},"A.US":{"Assets_%":1.1}});
    assert_eq!(data::discovery(&etf, true).unwrap()[0][0], "B.US");
    let sector = json!({"data":[{"code":"AAA","name":"First","market_capitalization":12345}]});
    assert_eq!(data::discovery(&sector, false).unwrap()[0][0], "AAA.US")
}
#[test]
fn no_remote_models() {
    let m = json!({"models":[{"name":"local:8b","size":50,"digest":"local"},{"name":"hosted:cloud","size":10,"digest":"hosted"},{"name":"a:8b","size":100,"remote_host":"remote","digest":"remote"},{"name":"thin:8b","size":0}]});
    assert_eq!(chat::local_models(&m), vec!["local:8b"])
}
#[test]
fn model_numbers_and_missing_fields_never_replace_verified_values() {
    let p = accounts::profile("TEST.US", &company()).unwrap();
    let a:chat::Ask=serde_json::from_value(json!({"profiles":[p],"model":"local","question":"CA","frequency":"yearly","history":[],"confirmed":true})).unwrap();
    let docs = chat::evidence(&a).unwrap();
    let fake = json!({"facts":[{"ref":1,"period":0,"field":"totalRevenue"},{"ref":2,"period":0,"field":"fiction"}],"comment":"La croissance reste positive. Le chiffre est 1200 milliards."});
    let answer = chat::render(&fake, &docs).unwrap();
    let text = answer["text"].as_str().unwrap();
    assert!(text.contains("1.2 B USD") && text.contains("2024-12-31") && text.contains("[1]"));
    assert!(!text.contains("1200") && !text.contains("fiction"));
    assert_eq!(answer["cited"], json!([1]));
    assert_eq!(answer["evidence"], docs);
    let empty = chat::render(&json!({"facts":[],"comment":"Incorrect"}), &docs).unwrap();
    assert_eq!(empty["cited"], json!([]));
    assert_eq!(empty["evidence"], json!([]));
    assert!(!empty["text"].as_str().unwrap().contains("Incorrect"));
}
#[test]
fn sentiment_needs_breadth_and_a_proxy() {
    assert_eq!(
        brief::sentiment(Some((0.1, 0.2)), 60, 52, 100, 100).1,
        Some(100)
    );
    assert_eq!(
        brief::sentiment(Some((-0.1, -0.2)), 12, 20, 90, 100).1,
        Some(-100)
    );
    assert_eq!(brief::sentiment(None, 100, 100, 100, 100).1, None);
    assert_eq!(brief::sentiment(Some((0.1, 0.2)), 80, 80, 89, 100).1, None)
}
#[test]
fn slots_follow_paris_in_both_seasons_and_exchange_holidays() {
    let t = |m, d, h, min| Utc.with_ymd_and_hms(2027, m, d, h, min, 0).unwrap();
    assert_eq!(
        brief::slot(t(1, 4, 8, 30)).as_deref(),
        Some("2027-01-04-0930")
    );
    assert_eq!(
        brief::slot(t(7, 6, 13, 30)).as_deref(),
        Some("2027-07-06-1530")
    );
    assert!(brief::slot(t(3, 17, 13, 30)).is_none());
    assert!(brief::slot(t(3, 17, 14, 30)).is_some());
    assert!(brief::slot(t(3, 29, 7, 30)).is_none());
    assert!(brief::slot(t(7, 5, 13, 30)).is_none());
    assert!(brief::slot(t(1, 4, 8, 35)).is_none());
    assert!(brief::slot(t(1, 3, 8, 30)).is_none());
}
#[tokio::test]
async fn service_scopes_and_does_not_echo_input() {
    let svc = app(8766, "one-time-fixture".into()).unwrap();
    for (host, origin, session, status) in [
        ("other", "http://127.0.0.1:8766", "one-time-fixture", 403),
        ("127.0.0.1:8766", "null", "one-time-fixture", 403),
        ("127.0.0.1:8766", "http://127.0.0.1:8766", "other", 403),
        (
            "127.0.0.1:8766",
            "http://127.0.0.1:8766",
            "one-time-fixture",
            400,
        ),
    ] {
        let req = Request::post("/api/data")
            .header("origin", origin)
            .header("host", host)
            .header("x-cwf-session", session)
            .header("content-type", "application/json")
            .body(Body::from(r#"{"key":"synthetic-private-input"}"#))
            .unwrap();
        let res = svc.clone().oneshot(req).await.unwrap();
        assert_eq!(res.status().as_u16(), status);
        assert_eq!(res.headers()["cache-control"], "no-store");
        let text =
            String::from_utf8(to_bytes(res.into_body(), 1024).await.unwrap().to_vec()).unwrap();
        assert!(!text.contains("synthetic-private-input"));
    }
}
