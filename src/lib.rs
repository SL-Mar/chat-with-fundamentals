pub mod accounts;
pub mod alerts;
mod assets;
pub mod brief;
pub mod chat;
mod credential;
pub mod data;
mod fx;
mod hourly;
mod invalidation;
mod local_queue;
use local_queue::{Job, Queue};
mod market;
mod narrative;
mod news;
mod pairs;
mod papers;
pub mod phone;
mod pulse;
pub mod review;
mod scanner;
mod scenarios;
pub mod screen;
pub mod sdk;
mod sentiment;
mod station;
pub mod swing;
mod technical;
mod terminal;
mod universe;
mod views;
mod workspace;
use axum::{
    Json, Router,
    extract::{DefaultBodyLimit, Path, Request, State, rejection::JsonRejection},
    http::{HeaderValue, StatusCode, header},
    middleware::{self, Next},
    response::{Html, IntoResponse, Response},
    routing::{get, post},
};
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use std::sync::Arc;
use subtle::ConstantTimeEq;
use tokio::sync::Semaphore;

#[derive(Clone)]
struct App {
    client: reqwest::Client,
    host: String,
    session: String,
    phone: Option<phone::Phone>,
    workspace: Option<Arc<workspace::Workspace>>,
    archive_error: bool,
    quit: Option<Arc<tokio::sync::Notify>>,
    generation: Arc<Queue>,
    coding: Arc<Semaphore>,
    outlook: Arc<tokio::sync::Mutex<Option<Value>>>,
    pulse: Arc<tokio::sync::Mutex<Value>>,
    commentary: Arc<tokio::sync::Mutex<Value>>,
    headline_cache: Arc<tokio::sync::Mutex<Value>>,
    downloads: Arc<Semaphore>,
    updating: universe::Progress,
    terminal: Arc<terminal::Station>,
}
fn fail(code: StatusCode, text: &'static str) -> Response {
    (code, Json(json!({"error":text}))).into_response()
}
async fn boundary(State(state): State<App>, req: Request, next: Next) -> Response {
    let headers = req.headers();
    let value = |k: &str| {
        headers
            .get(k)
            .and_then(|v| v.to_str().ok())
            .unwrap_or_default()
    };
    let remote = state.phone.is_some();
    let scheme = if remote { "https" } else { "http" };
    let good_post = req.method() == "POST"
        && value("origin") == format!("{scheme}://{}", state.host)
        && value("content-type").split(';').next() == Some("application/json")
        && ((remote && req.uri().path() == "/api/init")
            || bool::from(
                value("x-cwf-session")
                    .as_bytes()
                    .ct_eq(state.session.as_bytes()),
            ));
    let mut res = if value("host") != state.host
        || state.phone.as_ref().is_some_and(|p| !p.accepts(headers))
        || (remote
            && !value("origin").is_empty()
            && value("origin") != format!("https://{}", state.host))
        || (remote && value("sec-fetch-site") == "cross-site" && req.uri().path() != "/")
        || req.uri().query().is_some()
        || (req.uri().path().starts_with("/api/") && !good_post)
    {
        fail(
            StatusCode::FORBIDDEN,
            "Open the address provided by the application.",
        )
    } else {
        next.run(req).await
    };
    for (name, v) in [
        ("cache-control", "no-store"),
        ("referrer-policy", "no-referrer"),
        ("cross-origin-resource-policy", "same-origin"),
        ("x-content-type-options", "nosniff"),
        // Permit only the bundled chart attribution stylesheet.
        (
            "content-security-policy",
            "default-src 'none'; script-src 'self'; style-src 'self' 'sha256-3pRED1tOXas1FXFoPb9TGCjmYe9XQsmO9OV23khV2nY='; connect-src 'self'; img-src 'self' data:; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
        ),
    ] {
        res.headers_mut().insert(name, HeaderValue::from_static(v));
    }
    res
}
fn decode<T: DeserializeOwned>(v: Value) -> accounts::Check<T> {
    serde_json::from_value(v).map_err(|_| "Missing or invalid parameters.")
}
fn desktop_access(state: &App) -> bool {
    cfg!(unix) && state.phone.is_none() && std::env::var_os("CWF_EXAMPLE").is_none()
}
fn coder_access(state: &App) -> bool {
    desktop_access(state) && std::env::var_os("CWF_NO_MODEL").is_none()
}
fn terminal_access(state: &App) -> bool {
    desktop_access(state) && state.quit.is_some() && std::env::var_os("CWF_NO_QUOTES").is_none()
}
fn providers(state: &App) -> Value {
    json!({"canConfigure":desktop_access(state),
       "eodhd":std::env::var_os("CWF_EXAMPLE").is_none() && credential::local().is_some(),
       "openrouter":coder_access(state) && credential::coder().is_some(),
       "coders":if coder_access(state){&views::coder::MODELS[..]}else{&[]}})
}
async fn run(state: App, op: &str, input: Value) -> accounts::Check<Value> {
    match op {
        "data"|"fx" if std::env::var_os("CWF_EXAMPLE").is_some()=>Err("External data is disabled in this practice session."),
        "quit" => {
            if state.phone.is_some() || input["confirmed"]!=true {return Err("Confirm closing this desktop session.");}
            state.quit.as_ref().ok_or("Quit from the desktop app.")?.notify_one();
            Ok(json!({"closing":true}))
        }
        "terminal" => {
            if !terminal_access(&state) {return Err("Use a local desktop session with quotes enabled.");}
            state.terminal.request(decode(input)?)
        }
        "station_settings" if desktop_access(&state) && state.quit.is_some() =>
            tokio::task::spawn_blocking(move||station::settings(input)).await.map_err(|_|"Station settings unavailable.")?,
        "station_digest" if desktop_access(&state) && state.quit.is_some() => station::digest(&state,input).await,
        "tws_layout" if desktop_access(&state) && state.quit.is_some() =>
            tokio::task::spawn_blocking(move||state.terminal.layout(input)).await.map_err(|_|"Window layout interrupted.")?,
        "credentials" => {
            if !desktop_access(&state) {return Err("Manage keys in the desktop app.");}
            let change:credential::Change=decode(input)?;
            change.apply()?;
            Ok(providers(&state))
        }
        "model_status" => {
            if !desktop_access(&state) {return Err("Use the desktop app.");}
            let ticket=decode::<u32>(input["ticket"].clone())?;
            Ok(state.generation.status(ticket).map(|(ahead,active)|json!({"ahead":ahead,"active":active})).unwrap_or_default())
        }
        "llm_status" => {
            if !desktop_access(&state) || state.quit.is_none() {return Err("Use the desktop app.");}
            let selected = decode::<Option<String>>(input["model"].clone())?;
            if selected.as_ref().is_some_and(|s| s.len() > 256) {return Err("Invalid model name.");}
            let status = chat::local_status(&state.client, selected.as_deref()).await;
            Ok(json!({"state":status,"queued":state.generation.depth()}))
        }
        "market_plan" => {
            if !desktop_access(&state) {return Err("Ask market questions in your desktop session.");}
            let hosted=input["hosted"]==true;
            if hosted&&!coder_access(&state) {return Err("OpenRouter is disabled in this session.");}
            let direct=input.get("query").is_some_and(|q|q.is_object());
            let request:market::Request=decode(input)?;
            if direct {return market::plan(&state.client,request).await;}
            if hosted {
                let _slot=state.coding.try_acquire().map_err(|_|"Another planner request is in progress.")?;
                return market::plan(&state.client,request).await;
            }
            let _slot=state.generation.acquire(Job::Lookup,request.ticket).await;
            market::plan(&state.client,request).await
        }
        "market_read" => {
            if !desktop_access(&state) {return Err("Market data requests are disabled here.");}
            let _slot=state.downloads.try_acquire().map_err(|_|"A download is in progress.")?;
            market::execute(&state.client,decode(input)?).await
        }
        "view_coder" => {
            if !coder_access(&state) {return Err("OpenRouter is disabled in this session.");}
            let _slot=state.coding.try_acquire().map_err(|_|"Another View request is in progress.")?;
            views::coder::design(&state.client,decode(input)?).await
        }
        "compare" => sdk::compare(decode(input)?,chrono::Utc::now().with_timezone(&chrono_tz::Europe::Paris).date_naive()),
        "levels" => technical::study(decode(input)?),
        "context" => tokio::task::spawn_blocking(move||technical::context(decode(input)?))
            .await.map_err(|_|"Chart context interrupted.")?,
        "preferences" => {
            if input["action"]=="save"{
                let selected=input["model"].as_str().ok_or("Choose a local model.")?;
                if !selected.is_empty() && !chat::models(&state.client).await?.iter().any(|m|m==selected) {
                    return Err("Choose an installed local model.");
                }
                let auto=input["automatic"].as_bool().ok_or("Choose a briefing mode.")?;
                views::store("settings","model",&json!({"model":selected,"automatic":auto}))?;
            }
            Ok(views::cached(&views::db()?,"settings","model").unwrap_or_default()["value"].clone())
        }
        "flows" => tokio::task::spawn_blocking(views::flows).await.map_err(|_|"Data status unavailable.")?,
        "daily" => {
            scanner::daily(&state.client,input,&state.generation).await
        }
        "universes" => universe::request(state.client.clone(),state.updating.clone(),desktop_access(&state),input).await,
        "scans" => tokio::task::spawn_blocking(move || scanner::saved(input)).await.map_err(|_|"Scanner interrupted.")?,
        "papers" => {
            if !desktop_access(&state){return Err("Research notes are available on the desktop.");}
            let _slot=if input["action"]=="extract"{Some(state.generation.enter(Job::Scan).await)}else{None};
            papers::request(&state.client,input).await
        }
        "factor_plan" => {
            let _slot=state.generation.enter(Job::Scan).await;
            universe::factors::plan(&state.client,input).await
        }
        "scan" => {
            scanner::select(&state.client,decode(input)?,&state.generation).await
        }
        "pair" => pairs::study(decode(input)?),
        "alerts" => tokio::task::spawn_blocking(move || alerts::request(input))
            .await.map_err(|_| "Price alert interrupted.")?,
        "views" | "records" | "rank" | "intraday" => {
            let cmd=op.to_owned();
            tokio::task::spawn_blocking(move||match cmd.as_str(){
              "views"=>views::views(input),
              "records"=>views::records(input,state.workspace.as_deref()),
              "rank"=>views::rank(input),
              _=>match input["symbol"].as_str(){
                  Some(t) if input["interval"]=="1h"=>universe::hour(t).or_else(|e|if t=="SPY.US" && input["storedOnly"]!=true{hourly::study("bars",Value::Null)}else{Err(e)}),
                  _=>hourly::study("bars",Value::Null)
              }
            }).await.map_err(|_|"View loading interrupted.")?
        }
        "design"|"appraise"=>{
           let job=if op=="design"{Job::Design}else if input["kind"]=="market"{Job::Explain}else{Job::Annotation};
           let _slot=state.generation.enter(job).await;
           if op=="design"{views::design(&state.client,input).await}else{views::appraise(&state.client,input).await}
        }
        "fx"=>fx::rates(&state.client,input).await,
        "models" => Ok(json!(chat::models(&state.client).await.unwrap_or_default())),
        "brief" => tokio::task::spawn_blocking(move || {
            let report = match input["name"].as_str() {
                Some(s) if !s.is_empty() => brief::view(s)?,
                _ => {
                    let mut b=brief::build(chrono::Utc::now());
                    views::briefing_news(&mut b);
                    b
                },
            };
            Ok(json!({"basis":narrative::basis(&report).to_string(),"report":report,"saved":brief::latest()}))
        })
        .await
        .map_err(|_| "Read interrupted.")?,
        "pulse" => {
            let full=input["full"]==true;
            let mut last=state.pulse.lock().await;
            let now=chrono::Utc::now();
            let age=now.timestamp()-last["now"].as_i64().unwrap_or_default();
            if (0..3).contains(&age) && last["full"]==full {return Ok(last.clone());}
            let mut data=pulse::snapshot(&state.client,full,now).await;
            data["full"]=json!(full);
            *last=data.clone();
            Ok(data)
        }
        "headline_sentiment" => sentiment::handle(&state,input).await,
        "station_rates" if desktop_access(&state) && state.quit.is_some() =>
            tokio::task::spawn_blocking(brief::station_rates).await.map_err(|_|"Read interrupted.")?,
        "pulse_summary" => {
            let model=input["model"].as_str().ok_or("Choose a local model.")?;
            let data=state.pulse.lock().await.clone();
            if data["now"]!=input["now"]||data["full"]!=true {return Err("The market snapshot has changed.");}
            let facts=pulse::facts(&data);
            let mut cached=state.commentary.lock().await;
            if cached["model"]==model && cached["facts"]==facts {return Ok(cached["text"].clone());}
            let _slot=state.generation.enter(Job::Briefing).await;
            let text=pulse::write(&state.client,model,&facts).await?;
            *cached=json!({"model":model,"facts":facts,"text":text});
            Ok(text)
        }
        "outlook" => {
            let model=input["model"].as_str().ok_or("Choose a local model.")?;
            let name=input["name"].as_str().unwrap_or_default().to_owned();
            let inputs=tokio::task::spawn_blocking(move || {
                let report=if name.is_empty(){brief::build(chrono::Utc::now())}else{brief::view(&name)?};
                Ok::<_, &'static str>(narrative::basis(&report))
            }).await.map_err(|_|"Read interrupted.")??;
            let basis=inputs.to_string();
            if input["basis"]!=basis {return Err("The market data changed. Refresh the briefing.");}
            let mut cache=state.outlook.lock().await;
            if let Some(item)=cache.as_ref().filter(|v|v["basis"]==basis && v["model"]==model){
                return Ok(item.clone());
            }
            let _slot=state.generation.enter(Job::Briefing).await;
            let summary=narrative::write(&state.client,model,&inputs).await?;
            let response=json!({"model":model,"summary":summary,"basis":basis});
            *cache=Some(response.clone());
            Ok(response)
        }
        "chart" => tokio::task::spawn_blocking(move || {
            brief::chart(input["symbol"].as_str().unwrap_or_default())
        })
        .await
        .map_err(|_| "Price data unavailable.")?,
        "news" => tokio::task::spawn_blocking(move || {
            news::local(
                input["symbol"].as_str().unwrap_or_default(),
                input["date"].as_str().unwrap_or_default(),
            )
        })
        .await
        .map_err(|_| "Headline lookup failed.")?,
        "hourly" => {
            let mode = match input["mode"].as_str() {
                Some(s @ ("sample" | "saved" | "file")) => s.to_owned(),
                _ => return Err("Unknown study source."),
            };
            let _slot = state
                .downloads
                .try_acquire()
                .map_err(|_| "Study in progress.")?;
            tokio::task::spawn_blocking(move || {
                let mut input = input;
                hourly::study(&mode, input["bars"].take())
            })
            .await
            .map_err(|_| "Study interrupted.")?
        }
        "simulation" => {
            let req = decode(input)?;
            tokio::task::spawn_blocking(move || scenarios::simulate(req))
                .await
                .map_err(|_| "Simulation interrupted.")?
        }
        "plan" => Ok(json!(swing::size(&decode(input)?)?)),
        "init" => Ok(
            json!({"rules":screen::Rules::default(),"version":env!("CARGO_PKG_VERSION"),
            "example":std::env::var_os("CWF_EXAMPLE").is_some(),"eodhd":std::env::var_os("CWF_EXAMPLE").is_none() && credential::local().is_some(),"providers":providers(&state),"desktop":state.quit.is_some(),"research":state.workspace.is_some(),"archiveError":state.archive_error,
            "terminal":terminal_access(&state),"pairedSession":state.phone.is_some().then_some(&state.session)}),
        ),
        "watch" => {
            if !input.is_object() || !matches!(input["action"].as_str(),None|Some("watch")|Some("read")) {return Err("Use a watchlist action.");}
            let ws = state.workspace.ok_or("No shared watchlist configured.")?;
            tokio::task::spawn_blocking(move || ws.journal(input).map(|w|json!({"watch":w["watch"]})))
                .await.map_err(|_| "Watchlist read interrupted.")?
        }
        #[cfg(unix)]
        "dialog" => {
            if input["op"]!="trend_batch" {return Err("Only chart checks are available.");}
            let ws = state
                .workspace
                .ok_or("Research workspace not configured.")?;
            tokio::task::spawn_blocking(move || {
                let compact = input["op"] == "trend_batch";
                let mut packet = ws.dialog(input)?;
                if let Some(rows) = packet["rows"].as_array_mut() {
                    for row in rows {
                        if let Some(levels) = invalidation::levels(row) {
                            row["levels"] = levels;
                        }
                        if compact && let Some(map) = row.as_object_mut() {
                            map.remove("bars");
                            map.remove("stamp");
                            if let Some(plan) = map.get_mut("plan").and_then(Value::as_object_mut) {
                                plan.retain(|k, _| {
                                    matches!(k.as_str(), "trigger" | "side" | "dates" | "days")
                                });
                            }
                        }
                    }
                }
                Ok(packet)
            })
            .await
            .map_err(|_| "Research interrupted.")?
        }
        "data" => {
            let _slot = state
                .downloads
                .try_acquire()
                .map_err(|_| "Import in progress.")?;
            let save=input.get("cache")==Some(&Value::Bool(true));
            let mut input=input;
            if let Some(map)=input.as_object_mut(){map.remove("cache");}
            let req:data::Request=decode(input)?;
            let source=req.action.clone();
            let ticker=req.target.clone();
            let out=data::load(&state.client,req).await?;
            if save && matches!(source.as_str(),"prices"|"accounts"|"news"){
                views::store(&source,&ticker,&out)?;
            }
            if source=="prices" {
                alerts::imported(&ticker,&out["bars"])?;
            }
            Ok(out)
        }
        "chat" => {
            let request: chat::Ask = decode(input)?;
            if invalidation::requested(&request.question) {
                chat::evidence(&request)?;
                return tokio::task::spawn_blocking(move || {
                    invalidation::explain(&request, state.workspace)
                })
                .await
                .map_err(|_| "Technical calculation interrupted.")?;
            }
            let _slot=state.generation.enter(Job::Chat).await;
            chat::ask(&state.client, request).await
        }
        _ => Err("Unknown command."),
    }
}
async fn api(
    State(state): State<App>,
    Path(op): Path<String>,
    body: Result<Json<Value>, JsonRejection>,
) -> Response {
    let Ok(Json(body)) = body else {
        return fail(StatusCode::BAD_REQUEST, "Invalid or oversized input.");
    };
    match run(state, &op, body).await {
        Ok(answer) => Json(answer).into_response(),
        Err(e) => fail(StatusCode::BAD_REQUEST, e),
    }
}
pub fn app(port: u16, session: String) -> Result<Router, reqwest::Error> {
    router(port, session, None)
}
pub fn router(
    port: u16,
    session: String,
    phone: Option<phone::Phone>,
) -> Result<Router, reqwest::Error> {
    build_router(port, session, phone, None)
}
pub fn desktop_router(
    port: u16,
    session: String,
    quit: Arc<tokio::sync::Notify>,
) -> Result<Router, reqwest::Error> {
    build_router(port, session, None, Some(quit))
}
fn build_router(
    port: u16,
    session: String,
    phone: Option<phone::Phone>,
    quit: Option<Arc<tokio::sync::Notify>>,
) -> Result<Router, reqwest::Error> {
    let client = local_client()?;
    let ws = workspace::Workspace::configured();
    let state = App {
        quit,
        phone: phone.clone(),
        archive_error: ws.is_err(),
        workspace: ws.ok().flatten().map(Arc::new),
        client,
        host: phone
            .map(|p| p.host)
            .unwrap_or_else(|| format!("127.0.0.1:{port}")),
        session,
        outlook: Default::default(),
        pulse: Default::default(),
        updating: Default::default(),
        terminal: Default::default(),
        commentary: Default::default(),
        headline_cache: Default::default(),
        generation: Arc::new(Queue::default()),
        coding: Arc::new(Semaphore::new(1)),
        downloads: Arc::new(Semaphore::new(2)),
    };
    Ok(Router::new()
        .route(
            "/station",
            get(|State(app): State<App>| async move {
                if desktop_access(&app) && app.quit.is_some() {
                    Html(include_str!("../ui/station.html")).into_response()
                } else {
                    StatusCode::NOT_FOUND.into_response()
                }
            }),
        )
        .route(
            "/",
            get(|| async { Html(include_str!("../ui/index.html")) }),
        )
        .route(
            "/app.js",
            get(|| async {
                (
                    [(header::CONTENT_TYPE, "text/javascript; charset=utf-8")],
                    include_str!("../ui/app.js"),
                )
            }),
        )
        .route(
            "/style.css",
            get(|| async {
                (
                    [(header::CONTENT_TYPE, "text/css; charset=utf-8")],
                    include_str!("../ui/style.css"),
                )
            }),
        )
        // Preserve the installed phone shortcut's root, manifest and icon URLs.
        .route("/manifest.webmanifest", get(assets::manifest))
        .route(
            "/icon-180.png",
            get(|| async { assets::png(include_bytes!("../desktop/icon-180.png")) }),
        )
        .route(
            "/icon-192.png",
            get(|| async { assets::png(include_bytes!("../desktop/icon-192.png")) }),
        )
        .route(
            "/icon-512.png",
            get(|| async { assets::png(include_bytes!("../desktop/icon-512.png")) }),
        )
        .route("/assets/{name}", get(assets::asset))
        .route("/api/{op}", post(api))
        .layer(DefaultBodyLimit::max(10 * 1024 * 1024))
        .layer(middleware::from_fn_with_state(state.clone(), boundary))
        .with_state(state))
}

fn local_client() -> Result<reqwest::Client, reqwest::Error> {
    reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .connect_timeout(std::time::Duration::from_secs(8))
        .user_agent("ChatWithFundamentals/3")
        .build()
}

/// Shared local CWF and QuantCoder entry point. Desktop credentials stay in CWF.
pub async fn price_archive(args: Vec<String>) -> Result<serde_json::Value, &'static str> {
    universe::archive::cli(
        local_client().map_err(|_| "Local client unavailable.")?,
        args,
    )
    .await
}
