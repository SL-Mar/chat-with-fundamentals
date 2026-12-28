//! EODHD Streamable HTTP. No endpoint, credentials or retry policy from a model.
use super::Call;
use crate::accounts::Check;
use reqwest::{Client, header::HeaderValue};
use serde_json::{Value, json};
use std::time::Duration;

const ENDPOINT: &str = "https://mcp.eodhd.com/v1/mcp";
const PROTOCOL: &str = "2025-06-18";
const BAD: &str = "EODHD MCP returned an incomplete response. Check usage before retrying.";
const ACCESS: &str =
    "EODHD denied this request. Check the key and your plan's access to this tool.";
const QUOTA: &str = "EODHD quota or request limit reached. Check the account before retrying.";
const TOOL: &str = "EODHD could not complete this tool. Check the inputs and plan coverage.";
const LIMIT: usize = 4_000_000;

struct Session<'a> {
    client: &'a Client,
    url: &'a str,
    key: &'a str,
    id: Option<HeaderValue>,
    version: &'static str,
}

fn status(code: u64) -> &'static str {
    match code {
        401 | 403 => ACCESS,
        402 | 429 => QUOTA,
        _ => TOOL,
    }
}
fn message(value: Value, id: u32) -> Check<Option<Value>> {
    if value["jsonrpc"] != "2.0" {
        return Err(BAD);
    }
    if value["id"].is_null() && value["method"].is_string() {
        return Ok(None);
    }
    if value["id"] != id {
        return Err(BAD);
    }
    if let Some(err) = value.get("error") {
        return Err(status(err["code"].as_u64().unwrap_or_default()));
    }
    Ok(Some(value.get("result").cloned().ok_or(BAD)?))
}
fn event(frame: &[u8], id: u32) -> Check<Option<Value>> {
    let frame = std::str::from_utf8(frame).map_err(|_| BAD)?;
    let data = frame
        .lines()
        .filter_map(|line| line.strip_prefix("data:"))
        .map(str::trim_start)
        .collect::<Vec<_>>()
        .join("\n");
    if data.is_empty() {
        return Ok(None);
    }
    message(serde_json::from_str(&data).map_err(|_| BAD)?, id)
}

impl Session<'_> {
    async fn rpc(&mut self, id: u32, method: &str, params: Value) -> Check<Value> {
        let mut payload = json!({"jsonrpc":"2.0","method":method,"params":params});
        if id != 0 {
            payload["id"] = json!(id);
        }
        let mut req = self
            .client
            .post(self.url)
            .bearer_auth(self.key)
            .timeout(Duration::from_secs(30))
            .header("Accept", "application/json, text/event-stream")
            .json(&payload);
        if id != 1 {
            req = req.header("MCP-Protocol-Version", self.version);
        }
        if let Some(session) = &self.id {
            req = req.header("MCP-Session-Id", session);
        }
        let mut res = req
            .send()
            .await
            .map_err(|_| "Cannot reach EODHD MCP. Check connectivity and usage before retrying.")?;
        if !res.status().is_success() {
            return Err(status(res.status().as_u16().into()));
        }
        if id == 0 {
            return Ok(Value::Null);
        }
        if id == 1 {
            self.id = res.headers().get("MCP-Session-Id").cloned();
        }
        let kind = res
            .headers()
            .get("content-type")
            .and_then(|v| v.to_str().ok())
            .unwrap_or_default();
        let stream = kind.starts_with("text/event-stream");
        if !stream && !kind.starts_with("application/json") {
            return Err(BAD);
        }
        let mut bytes = Vec::new();
        let mut total = 0;
        while let Some(chunk) = res.chunk().await.map_err(|_| BAD)? {
            total += chunk.len();
            if total > LIMIT {
                return Err("EODHD response too large. Narrow the date range or filters.");
            }
            if stream {
                for &b in &chunk {
                    bytes.push(b);
                    if b == b'\n' && (bytes.ends_with(b"\n\n") || bytes.ends_with(b"\r\n\r\n")) {
                        if let Some(r) = event(&bytes, id)? {
                            return Ok(r);
                        }
                        bytes.clear();
                    }
                }
            } else {
                bytes.extend_from_slice(&chunk);
            }
        }
        if stream {
            return event(&bytes, id)?.ok_or(BAD);
        }
        message(serde_json::from_slice(&bytes).map_err(|_| BAD)?, id)?.ok_or(BAD)
    }

    async fn catalog(&mut self, call: &Call) -> Check<()> {
        let init=self.rpc(1,"initialize",json!({"protocolVersion":PROTOCOL,"capabilities":{},"clientInfo":{"name":"chat-with-fundamentals","version":env!("CARGO_PKG_VERSION")}})).await?;
        self.version = match init["protocolVersion"].as_str() {
            Some(PROTOCOL) => PROTOCOL,
            Some("2025-03-26") => "2025-03-26",
            Some("2025-11-25") => "2025-11-25",
            _ => return Err("Unsupported EODHD MCP protocol version."),
        };
        if !init["capabilities"]["tools"].is_object() {
            return Err(BAD);
        }
        self.rpc(0, "notifications/initialized", json!({})).await?;
        let mut params = json!({});
        for id in 2..=5 {
            let page = self.rpc(id, "tools/list", params).await?;
            if let Some(tool) = page["tools"]
                .as_array()
                .ok_or(BAD)?
                .iter()
                .find(|t| t["name"] == call.name)
            {
                let schema = &tool["inputSchema"];
                if tool.pointer("/annotations/destructiveHint") == Some(&Value::Bool(true))
                    || tool.pointer("/annotations/readOnlyHint") == Some(&Value::Bool(false))
                    || !call
                        .args
                        .as_object()
                        .ok_or(BAD)?
                        .keys()
                        .all(|k| schema["properties"].get(k).is_some())
                    || schema["required"].as_array().is_some_and(|required| {
                        !required
                            .iter()
                            .all(|k| k.as_str().is_some_and(|s| call.args.get(s).is_some()))
                    })
                {
                    return Err("The EODHD tool definition has changed. No data requested.");
                }
                return Ok(());
            }
            let Some(cursor) = page["nextCursor"]
                .as_str()
                .filter(|v| !v.is_empty() && v.len() <= 1024)
            else {
                break;
            };
            params = json!({"cursor":cursor});
        }
        Err("EODHD MCP does not offer that tool. No data requested.")
    }
}

