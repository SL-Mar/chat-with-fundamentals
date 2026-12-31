use axum::extract::Path;
use axum::http::header;
use axum::response::{IntoResponse, Response};

pub async fn manifest() -> Response {
    asset(Path("manifest.webmanifest".into())).await
}
pub fn png(bytes: &'static [u8]) -> Response {
    ([(header::CONTENT_TYPE, "image/png")], bytes).into_response()
}
pub async fn asset(Path(name): Path<String>) -> Response {
    let (kind, body) = match name.as_str() {
        "preview.css" => ("text/css", include_str!("../ui/preview.css")),
        "preview.js" => (
            "text/javascript",
            concat!(
                "(()=>{\n",
                include_str!("../ui/preview-data.js"),
                "\n",
                include_str!("../ui/preview.js"),
                "\n})();"
            ),
        ),
        "market.js" => ("text/javascript", include_str!("../ui/market.js")),
        "station.css" => ("text/css", include_str!("../ui/station.css")),
        "station.js" => ("text/javascript", include_str!("../ui/station.js")),
        "station-charts.js" => ("text/javascript", include_str!("../ui/station-charts.js")),
        "station-math.js" => (
            "text/javascript",
            include_str!("../desk/engines/station/analytics.js"),
        ),
        "market.css" => ("text/css", include_str!("../ui/market.css")),
        "setup.js" => ("text/javascript", include_str!("../ui/setup.js")),
        "setup.css" => ("text/css", include_str!("../ui/setup.css")),
        "sdk.js" => ("text/javascript", include_str!("../ui/sdk.js")),
        "universe.js" => ("text/javascript", include_str!("../ui/universe.js")),
        "pulse.js" => ("text/javascript", include_str!("../ui/pulse.js")),
        "pulse.css" => ("text/css", include_str!("../ui/pulse.css")),
        "llm.js" => ("text/javascript", include_str!("../ui/llm.js")),
        "llm.css" => ("text/css", include_str!("../ui/llm.css")),
        "briefing.js" => ("text/javascript", include_str!("../ui/briefing.js")),
        "daily.js" => ("text/javascript", include_str!("../ui/daily.js")),
        "papers.js" => ("text/javascript", include_str!("../ui/papers.js")),
        "factors.js" => ("text/javascript", include_str!("../ui/factors.js")),
        "scanner.js" => ("text/javascript", include_str!("../ui/scanner.js")),
        "grid.js" => ("text/javascript", include_str!("../ui/grid.js")),
        "alerts.js" => ("text/javascript", include_str!("../ui/alerts.js")),
        "pairs.js" => ("text/javascript", include_str!("../ui/pairs.js")),
        "workspace.css" => ("text/css", include_str!("../ui/workspace.css")),
        "views.js" => ("text/javascript", include_str!("../ui/views.js")),
        "views.css" => ("text/css", include_str!("../ui/views.css")),
        "volume.js" => ("text/javascript", include_str!("../ui/volume.js")),
        "chart.js" => ("text/javascript", include_str!("../ui/chart.js")),
        "charts.js" => (
            "text/javascript",
            include_str!(
                "../desk/ui/vendor/lightweight-charts/lightweight-charts.standalone.production.js"
            ),
        ),
        "charts-license" => (
            "text/plain",
            concat!(
                include_str!("../desk/ui/vendor/lightweight-charts/NOTICE"),
                "\n",
                include_str!("../desk/ui/vendor/lightweight-charts/LICENSE")
            ),
        ),
        "trash.svg" => (
            "image/svg+xml",
            include_str!("../desk/ui/vendor/fontawesome/trash-can.svg"),
        ),
        "icon.svg" => ("image/svg+xml", include_str!("../desktop/cwf.svg")),
        "manifest.webmanifest" => (
            "application/manifest+json",
            include_str!("../ui/manifest.webmanifest"),
        ),
        _ => return axum::http::StatusCode::NOT_FOUND.into_response(),
    };
    (
        [(header::CONTENT_TYPE, format!("{kind}; charset=utf-8"))],
        body,
    )
        .into_response()
}
