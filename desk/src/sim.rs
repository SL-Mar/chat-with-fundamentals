use crate::{book, market};
use anyhow::{Context, Result, ensure};
use cwf_simulation::sample;
use rusqlite::Connection;
use serde_json::{Value, json};

pub fn simulate(db: &Connection, p: &Value) -> Result<Value> {
    let symbol = book::text(p, "symbol", 24)?;
    let q = market::one(db, symbol)?;
    ensure!(
        q["status"] == "Current" || q["status"] == "Demo",
        "Refresh and verify the latest daily close before simulating"
    );
    let bars = market::bars(db, symbol)?;
    let slice = &bars[bars.len().saturating_sub(253)..];
    ensure!(
        q["date"] == slice.last().context("No bars")?.date,
        "Price data changed"
    );
    let adj = market::adjusted(slice);
    let closes = adj.iter().map(|b| b.close).collect::<Vec<_>>();
    let mut result = sample(
        &closes,
        p["days"].as_u64().unwrap_or(5) as usize,
        p["paths"].as_u64().unwrap_or(10_000) as usize,
    )?;
    for key in ["symbol", "ccy", "date", "adjusted", "status"] {
        result[key] = q[key].clone();
    }
    result["first"] = json!(slice[0].date);
    Ok(result)
}
