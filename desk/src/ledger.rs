use anyhow::{Context, Result, bail, ensure};
use rusqlite::{Connection, TransactionBehavior, params};
use serde_json::{Value, json};

use crate::{label, log, now};

// Fixed-point arithmetic handles fractional cents and scientific notation exactly.
// Refuse sub-picodollar amounts instead of silently turning them into free calls.
const SCALE: i64 = 1_000_000_000_000;

fn parse_cost(price: &Value) -> Result<i64> {
    let literal = price
        .as_number()
        .context("cost must be numeric")?
        .to_string();
    let (base, power) = literal.split_once(['e', 'E']).unwrap_or((&literal, "0"));
    let (whole, fraction) = base.split_once('.').unwrap_or((base, ""));
    let exponent: i32 = power.parse()?;
    ensure!(
        (-100..100).contains(&exponent) && base.len() < 36 && !base.starts_with('-'),
        "invalid cost"
    );
    let digits: i128 = format!("{whole}{fraction}").parse()?;
    let shift = 12 + exponent - fraction.len() as i32;
    let scale = 10_i128
        .checked_pow(shift.unsigned_abs())
        .context("cost precision unsupported")?;
    let scaled = if shift < 0 {
        ensure!(
            digits % scale == 0,
            "sub-picodollar charge must be reconciled"
        );
        digits / scale
    } else {
        digits.checked_mul(scale).context("cost too large")?
    };
    Ok(scaled.try_into()?)
}

pub fn usd(units: i64) -> String {
    let value = format!("{}.{:012}", units / SCALE, units % SCALE);
    let trimmed = value.trim_end_matches('0');
    value[..trimmed.len().max(value.find('.').unwrap() + 3)].to_owned()
}

pub fn init(db: &Connection) -> Result<()> {
    db.execute_batch(
        "CREATE TABLE IF NOT EXISTS calls(
        id INTEGER PRIMARY KEY, started TEXT NOT NULL, session TEXT NOT NULL, task TEXT NOT NULL,
        requested TEXT NOT NULL, generation TEXT UNIQUE, model TEXT, provider TEXT,
        input_tokens INTEGER, output_tokens INTEGER, charge INTEGER CHECK(charge >= 0),
        byok INTEGER, settled TEXT, checked TEXT);
        CREATE INDEX IF NOT EXISTS calls_session ON calls(session);
        CREATE INDEX IF NOT EXISTS calls_started ON calls(started);",
    )?;
    Ok(())
}

pub fn begin(db: &mut Connection, session: &str, task: &str, model: &str) -> Result<i64> {
    register(db, session, task, model, None)
}
pub fn budgeted(
    db: &mut Connection,
    session: &str,
    task: &str,
    model: &str,
    day: f64,
    month: f64,
) -> Result<i64> {
    register(db, session, task, model, Some((day, month)))
}
fn register(
    db: &mut Connection,
    session: &str,
    task: &str,
    model: &str,
    limits: Option<(f64, f64)>,
) -> Result<i64> {
    label(task)?;
    label(model)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    if let Some((day, month)) = limits {
        let r = report(&tx, session)?;
        for (k, limit) in [("day", day), ("month", month)] {
            let spent = r[k].as_str().context("Invalid spend")?.parse::<f64>()?;
            ensure!(
                limit.is_finite() && spent + 0.05 <= limit,
                "Insufficient {k} budget for $0.05 headroom"
            );
        }
    }
    let pending: Option<i64> =
        tx.query_row("SELECT min(id) FROM calls WHERE charge IS NULL", [], |r| {
            r.get(0)
        })?;
    if let Some(id) = pending {
        bail!("request #{id} awaiting a receipt, reconcile it first");
    }
    tx.execute(
        "INSERT INTO calls(started,session,task,requested) VALUES(?,?,?,?)",
        params![now(), session, task, model],
    )?;
    let id = tx.last_insert_rowid();
    log(&tx, session, "requested", &format!("#{id} {task} {model}"))?;
    tx.commit()?;
    Ok(id)
}

