//! Volatile quote, trades and SMART depth for one connection. No archive writes.
use ibapi::contracts::tick_types::TickType;
use ibapi::market_data::{
    MarketDataType,
    realtime::{DepthOperation, DepthSide, MarketDepths, TickLast, TickTypes},
};
use serde::Serialize;
use std::collections::VecDeque;

const MAX_AGE_MS: i64 = 30_000;

fn fresh(time: Option<i64>, now: i64) -> bool {
    time.is_some_and(|t| (0..MAX_AGE_MS).contains(&now.saturating_sub(t)))
}

#[derive(Default, Clone, Serialize)]
pub(super) struct Quote {
    mode: Option<&'static str>,
    pub error: Option<String>,
    bid: Option<f64>,
    ask: Option<f64>,
    last: Option<f64>,
    bid_size: Option<f64>,
    ask_size: Option<f64>,
    last_size: Option<f64>,
    open: Option<f64>,
    high: Option<f64>,
    low: Option<f64>,
    close: Option<f64>,
    volume: Option<f64>,
    halted: bool,
    updated: Option<i64>,
    last_time: Option<i64>,
    bid_at: Option<i64>,
    ask_at: Option<i64>,
    last_at: Option<i64>,
}

fn valid(x: f64) -> bool {
    x.is_finite() && x > 0. && x < 1e18
}

impl Quote {
    // The negotiated data type and a recent quote are separate facts. New bid
    // messages cannot keep a stale ask visible (or refresh the last trade).
    pub fn snapshot(&self, now: i64) -> Self {
        let mut row = self.clone();
        if self.mode != Some("Live") {
            return row;
        }
        if !fresh(row.bid_at, now) {
            row.bid = None;
            row.bid_size = None;
        }
        if !fresh(row.ask_at, now) {
            row.ask = None;
            row.ask_size = None;
        }
        if !fresh(row.last_at, now)
            || row
                .last_time
                .is_some_and(|t| !fresh(Some(t.saturating_mul(1000)), now))
        {
            row.last = None;
            row.last_size = None;
        }
        if row.halted || (row.bid.is_none() && row.ask.is_none() && row.last.is_none()) {
            let mode = if row.halted {
                "Halted"
            } else if row.updated.is_some() {
                "Stale"
            } else {
                "Awaiting price"
            };
            return Self {
                mode: Some(mode),
                error: row.error,
                halted: row.halted,
                updated: row.updated,
                ..Default::default()
            };
        }
        row
    }

    fn mode(&mut self, label: &'static str) {
        if self.mode != Some(label) {
            *self = Self {
                mode: Some(label),
                error: self.error.take(),
                ..Default::default()
            };
        }
    }

    fn price(&mut self, kind: TickType, value: f64, now: i64) {
        use TickType::*;
        let price = valid(value).then_some(value);
        match kind {
            Bid => {
                self.bid = price;
                self.bid_at = price.map(|_| now);
            }
            Ask => {
                self.ask = price;
                self.ask_at = price.map(|_| now);
            }
            Last => {
                self.last = price;
                self.last_at = price.map(|_| now);
            }
            Open => self.open = price,
            High => self.high = price,
            Low => self.low = price,
            Close => self.close = price,
            _ => return,
        }
        if price.is_some() && matches!(kind, Bid | Ask | Last) {
            self.updated = Some(now);
        }
        if self.bid.is_none() && self.ask.is_none() && self.last.is_none() {
            self.updated = None;
        }
    }

    fn size(&mut self, kind: TickType, value: f64) {
        use TickType::*;
        let size = (0.0..1e18).contains(&value).then_some(value);
        match kind {
            BidSize => self.bid_size = size,
            AskSize => self.ask_size = size,
            LastSize => self.last_size = size,
            Volume => self.volume = size,
            _ => {}
        }
    }

