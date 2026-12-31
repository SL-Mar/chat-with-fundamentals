use rand::{RngCore, rngs::OsRng};
use std::{io::Write, process::Command};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    if std::env::args().nth(1).as_deref() == Some("--price-archive") {
        let out = tokio::runtime::Runtime::new()?.block_on(
            chat_with_fundamentals::price_archive(std::env::args().skip(2).collect()),
        )?;
        println!("{out}");
        return Ok(());
    }
    // The local research worker calls the same executable for bounded CLI operations.
    #[cfg(unix)]
    match std::env::args().nth(1).as_deref() {
        Some("--research") => return Ok(cwf_desk::cli(std::env::args().skip(2).collect())?),
        Some("--session" | "--demo") => {
            return Ok(cwf_desk::cli(std::env::args().skip(1).collect())?);
        }
        _ => {}
    }
    serve()
}

#[tokio::main]
async fn serve() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args().skip(1);
    let mut port = 8766u16;
    let mut open = true;
    let mut desktop = std::env::args_os().len() == 1;
    let mut station = desktop;
    let mut phone = None;
    while let Some(a) = args.next() {
        match a.as_str() {
            "--port" => port = args.next().ok_or("Missing port")?.parse()?,
            "--no-browser" => open = false,
            "--desktop" => desktop = true,
            "--station" => {
                desktop = true;
                station = true;
            }
            "--paired-phone" => {
                phone = Some(chat_with_fundamentals::phone::Phone::from_env()?);
                open = false;
            }
            "--brief" | "--notify-brief" => {
                let now = chrono::Utc::now();
                let Some(slot) = chat_with_fundamentals::brief::slot(now) else {
                    println!("Outside the briefing window or market closed.");
                    return Ok(());
                };
                if a == "--notify-brief" {
                    let _ = chat_with_fundamentals::alerts::notify();
                }
                let result = chat_with_fundamentals::brief::save(now);
                if a == "--notify-brief" {
                    let label = if slot.ends_with("0930") {
                        "Paris"
                    } else {
                        "United States"
                    };
                    let message = if result.is_err() {
                        "Archive unavailable. Check your price source."
                    } else {
                        "Briefing ready. Check the closing date and review the warnings before acting."
                    };
                    let _ = Command::new("notify-send")
                        .args(["--app-name=CWF", &format!("CWF · {label}"), message])
                        .status();
                }
                if result?.is_some() {
                    println!("Saved local briefing.");
                } else {
                    println!("Briefing already saved.")
                }
                return Ok(());
            }
            "--version" | "-V" => {
                println!("Chat with Fundamentals {}", env!("CARGO_PKG_VERSION"));
                return Ok(());
            }
            "--help" | "-h" => {
                println!(
                    "chat-with-fundamentals [--port 8766] [--no-browser] [--station | --desktop] [--brief | --notify-brief] [--version]\nUnix · chat-with-fundamentals --research help"
                );
                return Ok(());
            }
            _ => return Err("Unknown option. Use --help.".into()),
        }
    }
    let listener = match tokio::net::TcpListener::bind(("127.0.0.1", port)).await {
        Ok(listener) => listener,
        Err(e) if desktop && phone.is_none() && e.kind() == std::io::ErrorKind::AddrInUse => {
            eprintln!("Port {port} is already in use. Opening a separate local session.");
            tokio::net::TcpListener::bind(("127.0.0.1", 0)).await?
        }
        Err(e) => return Err(e.into()),
    };
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    let key = bytes.iter().map(|b| format!("{b:02x}")).collect::<String>();
    let assigned = listener.local_addr()?.port();
    let path = if station && phone.is_none() && std::env::var_os("CWF_EXAMPLE").is_none() {
        "station"
    } else {
        ""
    };
    let url = format!("http://127.0.0.1:{assigned}/{path}#{key}");
    let paired = phone.is_some();
    let quit = std::sync::Arc::new(tokio::sync::Notify::new());
    let app = if desktop && !paired {
        chat_with_fundamentals::desktop_router(assigned, key, quit.clone())?
    } else {
        chat_with_fundamentals::router(assigned, key, phone)?
    };
    if !paired {
        if desktop && std::env::var_os("CWF_EXAMPLE").is_none() {
            tokio::spawn(async {
                let mut tick = tokio::time::interval(std::time::Duration::from_secs(60));
                loop {
                    tick.tick().await;
                    let _ =
                        tokio::task::spawn_blocking(chat_with_fundamentals::alerts::notify).await;
                }
            });
        }
        tokio::spawn(async {
            let mut interval = tokio::time::interval(std::time::Duration::from_secs(15));
            loop {
                interval.tick().await;
                let now = chrono::Utc::now();
                if chat_with_fundamentals::brief::slot(now).is_some() {
                    let _ = tokio::task::spawn_blocking(move || {
                        chat_with_fundamentals::brief::save(now)
                    })
                    .await;
                }
            }
        });
        println!(
            "Chat with Fundamentals  •  Private session\n{url}\nPress Ctrl+C to quit. Keep this address private."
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
    }
    axum::serve(listener, app)
        .with_graceful_shutdown(async move {
            tokio::select! {
                _ = tokio::signal::ctrl_c() => (),
                _ = quit.notified() => (),
            }
        })
        .await?;
    Ok(())
}