fn unpack(reply: Value) -> Check<Value> {
    if reply["isError"] == true {
        return Err(TOOL);
    }
    // FastMCP serves JSON as text and may also wrap it in structuredContent.result.
    let mut data = reply
        .pointer("/content/0/text")
        .and_then(Value::as_str)
        .and_then(|s| serde_json::from_str::<Value>(s).ok())
        .or_else(|| {
            reply
                .pointer("/structuredContent/result")
                .or_else(|| reply.get("structuredContent"))
                .cloned()
        })
        .ok_or(BAD)?;
    if let Some(text) = data.as_str() {
        data = serde_json::from_str(text).map_err(|_| BAD)?;
    }
    if !data["error"].is_null() || data["status_code"].as_u64().unwrap_or(0) >= 400 {
        return Err(status(data["status_code"].as_u64().unwrap_or_default()));
    }
    Ok(data)
}
async fn submit(client: &Client, url: &str, key: &str, call: &Call) -> Check<Value> {
    if call.args.to_string().contains(key) {
        return Err("Remove private information from the question.");
    }
    let mut session = Session {
        client,
        url,
        key,
        id: None,
        version: PROTOCOL,
    };
    session.catalog(call).await?;
    let result = session
        .rpc(
            6,
            "tools/call",
            json!({"name":call.name,"arguments":call.args}),
        )
        .await?;
    if result.to_string().contains(key) {
        return Err("Response hidden to protect the API key.");
    }
    unpack(result)
}
pub(super) async fn run(client: &Client, key: &str, call: &Call) -> Check<Value> {
    submit(client, ENDPOINT, key, call).await
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn event_stream_and_wrapped_errors_are_not_answers() {
        assert_eq!(event(b": comment\n", 1).unwrap(), None);
        assert!(event(br#"data: {"jsonrpc":"2.0","id":9,"result":{}}"#, 1).is_err());
        let reply=event(br#"data: {"jsonrpc":"2.0","id":6,"result":{"structuredContent":{"result":{"data":[1]}}}}"#,6).unwrap().unwrap();
        assert_eq!(unpack(reply).unwrap(), json!({"data":[1]}));
        let upstream =
            json!({"error":"denied","status_code":403,"text":"private provider message"});
        assert_eq!(
            unpack(json!({"content":[{"text":upstream.to_string()}],"isError":false})).unwrap_err(),
            ACCESS
        );
        assert!(unpack(json!({"isError":true,"content":[{"text":"private"}]})).is_err());
    }

    #[tokio::test]
    async fn session_header_pagination_and_exactly_one_checked_tool_call() {
        use axum::{Json, Router, http::HeaderMap, routing::post};
        use std::sync::{
            Arc,
            atomic::{AtomicUsize, Ordering},
        };
        let calls = Arc::new(AtomicUsize::new(0));
        let count = calls.clone();
        let app=Router::new().route("/v1/mcp",post(move|headers:HeaderMap,Json(input):Json<Value>|{
            let count=count.clone();
            async move{
                assert_eq!(headers["authorization"],"Bearer example-local-only");
                assert!(!input.to_string().contains("example-local-only"));
                let n=count.fetch_add(1,Ordering::SeqCst);
                if n>0{assert_eq!(headers["mcp-session-id"],"local");}
                let result=match n {
                    0=>json!({"capabilities":{"tools":{}},"protocolVersion":PROTOCOL}),
                    1=>{assert_eq!(input["method"],"notifications/initialized");json!({})},
                    2=>json!({"nextCursor":"page2","tools":[]}),
                    3=>{assert_eq!(input["params"]["cursor"],"page2");json!({"tools":[{"name":"stock_screener","annotations":{"readOnlyHint":true},"inputSchema":{"properties":{"limit":{}}}}]})},
                    4=>{assert_eq!(input["method"],"tools/call");assert_eq!(input["params"],json!({"name":"stock_screener","arguments":{"limit":5}}));json!({"content":[{"text":"[{\"code\":\"KEY\"}]"}],"isError":false})},
                    _=>panic!("unexpected repeat"),
                };
                ([("mcp-session-id","local")],Json(json!({"jsonrpc":"2.0","id":input["id"],"result":result})))
            }
        }));
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let task = tokio::spawn(async move {
            axum::serve(listener, app).await.unwrap();
        });
        let call = Call {
            name: "stock_screener",
            args: json!({"limit":5}),
            units: 5,
            title: String::new(),
            scope: String::new(),
        };
        let out = submit(
            &Client::builder().no_proxy().build().unwrap(),
            &format!("http://{addr}/v1/mcp"),
            "example-local-only",
            &call,
        )
        .await
        .unwrap();
        task.abort();
        assert_eq!(out[0]["code"], "KEY");
        assert_eq!(calls.load(Ordering::SeqCst), 5);
    }
}
