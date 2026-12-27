//! Owner-only local configuration. Only the availability bit goes to the UI.
use std::path::PathBuf;
use zeroize::Zeroizing;

pub fn path() -> Option<PathBuf> {
    if let Some(dir) = std::env::var_os("CWF_HOME") {
        return Some(PathBuf::from(dir).join("eodhd.key"));
    }
    Some(PathBuf::from(std::env::var_os("HOME")?).join(".config/cwf/eodhd.key"))
}
#[cfg(unix)]
fn read(file: &std::path::Path) -> Option<Zeroizing<String>> {
    use std::os::unix::fs::PermissionsExt;
    let m = file.symlink_metadata().ok()?;
    if !m.is_file() || m.permissions().mode() & 0o077 != 0 || m.len() > 162 {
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
pub fn local() -> Option<Zeroizing<String>> {
    #[cfg(unix)]
    {
        read(&path()?)
    }
    #[cfg(not(unix))]
    {
        None
    }
}
#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::os::unix::fs::{PermissionsExt, symlink};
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
        symlink(file, &link).unwrap();
        assert!(read(&link).is_none());
    }
}