    pub fn tick(&mut self, tick: TickTypes, now: i64) {
        use MarketDataType::*;
        if let TickTypes::MarketDataType(mode) = tick {
            self.mode(match mode {
                Realtime => "Live",
                Frozen => "Frozen",
                Delayed => "Delayed",
                DelayedFrozen => "Delayed frozen",
                Unknown(_) => "Unverified",
            });
            return;
        }
        let kind = match &tick {
            TickTypes::Price(p) => p.tick_type,
            TickTypes::PriceSize(p) => p.price_tick_type,
            TickTypes::Size(p) => p.tick_type,
            TickTypes::String(p) => p.tick_type,
            TickTypes::Generic(p) => p.tick_type,
            _ => return,
        };
        // Require an explicit live callback. Delayed tick IDs veto a live label even
        // if the mode callback arrived out of order or a TWS preference changed.
        if matches!(i32::from(kind),66..=76|80..=83|88|90) && self.mode != Some("Delayed frozen") {
            self.mode("Delayed");
        }
        if self.mode != Some("Live") {
            return;
        }
        match tick {
            TickTypes::Price(p) => self.price(kind, p.price, now),
            TickTypes::PriceSize(p) => {
                self.price(kind, p.price, now);
                self.size(p.size_tick_type, p.size);
            }
            TickTypes::Size(p) => self.size(kind, p.size),
            TickTypes::String(p) if kind == TickType::LastTimestamp => {
                self.last_time = p
                    .value
                    .parse::<i64>()
                    .ok()
                    .filter(|v| *v > 0 && *v <= now / 1000 + 60);
            }
            TickTypes::Generic(p) if kind == TickType::Halted => self.halted = p.value > 0.,
            _ => {}
        }
    }
}

#[derive(Serialize)]
struct Level {
    price: f64,
    size: f64,
    venue: String,
}

#[derive(Default, Serialize)]
pub(super) struct Book {
    bids: Vec<Level>,
    asks: Vec<Level>,
    updated: Option<i64>,
    pub error: Option<String>,
}
pub(super) const ROWS: u16 = 5;

impl Book {
    pub fn snapshot(&self, now: i64) -> serde_json::Value {
        if self.updated.is_some() && !fresh(self.updated, now) {
            return serde_json::json!({"bids":[],"asks":[],"updated":self.updated,"error":"Stale depth. Waiting for an update."});
        }
        serde_json::json!(self)
    }

    pub fn apply(&mut self, event: MarketDepths, now: i64) -> bool {
        let (side, index, op, level) = match event {
            MarketDepths::Reset => {
                *self = Self::default();
                return true;
            }
            MarketDepths::Reroute(_) => return false,
            MarketDepths::MarketDepth(m) => (
                m.side,
                m.position,
                m.operation,
                Level {
                    price: m.price,
                    size: m.size,
                    venue: String::new(),
                },
            ),
            MarketDepths::MarketDepthL2(m) => (
                m.side,
                m.position,
                m.operation,
                Level {
                    price: m.price,
                    size: m.size,
                    venue: m.market_maker.chars().take(16).collect(),
                },
            ),
        };
        let list = match side {
            DepthSide::Ask => &mut self.asks,
            DepthSide::Bid => &mut self.bids,
            _ => return false,
        };
        let pos = index as usize;
        if pos >= ROWS as usize
            || (op != DepthOperation::Delete && (!valid(level.price) || !valid(level.size)))
        {
            return false;
        }
        match op {
            DepthOperation::Insert if pos <= list.len() => {
                list.insert(pos, level);
                list.truncate(ROWS as usize);
            }
            DepthOperation::Update if pos < list.len() => list[pos] = level,
            DepthOperation::Delete if pos < list.len() => {
                list.remove(pos);
            }
            _ => return false,
        }
        self.updated = Some(now);
        true
    }
}

#[derive(Serialize)]
struct Trade {
    time: i64,
    price: f64,
    size: f64,
    venue: String,
}
#[derive(Serialize)]
struct Candle {
    time: i64,
    open: f64,
    high: f64,
    low: f64,
    close: f64,
    volume: f64,
}
#[derive(Default, Serialize)]
pub(super) struct Tape {
    trades: VecDeque<Trade>,
    bars: VecDeque<Candle>,
    pub error: Option<String>,
    pub waiting: Option<u64>,
}

