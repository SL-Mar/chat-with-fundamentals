//! Prove the upstream WebSocket is responding independently of trading activity
//! and of the periodic snapshots Rust sends to the local chart.
use axum::body::Bytes;
use serde_json::{Value, json};
use std::time::Duration;
use tokio::time::Instant;
use tokio_tungstenite::tungstenite::Message;

const PERIOD: Duration = Duration::from_secs(10);
const DEADLINE: Duration = Duration::from_secs(8);

pub(super) struct Heartbeat {
    next: Instant,
    sequence: u64,
    sent: Option<Instant>,
    market_update: bool,
    reply: Value,
}

impl Heartbeat {
    pub(super) fn new() -> Self {
        Self {
            next: Instant::now(),
            sequence: 0,
            sent: None,
            market_update: false,
            reply: Value::Null,
        }
    }

    pub(super) fn observed_price(&mut self) {
        self.market_update = true;
    }

    pub(super) fn poll(&mut self, now: Instant) -> Result<Option<Message>, ()> {
        if let Some(sent) = self.sent {
            if now.duration_since(sent) < DEADLINE {
                return Ok(None);
            }
            // Never interrupt a working price stream solely because an
            // intermediary filtered a control frame. Remove the old RTT.
            if !self.market_update {
                return Err(());
            }
            self.sent = None;
            self.reply = json!({"unverified":true});
        }
        if now < self.next {
            return Ok(None);
        }
        self.sequence += 1;
        self.sent = Some(now);
        self.market_update = false;
        self.next = now + PERIOD;
        Ok(Some(Message::Ping(Bytes::copy_from_slice(
            &self.sequence.to_be_bytes(),
        ))))
    }

    pub(super) fn acknowledge(&mut self, payload: &[u8], now: Instant) -> bool {
        let Some(sent) = self.sent else { return false };
        let duration = now.duration_since(sent);
        if payload != self.sequence.to_be_bytes() || duration >= DEADLINE {
            return false;
        }
        self.sent = None;
        self.reply = json!({"checkedAt":chrono::Utc::now().timestamp_millis(),"rttMs":duration.as_millis() as u64});
        true
    }

    pub(super) fn snapshot(&self) -> Value {
        self.reply.clone()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::live::{Feed, pump};
    use futures_util::{SinkExt, StreamExt};
    use tokio::{sync::watch, time::timeout};
    use tokio_tungstenite::{WebSocketStream, tungstenite::protocol::Role};

    #[test]
    fn only_a_matching_timely_reply_confirms_the_socket() {
        let mut h = Heartbeat::new();
        let start = Instant::now();
        let first = h.poll(start).unwrap().unwrap().into_data();
        assert!(!h.acknowledge(b"wrong", start));
        assert!(h.snapshot().is_null());
        let reply = start + Duration::from_millis(154);
        assert!(h.acknowledge(&first, reply));
        assert!(!h.acknowledge(&first, reply));
        assert_eq!(h.snapshot()["rttMs"], 154);
        let second = h.poll(start + PERIOD).unwrap().unwrap().into_data();
        assert!(!h.acknowledge(&first, start + PERIOD));
        assert!(!h.acknowledge(&second, start + PERIOD + DEADLINE));
        assert!(h.poll(start + PERIOD + DEADLINE).is_err());
    }

    #[test]
    fn missing_pong_with_market_data_preserves_stream_and_clears_old_rtt() {
        let mut h = Heartbeat::new();
        let start = Instant::now();
        let first = h.poll(start).unwrap().unwrap().into_data();
        assert!(h.acknowledge(&first, start));
        assert!(h.poll(start + PERIOD).unwrap().is_some());
        h.observed_price();
        assert!(h.poll(start + PERIOD + DEADLINE).unwrap().is_none());
        assert_eq!(h.snapshot(), json!({"unverified": true}));
        assert!(h.poll(start + PERIOD * 2).unwrap().is_some());
        assert!(h.poll(start + PERIOD * 2 + DEADLINE).is_err());
    }

    #[tokio::test(start_paused = true)]
    async fn quiet_market_survives_then_silent_socket_times_out_despite_local_snapshots() {
        let (a, b) = tokio::io::duplex(8192);
        let mut server = WebSocketStream::from_raw_socket(a, Role::Server, None).await;
        let client = WebSocketStream::from_raw_socket(b, Role::Client, None).await;
        let (out, mut rx) = watch::channel(Bytes::new());
        let feed = Feed::new("AF.PA").unwrap();
        let running = tokio::spawn(async move { pump(client, &feed, &out).await });
        server
            .send(Message::text(r#"{"status_code":200}"#))
            .await
            .unwrap();
        assert!(server.next().await.unwrap().unwrap().is_text());
        let t = chrono::Utc::now().timestamp_millis() - 900_000;
        server
            .send(Message::text(
                json!({"s":"AF.PA","p":10,"t":t,"v":100}).to_string(),
            ))
            .await
            .unwrap();

        // Tungstenite queues an automatic reply when reading each ping.
        for _ in 0..8 {
            let frame = timeout(PERIOD + Duration::from_secs(1), server.next())
                .await
                .unwrap()
                .unwrap()
                .unwrap();
            assert!(frame.is_ping());
            tokio::time::sleep(Duration::from_millis(128)).await;
            server.flush().await.unwrap();
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
        let last = serde_json::from_slice::<Value>(&rx.borrow_and_update()).unwrap();
        assert_eq!(last["socket"]["rttMs"], 128);
        assert_eq!(last["state"], "reference");
        assert_eq!(last["t"], t);
        assert_eq!(last["samples"], 1);
        assert!(last.get("bar").is_none());
        // Stop reading. Ignore local replays, incoming garbage and unrelated symbols.
        let lost = Instant::now();
        for _ in 0..3 {
            rx.changed().await.unwrap();
            let replay = serde_json::from_slice::<Value>(&rx.borrow_and_update()).unwrap();
            assert_eq!(replay, last);
            server.send(Message::text("garbage")).await.unwrap();
            server
                .send(Message::text(
                    json!({"s":"OTHER.PA","p":9,"v":5,"t":t+1}).to_string(),
                ))
                .await
                .unwrap();
        }
        assert_eq!(
            timeout(DEADLINE, running).await.unwrap().unwrap(),
            "disconnect"
        );
        assert!(lost.elapsed() <= PERIOD + DEADLINE);
    }

    #[tokio::test(start_paused = true)]
    async fn a_blocked_write_cannot_suspend_the_watchdog() {
        let start = Instant::now();
        assert!(!crate::live::written(std::future::pending()).await);
        assert!(start.elapsed() < DEADLINE);
    }
}
