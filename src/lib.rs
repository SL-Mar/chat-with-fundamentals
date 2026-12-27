pub mod accounts;
pub mod brief;
pub mod chat;
pub mod data;
pub mod screen;
pub mod swing;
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
    generation: Arc<Semaphore>,
    downloads: Arc<Semaphore>,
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
    let good_post = req.method() == "POST"
        && value("origin") == format!("http://{}", state.host)
        && value("content-type").split(';').next() == Some("application/json")
        && bool::from(
            value("x-cwf-session")
                .as_bytes()
                .ct_eq(state.session.as_bytes()),
        );
    let mut res = if value("host") != state.host
        || req.uri().query().is_some()
        || (req.uri().path().starts_with("/api/") && !good_post)
    {
        fail(
            StatusCode::FORBIDDEN,
            "Ouvrez l’adresse fournie par le programme.",
        )
    } else {
        next.run(req).await
    };
    for (name, v) in [
        ("cache-control", "no-store"),
        ("referrer-policy", "no-referrer"),
        ("cross-origin-resource-policy", "same-origin"),
        ("x-content-type-options", "nosniff"),
        (
            "content-security-policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'",
        ),
    ] {
        res.headers_mut().insert(name, HeaderValue::from_static(v));
    }
    res
}
fn decode<T: DeserializeOwned>(v: Value) -> accounts::Check<T> {
    serde_json::from_value(v).map_err(|_| "Paramètres manquants ou invalides.")
}
async fn run(state: App, op: &str, input: Value) -> accounts::Check<Value> {
    match op {
        "models" => Ok(json!(chat::models(&state.client).await?)),
        "brief" => tokio::task::spawn_blocking(move || {
            let report = match input["name"].as_str() {
                Some(s) if !s.is_empty() => brief::view(s)?,
                _ => brief::build(chrono::Utc::now()),
            };
            Ok(json!({"report":report,"saved":brief::latest()}))
        })
        .await
        .map_err(|_| "Lecture interrompue.")?,
        "chart" => tokio::task::spawn_blocking(move || {
            brief::chart(input["symbol"].as_str().unwrap_or_default())
        })
        .await
        .map_err(|_| "Cours indisponibles.")?,
        "plan" => Ok(json!(swing::size(&decode(input)?)?)),
        "init" => Ok(json!({"rules":screen::Rules::default(),"version":env!("CARGO_PKG_VERSION")})),
        "data" => {
            let _slot = state
                .downloads
                .try_acquire()
                .map_err(|_| "Import en cours.")?;
            data::load(&state.client, decode(input)?).await
        }
        "chat" => {
            let _slot = state
                .generation
                .try_acquire()
                .map_err(|_| "Le modèle traite déjà une question.")?;
            chat::ask(&state.client, decode(input)?).await
        }
        "screen" => {
            tokio::task::spawn_blocking(move || Ok(json!(screen::screen(&decode(input)?)?)))
                .await
                .map_err(|_| "Calcul interrompu.")?
        }
        _ => Err("Commande inconnue."),
    }
}
async fn api(
    State(state): State<App>,
    Path(op): Path<String>,
    body: Result<Json<Value>, JsonRejection>,
) -> Response {
    let Ok(Json(body)) = body else {
        return fail(
            StatusCode::BAD_REQUEST,
            "Données invalides ou trop volumineuses.",
        );
    };
    match run(state, &op, body).await {
        Ok(answer) => Json(answer).into_response(),
        Err(e) => fail(StatusCode::BAD_REQUEST, e),
    }
}
pub fn app(port: u16, session: String) -> Result<Router, reqwest::Error> {
    let client = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .connect_timeout(std::time::Duration::from_secs(8))
        .user_agent("ChatWithFundamentals/3")
        .build()?;
    let state = App {
        client,
        host: format!("127.0.0.1:{port}"),
        session,
        generation: Arc::new(Semaphore::new(1)),
        downloads: Arc::new(Semaphore::new(2)),
    };
    Ok(Router::new()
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
        .route("/api/{op}", post(api))
        .layer(DefaultBodyLimit::max(10 * 1024 * 1024))
        .layer(middleware::from_fn_with_state(state.clone(), boundary))
        .with_state(state))
}