impl Tape {
    // Only actual Last prints. No historical prefix, no interpolation across gaps.
    pub fn trade(&mut self, tick: TickLast, now: i64) {
        let (time, price, size) = (tick.time.unix_timestamp(), tick.price, tick.size);
        if !valid(price) || !valid(size) || time <= 0 || time > now / 1000 + 60 {
            return;
        }
        let minute = time / 60 * 60;
        match self.bars.back_mut() {
            Some(b) if minute < b.time => return,
            Some(b) if minute == b.time => {
                b.high = b.high.max(price);
                b.low = b.low.min(price);
                b.close = price;
                b.volume += size;
            }
            _ => {
                if self.bars.len() == 390 {
                    self.bars.pop_front();
                }
                self.bars.push_back(Candle {
                    time: minute,
                    open: price,
                    high: price,
                    low: price,
                    close: price,
                    volume: size,
                });
            }
        }
        self.trades.push_front(Trade {
            time,
            price,
            size,
            venue: tick.exchange.chars().take(16).collect(),
        });
        self.trades.truncate(50);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ibapi::market_data::realtime::{MarketDepth, TickPrice};
    #[test]
    fn only_confirmed_live_prices_survive() {
        let mut q = Quote::default();
        let event = |tick_type, price| {
            TickTypes::Price(TickPrice {
                tick_type,
                price,
                ..Default::default()
            })
        };
        let live = TickTypes::MarketDataType(MarketDataType::Realtime);
        q.tick(event(TickType::Last, 9.), 1);
        assert!(q.last.is_none());
        q.tick(live.clone(), 2);
        q.tick(event(TickType::Bid, 10.), 3);
        assert_eq!(q.bid, Some(10.));
        q.tick(event(TickType::Bid, -1.), 4);
        assert_eq!(q.bid, None);
        q.tick(event(TickType::Last, 12.), 5);
        q.tick(event(TickType::DelayedLast, 14.), 6);
        assert_eq!(q.mode, Some("Delayed"));
        assert!(q.last.is_none());
        q.tick(live, 7);
        q.tick(event(TickType::Last, 11.), 8);
        q.tick(TickTypes::MarketDataType(MarketDataType::Frozen), 9);
        assert!(q.last.is_none() && q.updated.is_none());
    }
    #[test]
    fn fresh_bid_cannot_revive_old_ask_or_trade() {
        let mut q = Quote::default();
        q.mode("Live");
        q.price(TickType::Ask, 20., 100);
        q.price(TickType::Last, 19.5, 100);
        q.price(TickType::Bid, 19., 31_000);
        let row = q.snapshot(31_001);
        assert_eq!((row.ask, row.last, row.bid), (None, None, Some(19.)));
        assert_eq!(q.snapshot(61_000).mode, Some("Stale"));
        q.halted = true;
        assert_eq!(q.snapshot(31_100).bid, None);
    }
    #[test]
    fn book_sequence_and_reset() {
        use DepthOperation::*;
        let mut b = Book::default();
        let entry = |position, operation, price| {
            MarketDepths::MarketDepth(MarketDepth {
                position,
                operation,
                price,
                side: DepthSide::Bid,
                size: 30.,
            })
        };
        assert!(b.apply(entry(0, Insert, 20.), 1));
        assert!(b.apply(entry(0, Insert, 21.), 2));
        assert!(b.apply(entry(1, Update, 20.5), 3));
        assert!(b.apply(entry(0, Delete, 0.), 4));
        assert_eq!(b.bids[0].price, 20.5);
        assert_eq!(b.snapshot(31_000)["bids"], serde_json::json!([]));
        assert!(!b.apply(entry(3, Update, 1.), 5));
        assert!(b.apply(MarketDepths::Reset, 6));
        assert!(b.bids.is_empty() && b.updated.is_none());
    }
    #[test]
    fn minute_bars_are_bounded_and_do_not_fill_gaps() {
        let mut tape = Tape::default();
        for (t, p) in [(60, 10.), (62, 9.), (70, 13.), (180, 8.)] {
            tape.trade(
                TickLast {
                    time: TickLast::default().time.replace_second(0).unwrap()
                        + std::time::Duration::from_secs(t),
                    price: p,
                    size: 10.,
                    ..Default::default()
                },
                200000,
            );
        }
        assert_eq!(tape.bars.len(), 2);
        let b = &tape.bars[0];
        assert_eq!(
            (b.open, b.low, b.high, b.close, b.volume),
            (10., 9., 13., 13., 30.)
        );
        assert_eq!(tape.trades[0].price, 8.);
    }
}
