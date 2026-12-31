//! Desktop-only, process-local market data. The browser selects a socket profile,
//! never a host or an arbitrary TWS operation. No credentials or raw broker frames
//! cross the HTTP boundary.
mod market;

use crate::accounts::Check;
use futures_util::{
    Stream, StreamExt,
    stream::{self, BoxStream},
};
use ibapi::{
    Client, Error,
    contracts::Contract,
    market_data::{
        MarketDataType, SmartDepth,
        realtime::{MarketDepths, TickLast, TickTypes},
    },
    notices::{ConnectivityStatus, DataFarmKind, TwsLink},
    subscriptions::SubscriptionItem,
};
use market::{Book, Quote, ROWS, Tape};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    collections::{HashMap, HashSet},
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};
use tokio::{
    task::JoinHandle,
    time::{interval, timeout},
};
use tokio_stream::StreamMap;

const MAX_LINES: usize = 16;
const IDLE: Duration = Duration::from_secs(90);
const TICK_PAUSE: Duration = Duration::from_secs(16);

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "lowercase", deny_unknown_fields)]
pub(crate) enum Command {
    Status,
    Connect {
        port: u16,
        client: i32,
        watch: Watch,
    },
    Watch {
        watch: Watch,
    },
    Disconnect,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Default)]
#[serde(deny_unknown_fields)]
pub(crate) struct Watch {
    symbols: Vec<String>,
    selected: String,
    trades: bool,
    depth: bool,
}

pub(crate) fn supported(t: &str) -> bool {
    t.is_ascii() && contract(t).is_ok()
}
fn contract(t: &str) -> Check<Contract> {
    if crate::views::is_fx(t) {
        return Ok(Contract::forex(&t[..3], &t[3..6]).build());
    }
    let (base, market) = t
        .rsplit_once('.')
        .ok_or("Use .US, .PA or .FOREX tickers.")?;
    if !(1..=12).contains(&base.len())
        || !base.as_bytes()[0].is_ascii_uppercase()
        || !base
            .bytes()
            .all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == b'-')
        || base.ends_with('-')
        || base.contains("--")
    {
        return Err("Invalid equity symbol.");
    }
    match market {
        "US" => Ok(Contract::stock(base.replace('-', " ")).build()),
        "PA" => Ok(Contract::stock(base)
            .primary("SBF")
            .in_currency("EUR")
            .build()),
        _ => Err("Choose a US or Paris listing or a currency pair such as EURUSD.FOREX."),
    }
}

impl Watch {
    fn validate(&self) -> Check<()> {
        if !(1..=MAX_LINES).contains(&self.symbols.len())
            || !self.symbols.contains(&self.selected)
            || self.symbols.iter().collect::<HashSet<_>>().len() != self.symbols.len()
        {
            return Err("Choose 1 to 16 different tickers, including the selected ticker.");
        }
        for ticker in &self.symbols {
            contract(ticker)?;
        }
        if crate::views::is_fx(&self.selected) && (self.trades || self.depth) {
            return Err("Spot FX supports quotes only. Disable stock trades and SMART depth.");
        }
        Ok(())
    }
    fn lines(&self) -> Vec<Line> {
        let mut lines = vec![Line::Quote(self.selected.clone())];
        if self.trades {
            lines.push(Line::Trades(self.selected.clone()));
        }
        if self.depth {
            lines.push(Line::Depth(self.selected.clone()));
        }
        lines.extend(
            self.symbols
                .iter()
                .filter(|s| **s != self.selected)
                .cloned()
                .map(Line::Quote),
        );
        lines
    }
}

fn custom_port() -> Option<u16> {
    std::env::var("CWF_IBKR_PORT")
        .ok()?
        .parse()
        .ok()
        .filter(|p| *p >= 1024)
}

#[derive(Default)]
pub(crate) struct Station {
    layout: Mutex<Option<Value>>,
    session: Mutex<Option<Session>>,
    // The trade pacing rule also applies across manual reconnects.
    recent: Arc<Mutex<HashMap<String, Instant>>>,
}

