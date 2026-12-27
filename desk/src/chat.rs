//! One isolated conversation per authenticated local browser session.
use anyhow::{Context, Result, ensure};
use serde_json::Value;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::{Child, ChildStdout, Stdio};
use std::sync::Mutex;

pub struct Chat {
    child: Child,
    replies: BufReader<ChildStdout>,
}

impl Chat {
    fn new(path: &str, session: &str, demo: bool) -> Result<Self> {
        let mut child = crate::conversation(Path::new(path), session, demo)?
            .arg("--web-worker")
            // Desktop and phone use local models only. Do not inherit provider credentials.
            .env_clear()
            .env("HOME", std::env::var_os("HOME").context("missing HOME")?)
            .env(
                "SLMAR_QUANT_HOME",
                Path::new(path)
                    .parent()
                    .and_then(Path::parent)
                    .context("archive root")?,
            )
            .env("PATH", "/usr/bin:/bin")
            .env("LC_ALL", "C.UTF-8")
            .env("CWF_LOCAL", "1")
            .env(
                "CWF_KEY_PATH",
                std::env::var_os("CWF_HOME")
                    .map(|p| Path::new(&p).join("eodhd.key"))
                    .unwrap_or_else(|| {
                        Path::new(&std::env::var_os("HOME").unwrap_or_default())
                            .join(".config/cwf/eodhd.key")
                    }),
            )
            .env("NO_COLOR", "1")
            .env("COLUMNS", "100")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        let replies = BufReader::new(child.stdout.take().context("missing conversation stream")?);
        Ok(Self { child, replies })
    }

    fn send(&mut self, data: &Value) -> Result<Value> {
        let input = self.child.stdin.as_mut().context("conversation ended")?;
        writeln!(input, "{data}")?;
        input.flush()?;
        let mut line = Vec::new();
        (&mut self.replies)
            .take(32_000_000)
            .read_until(b'\n', &mut line)?;
        ensure!(
            line.last() == Some(&b'\n'),
            "incomplete conversation response"
        );
        Ok(serde_json::from_slice(&line)?)
    }
}

impl Drop for Chat {
    fn drop(&mut self) {
        self.child.stdin.take();
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

pub fn request(
    worker: &Mutex<Option<Chat>>,
    path: &str,
    s: &str,
    demo: bool,
    data: Value,
) -> Result<Value> {
    let mut slot = worker
        .try_lock()
        .map_err(|_| anyhow::anyhow!("A reply is already in progress."))?;
    if slot.is_none() {
        *slot = Some(Chat::new(path, s, demo)?);
    }
    let result = slot.as_mut().unwrap().send(&data);
    if result.is_err() {
        // Never repeat a request that could already have been recorded or billed.
        slot.take();
        anyhow::bail!("Conversation interrupted. Reload to check the saved answer and costs.");
    }
    result
}
