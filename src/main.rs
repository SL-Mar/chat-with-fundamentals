use rand::{RngCore, rngs::OsRng};
use std::{io::Write, process::Command};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let mut port = 8766u16;
    let mut open = true;
    while let Some(a) = args.next() {
        match a.as_str() {
            "--port" => port = args.next().ok_or("port absent")?.parse()?,
            "--no-browser" => open = false,
            "--brief" | "--notify-brief" => {
                let now = chrono::Utc::now();
                let Some(slot) = chat_with_fundamentals::brief::slot(now) else {
                    println!("Hors créneau ou marché fermé.");
                    return Ok(());
                };
                let result = chat_with_fundamentals::brief::save(now);
                if a == "--notify-brief" {
                    let label = if slot.ends_with("0930") {
                        "Paris"
                    } else {
                        "États-Unis"
                    };
                    let message = if result.is_err() {
                        "Archive indisponible. Vérifiez la source de cours."
                    } else {
                        "Briefing disponible. Vérifiez la date de clôture et les contrôles avant toute décision."
                    };
                    let _ = Command::new("notify-send")
                        .args(["--app-name=CWF", &format!("CWF · {label}"), message])
                        .status();
                }
                if result?.is_some() {
                    println!("Briefing local enregistré.");
                } else {
                    println!("Briefing déjà enregistré.")
                }
                return Ok(());
            }
            "--help" | "-h" => {
                println!(
                    "chat-with-fundamentals [--port 8766] [--no-browser] [--brief | --notify-brief]"
                );
                return Ok(());
            }
            _ => return Err("Option inconnue. Utilisez --help.".into()),
        }
    }
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await?;
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    let key = bytes.iter().map(|b| format!("{b:02x}")).collect::<String>();
    let assigned = listener.local_addr()?.port();
    let url = format!("http://127.0.0.1:{assigned}/#{key}");
    let app = chat_with_fundamentals::app(assigned, key)?;
    tokio::spawn(async {
        let mut interval = tokio::time::interval(std::time::Duration::from_secs(15));
        loop {
            interval.tick().await;
            let now = chrono::Utc::now();
            if chat_with_fundamentals::brief::slot(now).is_some() {
                let _ =
                    tokio::task::spawn_blocking(move || chat_with_fundamentals::brief::save(now))
                        .await;
            }
        }
    });
    println!(
        "Chat with Fundamentals  •  Session privée\n{url}\nCtrl+C pour quitter. Ne partagez pas cette adresse."
    );
    std::io::stdout().flush()?;
    if open {
        #[cfg(target_os = "linux")]
        let _ = Command::new("xdg-open").arg(&url).spawn();
        #[cfg(target_os = "macos")]
        let _ = Command::new("open").arg(&url).spawn();
        #[cfg(target_os = "windows")]
        let _ = Command::new("rundll32.exe")
            .args(["url.dll,FileProtocolHandler", &url])
            .spawn();
    }
    axum::serve(listener, app)
        .with_graceful_shutdown(async {
            let _ = tokio::signal::ctrl_c().await;
        })
        .await?;
    Ok(())
}
