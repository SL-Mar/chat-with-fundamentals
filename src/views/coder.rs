//! A single reviewed request can propose a View. Only CWF can run its blocks.
use super::{Block, COMPILER, INVALID, Program, finish, program_schema};
use crate::{accounts::Check, credential, data::receive};
use reqwest::Client;
use serde::Deserialize;
use serde_json::{Value, json};
use std::time::Duration;

pub(crate) const MODELS: [&str; 2] = ["qwen/qwen3-coder", "openai/gpt-5.4-mini"];
const ENDPOINT: &str = "https://openrouter.ai/api/v1/chat/completions";
const INSTRUCTIONS: &str = "You are the CWF View coder. Use only the CWF SDK below. Set build=true and return the complete layout when possible. Set build=false and return an empty array plus one short English explanation if the request is unclear, requires missing operations or is not a layout request. Do not silently drop requested filters. No orders, advice, arbitrary code, data retrieval, links or external facts. The only output is the JSON object. For edits current contains the blocks in order. Preserve existing symbols, personal lists, untouched blocks and note placeholders. Existing titles and note contents are local. Never author notes. Only a single selected ticker can drive linked blocks. Never claim access to prices. No streaming. Without an explicit selection or an earlier rank or watchlist, ask for a symbol for linked blocks.";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Request {
    question: String,
    model: String,
    area: String,
    current: Option<Program>,
    confirmed: bool,
}

pub(crate) fn sensitive(text: &str) -> bool {
    let lower = text.to_ascii_lowercase();
    [
        "sk-or-",
        "sk-proj-",
        "api_key",
        "api-token",
        "api_token",
        "api key",
        "bearer ",
        "password",
        "private key",
        "-----begin",
    ]
    .iter()
    .any(|key| lower.contains(key))
        || text
            .split(|c: char| !c.is_ascii_alphanumeric() && !"._-".contains(c))
            .any(|word| word.len() >= 30)
}

impl Request {
    fn preview(&self) -> Check<Value> {
        if !MODELS.contains(&self.model.as_str())
            || !matches!(self.area.as_str(), "fr" | "us")
            || self.question.trim().is_empty()
            || self.question.chars().count() > 850
        {
            return Err("Choose a supported coder and describe a View in up to 850 characters.");
        }
        if sensitive(&self.question) {
            return Err("Keep credentials out of prompts. Use API keys in Settings.");
        }
        let mut current = vec![];
        if let Some(program) = &self.current {
            program.validate()?;
            if program.blocks.len() > 12 {
                return Err("Edit Views with more than 12 blocks using the block menu.");
            }
            for b in &program.blocks {
                // Explicit allowlist. Future private fields stay local by default.
                current.push(json!({"kind":b.kind,"area":b.area,"symbols":b.symbols,
                    "days":b.days,"interval":b.interval,"width":b.width,"count":b.count,"appraisal":b.appraisal}));
            }
        }
        Ok(json!({"request":self.question,"area":self.area,"current":current}))
    }
}

pub(crate) async fn market_plan(
    c: &Client,
    model: &str,
    guide: &str,
    input: Value,
    schema: Value,
) -> Check<Value> {
    if !MODELS.contains(&model) {
        return Err("Choose a supported market planner.");
    }
    let key = credential::coder().ok_or("Set up OpenRouter in Settings first.")?;
    let payload = json!({"model":model,"stream":false,"max_tokens":800,
        "provider":{"require_parameters":true,"allow_fallbacks":false,"data_collection":"deny"},
        "messages":[{"role":"system","content":guide},{"role":"user","content":input.to_string()}],
        "response_format":{"type":"json_schema","json_schema":{"name":"market_query","strict":true,"schema":schema}}});
    let reply = receive(
        c.post(ENDPOINT)
            .timeout(Duration::from_secs(60))
            .bearer_auth(key.as_str())
            .json(&payload),
        64000,
    )
    .await?;
    let choice = &reply["choices"][0];
    if choice["finish_reason"] != "stop" || !choice["message"]["refusal"].is_null() {
        return Err("The planner did not finish. No market data requested.");
    }
    serde_json::from_str(choice["message"]["content"].as_str().unwrap_or_default())
        .map_err(|_| "Invalid market plan. No market data requested.")
}

