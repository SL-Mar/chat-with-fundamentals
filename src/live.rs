//! One explicit, transient trade subscription per local CWF workspace.
//! Local clients receive chart values, feed status and an opaque transfer ID.
mod heartbeat;
mod quotes;
mod slot;
use crate::{
    accounts::{Check, symbol},
    credential, fail,
};
use axum::{
    body::{Body, Bytes},
    http::{StatusCode, header},
    response::{IntoResponse, Response},
};
use futures_util::{SinkExt, StreamExt, stream};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::{convert::Infallible, time::Duration};
use tokio::{
    sync::watch,
    time::{Instant, interval, sleep, timeout},
};
use tokio_tungstenite::{
    connect_async_with_config,
    tungstenite::{Error, Message, protocol::WebSocketConfig},
};
use zeroize::Zeroizing;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    symbol: String,
    confirmed: bool,
    #[serde(default)]
    demo: bool,
    #[serde(default)]
    interval: Option<String>,
    #[serde(default)]
    move_from: Option<String>,
    #[serde(default)]
    midpoint: bool,
}

struct Feed {
    market: &'static str,
    ticker: String,
    seconds: Option<i64>,
    midpoint: bool,
}
impl Feed {
    fn new(name: &str) -> Option<Self> {
        if !symbol(name) {
            return None;
        }
        let (market, ticker) = if let Some(code) = name.strip_suffix(".US") {
            ("us", code)
        } else if name.ends_with(".PA") {
            ("eu", name)
        } else {
            return None;
        };
        Some(Self {
            market,
            ticker: ticker.to_owned(),
            seconds: None,
            midpoint: false,
        })
    }
    fn endpoint(&self) -> &'static str {
        match (self.market, self.midpoint) {
            ("eu", true) => "eu-quote",
            ("us", true) => "us-quote",
            _ => self.market,
        }
    }

    fn stamp(&self, v: &Value, now: i64) -> Option<(i64, chrono::NaiveDate)> {
        if !self.matches(v["s"].as_str()?) {
            return None;
        }
        let t = v["t"].as_i64()?;
        if t < 1_000_000_000_000 || t > now + 60_000 {
            return None;
        }
        let zone = if self.market == "us" {
            chrono_tz::America::New_York
        } else {
            chrono_tz::Europe::Paris
        };
        let date = chrono::DateTime::from_timestamp_millis(t)?
            .with_timezone(&zone)
            .date_naive();
        Some((t, date))
    }
    fn matches(&self, s: &str) -> bool {
        self.ticker == s
            || (self.market == "eu" && self.ticker.replace('-', "") == s.replace('-', ""))
    }
    fn demo(&self) -> bool {
        self.market == "us"
            && matches!(
                self.ticker.as_str(),
                "AAPL" | "MSFT" | "AMZN" | "TSLA" | "INTC" | "MCD" | "VTI" | "SWPPX"
            )
    }
    fn subscribe(&self) -> Message {
        Message::Text(
            json!({"action":"subscribe","symbols":self.ticker})
                .to_string()
                .into(),
        )
    }
}

const HISTORY_LIMIT: usize = 120;

impl Feed {
    fn key(&self, demo: bool) -> Check<Zeroizing<String>> {
        if demo {
            if !self.demo() {
                return Err("Demo streaming is unavailable for this symbol.");
            }
            return Ok(Zeroizing::new("demo".to_owned()));
        }
        credential::local().ok_or("Connect your local EODHD key first.")
    }
}

// One optional HTTPS request. Closed minutes are display context only. They
// never enter the trade accumulator, scanner, alerts or persistent history.
pub(crate) async fn history(client: &reqwest::Client, req: Request) -> Check<Value> {
    if req.midpoint {
        return Err("Minute history contains executions only.");
    }
    if !req.confirmed
        || req.interval.as_deref() != Some("1m")
        || std::env::var_os("CWF_EXAMPLE").is_some()
    {
        return Err("Confirm the recent minutes request outside practice mode.");
    }
    let feed = Feed::new(&req.symbol).ok_or("Choose a US or Paris stock.")?;
    let key = feed.key(req.demo)?;
    let request = client
        .get("https://ws.eodhistoricaldata.com/history")
        .query(&[
            ("market", feed.market),
            ("symbol", feed.ticker.as_str()),
            ("api_token", key.as_str()),
        ])
        .timeout(Duration::from_secs(10));
    let raw = crate::data::receive(request, 2_000_000).await?;
    closed_minutes(&feed, &raw, chrono::Utc::now().timestamp_millis())
}