struct Session {
    screen: Arc<Mutex<Screen>>,
    task: JoinHandle<()>,
}
impl Drop for Session {
    fn drop(&mut self) {
        // Dropping subscriptions cancels them. Dropping Client closes the socket.
        self.task.abort();
    }
}

#[derive(Serialize, Default)]
struct Screen {
    phase: &'static str,
    error: Option<String>,
    port: u16,
    client: i32,
    server: Option<i32>,
    watch: Watch,
    #[serde(skip)]
    quotes: HashMap<String, Quote>,
    #[serde(skip)]
    book: Book,
    tape: Tape,
    #[serde(skip)]
    seen: Option<Instant>,
}

impl Screen {
    fn snapshot(&self) -> Value {
        let mut out = json!(self);
        let now = chrono::Utc::now().timestamp_millis();
        out["quotes"] = Value::Object(
            self.quotes
                .iter()
                .map(|(k, q)| (k.clone(), json!(q.snapshot(now))))
                .collect(),
        );
        out["book"] = self.book.snapshot(now);
        out
    }
    fn update(&mut self, watch: Watch) {
        if watch.selected != self.watch.selected || watch.trades != self.watch.trades {
            self.tape = Tape::default();
        }
        if watch.selected != self.watch.selected || watch.depth != self.watch.depth {
            self.book = Book::default();
        }
        self.quotes.retain(|t, _| watch.symbols.contains(t));
        for t in &watch.symbols {
            self.quotes.entry(t.clone()).or_default();
        }
        self.watch = watch;
    }
    fn stop(&mut self, error: String) {
        self.phase = "offline";
        self.error = Some(error);
        self.quotes.clear();
        self.tape = Tape::default();
        self.book = Book::default();
    }
    fn failed(&mut self, key: &Line, why: String) {
        match key {
            Line::Quote(t) => {
                if let Some(row) = self.quotes.get_mut(t) {
                    *row = Quote::default();
                    row.error = Some(why);
                }
            }
            Line::Trades(t) if self.watch.trades && self.watch.selected == *t => {
                self.tape = Tape::default();
                self.tape.error = Some(why);
            }
            Line::Depth(t) if self.watch.depth && self.watch.selected == *t => {
                self.book = Book::default();
                self.book.error = Some(why);
            }
            _ => {}
        }
    }
}

impl Station {
    // The browser can choose a broker window only. Original coordinates stay
    // in the desktop process and are never accepted from the browser.
    pub fn layout(&self, input: Value) -> Check<Value> {
        const UNAVAILABLE: &str = "Native tiling needs a focused CWF station, TWS, X11, Python 3 and Wnck on a display at least 1360 pixels wide.";
        let mut saved = self.layout.lock().map_err(|_| UNAVAILABLE)?;
        let action = input["action"].as_str().ok_or(UNAVAILABLE)?;
        let arg = match action {
            "list" => String::new(),
            "pin" if saved.is_none() => input["window"].as_u64().ok_or(UNAVAILABLE)?.to_string(),
            "restore" if saved.is_some() => saved.as_ref().unwrap().to_string(),
            _ => return Err("Reopen the TWS workspace and check the window selection."),
        };
        if !cfg!(target_os = "linux")
            || std::env::var("XDG_SESSION_TYPE").as_deref() == Ok("wayland")
        {
            return Err(UNAVAILABLE);
        }
        let out = std::process::Command::new("/usr/bin/python3")
            .args([
                "-I",
                "-B",
                "-c",
                include_str!("terminal/layout.py"),
                action,
                &arg,
            ])
            .output()
            .map_err(|_| UNAVAILABLE)?;
        if !out.status.success() {
            return Err(UNAVAILABLE);
        }
        let result: Value = serde_json::from_slice(&out.stdout).map_err(|_| UNAVAILABLE)?;
        if action == "list" {
            return Ok(json!({"choices":result,"pinned":saved.is_some()}));
        }
        *saved = if action == "pin" { Some(result) } else { None };
        Ok(json!({"pinned":saved.is_some()}))
    }
    pub fn request(&self, command: Command) -> Check<Value> {
        let mut session = self.session.lock().unwrap();
        match command {
            Command::Connect {
                port,
                client,
                watch,
            } => {
                if !matches!(port, 7496 | 7497 | 4001 | 4002) && Some(port) != custom_port() {
                    return Err("Use a configured local IBKR socket.");
                }
                if !(1..=32767).contains(&client) {
                    return Err("Choose a nonzero client ID from 1 to 32767.");
                }
                watch.validate()?;
                if session.as_ref().is_some_and(|s| !s.task.is_finished()) {
                    return Err("Disconnect before changing sockets.");
                }
                let mut initial = Screen {
                    phase: "connecting",
                    port,
                    client,
                    seen: Some(Instant::now()),
                    ..Default::default()
                };
                initial.update(watch);
                let screen = Arc::new(Mutex::new(initial));
                let shared = screen.clone();
                let recent = self.recent.clone();
                let task = tokio::spawn(async move {
                    let error = run(port, client, &shared, &recent).await;
                    shared.lock().unwrap().stop(error);
                });
                *session = Some(Session { screen, task });
            }
            Command::Disconnect => *session = None,
            Command::Watch { watch } => {
                watch.validate()?;
                let s = session
                    .as_ref()
                    .filter(|s| !s.task.is_finished())
                    .ok_or("Connect the feed first.")?;
                s.screen.lock().unwrap().update(watch);
            }
            Command::Status => {}
        }
        let mut result = if let Some(s) = session.as_ref() {
            let mut view = s.screen.lock().unwrap();
            view.seen = Some(Instant::now());
            if s.task.is_finished() && view.phase != "offline" {
                view.stop("Connection ended.".into());
            }
            view.snapshot()
        } else {
            json!({"phase":"offline"})
        };
        result["now"] = json!(chrono::Utc::now().timestamp_millis());
        result["custom"] = json!(custom_port());
        Ok(result)
    }
}

