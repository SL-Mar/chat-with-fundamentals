use anyhow::Result;
use rusqlite::Connection;
use serde_json::{Value, json};
use std::io::{BufRead, Write};

/// A deliberately small stdio interface. No access to notes, files, receipts or shell.
pub fn run(
    db: &mut Connection,
    session: &str,
    demo: bool,
    research: bool,
    input: impl BufRead,
    mut output: impl Write,
) -> Result<()> {
    let mut initialized = false;
    let mut ready = false;
    for line in input.lines() {
        let line = line?;
        let req: Value = serde_json::from_str(&line).unwrap_or(Value::Null);
        let id = &req["id"];
        let method = req["method"].as_str().unwrap_or("");
        if req.get("id").is_none() && method.starts_with("notifications/") {
            if method == "notifications/initialized" && initialized {
                ready = true
            }
            continue;
        }
        let err = |code: i32, msg: &str| json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":msg}});
        let ok = |result: Value| json!({"jsonrpc":"2.0","id":id,"result":result});
        let reply = match method {
            _ if req.is_null() => err(-32700, "Invalid JSON"),
            _ if req["jsonrpc"] != "2.0" || !(id.is_number() || id.is_string()) => {
                err(-32600, "Invalid request")
            }
            "initialize" => {
                let version = req["params"]["protocolVersion"]
                    .as_str()
                    .filter(|v| matches!(*v, "2024-11-05" | "2025-03-26" | "2025-06-18"))
                    .unwrap_or("2025-11-25");
                initialized = true;
                ok(
                    json!({"protocolVersion":version,"capabilities":{"tools":{}},
                    "serverInfo":{"name":"chat-with-fundamentals","version":env!("CARGO_PKG_VERSION")}}),
                )
            }
            "ping" => ok(json!({})),
            _ if !ready => err(-32600, "Initialize first"),
            "tools/list" => {
                let mut tools = vec![json!({
                    "name":"save_chart",
                    "description":"Save a daily candlestick chart from a named local series in the SLMar Quant library. Uses adjusted prices when available. No downloads or orders.",
                    "inputSchema":{"type":"object","properties":{
                        "symbol":{"type":"string","maxLength":24},
                        "period":{"type":"integer","enum":[21,63,126]}},
                        "additionalProperties":false,"required":["symbol","period"]}
                })];
                if research {
                    tools.push(json!({"name":"inspect_stock","description":"Dated local price, company metrics and trend. Check the status before using data.","inputSchema":{"type":"object","properties":{"symbol":{"type":"string","maxLength":24}},"required":["symbol"],"additionalProperties":false}}));
                    tools.push(json!({"name":"scan_setups","description":"Top 30 qualifying liquid equities by 63-session change, screened on the latest local daily close.","inputSchema":{"type":"object","properties":{"rule":{"type":"string","enum":["Pullback","Breakout"]}},"required":["rule"],"additionalProperties":false}}));
                    tools.push(json!({"name":"test_setup","description":"Run a single-stock historical test with next-open entries and save a dated report.","inputSchema":{"type":"object","properties":{"symbol":{"type":"string","maxLength":24},"rule":{"type":"string","enum":["Pullback","Breakout"]}},"required":["symbol","rule"],"additionalProperties":false}}));
                }
                ok(json!({"tools":tools}))
            }
            "tools/call" => {
                let p = &req["params"];
                let a = &p["arguments"];
                match (
                    p["name"].as_str(),
                    a["symbol"].as_str(),
                    a["period"].as_u64(),
                ) {
                    (Some("save_chart"), Some(symbol), Some(n @ (21 | 63 | 126)))
                        if symbol.len() <= 24 && a.as_object().is_some_and(|o| o.len() == 2) =>
                    {
                        let result =
                            crate::chart::save(db, session, demo, symbol, n as usize, "MCP");
                        let failed = result.is_err();
                        let text = match result {
                            Ok(number) => format!(
                                "{}Chart #{number} saved in SLMar Quant Library. {symbol}, {n} daily bars.",
                                if demo { "Simulation. " } else { "" }
                            ),
                            Err(_) => {
                                "Chart unavailable. Check your local data and requested history."
                                    .into()
                            }
                        };
                        ok(json!({"content":[{"type":"text","text":text}],"isError":failed}))
                    }
                    (Some(name), sym, None) if research => {
                        let rule = a["rule"]
                            .as_str()
                            .filter(|v| matches!(*v, "Pullback" | "Breakout"));
                        let count = a.as_object().map_or(0, |o| o.len());
                        let data = match (name, sym, rule, count) {
                            ("inspect_stock", Some(sym), None, 1) if sym.len() <= 24 => {
                                Some(crate::market::one(db, sym))
                            }
                            ("scan_setups", None, Some(rule), 1) => Some(scan(db, rule)),
                            ("test_setup", Some(sym), Some(rule), 2) if sym.len() <= 24 => Some(
                                crate::swing::action(
                                    db,
                                    session,
                                    demo,
                                    &json!({"op":"test","symbol":sym,"rule":rule}),
                                )
                                .map(|mut v| {
                                    v["completed"] =
                                        json!(v["trades"].as_array().map_or(0, |l| l.len()));
                                    if let Some(o) = v.as_object_mut() {
                                        o.remove("trades");
                                    }
                                    v
                                }),
                            ),
                            _ => None,
                        };
                        match data {
                            None => err(-32602, "Unknown research tool or invalid input"),
                            Some(Err(_)) => ok(
                                json!({"content":[{"type":"text","text":"Check the symbol and available history."}],"isError":true}),
                            ),
                            Some(Ok(v)) => ok(
                                json!({"content":[{"type":"text","text":json!({"simulation":demo,"result":v}).to_string()}],"isError":false}),
                            ),
                        }
                    }
                    _ => err(-32602, "Expected save_chart with symbol and period"),
                }
            }
            _ => err(-32601, "Unsupported method"),
        };
        writeln!(output, "{reply}")?;
        output.flush()?;
    }
    Ok(())
}