fn closed_minutes(feed: &Feed, raw: &Value, now: i64) -> Check<Value> {
    let mut bars = BTreeMap::new();
    for row in raw.as_array().ok_or("Minute history unavailable.")? {
        if row["i"] != "1m" || !row["s"].as_str().is_some_and(|s| feed.matches(s)) {
            continue;
        }
        let (Some(t), Some(o), Some(h), Some(l), Some(c), Some(v)) = (
            row["t"].as_i64(),
            row["o"].as_f64(),
            row["h"].as_f64(),
            row["l"].as_f64(),
            row["c"].as_f64(),
            row["v"].as_u64(),
        ) else {
            continue;
        };
        if t < 1_000_000_000_000
            || t % 60_000 != 0
            || t > now - 60_000
            || v == 0
            || l <= 0.0
            || h < o.max(c)
            || l > o.min(c)
        {
            continue;
        }
        bars.insert(
            t,
            json!({"time":t/1000,"open":o,"high":h,"low":l,"close":c,"volume":v}),
        );
        if bars.len() > HISTORY_LIMIT {
            bars.pop_first();
        }
    }
    Ok(Value::Array(bars.into_values().collect()))
}

// Aggregate ticks before throttling HTTP updates. A client reading one
// snapshot per frame must see the highs, lows and sizes between those frames.
#[derive(Default)]
struct PartialBar {
    slot: Option<i64>,
    first: i64,
    last: i64,
    close: f64,
    open: f64,
    high: f64,
    low: f64,
    volume: u64,
    samples: u64,
}
impl PartialBar {
    fn record(&mut self, time: i64, price: f64, size: u64, seconds: Option<i64>) {
        // Match the half-hour alignment of the saved SPY chart. Daily bars
        // get their date from the venue's calendar, never from UTC midnight.
        let slot = seconds.map(|span| (time / 1000 - 1800).div_euclid(span) * span + 1800);
        if slot < self.slot {
            return;
        }
        if self.samples == 0 || slot > self.slot {
            *self = Self {
                slot,
                first: time,
                last: time,
                close: price,
                open: price,
                high: price,
                low: price,
                volume: size,
                samples: 1,
            };
            return;
        }
        if time < self.first {
            self.first = time;
            self.open = price;
        }
        if time >= self.last {
            self.last = time;
            self.close = price;
        }
        self.high = self.high.max(price);
        self.low = self.low.min(price);
        // Both totals are bounded by the checked daily volume.
        self.volume += size;
        self.samples += 1;
    }
}

#[derive(Default)]
struct Minutes(BTreeMap<i64, PartialBar>);
impl Minutes {
    fn record(&mut self, t: i64, price: f64, size: u64) {
        self.0
            .entry(t / 60_000 * 60)
            .or_default()
            .record(t, price, size, None);
        if self.0.len() > HISTORY_LIMIT {
            self.0.pop_first();
        }
    }

    // Always send the bounded window so a missed browser frame cannot lose
    // intraminute highs and lows or a correction to an earlier bar.
    fn snapshot(&self, midpoint: bool) -> Vec<Value> {
        self.0
            .iter()
            .map(|(time, m)| {
                let mut row =
                    json!({"time":time,"open":m.open,"high":m.high,"low":m.low,"close":m.close});
                if midpoint {
                    row["updates"] = json!(m.samples);
                } else {
                    row["trades"] = json!(m.samples);
                    row["volume"] = json!(m.volume);
                }
                row
            })
            .collect()
    }
}

fn trade_values(v: &Value) -> Option<(f64, u64)> {
    let size = v["v"].as_u64()?;
    let price = v["p"].as_f64()?;
    (size > 0 && price.is_finite() && price > 0.0).then_some((price, size))
}

