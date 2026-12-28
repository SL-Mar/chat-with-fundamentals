//! A quote can move before the next execution. Quoted sizes never contribute
//! to traded volume, daily bars, alerts, the journal or VWAP.
use super::{Feed, Minutes};
use serde_json::{Value, json};

#[derive(PartialEq)]
struct Quote {
    t: i64,
    bid: f64,
    ask: f64,
    bid_size: Option<u64>,
    ask_size: Option<u64>,
}

impl Quote {
    fn mid(&self) -> f64 {
        self.bid + (self.ask - self.bid) / 2.0
    }

    fn from_message(v: &Value, t: i64) -> Option<Self> {
        let bid = v["bp"].as_f64()?;
        let ask = v["ap"].as_f64()?;
        if !bid.is_finite() || !ask.is_finite() || bid <= 0.0 || ask < bid {
            return None;
        }
        let size = |name: &str| match v.get(name) {
            None | Some(Value::Null) => Some(None),
            Some(s) => s.as_u64().filter(|n| *n > 0).map(Some),
        };
        Some(Self {
            t,
            bid,
            ask,
            bid_size: size("bs")?,
            ask_size: size("as")?,
        })
    }
}

pub(super) fn prior_midpoint(v: &Value, t: i64) -> Option<f64> {
    Some(Quote::from_message(v, t)?.mid())
}

#[derive(Default)]
pub(super) struct Book {
    latest: Option<Quote>,
    updates: u64,
    date: Option<chrono::NaiveDate>,
    minutes: Minutes,
}
impl Book {
    pub(super) fn add(&mut self, feed: &Feed, v: &Value, now: i64) -> Option<()> {
        let (t, date) = feed.stamp(v, now)?;
        let q = Quote::from_message(v, t)?;
        if self
            .latest
            .as_ref()
            .is_some_and(|last| last.t > t || *last == q)
        {
            return None;
        }
        if self.date != Some(date) {
            *self = Self {
                date: Some(date),
                ..Default::default()
            };
        }
        self.updates = self.updates.checked_add(1)?;
        self.minutes.record(t, q.mid(), 0);
        self.latest = Some(q);
        Some(())
    }

    pub(super) fn snapshot(&self) -> Value {
        let Some(q) = &self.latest else {
            return json!({"state":"waiting"});
        };
        json!({"state":"quote","t":q.t,"bid":q.bid,"ask":q.ask,
            "bidSize":q.bid_size,"askSize":q.ask_size,"mid":q.mid(),
            "updates":self.updates,"minutes":self.minutes.snapshot(true)})
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn quote(t: i64, bid: f64, ask: f64) -> Value {
        json!({"s":"EXENS.PA","bp":bid,"ap":ask,"bs":350,"as":20,"t":t})
    }

    #[test]
    fn midpoint_retains_every_update_but_never_turns_depth_into_volume() {
        let mut feed = Feed::new("EXENS.PA").unwrap();
        assert_eq!(feed.endpoint(), "eu");
        feed.midpoint = true;
        assert_eq!(feed.endpoint(), "eu-quote");
        let mut us = Feed::new("AAPL.US").unwrap();
        us.midpoint = true;
        assert_eq!(us.endpoint(), "us-quote");
        let t = 1_798_452_000_000_i64;
        let mut book = Book::default();
        for (dt, bid, ask) in [
            (0, 100., 102.),
            (10, 104., 106.),
            (78, 98., 100.),
            (79, 101., 103.),
            (61000, 102., 104.),
        ] {
            book.add(&feed, &quote(t + dt, bid, ask), t + dt).unwrap();
        }
        let v = book.snapshot();
        assert_eq!(v["state"], "quote");
        assert_eq!(v["updates"], 5);
        assert_eq!(v["bidSize"], 350);
        assert_eq!(v["askSize"], 20);
        assert_eq!(v["mid"], 103.);
        assert_eq!(
            v["minutes"],
            json!([
                {"time":t/1000,"open":101.,"high":105.,"low":99.,"close":102.,"updates":4},
                {"time":t/1000+60,"open":103.,"high":103.,"low":103.,"close":103.,"updates":1}
            ])
        );
        for key in ["volume", "trades", "vwap", "bar", "price"] {
            assert!(v.get(key).is_none());
        }
        let next = t + 86_400_000;
        book.add(&feed, &quote(next, 102., 103.), next).unwrap();
        assert_eq!(book.snapshot()["updates"], 1);
        assert_eq!(book.snapshot()["minutes"].as_array().unwrap().len(), 1);
    }

    #[test]
    fn only_valid_two_sided_quotes_can_change_a_candle() {
        let feed = Feed::new("EXENS.PA").unwrap();
        let mut book = Book::default();
        let t = 1_798_452_000_000_i64;
        for bad in [
            quote(t, 103., 102.),
            quote(t, 0., 102.),
            quote(t + 61000, 100., 102.),
            json!({"s":"EXENS.PA","t":t,"bp":101.}),
            json!({"s":"EXENS.PA","t":t,"bp":101.,"ap":105.,"as":0}),
            json!({"s":"EXENS.PA","t":t,"v":17,"p":103.}),
            json!({"s":"MC.PA","t":t,"bp":101.,"ap":105.}),
        ] {
            assert!(book.add(&feed, &bad, t).is_none());
        }
        assert_eq!(book.snapshot()["state"], "waiting");
        let first = quote(t, 102., 103.);
        book.add(&feed, &first, t).unwrap();
        assert!(book.add(&feed, &first, t).is_none());
        assert!(book.add(&feed, &quote(t - 1, 70., 71.), t).is_none());
        assert_eq!(book.snapshot()["mid"], 102.5);
        assert_eq!(book.snapshot()["updates"], 1);
        let mut changed = first;
        changed["bs"] = json!(500);
        book.add(&feed, &changed, t).unwrap();
        assert_eq!(book.snapshot()["updates"], 2);
        assert_eq!(book.snapshot()["minutes"][0]["high"], 102.5);
    }
}