#[derive(Hash, Eq, PartialEq, Clone, Debug)]
enum Line {
    Quote(String),
    Trades(String),
    Depth(String),
}
enum Event {
    Quote(TickTypes),
    Trade(TickLast),
    Depth(MarketDepths),
    End(String),
    Notice(i32),
}
type Events = BoxStream<'static, Event>;

fn notice(code: i32) -> String {
    let reason = match code {
        100 | 101 | 309 => {
            "Market data line or pacing limit. Reduce the watchlist or disable depth."
        }
        200 => "Unknown or ambiguous contract. Check the listing in TWS.",
        316 => "Depth halted. Restart depth when available.",
        326 => "Client ID in use. Choose another ID.",
        10089 => {
            "This feed lacks API access. Check Market Data API Acknowledgement and the listing’s API subscription in Client Portal."
        }
        354 | 10090 | 10167 | 10168 | 10186 => {
            "Check API market data permissions and acknowledgement in IBKR."
        }
        10197 => "Competing IBKR session. Check other logins.",
        _ => "Check the API message in TWS.",
    };
    format!("IBKR {code} · {reason}")
}

fn diagnostic(e: Error) -> String {
    match e {
        Error::Notice(n) => notice(n.code),
        Error::ClientIdInUse { .. } => notice(326),
        Error::ServerVersion {
            required, actual, ..
        } => format!("Update TWS or Gateway. Protocol {actual} is older than {required}."),
        Error::ConnectionRejected(_) => {
            "Socket rejected. Check local access and API settings in TWS.".into()
        }
        _ => "IBKR connection unavailable. Check login, socket port and API access.".into(),
    }
}

fn messages<T: Send + 'static>(
    subscription: impl Stream<Item = Result<SubscriptionItem<T>, Error>> + Send + 'static,
    convert: fn(T) -> Event,
) -> Events {
    subscription
        .map(move |entry| match entry {
            Ok(SubscriptionItem::Data(item)) => convert(item),
            Ok(SubscriptionItem::Notice(n)) => Event::Notice(n.code),
            Ok(SubscriptionItem::Gap(_)) => Event::End("Data gap. Restart this stream.".into()),
            Err(e) => Event::End(diagnostic(e)),
        })
        .chain(stream::iter([Event::End(
            "Stream ended. Reconnect to retry.".into(),
        )]))
        .boxed()
}