fn optional_name(v: &Value) -> Result<Option<&str>> {
    if v.is_null() {
        return Ok(None);
    }
    let s = v.as_str().context("invalid label")?;
    label(s)?;
    Ok(Some(s))
}

fn tokens(v: &Value) -> Result<Option<i64>> {
    if v.is_null() {
        return Ok(None);
    }
    let n = v.as_i64().context("invalid token count")?;
    ensure!(n >= 0, "negative token count");
    Ok(Some(n))
}

/// One outbound attempt per row. Updates from multiple stream chunks are idempotent.
/// Reads only accounting fields. Never persist free text from a model response.
pub fn receive(db: &mut Connection, id: i64, payload: &Value, lookup: bool) -> Result<()> {
    let (data, usage) = if lookup {
        (&payload["data"], &payload["data"])
    } else {
        (payload, &payload["usage"])
    };
    let gid = optional_name(&data["id"])?.context("missing generation ID")?;
    let model = optional_name(&data["model"])?;
    let provider = optional_name(&data[if lookup { "provider_name" } else { "provider" }])?;
    let input = tokens(
        &usage[if lookup {
            "native_tokens_prompt"
        } else {
            "prompt_tokens"
        }],
    )?;
    let output = tokens(
        &usage[if lookup {
            "native_tokens_completion"
        } else {
            "completion_tokens"
        }],
    )?;
    let field = &usage[if lookup { "total_cost" } else { "cost" }];
    let price = if field.is_null() {
        None
    } else {
        Some(parse_cost(field)?)
    };
    let byok = usage["is_byok"].as_bool();
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let (session, prev, paid, verified): (String, Option<String>, Option<i64>, Option<String>) = tx
        .query_row(
            "SELECT session,generation,charge,checked FROM calls WHERE id=?",
            [id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )?;
    if lookup {
        ensure!(
            price.is_some() && prev.is_some(),
            "need matching generation ID and total_cost"
        )
    }
    if let Some(ref x) = prev {
        ensure!(x == gid, "generation mismatch")
    }
    if let (Some(a), Some(b)) = (paid, price) {
        ensure!(a == b, "conflicting charge, review the provider record")
    }
    let settled = price.map(|_| now());
    let checked = lookup.then(now);
    tx.execute(
        "UPDATE calls SET generation=?,
        model=coalesce(model,?),provider=coalesce(provider,?),
        input_tokens=coalesce(input_tokens,?),output_tokens=coalesce(output_tokens,?),
        charge=coalesce(charge,?),settled=coalesce(settled,?),byok=coalesce(byok,?),
        checked=coalesce(checked,?) WHERE id=?",
        params![
            gid, model, provider, input, output, price, settled, byok, checked, id
        ],
    )?;
    if paid.is_none()
        && let Some(n) = price
    {
        log(
            &tx,
            &session,
            "receipt",
            &format!("#{id} {gid} USD {}", usd(n)),
        )?;
    } else if prev.is_none() {
        log(&tx, &session, "pending", &format!("#{id} {gid}"))?;
    }
    if lookup && verified.is_none() {
        log(&tx, &session, "verified", &format!("#{id} {gid}"))?
    }
    tx.commit()?;
    Ok(())
}

pub fn report(db: &Connection, session: &str) -> Result<Value> {
    let date = now();
    let (run, today, month, pending): (i64, i64, i64, i64) = db.query_row(
        "SELECT coalesce(sum(charge) FILTER (WHERE session=?1),0),
         coalesce(sum(charge) FILTER (WHERE substr(started,1,10)=substr(?2,1,10)),0),
         coalesce(sum(charge) FILTER (WHERE substr(started,1,7)=substr(?2,1,7)),0),
         count(*) FILTER (WHERE charge IS NULL) FROM calls",
        params![session, date],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
    )?;
    let mut stmt=db.prepare("SELECT id,started,task,coalesce(model,requested),provider,input_tokens,
        output_tokens,charge,generation,checked,byok,requested FROM calls WHERE session=? ORDER BY id DESC")?;
    let calls = stmt
        .query_map([session], |r| {
            Ok(
                json!({"id":r.get::<_,i64>(0)?, "time":r.get::<_,String>(1)?,
            "task":r.get::<_,String>(2)?, "model":r.get::<_,String>(3)?,
            "provider":r.get::<_,Option<String>>(4)?, "input":r.get::<_,Option<i64>>(5)?,
            "output":r.get::<_,Option<i64>>(6)?, "usd":r.get::<_,Option<i64>>(7)?.map(usd),
            "generation":r.get::<_,Option<String>>(8)?, "verified":r.get::<_,Option<String>>(9)?,
            "byok":r.get::<_,Option<bool>>(10)?, "requested":r.get::<_,String>(11)?}),
            )
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut groups = db.prepare(
        "SELECT coalesce(model,requested),sum(charge) FROM calls
        WHERE charge IS NOT NULL AND substr(started,1,7)=? GROUP BY 1 ORDER BY 2 DESC",
    )?;
    let models = groups
        .query_map([&date[..7]], |r| {
            Ok((r.get::<_, String>(0)?, usd(r.get::<_, i64>(1)?)))
        })?
        .collect::<rusqlite::Result<std::collections::BTreeMap<_, _>>>()?;
    Ok(
        json!({"asof":date,"session":session,"run":usd(run),"day":usd(today),"month":usd(month),
        "pending":pending,"calls":calls,"month_by_model":models}),
    )
}

/// Accept a tee of a single Chat Completions SSE response. Capture the ID
/// immediately so an interrupted connection can be audited after the fact.
pub fn stream(db: &mut Connection, id: i64, input: impl std::io::BufRead) -> Result<()> {
    let mut generation: Option<String> = None;
    let mut complete = false;
    for line in input.lines() {
        let line = line?;
        let Some(text) = line.strip_prefix("data:").map(str::trim) else {
            continue;
        };
        if text == "[DONE]" {
            break;
        }
        if text.is_empty() {
            continue;
        }
        let data: Value = serde_json::from_str(text)?;
        let gid = optional_name(&data["id"])?.context("no generation identifier")?;
        if let Some(first) = generation.as_deref() {
            ensure!(first == gid, "mixed generation IDs")
        }
        if generation.is_none() || !data["usage"].is_null() {
            receive(db, id, &data, false)?;
            generation = Some(gid.to_string());
        }
        if !data["usage"]["cost"].is_null() {
            complete = true
        }
        if !data["error"].is_null() {
            bail!("provider stream reported an error, check the receipt")
        }
    }
    ensure!(
        complete,
        "no confirmed charge, reconcile this attempt before continuing"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn budgets_are_shared_and_pending_calls_block() {
        let mut db = crate::open_db(":memory:", false).unwrap();
        assert!(budgeted(&mut db, "a", "review", "test/model", 0.01, 1.0).is_err());
        let id = budgeted(&mut db, "a", "review", "test/model", 0.05, 1.0).unwrap();
        assert!(budgeted(&mut db, "b", "review", "test/model", 0.05, 1.0).is_err());
        receive(
            &mut db,
            id,
            &json!({"id":"gen-test","usage":{"cost":0.012}}),
            false,
        )
        .unwrap();
        assert!(budgeted(&mut db, "b", "review", "test/model", 0.05, 1.0).is_err());
        assert!(budgeted(&mut db, "b", "review", "test/model", 0.10, 0.06).is_err());
        assert!(budgeted(&mut db, "b", "review", "test/model", 0.10, 1.0).is_ok());
    }
    #[test]
    fn stream_and_disconnect() {
        let mut db = crate::open_db(":memory:", false).unwrap();
        let id = begin(&mut db, "demo", "quotes", "provider/model").unwrap();
        let source = r#": OPENROUTER PROCESSING
data: {"id":"gen-a","choices":[{"delta":{"content":"private text"}}]}
data: {"id":"gen-a","usage":{"cost":0.00121,"prompt_tokens":72,"completion_tokens":12}}
data: [DONE]
"#;
        stream(&mut db, id, source.as_bytes()).unwrap();
        assert_eq!(report(&db, "demo").unwrap()["run"], "0.00121");
        let attempt = begin(&mut db, "demo", "later", "provider/model").unwrap();
        assert!(stream(&mut db, attempt, br#"data: {"id":"gen-b"}"#.as_slice()).is_err());
        assert!(begin(&mut db, "demo", "block", "provider/model").is_err());
        receive(
            &mut db,
            attempt,
            &json!({"data":{"id":"gen-b","total_cost":0.0}}),
            true,
        )
        .unwrap();
        assert_eq!(report(&db, "demo").unwrap()["pending"], 0);
        let count: i64 = db
            .query_row(
                "SELECT count(*) FROM calls WHERE generation='gen-b' AND charge=0",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(count, 1);
    }
    #[test]
    fn exact() {
        for n in [
            "0",
            "0.0012",
            "0.000000003",
            "3.999999999999",
            "2.1345678901",
            "0.10",
        ] {
            let value = serde_json::from_str(n).unwrap();
            let cost = parse_cost(&value).unwrap();
            assert_eq!(
                parse_cost(&serde_json::from_str(&usd(cost)).unwrap()).unwrap(),
                cost
            );
        }
        assert_eq!(
            parse_cost(&serde_json::from_str("1.2e-8").unwrap()).unwrap(),
            12000
        );
        for n in ["-3", "1e-14", "null", "true", "1e400"] {
            assert!(parse_cost(&serde_json::from_str(n).unwrap()).is_err())
        }
    }
    #[test]
    fn handles_streams_retries_and_lookup() {
        let mut db = crate::open_db(":memory:", false).unwrap();
        let id = begin(&mut db, "a", "idea", "test/model").unwrap();
        receive(
            &mut db,
            id,
            &json!({"id":"gen-a","choices":["sensitive-data"]}),
            false,
        )
        .unwrap();
        assert!(begin(&mut db, "b", "retry", "model").is_err());
        assert_eq!(report(&db, "a").unwrap()["pending"], 1);
        let receipt = json!({"id":"gen-a","usage":{"cost":0.0000003,"prompt_tokens":12,
          "cost_details":{"upstream_inference_cost":54}}});
        for _ in 0..2 {
            receive(&mut db, id, &receipt, false).unwrap()
        }
        let lookup =
            json!({"data":{"id":"gen-a","total_cost":0.0000003,"provider_name":"Example"}});
        receive(&mut db, id, &lookup, true).unwrap();
        assert!(
            receive(
                &mut db,
                id,
                &json!({"data":{"id":"gen-a","total_cost":1}}),
                true
            )
            .is_err()
        );
        assert!(receive(&mut db, id, &json!({"id":"gen-x"}), false).is_err());
        let next = begin(&mut db, "b", "retry", "test/model").unwrap();
        assert!(receive(&mut db, next, &receipt, false).is_err());
        receive(
            &mut db,
            next,
            &json!({"id":"gen-b","usage":{"cost":0.0000001}}),
            false,
        )
        .unwrap();
        let a = report(&db, "a").unwrap();
        assert_eq!(a["run"], "0.0000003");
        assert_eq!(a["day"], "0.0000004");
        assert_eq!(a["pending"], 0);
        assert!(a["calls"][0]["verified"].is_string());
        assert!(!a.to_string().contains("sensitive-data"));
        db.execute(
            "UPDATE calls SET started='2000-01-01T00:00:00Z' WHERE id=?",
            [next],
        )
        .unwrap();
        assert_eq!(report(&db, "b").unwrap()["month"], "0.0000003");
    }
}
