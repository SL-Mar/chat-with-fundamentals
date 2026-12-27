use crate::accounts::{Bar, Check};
use serde::{Deserialize, Serialize};
#[derive(Deserialize, Serialize, Clone, Debug)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub side: String,
    pub entry: f64,
    pub stop: f64,
    pub target: f64,
    pub budget: f64,
    pub ceiling: f64,
}
#[derive(Serialize, Debug)]
pub struct Sizing {
    pub shares: u64,
    pub notional: f64,
    pub risk: f64,
    pub gain: f64,
    pub multiple: f64,
    pub distance: f64,
}
pub fn size(p: &Plan) -> Check<Sizing> {
    if [p.entry, p.stop, p.target, p.budget, p.ceiling]
        .iter()
        .any(|x| !(0.0001..=1e10).contains(x))
    {
        return Err("Entrez cinq montants strictement positifs.");
    }
    let sign = match p.side.as_str() {
        "long" => 1.,
        "short" => -1.,
        _ => return Err("Sens invalide."),
    };
    let distance = (p.entry - p.stop) * sign;
    let reward = (p.target - p.entry) * sign;
    if distance < 0.000001 || reward < 0.000001 {
        return Err("L’invalidation et l’objectif doivent encadrer l’entrée dans le sens choisi.");
    }
    let mut shares = (p.budget / distance).min(p.ceiling / p.entry).floor() as u64;
    let fits =
        |n: u64| distance * n as f64 <= p.budget + 1e-8 && n as f64 * p.entry <= p.ceiling + 1e-8;
    if fits(shares + 1) {
        shares += 1
    }
    if !fits(shares) {
        shares = shares.saturating_sub(1)
    }
    if shares == 0 {
        return Err("Le budget de risque ou le plafond ne permet pas une action entière.");
    }
    Ok(Sizing {
        shares,
        notional: p.entry * shares as f64,
        risk: distance * shares as f64,
        gain: reward * shares as f64,
        multiple: reward / distance,
        distance,
    })
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Tape {
    pub date: String,
    pub close: f64,
    pub day: Option<f64>,
    pub week: Option<f64>,
    pub month: Option<f64>,
    pub sma20: Option<f64>,
    pub sma50: Option<f64>,
    pub sma200: Option<f64>,
    pub atr14: Option<f64>,
    pub prior_high20: Option<f64>,
    pub prior_low20: Option<f64>,
    pub volume_ratio20: Option<f64>,
    pub adjusted: bool,
    pub price_gap: bool,
}
fn range(b: &Bar) -> Option<(f64, f64)> {
    let (h, l) = (b.5?, b.6?);
    if h >= b.1 && b.1 >= l && l > 0. {
        Some((h, l))
    } else {
        None
    }
}
pub fn tape(b: &[Bar]) -> Check<Tape> {
    let last = b.last().ok_or("Pas de cours.")?;
    let n = b.len();
    let delta = |k: usize| {
        if n > k {
            Some(last.mark() / b[n - 1 - k].mark() - 1.)
        } else {
            None
        }
    };
    let avg = |k: usize| {
        if n >= k {
            Some(b[n - k..].iter().map(|x| x.1).sum::<f64>() / k as f64)
        } else {
            None
        }
    };
    let mut tr = 0.;
    let mut count = 0;
    for pair in b.windows(2) {
        if let Some((high, low)) = range(&pair[1]) {
            let value = high.max(pair[0].1) - low.min(pair[0].1);
            count += 1;
            tr = if count <= 14 {
                tr + value / 14.
            } else {
                (13. * tr + value) / 14.
            };
        } else {
            tr = 0.;
            count = 0
        }
    }
    let prior = if n > 20 { &b[n - 21..n - 1] } else { &[] };
    let high_low: Option<Vec<_>> = prior.iter().map(range).collect();
    let volume = prior.iter().map(|b| b.2).sum::<f64>() / 20.;
    let price_gap = b[n.saturating_sub(201)..]
        .windows(2)
        .any(|p| (p[1].1 / p[0].1 - 1.).abs() > 0.4);
    Ok(Tape {
        date: last.0.clone(),
        close: last.1,
        day: delta(1),
        week: delta(5),
        month: delta(21),
        sma20: avg(20),
        sma50: avg(50),
        sma200: avg(200),
        atr14: (count >= 14).then_some(tr),
        prior_high20: high_low
            .as_ref()
            .and_then(|v| v.iter().map(|p| p.0).reduce(f64::max)),
        prior_low20: high_low
            .as_ref()
            .and_then(|v| v.iter().map(|p| p.1).reduce(f64::min)),
        volume_ratio20: (volume > 0.).then(|| last.2 / volume),
        adjusted: last.3.is_some(),
        price_gap,
    })
}
