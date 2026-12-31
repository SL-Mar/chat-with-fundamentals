//! One Ollama generation at a time. Foreground tasks keep their arrival order
//! and run before waiting automatic work. Never interrupt a running generation.
use std::{
    collections::VecDeque,
    sync::{Arc, Mutex},
};
use tokio::sync::Notify;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Job {
    Briefing,
    Ideas,
    Annotation,
    Chat,
    Scan,
    Design,
    Explain,
    Lookup,
}
impl Job {
    fn background(self) -> bool {
        matches!(self, Self::Briefing | Self::Ideas | Self::Annotation)
    }
    fn label(self) -> &'static str {
        match self {
            Self::Briefing => "the market summary",
            Self::Ideas => "the daily stock selection",
            Self::Annotation => "a block appraisal",
            Self::Chat | Self::Lookup => "another question",
            Self::Scan => "a scan",
            Self::Design => "a View",
            Self::Explain => "an explanation",
        }
    }
}

struct Entry {
    job: Job,
    ticket: Option<u32>,
    ready: Notify,
}
#[derive(Default)]
pub(crate) struct Queue(Mutex<VecDeque<Arc<Entry>>>);
pub(crate) struct Turn<'a> {
    queue: &'a Queue,
    entry: Arc<Entry>,
}

impl Queue {
    fn enqueue(&self, job: Job, ticket: Option<u32>) -> Turn<'_> {
        let entry = Arc::new(Entry {
            job,
            ticket,
            ready: Notify::new(),
        });
        let mut line = self.0.lock().unwrap();
        let pos = if job.background() {
            line.len()
        } else {
            // The first entry owns the model, even if it is still waking up.
            line.iter()
                .enumerate()
                .skip(1)
                .find(|(_, e)| e.job.background())
                .map_or(line.len(), |(i, _)| i)
        };
        line.insert(pos, entry.clone());
        if pos == 0 {
            entry.ready.notify_one();
        }
        Turn { queue: self, entry }
    }

    pub(crate) async fn enter(&self, job: Job) -> Turn<'_> {
        self.acquire(job, None).await
    }
    pub(crate) async fn acquire(&self, job: Job, ticket: Option<u32>) -> Turn<'_> {
        let turn = self.enqueue(job, ticket);
        turn.entry.ready.notified().await;
        turn
    }
    // Aggregate count only, including the owner. Never expose other tabs' tickets.
    pub(crate) fn depth(&self) -> usize {
        self.0.lock().unwrap().len()
    }

    // Only the matching tab's queue position and the type of the current
    // task are visible. Never retain prompts, tickers or model output.
    pub(crate) fn status(&self, ticket: u32) -> Option<(usize, &'static str)> {
        let line = self.0.lock().unwrap();
        let ahead = line.iter().position(|e| e.ticket == Some(ticket))?;
        Some((ahead, line.front()?.job.label()))
    }
}

impl Drop for Turn<'_> {
    fn drop(&mut self) {
        // Runs on normal completion, errors and cancellation, including
        // cancellation between a wake-up and the next poll of a request.
        let mut line = self.queue.0.lock().unwrap();
        if let Some(i) = line.iter().position(|e| Arc::ptr_eq(e, &self.entry)) {
            line.remove(i);
            if i == 0
                && let Some(next) = line.front()
            {
                next.ready.notify_one();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::time::{Duration, timeout};

    #[test]
    fn aggregate_depth_counts_the_owner_and_forgets_cancelled_requests() {
        let queue = Queue::default();
        let first = queue.enqueue(Job::Chat, Some(99));
        let second = queue.enqueue(Job::Briefing, None);
        assert_eq!(queue.depth(), 2);
        drop(second);
        assert_eq!(queue.depth(), 1);
        drop(first);
        assert_eq!(queue.depth(), 0);
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn market_route_waits_and_direct_screens_bypass_the_queue() {
        use crate::{App, run};
        use serde_json::json;
        use tokio::sync::Semaphore;
        let queue = Arc::new(Queue::default());
        let state = App {
            client: reqwest::Client::new(),
            host: String::new(),
            session: String::new(),
            phone: None,
            workspace: None,
            archive_error: false,
            quit: None,
            generation: queue.clone(),
            outlook: Default::default(),
            pulse: Default::default(),
            updating: Default::default(),
            terminal: Default::default(),
            commentary: Default::default(),
            headline_cache: Default::default(),
            coding: Arc::new(Semaphore::new(1)),
            downloads: Arc::new(Semaphore::new(1)),
        };
        let active = queue.enter(Job::Ideas).await;
        // Invalid text guarantees validation after handoff cannot call a provider.
        let mut lookup = Box::pin(run(
            state.clone(),
            "market_plan",
            json!({
                "question":"","area":"fr","model":"offline","ticket":217
            }),
        ));
        assert!(
            timeout(Duration::from_millis(10), &mut lookup)
                .await
                .is_err()
        );
        let status = run(state.clone(), "model_status", json!({"ticket":217}))
            .await
            .unwrap();
        assert_eq!(
            status,
            json!({"ahead":1,"active":"the daily stock selection"})
        );
        let direct = run(
            state.clone(),
            "market_plan",
            json!({"query":{
                "tool":"screen","subject":"PA","metric":"market_capitalization","direction":"desc","limit":5
            }}),
        );
        assert_eq!(
            timeout(Duration::from_secs(1), direct)
                .await
                .unwrap()
                .unwrap()["name"],
            "stock_screener"
        );
        drop(active);
        let err = timeout(Duration::from_secs(1), lookup)
            .await
            .unwrap()
            .unwrap_err();
        assert!(err.contains("short market question"));
        assert!(queue.status(217).is_none());
    }
    #[tokio::test]
    async fn lookup_goes_next_without_overlapping_or_losing_the_briefing() {
        let q = Queue::default();
        let summary = q.enter(Job::Briefing).await;
        let ideas = q.enqueue(Job::Ideas, None);
        let note = q.enqueue(Job::Annotation, None);
        let mut lookup = Box::pin(q.acquire(Job::Lookup, Some(12)));
        assert!(
            timeout(Duration::from_millis(10), &mut lookup)
                .await
                .is_err()
        );
        assert_eq!(q.status(12), Some((1, "the market summary")));
        assert_eq!(q.status(20), None);
        drop(summary);
        let question = timeout(Duration::from_secs(1), lookup).await.unwrap();
        assert_eq!(q.status(12).unwrap().0, 0);
        drop(question);
        assert!(q.status(12).is_none());
        timeout(Duration::from_secs(1), ideas.entry.ready.notified())
            .await
            .unwrap();
        drop(ideas);
        timeout(Duration::from_secs(1), note.entry.ready.notified())
            .await
            .unwrap();
    }

    #[tokio::test]
    async fn cancelled_waiters_and_dropped_owners_release_the_next_request() {
        let q = Queue::default();
        let active = q.enter(Job::Chat).await;
        let waiting = q.enqueue(Job::Lookup, Some(1));
        let next = q.enqueue(Job::Lookup, Some(2));
        let last = q.enqueue(Job::Lookup, Some(3));
        assert_eq!(q.status(3).unwrap().0, 3);
        drop(waiting);
        assert!(q.status(1).is_none());
        assert_eq!(q.status(2).unwrap().0, 1);
        drop(active);
        drop(next);
        timeout(Duration::from_secs(1), last.entry.ready.notified())
            .await
            .unwrap();
        drop(last);
        assert!(q.0.lock().unwrap().is_empty());
    }
}