#[derive(Default)]
struct Tape {
    bar: PartialBar,
    minutes: Minutes,
    first: i64,
    last: i64,
    price: f64,
    size: u64,
    volume: u64,
    value: f64,
    market: &'static str,
    session_date: Option<chrono::NaiveDate>,
}
impl Tape {
    fn add(&mut self, feed: &Feed, v: &Value, now: i64) -> Option<()> {
        let (t, date) = feed.stamp(v, now)?;
        let (price, size) = trade_values(v)?;
        if self.session_date.is_some_and(|d| date < d) {
            return None;
        }
        if self.session_date != Some(date) {
            *self = Self {
                first: t,
                session_date: Some(date),
                ..Default::default()
            };
        }
        let volume = self.volume.checked_add(size)?;
        let value = self.value + size as f64 * price;
        if !value.is_finite() {
            return None;
        }
        self.bar.record(t, price, size, feed.seconds);
        self.minutes.record(t, price, size);
        self.volume = volume;
        self.value = value;
        self.first = self.first.min(t);
        if t >= self.last {
            self.last = t;
            self.price = price;
            self.size = size;
            self.market = match v["ms"].as_str() {
                Some("open") => "open",
                Some("closed") => "closed",
                Some("extended-hours") => "extended",
                _ => "unknown",
            };
        }
        Some(())
    }
    fn snapshot(&self) -> Value {
        if self.volume == 0 {
            return json!({"state":"waiting"});
        }
        let minutes = self.minutes.snapshot(false);
        let b = &self.bar;
        let time = b.slot.map_or_else(
            || json!(self.session_date.map(|d| d.to_string())),
            |slot| json!(slot),
        );
        json!({
            "state":"trade", "t":self.last, "start":self.first, "price":self.price,
            "size":self.size, "volume":self.volume, "vwap":self.value/self.volume as f64,
            "session":self.market, "minutes":minutes,
            "bar":{"time":time,"open":b.open,"high":b.high,"low":b.low,"close":self.price,
                   "volume":b.volume,"trades":b.samples}
        })
    }
}
// The venue can send its last known event immediately on subscribe. An
// earlier minute is context only. It cannot establish OHLC for that minute,
// contribute to observed volume or be mistaken for a just-executed trade.
#[derive(Default)]
struct StreamWindow {
    since: i64,
    tape: Tape,
    book: quotes::Book,
    reference: Option<Value>,
    latest: i64,
    received: i64,
}

impl StreamWindow {
    fn new(now: i64) -> Self {
        Self {
            since: now.div_euclid(60_000) * 60_000,
            ..Default::default()
        }
    }

    fn record(&mut self, feed: &Feed, v: &Value, now: i64) -> Option<()> {
        let t = v["t"].as_i64()?;
        let started = self.latest != 0 && self.reference.is_none();
        if t < self.since || (!started && now.saturating_sub(t) >= 60_000) {
            if started || t <= self.latest {
                return None;
            }
            feed.stamp(v, now)?;
            let value = if feed.midpoint {
                quotes::prior_midpoint(v, t)?
            } else {
                trade_values(v)?.0
            };
            let count = self
                .reference
                .as_ref()
                .and_then(|r| r["samples"].as_u64())
                .unwrap_or_default();
            self.reference =
                Some(json!({"state":"reference","value":value,"t":t,"samples":count+1}));
        } else {
            if feed.midpoint {
                self.book.add(feed, v, now)?;
            } else {
                self.tape.add(feed, v, now)?;
            }
            self.reference = None;
        }
        // A heartbeat repeats the last payload. Neither that nor a late
        // correction to an earlier bar should reset the price's age.
        if t >= self.latest {
            self.latest = t;
            self.received = now;
        }
        Some(())
    }

    fn snapshot(&self, feed: &Feed) -> Value {
        let mut frame = if let Some(previous) = &self.reference {
            previous.clone()
        } else if feed.midpoint {
            self.book.snapshot()
        } else {
            self.tape.snapshot()
        };
        if self.received > 0 {
            frame["received"] = json!(self.received);
        }
        frame
    }
}
type Out = watch::Sender<Bytes>;
fn send(out: &Out, v: Value) {
    out.send_replace(Bytes::from(format!("{v}\n")));
}
fn status(out: &Out, state: &str) {
    send(out, json!({"state":state}));
}
fn refusal(code: u64) -> &'static str {
    match code {
        401 | 403 => "denied",
        422 => "unsupported",
        429 => "limit",
        _ => "unavailable",
    }
}

// A wedged write must not suspend the timeout checks in the read loop.
async fn written(operation: impl Future<Output = Result<(), Error>>) -> bool {
    matches!(timeout(Duration::from_secs(3), operation).await, Ok(Ok(())))
}

