//! One explicit, transient trade subscription per CWF process. Only derived
//! values and fixed status codes cross the authenticated local HTTP boundary.
use crate::{accounts::symbol, credential, fail};
use axum::{
    body::{Body, Bytes},
    http::{StatusCode, header},
    response::{IntoResponse, Response},
};
use futures_util::{SinkExt, StreamExt, stream};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{convert::Infallible, sync::Arc, time::Duration};
use tokio::{
    sync::{Semaphore, watch},
    time::{interval, sleep, timeout},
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
}

struct Feed {
    market: &'static str,
    ticker: String,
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
        })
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

#[derive(Default)]
struct Tape {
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
        if !feed.matches(v["s"].as_str()?) {
            return None;
        }
        let t = v["t"].as_i64()?;
        let size = v["v"].as_u64()?;
        let price = v["p"].as_f64()?;
        if t < 1_000_000_000_000
            || t > now + 60_000
            || size == 0
            || !price.is_finite()
            || price <= 0.0
        {
            return None;
        }
        let zone = if feed.market == "us" {
            chrono_tz::America::New_York
        } else {
            chrono_tz::Europe::Paris
        };
        let date = chrono::DateTime::from_timestamp_millis(t)?
            .with_timezone(&zone)
            .date_naive();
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
        json!({"state":"trade","t":self.last,"start":self.first,"price":self.price,
        "size":self.size,"volume":self.volume,"vwap":self.value/self.volume as f64,"session":self.market})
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

async fn pump<S>(
    mut socket: tokio_tungstenite::WebSocketStream<S>,
    feed: &Feed,
    out: &Out,
) -> &'static str
where
    S: tokio::io::AsyncRead + tokio::io::AsyncWrite + Unpin,
{
    let mut subscribed = false;
    let mut tape = Tape::default();
    let mut flush = interval(Duration::from_millis(250));
    flush.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut dirty = false;
    let mut ticks = 0;
    let mut quiet = 0;
    loop {
        tokio::select! {
            _=flush.tick()=>{
                ticks+=1;
                quiet+=1;
                if !subscribed && ticks>=48{return "disconnect";}
                if quiet>=240{return "disconnect";}
                if quiet==100 && socket.send(Message::Ping(Bytes::new())).await.is_err(){return "disconnect";}
                if subscribed && (dirty || ticks%16==0) {
                    send(out,tape.snapshot());
                    dirty=false;
                }
            }
            msg=socket.next()=>{
                let Some(Ok(msg))=msg else{return "disconnect";};
                quiet=0;
                match msg{
                    Message::Close(_)=>return "disconnect",
                    Message::Ping(_)=>{
                        if socket.flush().await.is_err(){return "disconnect";}
                    }
                    Message::Text(text)=>{
                        let Ok(v)=serde_json::from_str::<Value>(&text) else {continue;};
                        if let Some(code)=v["status_code"].as_u64(){
                            if code == 422 && v["message"] == "Symbols limit reached" {
                                return "limit";
                            }
                            if code!=200 {return refusal(code);}
                            if !subscribed {
                                if socket.send(feed.subscribe()).await.is_err(){return "disconnect";}
                                subscribed=true;
                                status(out,"waiting");
                            }
                        } else if subscribed && tape.add(feed,&v,chrono::Utc::now().timestamp_millis()).is_some() {
                            dirty=true;
                        }
                    }
                    _=>{}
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
        feed.market, key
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

pub(crate) fn start(req: Request, slot: Arc<Semaphore>) -> Response {
    if !req.confirmed || std::env::var_os("CWF_EXAMPLE").is_some() {
        return fail(
            StatusCode::FORBIDDEN,
            "Live data requires confirmation outside practice mode.",
        );
    }
    let Some(feed) = Feed::new(&req.symbol) else {
        return fail(StatusCode::BAD_REQUEST, "Choose a US or Paris stock.");
    };
    let key = if req.demo && feed.demo() {
        Zeroizing::new("demo".to_owned())
    } else if req.demo {
        return fail(
            StatusCode::BAD_REQUEST,
            "Demo streaming is unavailable for this symbol.",
        );
    } else if let Some(key) = credential::local() {
        key
    } else {
        return fail(
            StatusCode::BAD_REQUEST,
            "Connect your local EODHD key first.",
        );
    };
    let Ok(permit) = slot.try_acquire_owned() else {
        return fail(
            StatusCode::CONFLICT,
            "Stop the current live chart before starting another.",
        );
    };
    let (out, rx) = watch::channel(Bytes::new());
    tokio::spawn(async move {
        let _hold = permit;
        tokio::select! {
            _=out.closed()=>(),
            _=async{
                for attempt in 0..3 {
                    if attempt>0 {
                        status(&out,"reconnecting");
                        sleep(Duration::from_secs(1<<attempt)).await;
                    }else{status(&out,"connecting");}
                    let result=connect(&feed,&key,&out).await;
                    if result!="disconnect" {status(&out,result);return;}
                }
                status(&out,"disconnected");
            }=>()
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
    fn market_names_and_opt_in() {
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
        };
        assert_eq!(
            start(request, Arc::new(Semaphore::new(1))).status(),
            StatusCode::FORBIDDEN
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
            let tick = json!({"s":"AAPL","p":price,"t":1_684_115_291_977i64,"v":vol,"ms":"extended-hours"});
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