async fn subscribe(client: &Client, key: &Line) -> Result<Events, String> {
    let symbol = match key {
        Line::Quote(t) | Line::Trades(t) | Line::Depth(t) => t,
    };
    let c = contract(symbol)?;
    // No snapshots (including chargeable regulatory snapshots), history, account
    // calls, historical prefix on tick streams, or order interface.
    Ok(match key {
        Line::Quote(_) => messages(
            client
                .market_data(&c)
                .subscribe()
                .await
                .map_err(diagnostic)?,
            Event::Quote,
        ),
        Line::Trades(_) => messages(
            client.tick_by_tick(&c).last().await.map_err(diagnostic)?,
            Event::Trade,
        ),
        Line::Depth(_) => messages(
            client
                .market_depth(&c, ROWS)
                .smart_depth(SmartDepth::Yes)
                .subscribe()
                .await
                .map_err(diagnostic)?,
            Event::Depth,
        ),
    })
}

fn apply(screen: &mut Screen, key: &Line, event: Event) -> Result<(), String> {
    let now = chrono::Utc::now().timestamp_millis();
    match (key, event) {
        (_, Event::End(why)) => return Err(why),
        (Line::Quote(t), Event::Notice(10090)) => {
            if let Some(q) = screen.quotes.get_mut(t) {
                q.error = Some(notice(10090));
            }
        }
        (_, Event::Notice(code)) => return Err(notice(code)),
        (Line::Quote(t), Event::Quote(value)) => {
            if let Some(q) = screen.quotes.get_mut(t) {
                q.tick(value, now);
            }
        }
        (Line::Trades(t), Event::Trade(value))
            if t == &screen.watch.selected && screen.watch.trades =>
        {
            screen.tape.trade(value, now)
        }
        (Line::Depth(t), Event::Depth(value))
            if t == &screen.watch.selected && screen.watch.depth =>
        {
            if !screen.book.apply(value, now) {
                return Err("Depth sequence lost. Restart depth.".into());
            }
        }
        _ => {}
    }
    Ok(())
}