async fn pump<S>(
    mut socket: tokio_tungstenite::WebSocketStream<S>,
    feed: &Feed,
    out: &Out,
) -> &'static str
where
    S: tokio::io::AsyncRead + tokio::io::AsyncWrite + Unpin,
{
    let mut subscribed = false;
    let mut window = StreamWindow::default();
    let mut heartbeat = heartbeat::Heartbeat::new();
    let auth_deadline = Instant::now() + Duration::from_secs(12);
    let mut flush = interval(Duration::from_millis(250));
    flush.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut dirty = false;
    let mut refresh = Instant::now();
    loop {
        tokio::select! {
            _ = flush.tick() => {
                let now = Instant::now();
                if !subscribed {
                    if now >= auth_deadline { return "disconnect"; }
                    continue;
                }
                match heartbeat.poll(now) {
                    Err(()) => return "disconnect",
                    Ok(Some(ping)) => {
                        if !written(socket.send(ping)).await { return "disconnect"; }
                    }
                    Ok(None) => {}
                }
                if dirty || now >= refresh {
                    let mut frame = window.snapshot(feed);
                    frame["socket"] = heartbeat.snapshot();
                    send(out, frame);
                    dirty = false;
                    refresh = now + Duration::from_secs(4);
                }
            }
            msg = socket.next() => {
                let Some(Ok(msg)) = msg else { return "disconnect"; };
                match msg {
                    Message::Close(_) => return "disconnect",
                    Message::Ping(_) => {
                        if !written(socket.flush()).await { return "disconnect"; }
                    }
                    Message::Pong(payload) => {
                        dirty |= heartbeat.acknowledge(&payload, Instant::now());
                    }
                    Message::Text(text) => {
                        let Ok(v) = serde_json::from_str::<Value>(&text) else { continue; };
                        if let Some(code) = v["status_code"].as_u64().or_else(||v["status"].as_u64()) {
                            if code == 422 && v["message"] == "Symbols limit reached" {
                                return "limit";
                            }
                            if code != 200 { return refusal(code); }
                            if !subscribed {
                                window = StreamWindow::new(chrono::Utc::now().timestamp_millis());
                                if !written(socket.send(feed.subscribe())).await { return "disconnect"; }
                                subscribed = true;
                                status(out, "waiting");
                                refresh = Instant::now() + Duration::from_secs(4);
                            }
                        } else if subscribed {
                            let now = chrono::Utc::now().timestamp_millis();
                            if window.record(feed, &v, now).is_some() {
                                heartbeat.observed_price();
                                dirty = true;
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
    }
}

async fn connect(feed: &Feed, key: &str, out: &Out) -> &'static str {
    // The destination is fixed. Never forward provider errors, handshake headers
    // or the URL, as these may contain the API token.
    let url = Zeroizing::new(format!(
        "wss://ws.eodhistoricaldata.com/ws/{}?api_token={}",
        feed.endpoint(),
        key
    ));
    let config = WebSocketConfig::default()
        .max_message_size(Some(65536))
        .max_frame_size(Some(65536));
    let socket = timeout(
        Duration::from_secs(10),
        connect_async_with_config(url.as_str(), Some(config), true),
    )
    .await;
    drop(url);
    match socket {
        Ok(Ok((socket, _))) => pump(socket, feed, out).await,
        Ok(Err(Error::Http(res))) if res.status().is_client_error() => {
            refusal(res.status().as_u16().into())
        }
        _ => "disconnect",
    }
}

// Keep both retries available on long-lived charts after a stable connection.
// The connection future (and its socket) is dropped before a retry starts.
// Handshake and authorization are bounded well below the reset interval.
async fn supervise<F>(out: &Out, mut open: impl FnMut() -> F)
where
    F: Future<Output = &'static str>,
{
    let mut retries = 0;
    status(out, "connecting");
    loop {
        let start = Instant::now();
        let result = open().await;
        if result != "disconnect" {
            status(out, result);
            return;
        }
        if start.elapsed() >= Duration::from_secs(90) {
            retries = 0;
        }
        if retries == 2 {
            status(out, "disconnected");
            return;
        }
        retries += 1;
        status(out, "reconnecting");
        sleep(Duration::from_secs(1 << retries)).await;
    }
}

// Desktop windows can launch different Rust processes. The OS lock is
// released when a stream ends or a process exits, including on a crash.
// Never unlink the shared inode or store symbols or account data in it.
fn shared_slot(root: &std::path::Path) -> std::io::Result<std::fs::File> {
    use std::{
        fs::{OpenOptions, TryLockError},
        io::{Error, ErrorKind},
    };
    let path = root.join("live.lock");
    let mut options = OpenOptions::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.read(true).write(true);
    let file = match options.create_new(true).open(&path) {
        Ok(f) => f,
        Err(e) if e.kind() == ErrorKind::AlreadyExists => {
            if !path.symlink_metadata()?.is_file() {
                return Err(ErrorKind::InvalidInput.into());
            }
            OpenOptions::new().read(true).write(true).open(&path)?
        }
        Err(e) => return Err(e),
    };
    file.try_lock().map_err(|e| match e {
        TryLockError::WouldBlock => Error::from(ErrorKind::WouldBlock),
        TryLockError::Error(e) => e,
    })?;
    Ok(file)
}

const OCCUPIED: &str =
    "One live chart is already active. Select Stop live in the other CWF window, then try again.";

pub(crate) fn active() -> Value {
    let (busy, id) = slot::status(&crate::brief::root());
    json!({ "busy": busy, "move_from": id })
}

pub(crate) async fn start(req: Request) -> Response {
    if !req.confirmed || std::env::var_os("CWF_EXAMPLE").is_some() {
        return fail(
            StatusCode::FORBIDDEN,
            "Live data requires confirmation outside practice mode.",
        );
    }
    let Some(mut feed) = Feed::new(&req.symbol) else {
        return fail(StatusCode::BAD_REQUEST, "Choose a US or Paris stock.");
    };
    feed.midpoint = req.midpoint;
    feed.seconds = match req.interval.as_deref().unwrap_or("1D") {
        "1D" | "1W" | "1M" => None,
        "1m" => Some(60),
        "5m" => Some(300),
        "15m" => Some(900),
        "30m" => Some(1800),
        "1h" => Some(3600),
        _ => return fail(StatusCode::BAD_REQUEST, "Unsupported chart interval."),
    };
    let key = match feed.key(req.demo) {
        Ok(key) => key,
        Err(message) => return fail(StatusCode::BAD_REQUEST, message),
    };
    // Only the observed session can be asked to move. The socket is never
    // opened until the previous process has released the workspace lock.
    let guard = match slot::Lease::acquire(&crate::brief::root(), req.move_from.as_deref()).await {
        Ok(lease) => lease,
        Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
            let mut problem = active();
            problem["error"] = json!(OCCUPIED);
            return (StatusCode::CONFLICT, axum::Json(problem)).into_response();
        }
        Err(_) => {
            return fail(
                StatusCode::SERVICE_UNAVAILABLE,
                "Cannot reserve the live slot. Check CWF workspace permissions.",
            );
        }
    };
    let (out, rx) = watch::channel(Bytes::new());
    tokio::spawn(async move {
        tokio::select! {
            _ = out.closed() => (),
            _ = guard.moved() => status(&out, "moved"),
            _ = supervise(&out, || connect(&feed, &key, &out)) => (),
        }
    });
    let body = stream::unfold(rx, |mut rx| async move {
        rx.changed().await.ok()?;
        let msg = rx.borrow_and_update().clone();
        Some((Ok::<_, Infallible>(msg), rx))
    });
    (
        [(header::CONTENT_TYPE, "application/x-ndjson")],
        Body::from_stream(body),
    )
        .into_response()
}
#[cfg(test)]
mod tests {
    use super::*;
    use tokio_tungstenite::{WebSocketStream, tungstenite::protocol::Role};

    #[test]
    fn one_stream_per_workspace_until_the_handle_drops() {
        let dir = tempfile::tempdir().unwrap();
        let lease = shared_slot(dir.path()).unwrap();
        assert_eq!(
            shared_slot(dir.path()).unwrap_err().kind(),
            std::io::ErrorKind::WouldBlock
        );
        assert_eq!(
            std::fs::metadata(dir.path().join("live.lock"))
                .unwrap()
                .len(),
            0
        );
        drop(lease);
        assert!(shared_slot(dir.path()).is_ok());
    }
    #[tokio::test]
    async fn market_names_and_opt_in() {
        let us = Feed::new("MSFT.US").unwrap();
        assert_eq!(us.ticker, "MSFT");
        assert!(us.demo());
        let fr = Feed::new("MC.PA").unwrap();
        assert_eq!((fr.market, fr.ticker.as_str()), ("eu", "MC.PA"));
        assert!(!fr.demo());
        for s in ["bad", "AAPL,TSLA.US", "MSFT.US?x", "EURUSD.FOREX"] {
            assert!(Feed::new(s).is_none());
        }
        let request = Request {
            symbol: "AAPL.US".into(),
            confirmed: false,
            demo: true,
            interval: None,
            move_from: None,
            midpoint: false,
        };
        assert_eq!(start(request).await.status(), StatusCode::FORBIDDEN);
    }
    #[tokio::test]
    async fn midpoint_never_requests_execution_history() {
        let request: Request = serde_json::from_value(json!({
            "symbol":"EXENS.PA","confirmed":true,"midpoint":true,"interval":"1m"
        }))
        .unwrap();
        assert_eq!(
            history(&reqwest::Client::new(), request).await.unwrap_err(),
            "Minute history contains executions only."
        );
    }

    #[test]
    fn observed_trade_volume_and_vwap() {
        let mut tape = Tape::default();
        let feed = Feed::new("MC.PA").unwrap();
        let now = 1_784_115_291_977i64;
        for (symbol, price, volume, offset) in [
            ("MC.PA", 100, 2, 0),
            ("OR.PA", 50, 4, 0),
            ("MC.PA", 110, 3, -50),
            ("MC.PA", 0, 6, 0),
        ] {
            tape.add(
                &feed,
                &json!({"s":symbol,"p":price,"v":volume,"t":now+offset,"ms":"open"}),
                now,
            );
        }
        let v = tape.snapshot();
        assert_eq!(v["vwap"], 106.);
        assert_eq!(v["volume"], 5);
        assert_eq!(v["price"], 100.);
        assert_eq!(v["t"], now);
        let tomorrow = now + 86400000;
        tape.add(
            &feed,
            &json!({"s":"MC.PA","p":90,"v":3,"t":tomorrow}),
            tomorrow,
        )
        .unwrap();
        assert_eq!(tape.volume, 3);
        assert_eq!(tape.snapshot()["vwap"], 90.);
    }
    #[test]
    fn minute_bars_keep_intraminute_ranges_and_finalize_without_a_timer() {
        let feed = Feed::new("EXENS.PA").unwrap();
        let mut tape = Tape::default();
        let start = 1_798_452_000_000_i64;
        let start = start - start % 60000;
        for (price, offset) in [
            (70, 2000),
            (72, 3000),
            (71, 59999),
            (73, 60000),
            (68, 1000),
            (74, 181000),
        ] {
            tape.add(
                &feed,
                &json!({"s":"EXENS.PA","p":price,"v":6,"t":start+offset}),
                start + 182000,
            )
            .unwrap();
        }
        let snap = tape.snapshot();
        assert_eq!(
            snap["minutes"],
            json!([
                {"time":start/1000,"open":68.0,"high":72.0,"low":68.0,"close":71.0,"volume":24,"trades":4},
                {"time":start/1000+60,"open":73.0,"high":73.0,"low":73.0,"close":73.0,"volume":6,"trades":1},
                {"time":start/1000+180,"open":74.0,"high":74.0,"low":74.0,"close":74.0,"volume":6,"trades":1}
            ])
        );
        assert_eq!(snap["bar"]["volume"], 36);
        assert_eq!(snap, tape.snapshot());
        tape.add(
            &feed,
            &json!({"s":"EXENS.PA","p":66,"v":4,"t":start+86400000}),
            start + 86400001,
        )
        .unwrap();
        assert_eq!(tape.snapshot()["minutes"].as_array().unwrap().len(), 1);
    }
    #[test]
    fn closed_history_rejects_bad_rows_and_keeps_newest_revision_per_minute() {
        let feed = Feed::new("EXENS.PA").unwrap();
        let start = 1_798_452_000_000_i64;
        let bar = |offset: i64, s: &str, p: i32| json!({"s":s,"i":"1m","t":start+offset,"o":10,"h":12,"l":8,"c":p,"v":20});
        let rows = json!([
            bar(60000, "EXENS.PA", 11),
            bar(0, "EXENS.PA", 10),
            bar(0, "EXENS.PA", 12),
            bar(120000, "EXENS.PA", 11),
            bar(-60000, "MC.PA", 10),
            bar(-120000, "EXENS.PA", 100),
            bar(-2, "EXENS.PA", 11)
        ]);
        let bars = closed_minutes(&feed, &rows, start + 125000).unwrap();
        assert_eq!(bars.as_array().unwrap().len(), 2);
        assert_eq!(bars[0]["close"], 12.0);
        assert_eq!(bars[1]["time"], start / 1000 + 60);
        assert!(feed.key(true).is_err());
    }
    #[test]
    fn current_candle_keeps_every_execution_between_snapshots() {
        let feed = Feed::new("EXENS.PA").unwrap();
        let now = chrono::DateTime::parse_from_rfc3339("2026-12-28T11:10:00+01:00")
            .unwrap()
            .timestamp_millis();
        let mut tape = Tape::default();
        for (price, offset) in [(70, 0), (74, 45), (66, 60), (71, 80), (69, -10)] {
            tape.add(
                &feed,
                &json!({"s":"EXENS.PA","p":price,"v":6,"t":now+offset}),
                now + 100,
            )
            .unwrap();
        }
        let v = tape.snapshot();
        assert_eq!(
            v["bar"],
            json!({"time":"2026-12-28","open":69.0,"high":74.0,
                    "low":66.0,"close":71.0,"volume":30,"trades":5})
        );
        assert_eq!(v, tape.snapshot());
        let next = chrono::DateTime::parse_from_rfc3339("2026-12-29T00:01:00+01:00")
            .unwrap()
            .timestamp_millis();
        tape.add(&feed, &json!({"s":"EXENS.PA","p":72,"v":1,"t":next}), next)
            .unwrap();
        assert_eq!(
            tape.snapshot()["bar"],
            json!({"time":"2026-12-29","open":72.0,
                   "high":72.0,"low":72.0,"close":72.0,"volume":1,"trades":1})
        );
    }

    #[test]
    fn spy_current_hour_is_separate_from_observed_daily_totals() {
        let mut feed = Feed::new("SPY.US").unwrap();
        feed.seconds = Some(3600);
        let mut tape = Tape::default();
        let boundary = chrono::DateTime::parse_from_rfc3339("2026-12-28T10:30:00-05:00")
            .unwrap()
            .timestamp_millis();
        for (price, offset) in [(80, -15), (70, 0), (74, 45), (69, -10)] {
            tape.add(
                &feed,
                &json!({"s":"SPY","p":price,"v":6,"t":boundary+offset}),
                boundary + 100,
            )
            .unwrap();
        }
        let v = tape.snapshot();
        assert_eq!(v["volume"], 24);
        assert_eq!(
            v["bar"],
            json!({"time":boundary/1000,"open":70.0,"high":74.0,
                   "low":70.0,"close":74.0,"volume":12,"trades":2})
        );
    }
    #[test]
    fn old_first_print_is_a_reference_until_a_current_af_trade() {
        let feed = Feed::new("AF.PA").unwrap();
        let now = 1_798_452_000_000_i64 + 2000;
        let mut window = StreamWindow::new(now);
        let print = |t, p| json!({"s":"AF.PA","p":p,"v":15,"t":t});
        window
            .record(&feed, &print(now - 900_000, 10), now)
            .unwrap();
        let reference = window.snapshot(&feed);
        assert_eq!(
            reference,
            json!({"state":"reference","t":now-900_000,"received":now,"samples":1,"value":10.0})
        );
        assert!(
            window
                .record(&feed, &print(now - 900_000, 10), now + 3000)
                .is_none()
        );
        assert_eq!(window.snapshot(&feed), reference);
        window
            .record(&feed, &print(now - 895_000, 12), now + 5000)
            .unwrap();
        let later = window.snapshot(&feed);
        assert_eq!(later["samples"], 2);
        assert_eq!(later["received"], now + 5000);
        assert_eq!(later["t"], now - 895_000);
        window
            .record(&feed, &print(now + 5500, 9), now + 5570)
            .unwrap();
        assert!(
            window
                .record(&feed, &print(now - 900_000, 7), now + 5600)
                .is_none()
        );
        let tick = window.snapshot(&feed);
        assert_eq!(tick["state"], "trade");
        assert_eq!(tick["volume"], 15);
        assert_eq!(tick["vwap"], 9.0);
        assert_eq!(tick["bar"]["open"], 9.0);
        assert_eq!(tick["minutes"].as_array().unwrap().len(), 1);
        assert_eq!(tick["received"], now + 5570);
    }

    #[test]
    fn old_quote_never_seeds_a_midpoint_bar() {
        let mut feed = Feed::new("AF.PA").unwrap();
        feed.midpoint = true;
        let now = 1_798_452_000_000_i64;
        let mut window = StreamWindow::new(now);
        let quote = |t, b| json!({"s":"AF.PA","bp":b,"ap":12.0,"t":t});
        window
            .record(&feed, &quote(now - 900_000, 10), now)
            .unwrap();
        let r = window.snapshot(&feed);
        assert_eq!(r["value"], 11.);
        assert!(r.get("minutes").is_none());
        assert!(window.record(&feed, &quote(now + 1, 13), now + 2).is_none());
        window.record(&feed, &quote(now + 1, 11), now + 3).unwrap();
        let fresh = window.snapshot(&feed);
        assert_eq!(fresh["updates"], 1);
        assert_eq!(fresh["minutes"][0]["low"], 11.5);
        assert_eq!(fresh["mid"], 11.5);
        assert_eq!(fresh["received"], now + 3);
    }

    #[tokio::test(start_paused = true)]
    async fn consecutive_failures_back_off_and_stop_but_recovery_renews_retries() {
        let (out, rx) = watch::channel(Bytes::new());
        let start = Instant::now();
        let mut attempts = Vec::new();
        supervise(&out, || {
            attempts.push(start.elapsed().as_secs());
            let stable = attempts.len() == 3;
            async move {
                if stable {
                    sleep(Duration::from_secs(90)).await;
                }
                "disconnect"
            }
        })
        .await;
        assert_eq!(attempts, [0, 2, 6, 98, 102]);
        assert_eq!(
            serde_json::from_slice::<Value>(&rx.borrow()).unwrap()["state"],
            "disconnected"
        );
    }

    #[tokio::test(start_paused = true)]
    async fn unanswered_socket_reconnects_once_and_stops_on_denial() {
        let (out, rx) = watch::channel(Bytes::new());
        let start = Instant::now();
        let mut attempts = 0;
        let feed = Feed::new("AF.PA").unwrap();
        supervise(&out, || {
            attempts += 1;
            let number = attempts;
            let out = out.clone();
            let feed = &feed;
            async move {
                let (a, b) = tokio::io::duplex(8192);
                let mut server = WebSocketStream::from_raw_socket(a, Role::Server, None).await;
                let client = WebSocketStream::from_raw_socket(b, Role::Client, None).await;
                let msg = if number == 1 {
                    json!({"status_code":200})
                } else {
                    json!({"status":403})
                };
                server.send(Message::text(msg.to_string())).await.unwrap();
                pump(client, feed, &out).await
            }
        })
        .await;
        assert_eq!(attempts, 2);
        assert!(
            start.elapsed() >= Duration::from_secs(10) && start.elapsed() < Duration::from_secs(11)
        );
        assert_eq!(
            serde_json::from_slice::<Value>(&rx.borrow()).unwrap()["state"],
            "denied"
        );
    }

    #[tokio::test]
    async fn local_socket_authorization_subscription_and_refusal() {
        let (a, b) = tokio::io::duplex(8192);
        let mut server = WebSocketStream::from_raw_socket(a, Role::Server, None).await;
        let client = WebSocketStream::from_raw_socket(b, Role::Client, None).await;
        let (out, mut rx) = watch::channel(Bytes::new());
        let feed = Feed::new("AAPL.US").unwrap();
        let running = tokio::spawn(async move { pump(client, &feed, &out).await });
        server
            .send(Message::Text(json!({"status_code":200}).to_string().into()))
            .await
            .unwrap();
        let sub = timeout(Duration::from_secs(2), server.next())
            .await
            .unwrap()
            .unwrap()
            .unwrap();
        assert_eq!(
            serde_json::from_str::<Value>(sub.to_text().unwrap()).unwrap(),
            json!({"action":"subscribe","symbols":"AAPL"})
        );
        rx.changed().await.unwrap();
        assert_eq!(
            serde_json::from_slice::<Value>(&rx.borrow_and_update()).unwrap()["state"],
            "waiting"
        );
        for (price, vol) in [(7, 100), (9, 300)] {
            let tick = json!({"s":"AAPL","p":price,"t":chrono::Utc::now().timestamp_millis(),"v":vol,"ms":"extended-hours"});
            server
                .send(Message::Text(tick.to_string().into()))
                .await
                .unwrap();
        }
        timeout(Duration::from_secs(2), rx.changed())
            .await
            .unwrap()
            .unwrap();
        let data = serde_json::from_slice::<Value>(&rx.borrow()).unwrap();
        assert_eq!(data["volume"], 400);
        assert_eq!(data["vwap"], 8.5);
        assert_eq!(data["session"], "extended");
        server
            .send(Message::Text(
                json!({"status_code":422,"message":"never echo this"})
                    .to_string()
                    .into(),
            ))
            .await
            .unwrap();
        assert_eq!(running.await.unwrap(), "unsupported");
    }
}
