//! Cooperate across independent desktop processes without opening a second feed.
//! The existing file lock remains the authority, even with an older CWF build.
use std::{
    fs::{self, File, OpenOptions},
    io::{self, ErrorKind, Read, Write},
    path::{Path, PathBuf},
    time::Duration,
};
use tokio::time::{sleep, timeout};

const ID_LEN: usize = 32;
const PREFIX: &str = "cwf-v1-";
const RECORD_LEN: u64 = (PREFIX.len() + ID_LEN) as u64;
const MARKER: &str = "live.owner";

/// Each connection gets a fresh file with a random identifier. There are no
/// symbols, API credentials, prices or process IDs in either coordination file.
pub(super) struct Lease {
    _lock: File,
    marker: Option<(File, PathBuf)>,
}

fn read_id(file: &mut File) -> Option<String> {
    let mut bytes = [0; RECORD_LEN as usize];
    if file.metadata().ok()?.len() != RECORD_LEN {
        return None;
    }
    file.read_exact(&mut bytes).ok()?;
    let id = std::str::from_utf8(&bytes).ok()?.strip_prefix(PREFIX)?;
    id.bytes()
        .all(|c| c.is_ascii_hexdigit())
        .then(|| id.to_owned())
}

// Verify and append on the same descriptor. If a new connection starts while
// a dialog is open, a stale click cannot signal its replacement.
fn owner(root: &Path, move_from: Option<&str>) -> Option<String> {
    let path = root.join(MARKER);
    if !path.symlink_metadata().ok()?.is_file() {
        return None;
    }
    let mut file = OpenOptions::new()
        .read(true)
        .append(move_from.is_some())
        .open(path)
        .ok()?;
    let id = read_id(&mut file)?;
    if move_from == Some(id.as_str()) {
        file.write_all(b"\n").ok()?;
    }
    Some(id)
}

pub(super) fn status(root: &Path) -> (bool, Option<String>) {
    // Older builds hold the lock without publishing a marker. A crashed
    // process may leave a marker without a lock. Only the lock proves activity.
    if root.join("live.lock").exists()
        && let Err(e) = super::shared_slot(root)
        && e.kind() == ErrorKind::WouldBlock
    {
        return (true, owner(root, None));
    }
    (false, None)
}

fn publish(root: &Path) -> io::Result<(File, PathBuf)> {
    let path = root.join(MARKER);
    // Only the lock holder may replace a stale marker. Never re-use its inode.
    if let Ok(meta) = path.symlink_metadata() {
        let mut prefix = [0; PREFIX.len()];
        if !meta.is_file() || meta.len() < RECORD_LEN {
            return Err(ErrorKind::AlreadyExists.into());
        }
        File::open(&path)?.read_exact(&mut prefix)?;
        if prefix != PREFIX.as_bytes() {
            return Err(ErrorKind::AlreadyExists.into());
        }
        fs::remove_file(&path)?;
    }
    let mut options = OpenOptions::new();
    options.read(true).write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&path)?;
    write!(file, "{PREFIX}{:032x}", rand::random::<u128>())?;
    Ok((file, path))
}

impl Lease {
    pub(super) async fn acquire(root: &Path, move_from: Option<&str>) -> io::Result<Self> {
        let moving = move_from.is_some_and(|id| owner(root, Some(id)).as_deref() == Some(id));
        let take = async {
            loop {
                match super::shared_slot(root) {
                    Ok(lock) => {
                        return Ok(Self {
                            _lock: lock,
                            marker: publish(root).ok(),
                        });
                    }
                    Err(e) if e.kind() == ErrorKind::WouldBlock => {
                        sleep(Duration::from_millis(30)).await
                    }
                    Err(e) => return Err(e),
                }
            }
        };
        let wait = if moving { 2000 } else { 350 };
        timeout(Duration::from_millis(wait), take)
            .await
            .unwrap_or_else(|_| Err(ErrorKind::WouldBlock.into()))
    }

    pub(super) async fn moved(&self) {
        let Some((file, _)) = &self.marker else {
            return std::future::pending().await;
        };
        loop {
            sleep(Duration::from_millis(150)).await;
            if file.metadata().is_ok_and(|m| m.len() > RECORD_LEN) {
                return;
            }
        }
    }
}

impl Drop for Lease {
    fn drop(&mut self) {
        if let Some((_, path)) = &self.marker {
            let _ = fs::remove_file(path);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn current(root: &Path) -> Option<String> {
        status(root).1
    }

    #[tokio::test]
    async fn moving_is_explicit_and_never_targets_a_replacement() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path();
        assert_eq!(current(root), None);
        let first = Lease::acquire(root, None).await.unwrap();
        let original = current(root).unwrap();
        assert!(Lease::acquire(root, None).await.is_err());
        assert_eq!(current(root).as_deref(), Some(original.as_str()));
        let finish = async {
            timeout(Duration::from_secs(1), first.moved())
                .await
                .unwrap();
            assert!(super::super::shared_slot(root).is_err());
            drop(first);
        };
        let (second, ()) = tokio::join!(Lease::acquire(root, Some(&original)), finish);
        let second = second.unwrap();
        let active = current(root).unwrap();
        assert_ne!(original, active);
        assert!(Lease::acquire(root, Some(&original)).await.is_err());
        assert_eq!(current(root).unwrap(), active);
        drop(second);
        assert!(current(root).is_none());
        assert!(!root.join(MARKER).exists());
    }
    #[tokio::test]
    async fn racing_starts_never_open_two_streams() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path();
        let (a, b) = tokio::join!(Lease::acquire(root, None), Lease::acquire(root, None));
        assert_ne!(a.is_ok(), b.is_ok());
        assert!(status(root).0);
        drop((a, b));
        assert_eq!(status(root), (false, None));
    }

    #[tokio::test]
    async fn legacy_or_crashed_windows_cannot_override_the_lock() {
        let temp = tempfile::tempdir().unwrap();
        let root = temp.path();
        let legacy = super::super::shared_slot(root).unwrap();
        assert_eq!(status(root), (true, None));
        assert!(Lease::acquire(root, Some("unknown")).await.is_err());
        drop(legacy);
        let (stale, path) = publish(root).unwrap();
        let dead = owner(root, None).unwrap();
        assert_eq!(status(root), (false, None));
        let next = Lease::acquire(root, None).await.unwrap();
        assert_ne!(current(root).unwrap(), dead);
        drop(stale);
        drop(next);
        fs::write(&path, b"unrelated").unwrap();
        let fallback = Lease::acquire(root, None).await.unwrap();
        assert_eq!(current(root), None);
        drop(fallback);
        assert_eq!(fs::read(path).unwrap(), b"unrelated");
    }
}
