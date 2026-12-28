//! Two-series, constant-only Engle–Granger test on an OLS residual.
//! Fit differences on the lagged level and lagged differences, without a second intercept.
use super::{dot, mean};
use serde_json::{Value, json};

struct Fit {
    rss: f64,
    t: f64,
}

// Re-orthogonalized QR. Abort on rank deficiency or a numerically exact fit.
fn regression(e: &[f64], lag: usize, skip: usize) -> Option<Fit> {
    let d: Vec<_> = e.windows(2).map(|p| p[1] - p[0]).collect();
    let y = &d[skip..];
    let (n, p) = (y.len(), lag + 1);
    let mut q: Vec<Vec<f64>> = Vec::with_capacity(p);
    let mut r = vec![vec![0.; p]; p];
    let mut residual = y.to_vec();
    let mut projections = vec![];
    for j in 0..p {
        let mut v = if j == 0 {
            e[skip..skip + n].to_vec()
        } else {
            d[skip - j..skip - j + n].to_vec()
        };
        let scale = dot(&v, &v).sqrt();
        for _ in 0..2 {
            for (i, u) in q.iter().enumerate() {
                let a = dot(u, &v);
                r[i][j] += a;
                for (x, z) in v.iter_mut().zip(u) {
                    *x -= a * z;
                }
            }
        }
        let norm = dot(&v, &v).sqrt();
        if norm <= 1e-10 * scale || !norm.is_finite() {
            return None;
        }
        r[j][j] = norm;
        for x in &mut v {
            *x /= norm;
        }
        let a = dot(&v, y);
        for (x, z) in residual.iter_mut().zip(&v) {
            *x -= a * z;
        }
        projections.push(a);
        q.push(v);
    }
    let rss = dot(&residual, &residual);
    if rss <= 1e-18 * dot(y, y) {
        return None;
    }
    // First row of R^-1 gives the level coefficient and its variance.
    let mut first = vec![1. / r[0][0]];
    for j in 1..p {
        let v: f64 = (0..j).map(|i| first[i] * r[i][j]).sum();
        first.push(-v / r[j][j]);
    }
    let se = (dot(&first, &first) * rss / (n - p) as f64).sqrt();
    let t = dot(&first, &projections) / se;
    t.is_finite().then_some(Fit { rss, t })
}

pub(super) fn test(residual: &[f64], total_variation: f64) -> Option<Value> {
    let n = residual.len();
    if n < 60 || dot(residual, residual) <= 100. * f64::EPSILON.sqrt() * total_variation {
        return None;
    }
    // Compare lag models on identical observations then refit with all available rows.
    let max_lag = (12. * (n as f64 / 100.).powf(0.25)).ceil() as usize;
    let m = (n - 1 - max_lag) as f64;
    let (lag, _) = (0..=max_lag)
        .filter_map(|lag| {
            let fit = regression(residual, lag, max_lag)?;
            let aic = m * (fit.rss / m).ln() + 2. * (lag + 1) as f64;
            Some((lag, aic))
        })
        .min_by(|a, b| a.1.total_cmp(&b.1))?;
    let t = regression(residual, lag, lag)?.t;
    // MacKinnon (2010), QED working paper 1227, Table 2, N=2, tau_c.
    let inv = 1. / (n - 1) as f64;
    let critical = [
        -3.89644 - 10.9519 * inv - 22.527 * inv * inv,
        -3.33613 - 6.1101 * inv - 6.823 * inv * inv,
        -3.04445 - 4.2412 * inv - 2.720 * inv * inv,
    ];
    // Descriptive AR(1) with intercept. A non-positive slope oscillates and has
    // no monotone half-life. A failed test provides no basis for a reversion time.
    let prev = &residual[..n - 1];
    let p = mean(prev);
    let mean_next = mean(&residual[1..]);
    let covariance: f64 = prev
        .iter()
        .zip(&residual[1..])
        .map(|(x, y)| (x - p) * (y - mean_next))
        .sum();
    let variance: f64 = prev.iter().map(|x| (x - p).powi(2)).sum();
    let phi = covariance / variance;
    let half =
        (t < critical[1] && phi > 0. && phi < 1.).then(|| -std::f64::consts::LN_2 / phi.ln());
    Some(
        json!({"statistic":t,"critical":critical,"lag":lag,"reject5":t<critical[1],"halfLife":half,"observations":n}),
    )
}
