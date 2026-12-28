//! Desktop BYOK. Never round-trip the saved secret through the browser.
use crate::accounts::Check;
use serde::Deserialize;
use std::path::{Path, PathBuf};
use zeroize::Zeroizing;

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "lowercase")]
enum Provider {
    Eodhd,
    OpenRouter,
}

impl Provider {
    fn path(self) -> Option<PathBuf> {
        let dir = std::env::var_os("CWF_HOME")
            .map(PathBuf::from)
            .or_else(|| std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".config/cwf")))?;
        Some(dir.join(match self {
            Self::Eodhd => "eodhd.key",
            Self::OpenRouter => "openrouter.key",
        }))
    }

    fn accepts(self, key: &str) -> bool {
        (8..=160).contains(&key.len())
            && key
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"_-.".contains(&c))
            && match self {
                Self::Eodhd => !key.starts_with("sk-"),
                Self::OpenRouter => key.starts_with("sk-or-") && key.len() >= 24,
            }
    }

    fn load(self) -> Option<Zeroizing<String>> {
        let value = read(&self.path()?)?;
        self.accepts(&value).then_some(value)
    }
}

pub fn local() -> Option<Zeroizing<String>> {
    Provider::Eodhd.load()
}
pub fn coder() -> Option<Zeroizing<String>> {
    Provider::OpenRouter.load()
}

#[cfg(unix)]
fn read(file: &Path) -> Option<Zeroizing<String>> {
    use std::os::unix::fs::MetadataExt;
    let m = file.symlink_metadata().ok()?;
    if !m.is_file() || m.nlink() != 1 || m.mode() & 0o077 != 0 || m.len() > 162 {
        return None;
    }
    let s = Zeroizing::new(std::fs::read_to_string(file).ok()?);
    let value = s.trim();
    if !(8..=160).contains(&value.len())
        || !value
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_-.".contains(&c))
    {
        return None;
    }
    Some(Zeroizing::new(value.to_owned()))
}
#[cfg(not(unix))]
fn read(_: &Path) -> Option<Zeroizing<String>> {
    None
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Change {
    provider: Provider,
    action: String,
    #[serde(default)]
    key: String,
    confirmed: bool,
}

impl Change {
    pub fn apply(self) -> Check<()> {
        self.write(
            &self
                .provider
                .path()
                .ok_or("No personal configuration folder.")?,
        )
    }

    #[cfg(not(unix))]
    fn write(&self, _: &Path) -> Check<()> {
        Err("Persistent key setup is unavailable on this system.")
    }

    #[cfg(unix)]
    fn write(&self, path: &Path) -> Check<()> {
        use std::{
            fs,
            io::Write,
            os::unix::fs::{DirBuilderExt, MetadataExt},
        };
        const IO: &str = "Check permissions on the CWF configuration folder.";
        const STALE: &str =
            "Key file changed or is not private. Reopen setup and check file permissions.";
        if !self.confirmed {
            return Err("Confirm the key change.");
        }
        let key = self.key.trim();
        let forget = self.action == "forget";
        if forget && !key.is_empty()
            || !matches!(self.action.as_str(), "save" | "replace" | "forget")
        {
            return Err("Unknown key change.");
        }
        if !forget && !self.provider.accepts(key) {
            return Err("Check the key format and selected provider.");
        }

        let dir = path.parent().ok_or(IO)?;
        fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(dir)
            .map_err(|_| IO)?;
        let m = dir.symlink_metadata().map_err(|_| IO)?;
        if !m.is_dir() || m.mode() & 0o022 != 0 {
            return Err(IO);
        }
        if self.action != "save" && !read(path).is_some_and(|s| self.provider.accepts(&s)) {
            return Err(STALE);
        }
        if forget {
            return fs::remove_file(path).map_err(|_| IO);
        }

        let mut file = tempfile::NamedTempFile::new_in(dir).map_err(|_| IO)?;
        writeln!(file, "{key}").map_err(|_| IO)?;
        file.as_file().sync_all().map_err(|_| IO)?;
        if self.action == "save" {
            file.persist_noclobber(path).map_err(|_| STALE)?;
        } else {
            file.persist(path).map_err(|_| IO)?;
        }
        Ok(())
    }
}

impl Drop for Change {
    fn drop(&mut self) {
        use zeroize::Zeroize;
        self.key.zeroize();
    }
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};

    #[test]
    fn private_setup_is_explicit_atomic_and_provider_specific() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("config/eodhd.key");
        let mut change = Change {
            provider: Provider::Eodhd,
            action: "save".into(),
            key: "test-only-credential".into(),
            confirmed: false,
        };
        assert!(change.write(&file).is_err());
        assert!(!file.exists());
        change.confirmed = true;
        change.write(&file).unwrap();
        assert_eq!(file.metadata().unwrap().permissions().mode() & 0o777, 0o600);
        change.key = "test-only-rotated".into();
        assert!(change.write(&file).is_err());
        assert_eq!(read(&file).unwrap().as_str(), "test-only-credential");
        change.action = "replace".into();
        change.write(&file).unwrap();
        assert_eq!(read(&file).unwrap().as_str(), "test-only-rotated");
        change.provider = Provider::OpenRouter;
        assert!(change.write(&file).is_err());
        change.provider = Provider::Eodhd;
        change.action = "forget".into();
        change.key.clear();
        change.write(&file).unwrap();
        assert!(!file.exists());
    }
    #[test]
    fn refuses_shared_and_linked_secrets() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("key");
        std::fs::write(&file, "fixture-only").unwrap();
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o644)).unwrap();
        assert!(read(&file).is_none());
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o600)).unwrap();
        assert!(read(&file).is_some());
        let link = dir.path().join("link");
        symlink(&file, &link).unwrap();
        assert!(read(&link).is_none());
        let change = Change {
            provider: Provider::Eodhd,
            action: "replace".into(),
            key: "fixture-updated".into(),
            confirmed: true,
        };
        assert!(change.write(&link).is_err());
        assert_eq!(read(&file).unwrap().as_str(), "fixture-only");
        std::fs::remove_file(&link).unwrap();
        std::fs::hard_link(&file, &link).unwrap();
        assert!(read(&link).is_none());
        assert!(change.write(&link).is_err());
    }
}
