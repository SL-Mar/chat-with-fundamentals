//! Tailscale Serve forwards only to loopback. The helper resolves the *existing*
//! paired Android node and checks both pinned device IDs before starting CWF.
use axum::http::HeaderMap;
use std::net::IpAddr;

#[derive(Clone)]
pub struct Phone {
    pub host: String,
    owner: String,
    ips: Vec<IpAddr>,
}
impl Phone {
    pub fn from_env() -> Result<Self, &'static str> {
        let get = |key| std::env::var(key).map_err(|_| "Pairing missing");
        Self::new(
            get("CWF_PHONE_HOST")?,
            get("CWF_PHONE_USER")?,
            &get("CWF_PHONE_IPS")?,
        )
    }
    fn new(host: String, owner: String, addresses: &str) -> Result<Self, &'static str> {
        let Some((domain, "8450")) = host.rsplit_once(':') else {
            return Err("Private host required");
        };
        let ips: Vec<IpAddr> = addresses
            .split(',')
            .map(str::parse)
            .collect::<Result<_, _>>()
            .map_err(|_| "Private address required")?;
        if !domain.ends_with(".ts.net")
            || !domain
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".-".contains(&b))
            || owner.trim().is_empty()
            || ips.is_empty()
            || !ips.iter().all(|ip| match ip {
                IpAddr::V4(v) => v.octets()[0] == 100 && (64..128).contains(&v.octets()[1]),
                IpAddr::V6(v) => v.segments()[..3] == [0xfd7a, 0x115c, 0xa1e0],
            })
        {
            return Err("Unverified Tailscale identity");
        }
        Ok(Self { host, owner, ips })
    }
    pub fn accepts(&self, h: &HeaderMap) -> bool {
        let login = h.get("tailscale-user-login").and_then(|v| v.to_str().ok());
        let addr = h
            .get_all("x-forwarded-for")
            .iter()
            .next_back()
            .and_then(|v| {
                v.to_str()
                    .ok()?
                    .rsplit(',')
                    .next()?
                    .trim()
                    .parse::<IpAddr>()
                    .ok()
            });
        h.get_all("tailscale-user-login").iter().count() == 1
            && login == Some(self.owner.as_str())
            && addr.is_some_and(|ip| self.ips.contains(&ip))
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_trusted_last_hop_and_owner() {
        let m = Phone::new(
            "desk.example.ts.net:8450".into(),
            "owner".into(),
            "100.70.0.2",
        )
        .unwrap();
        let mut h = HeaderMap::new();
        assert!(!m.accepts(&h));
        h.insert("tailscale-user-login", "owner".parse().unwrap());
        h.insert("x-forwarded-for", "100.70.0.2, 100.70.0.3".parse().unwrap());
        assert!(!m.accepts(&h));
        h.insert("x-forwarded-for", "100.70.0.2".parse().unwrap());
        assert!(m.accepts(&h));
        h.insert("tailscale-user-login", "other".parse().unwrap());
        assert!(!m.accepts(&h));
        assert!(Phone::new(m.host.clone(), "owner".into(), "127.0.0.1").is_err());
    }
}