async fn run(
    port: u16,
    id: i32,
    shared: &Mutex<Screen>,
    recent: &Mutex<HashMap<String, Instant>>,
) -> String {
    let builder = Client::builder()
        .address(format!("127.0.0.1:{port}"))
        .client_id(id)
        .max_reconnect_attempts(0);
    let client = match timeout(Duration::from_secs(10), builder.connect()).await {
        Ok(Ok(c)) => c,
        Ok(Err(e)) => return diagnostic(e),
        Err(_) => return "No API handshake. Check for a connection prompt in TWS.".into(),
    };
    if let Err(e) = client
        .switch_market_data_type(MarketDataType::Realtime)
        .await
    {
        return diagnostic(e);
    }
    {
        let mut view = shared.lock().unwrap();
        view.server = Some(client.server_version());
        view.phase = "connected";
    }
    let mut streams = StreamMap::<Line, Events>::new();
    let mut attempted = HashSet::<Line>::new();
    let mut tick = interval(Duration::from_millis(125));
    tick.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    loop {
        tokio::select! {
            Some((key, event)) = streams.next(), if !streams.is_empty() => {
                let mut view = shared.lock().unwrap();
                if let Err(e) = apply(&mut view, &key, event) {
                    view.failed(&key, e);
                    streams.remove(&key);
                }
                continue;
            }
            _ = tick.tick() => {}
        }
        // Never carry a book or an apparently continuous chart over an outage.
        let link = client.link_state();
        if !client.is_connected()
            || link.session != 0
            || link.data_losses != 0
            || matches!(link.tws, TwsLink::Lost { .. })
        {
            return "IBKR link lost. Check TWS, then reconnect for fresh subscriptions.".into();
        }
        if link
            .farms
            .iter()
            .any(|f| f.kind == DataFarmKind::MarketData && f.status == ConnectivityStatus::Broken)
        {
            return "IBKR market data farm unavailable. Check TWS before reconnecting.".into();
        }
        let requested = {
            let view = shared.lock().unwrap();
            if view.seen.is_none_or(|t| t.elapsed() > IDLE) {
                return "Closed after 90 seconds without a desktop viewer.".into();
            }
            view.watch.lines()
        };
        attempted.retain(|key| {
            if requested.contains(key) {
                true
            } else {
                streams.remove(key);
                false
            }
        });
        // At most eight starts per second. A denied line remains stopped
        // until removed and added again or the owner reconnects.
        for key in requested {
            if attempted.contains(&key) {
                continue;
            }
            if let Line::Trades(t) = &key {
                let mut times = recent.lock().unwrap();
                times.retain(|_, stamp| stamp.elapsed() < TICK_PAUSE);
                let mut view = shared.lock().unwrap();
                if let Some(then) = times.get(t) {
                    view.tape.waiting =
                        Some(TICK_PAUSE.saturating_sub(then.elapsed()).as_secs() + 1);
                    continue;
                }
                view.tape.waiting = None;
                times.insert(t.clone(), Instant::now());
            }
            attempted.insert(key.clone());
            match timeout(Duration::from_secs(3), subscribe(&client, &key)).await {
                Ok(Ok(s)) => {
                    streams.insert(key, s);
                }
                Ok(Err(error)) => shared.lock().unwrap().failed(&key, error),
                Err(_) => return "IBKR subscription timeout. Check TWS and reconnect.".into(),
            }
            break;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn us_and_paris_stocks() {
        let us = contract("AAPL.US").unwrap();
        assert_eq!(us.exchange, "SMART");
        assert_eq!(us.currency, "USD");
        let fr = contract("MC.PA").unwrap();
        assert_eq!(fr.primary_exchange, "SBF");
        assert_eq!(fr.currency, "EUR");
        for t in ["", "AAPL", "AAPL\0.US", "A.US.PA", "MC.LSE", "<.PA"] {
            assert!(contract(t).is_err());
        }
    }
    #[test]
    fn spot_fx_uses_idealpro_and_only_requests_quotes() {
        let pair = contract("EURUSD.FOREX").unwrap();
        assert_eq!(pair.symbol, "EUR");
        assert_eq!(pair.exchange, "IDEALPRO");
        assert_eq!(pair.currency, "USD");
        for bad in [
            "EUR/USD",
            "EUR.FOREX",
            "EURUSD-X.FOREX",
            "USDUSD.FOREX",
            "EUR1SD.FOREX",
        ] {
            assert!(contract(bad).is_err());
        }
        let mut watch = Watch {
            symbols: vec!["EURUSD.FOREX".into(), "ABC.US".into()],
            selected: "EURUSD.FOREX".into(),
            ..Default::default()
        };
        assert!(watch.validate().is_ok());
        assert!(watch.lines().iter().all(|l| matches!(l, Line::Quote(_))));
        watch.trades = true;
        assert!(watch.validate().is_err());
        watch.trades = false;
        watch.depth = true;
        assert!(watch.validate().is_err());
        watch.selected = "ABC.US".into();
        assert!(watch.validate().is_ok());
        assert!(notice(10089).contains("API subscription"));
    }
    #[test]
    fn reject_unsafe_connections_and_actions() {
        let feed = Station::default();
        let watch = Watch {
            symbols: vec!["ABC.US".into()],
            selected: "ABC.US".into(),
            ..Default::default()
        };
        assert!(
            feed.request(Command::Connect {
                port: 80,
                client: 1,
                watch: watch.clone()
            })
            .is_err()
        );
        assert!(
            feed.request(Command::Connect {
                port: 7496,
                client: 0,
                watch: watch.clone()
            })
            .is_err()
        );
        assert!(
            Watch {
                symbols: vec!["ABC.US".into(); 17],
                ..watch.clone()
            }
            .validate()
            .is_err()
        );
        assert!(
            Watch {
                symbols: vec!["ABC.US".into(); 2],
                ..watch
            }
            .validate()
            .is_err()
        );
        for body in [
            json!({"action":"placeOrder"}),
            json!({"action":"connect","host":"remote","port":7496,"client":3,"watch":{"symbols":["A.US"],"selected":"A.US","trades":false,"depth":false}}),
        ] {
            assert!(serde_json::from_value::<Command>(body).is_err());
        }
    }
}
