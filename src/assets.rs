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
        "desk.html" => ("text/html", include_str!("../desk/ui/chat.html")),
        "desk.js" => (
            "text/javascript",
            concat!(
                "export function mountDesk(host, scope, bridge) {\n",
                include_str!("../desk/ui/chat.js"),
                "\n",
                include_str!("../desk/ui/markets.js"),
                "\n",
                include_str!("../desk/ui/desks.js"),
                "\n",
                include_str!("../desk/ui/stack.js"),
                "\n",
                include_str!("../desk/ui/trends.js"),
                "\n",
                include_str!("../desk/ui/connect.js"),
                "\n}\n"
            ),
        ),
        "desk.css" => (
            "text/css",
            concat!(
                include_str!("../desk/ui/chat.css"),
                "\n",
                include_str!("../desk/ui/markets.css"),
                "\n",
                include_str!("../desk/ui/trends.css"),
                "\n",
                include_str!("../desk/ui/connect.css")
            ),
        ),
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
        "market.css" => ("text/css", include_str!("../ui/market.css")),
        "setup.js" => ("text/javascript", include_str!("../ui/setup.js")),
        "setup.css" => ("text/css", include_str!("../ui/setup.css")),
        "sdk.js" => ("text/javascript", include_str!("../ui/sdk.js")),
        "briefing.js" => ("text/javascript", include_str!("../ui/briefing.js")),
        "daily.js" => ("text/javascript", include_str!("../ui/daily.js")),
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