fn scan(db: &Connection, rule: &str) -> Result<Value> {
    let data = crate::market::universe(db)?;
    let mut rows:Vec<_>=data["rows"].as_array().unwrap().iter().filter(|q|{
        q["symbol"]!="SPY.US" && (q["status"]=="Current"||q["status"]=="Demo") &&
        q["trend"]==rule && q["turnover"].as_f64().unwrap_or_default()>=1e7
    }).map(|q|json!({"symbol":q["symbol"],"ccy":q["ccy"],"date":q["date"],"price":q["price"],"trend":q["trend"],"change63Pct":q["strength"]})).collect();
    rows.sort_by(|a, b| {
        b["change63Pct"]
            .as_f64()
            .unwrap_or(-1e9)
            .total_cmp(&a["change63Pct"].as_f64().unwrap_or(-1e9))
    });
    rows.truncate(30);
    Ok(json!(rows))
}

#[cfg(test)]
mod tests {
    #[test]
    fn research_is_scoped() {
        let mut db = crate::open_db(":memory:", true).unwrap();
        crate::chart::seed(&mut db).unwrap();
        let data = r#"{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"inspect_stock","arguments":{"symbol":"ATLAS.US"}}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"scan_setups","arguments":{"rule":"Pullback"}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"test_setup","arguments":{"symbol":"ATLAS.US","rule":"Pullback"}}}
{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"book","arguments":{}}}"#;
        let mut out = Vec::new();
        super::run(&mut db, "desk", true, true, data.as_bytes(), &mut out).unwrap();
        let lines: Vec<serde_json::Value> = String::from_utf8(out)
            .unwrap()
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect();
        for r in &lines[1..4] {
            assert_eq!(r["result"]["isError"], false)
        }
        assert_eq!(lines[4]["error"]["code"], -32602);
    }
    #[test]
    fn local_protocol() {
        let mut db = crate::open_db(":memory:", true).unwrap();
        crate::chart::seed(&mut db).unwrap();
        let data = r#"{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"save_chart","arguments":{"symbol":"ATLAS.US","period":63}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"open","arguments":{}}}"#;
        let mut out = Vec::new();
        super::run(&mut db, "desk", true, false, data.as_bytes(), &mut out).unwrap();
        let replies: Vec<serde_json::Value> = String::from_utf8(out)
            .unwrap()
            .lines()
            .map(|l| serde_json::from_str(l).unwrap())
            .collect();
        assert_eq!(replies.len(), 4);
        assert_eq!(replies[1]["result"]["tools"].as_array().unwrap().len(), 1);
        assert_eq!(replies[2]["result"]["isError"], false);
        assert_eq!(replies[3]["error"]["code"], -32602);
        assert_eq!(
            crate::state(&db, "desk", true).unwrap()["artifacts"][0]["id"],
            1
        );
    }
}