fn body(model: &str, preview: &Value) -> Value {
    let mut schema = program_schema();
    schema["properties"]["blocks"]["minItems"] = json!(0);
    schema["properties"]["build"] = json!({"type":"boolean"});
    schema["properties"]["message"] = json!({"type":"string"});
    schema["required"] = json!(["build", "message", "name", "blocks"]);
    json!({"model":model, "stream":false, "max_tokens":3400,
        "provider":{"require_parameters":true,"allow_fallbacks":false,"data_collection":"deny"},
        "messages":[{"role":"system","content":format!("{INSTRUCTIONS}\n{COMPILER}")},
            {"role":"user","content":preview.to_string()}],
        "response_format":{"type":"json_schema","json_schema":{"name":"financial_view","strict":true,"schema":schema}}})
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Proposal {
    build: bool,
    message: String,
    name: String,
    blocks: Vec<Block>,
}

fn compile(request: Request, reply: Value) -> Check<Value> {
    let choice = &reply["choices"][0];
    if reply.get("error").is_some()
        || choice["finish_reason"] != "stop"
        || !choice["message"]["refusal"].is_null()
    {
        return Err("The coder did not finish. Your View is unchanged.");
    }
    let raw = choice["message"]["content"].as_str().ok_or(INVALID)?;
    let result: Proposal = serde_json::from_str(raw).map_err(|_| INVALID)?;
    if !result.build {
        if !result.blocks.is_empty() || result.message.trim().is_empty() {
            return Err(INVALID);
        }
        return Ok(json!({"message":result.message.chars().take(360).collect::<String>()}));
    }
    if result.blocks.is_empty()
        || result.blocks.len() > 12
        || result.blocks.iter().any(|b| {
            !b.note.is_empty()
                || b.size.is_some()
                || !matches!(b.days, 0..=5 | 20 | 21 | 60 | 63 | 120 | 126 | 252)
        })
    {
        return Err(INVALID);
    }
    let mut program = Program {
        name: result.name,
        blocks: result.blocks,
    };
    let mut notes = Vec::new();
    if let Some(original) = &request.current {
        program.name = original.name.clone();
        notes = original
            .blocks
            .iter()
            .filter(|b| b.kind == "note")
            .map(|b| b.note.clone())
            .collect();
    }
    // Require a valid program even when the provider claims strict JSON.
    program.validate()?;
    finish(program, request.current.as_ref(), notes, String::new())
}

pub(crate) async fn design(c: &Client, request: Request) -> Check<Value> {
    let preview = request.preview()?;
    let payload = preview.to_string();
    let secret = credential::coder().ok_or("Add a personal OpenRouter key in Settings.")?;
    if payload.contains(secret.as_str())
        || credential::local().is_some_and(|s| payload.contains(s.as_str()))
    {
        return Err("Remove the API key from the prompt.");
    }
    if !request.confirmed {
        return Ok(json!({"preview":preview}));
    }
    submit(c, ENDPOINT, secret.as_str(), request, &preview).await
}

// Only the test fixture uses a loopback URL. The desktop API cannot supply an endpoint.
async fn submit(
    c: &Client,
    endpoint: &str,
    secret: &str,
    request: Request,
    preview: &Value,
) -> Check<Value> {
    let req = c
        .post(endpoint)
        .timeout(Duration::from_secs(75))
        .bearer_auth(secret)
        .json(&body(&request.model, preview));
    let reply = receive(req, 96000).await.map_err(|e| match e {
        "Access denied. Check the key and your subscription." => {
            "OpenRouter denied access. Check your personal key."
        }
        "Insufficient quota or service access." => "Check OpenRouter credits and rate limits.",
        _ => "OpenRouter could not return a View. Check the model and provider availability.",
    })?;
    compile(request, reply)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn block(kind: &str, symbols: &[&str]) -> Value {
        json!({"kind":kind,"area":"us","count":5,"days":21,"symbols":symbols,"width":"full","interval":"1D","appraisal":false})
    }
    fn edit() -> Request {
        let mut note = block("note", &[]);
        note["note"] = json!("PRIVATE PHRASE");
        let p = json!({"name":"Private account","blocks":[block("candles",&["AAPL.US"]),note]});
        Request {
            question: "Add the latest headlines".into(),
            area: "us".into(),
            model: MODELS[0].into(),
            current: Some(serde_json::from_value(p).unwrap()),
            confirmed: true,
        }
    }
    fn proposal(blocks: Value) -> Value {
        let content = json!({"build":true,"message":"ok","name":"Research","blocks":blocks});
        json!({"choices":[{"finish_reason":"stop","message":{"content":content.to_string()}}]})
    }
    #[tokio::test]
    async fn one_request_across_a_local_provider_fixture_yields_a_checked_view() {
        use axum::{Json, Router, http::HeaderMap, routing::post};
        use std::sync::{
            Arc,
            atomic::{AtomicUsize, Ordering},
        };
        let calls = Arc::new(AtomicUsize::new(0));
        let counter = calls.clone();
        let server = Router::new().route(
            "/api/v1/chat/completions",
            post(
                move |headers: HeaderMap, Json(data): Json<Value>| async move {
                    counter.fetch_add(1, Ordering::Relaxed);
                    assert_eq!(headers["authorization"], "Bearer fixture-only");
                    assert_eq!(data["response_format"]["type"], "json_schema");
                    assert!(!data.to_string().contains("fixture-only"));
                    assert!(!data.to_string().contains("PRIVATE PHRASE"));
                    Json(proposal(json!([
                        block("candles", &["AAPL.US"]),
                        block("note", &[]),
                        block("news", &["AAPL.US"])
                    ])))
                },
            ),
        );
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!(
            "http://{}/api/v1/chat/completions",
            listener.local_addr().unwrap()
        );
        let running = tokio::spawn(async move { axum::serve(listener, server).await.unwrap() });
        let req = edit();
        let context = req.preview().unwrap();
        let c = Client::builder().no_proxy().build().unwrap();
        let result = submit(&c, &url, "fixture-only", req, &context)
            .await
            .unwrap();
        running.abort();
        assert_eq!(result["program"]["blocks"][2]["kind"], "news");
        assert_eq!(result["program"]["blocks"][1]["note"], "PRIVATE PHRASE");
        assert_eq!(calls.load(Ordering::Relaxed), 1);
    }

    #[test]
    fn typed_context_never_includes_private_text_or_a_second_user_turn() {
        let req = edit();
        let data = req.preview().unwrap();
        let outgoing = body(&req.model, &data);
        assert_eq!(outgoing["model"], MODELS[0]);
        assert_eq!(outgoing["provider"]["allow_fallbacks"], false);
        assert_eq!(outgoing["provider"]["require_parameters"], true);
        assert_eq!(outgoing["messages"].as_array().unwrap().len(), 2);
        let schema = &outgoing["response_format"]["json_schema"]["schema"];
        assert_eq!(schema["additionalProperties"], false);
        assert_eq!(
            schema["properties"]["blocks"]["items"]["additionalProperties"],
            false
        );
        assert_eq!(outgoing["messages"][1]["content"], data.to_string());
        assert_eq!(data["current"][0]["symbols"][0], "AAPL.US");
        assert!(!outgoing.to_string().contains("PRIVATE PHRASE"));
        assert!(!outgoing.to_string().contains("Private account"));
        assert!(data["current"][1].get("note").is_none());
    }
    #[test]
    fn editing_a_full_personal_ranking_can_keep_all_thirty_symbols() {
        let symbols: Vec<_> = (0..30).map(|i| format!("STOCK{i}.US")).collect();
        let mut rank = block("longs", &[]);
        rank["symbols"] = json!(symbols);
        let mut req = edit();
        req.current =
            Some(serde_json::from_value(json!({"name":"My ranks","blocks":[rank]})).unwrap());
        let schema = body(&req.model, &req.preview().unwrap());
        let blocks = &schema["response_format"]["json_schema"]["schema"]["properties"]["blocks"];
        assert_eq!(blocks["items"]["properties"]["symbols"]["maxItems"], 30);
        let out = compile(req, proposal(json!([rank, block("news", &[])]))).unwrap();
        assert_eq!(out["program"]["blocks"][0]["symbols"], json!(symbols));
    }

    #[test]
    fn edit_preserves_local_notes_and_title_and_rejects_lost_notes() {
        let stock = block("candles", &["AAPL.US"]);
        let news = block("news", &["AAPL.US"]);
        let out = compile(edit(), proposal(json!([stock, block("note", &[]), news]))).unwrap();
        assert_eq!(out["program"]["name"], "Private account");
        assert_eq!(out["program"]["blocks"][1]["note"], "PRIVATE PHRASE");
        assert_eq!(out["program"]["blocks"][2]["kind"], "news");
        assert!(compile(edit(), proposal(json!([stock, news]))).is_err());
    }
    #[test]
    fn untrusted_remote_programs_cannot_add_code_filters_or_private_lists() {
        let mut bad = block("candles", &["AAPL.US"]);
        bad["script"] = json!("not a block");
        let mut injected = block("note", &[]);
        injected["note"] = json!("injected");
        let mut unsupported = block("candles", &["AF.PA"]);
        unsupported["interval"] = json!("1m");
        for b in [
            bad,
            injected,
            unsupported,
            block("invented", &[]),
            block("longs", &["AAPL.US"]),
            block("candles", &["bad symbol"]),
        ] {
            let req = Request {
                current: None,
                ..edit()
            };
            assert!(compile(req, proposal(json!([b]))).is_err());
        }
        let mut short = proposal(json!([block("macro", &[])]));
        short["choices"][0]["finish_reason"] = json!("length");
        assert!(compile(edit(), short).is_err());
        assert!(compile(edit(), proposal(json!(vec![block("macro", &[]); 13]))).is_err());
        assert!(compile(edit(), json!({"error":"secret text"})).is_err());
    }
    #[test]
    fn rejects_model_overrides_and_credential_prompts_before_transport() {
        let mut req = edit();
        req.model = "auto".into();
        assert!(req.preview().is_err());
        req.model = MODELS[1].into();
        for q in [
            "",
            "password = do not transmit",
            "api_key abc",
            "make a chart 01234567890123456789012345678901",
        ] {
            req.question = q.into();
            assert!(req.preview().is_err());
        }
    }
    #[test]
    fn a_mixed_layout_keeps_distinct_tickers_and_follow_up_questions_do_not_create_views() {
        let req = Request {
            current: None,
            ..edit()
        };
        let r = compile(
            req,
            proposal(json!([
                block("candles", &["SPY.US"]),
                block("candles", &["AF.PA"])
            ])),
        )
        .unwrap();
        assert_eq!(r["program"]["blocks"][1]["symbols"], json!(["AF.PA"]));
        let answer = json!({"build":false,"message":"Which stock?","blocks":[],"name":""});
        let r = compile(
            edit(),
            json!({"choices":[{"finish_reason":"stop","message":{"content":answer.to_string()}}]}),
        )
        .unwrap();
        assert_eq!(r, json!({"message":"Which stock?"}));
    }
}
