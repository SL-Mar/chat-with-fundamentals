// A caller such as head may close a pipeline before all rows have been read.
macro_rules! output_line {
    ($($arg:tt)*) => { crate::output(format_args!($($arg)*))? };
}
mod book;
mod chart;
mod chat;
mod ideas;
mod ledger;
mod market;
mod mcp;
mod research;
mod sim;
mod swing;

use anyhow::{Context, Result, bail, ensure};
use chrono::{SecondsFormat, Utc};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::io::{self, IsTerminal, Read, Write};
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};

fn output(line: std::fmt::Arguments<'_>) -> Result<()> {
    match writeln!(io::stdout().lock(), "{line}") {
        Err(e) if e.kind() == io::ErrorKind::BrokenPipe => Ok(()),
        result => Ok(result?),
    }
}
fn now() -> String {
    Utc::now().to_rfc3339_opts(SecondsFormat::Secs, true)
}
fn label(s: &str) -> Result<()> {
    ensure!(
        !s.is_empty()
            && s.len() <= 160
            && s.bytes()
                .all(|c| c.is_ascii_alphanumeric() || b" _-.~/:@".contains(&c)),
        "invalid label"
    );
    Ok(())
}
fn log(db: &Connection, s: &str, event: &str, detail: &str) -> Result<()> {
    db.execute(
        "INSERT INTO events(at,session,action,detail) VALUES(?,?,?,?)",
        params![now(), s, event, detail],
    )?;
    Ok(())
}
fn open_db(path: &str, demo: bool) -> Result<Connection> {
    let db = Connection::open(path)?;
    db.busy_timeout(std::time::Duration::from_secs(3))?;
    db.execute_batch("PRAGMA journal_mode=WAL;
      CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,at TEXT,session TEXT,action TEXT,detail TEXT);
      CREATE TABLE IF NOT EXISTS series(symbol TEXT PRIMARY KEY, currency TEXT, source TEXT, bars TEXT, imported TEXT);
      CREATE TABLE IF NOT EXISTS artifacts(id INTEGER PRIMARY KEY,at TEXT,session TEXT,symbol TEXT,period INTEGER,
          asof TEXT,fragment TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS mode(id INTEGER PRIMARY KEY CHECK(id=1),demo INTEGER NOT NULL);")?;
    db.execute("INSERT OR IGNORE INTO mode VALUES(1,?)", [demo])?;
    let actual: bool = db.query_row("SELECT demo FROM mode", [], |row| row.get(0))?;
    ensure!(actual == demo, "Demo and real records must be separate");
    ledger::init(&db)?;
    market::init(&db)?;
    book::init(&db)?;
    Ok(db)
}

fn state(db: &Connection, s: &str, demo: bool) -> Result<Value> {
    let mut symbols = db.prepare("SELECT symbol FROM series ORDER BY symbol")?;
    let syms = symbols
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut arts = db.prepare(
        "SELECT id,at,symbol,period,asof FROM artifacts WHERE session=? ORDER BY id DESC LIMIT 100",
    )?;
    let artifacts=arts.query_map([s],|r|Ok(json!({"id":r.get::<_,i64>(0)?,"time":r.get::<_,String>(1)?,
                 "symbol":r.get::<_,String>(2)?,"period":r.get::<_,i64>(3)?,"asof":r.get::<_,String>(4)?})))?
                 .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut logs = db.prepare(
        "SELECT at,action,detail FROM events WHERE session=? ORDER BY id DESC LIMIT 100",
    )?;
    let events = logs
        .query_map([s], |r| {
            Ok(
                json!({"time":r.get::<_,String>(0)?,"event":r.get::<_,String>(1)?,
          "detail":r.get::<_,String>(2)?}),
            )
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    Ok(
        json!({"demo":demo,"session":s,"symbols":syms,"artifacts":artifacts,"events":events,"cost":ledger::report(db,s)?}),
    )
}

fn fragment(db: &Connection, s: &str, id: i64, actor: &str) -> Result<String> {
    let body = db.query_row(
        "SELECT fragment FROM artifacts WHERE id=? AND session=?",
        params![id, s],
        |row| row.get::<_, String>(0),
    )?;
    log(db, s, "opened", &format!("#{id} via {actor}"))?;
    Ok(body)
}
fn export(path: &Path, body: &str) -> Result<()> {
    // Do not replace existing work or follow an existing destination symlink.
    use std::os::unix::fs::OpenOptionsExt;
    let mut out = std::fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(path)?;
    out.write_all(body.as_bytes())?;
    output_line!("{}", std::fs::canonicalize(path)?.display());
    Ok(())
}
fn read_json(path: &str) -> Result<Value> {
    let mut bytes = Vec::new();
    if path == "-" {
        io::stdin().take(8_000_001).read_to_end(&mut bytes)?;
    } else {
        std::fs::File::open(path)?
            .take(8_000_001)
            .read_to_end(&mut bytes)?;
    }
    ensure!(bytes.len() <= 8_000_000, "file exceeds 8 MB");
    Ok(serde_json::from_slice(&bytes)?)
}
const HELP: &str = "CWF  /  Stock research
  chat                              Conversational terminal (default)
  pulse [SYMBOL]                    Market breadth, news and ticker sentiment
  tv SYMBOL [INTERVAL]              Terminal candles and an offline TradingView chart
  openalex TOPIC                    Search public research papers
  console                           Classic command prompt
  sync                              Refresh from the local EODHD snapshot
  scan [all|uptrend|pullback|breakout]  Screen daily bars
  inspect SYMBOL                    View technicals, company data and calendar
  watch SYMBOL    unwatch SYMBOL    Manage watchlist
  brief SYMBOL                      Save dated research
  test SYMBOL pullback|breakout     Test next-open entries over daily history
  ask SYMBOL QUESTION               Ask local Qwen to challenge a setup
  watchlist                         Saved daily alerts
  size SYMBOL ENTRY STOP TARGET [FX]  Whole shares and risk, FX in EUR per USD
  book                              Positions, trade plans, risk and outcomes
  export-book FILE                  New private JSON copy of this session's book
  reports     report ID             List or retrieve stored reports
  action                            Read one research or journal action as JSON
  symbols                           List available series
  import SYMBOL CURRENCY FILE       Load local EODHD daily JSON
  chart SYMBOL [21|63|126]          Save an interactive chart in SQLite
  list                              Show recent saved charts
  open ID [FILE]                    Export a chart to a new offline HTML file
  note TEXT                         Append a research note
  log                               Last 100 session events
  cost                              OpenRouter totals and receipt trace
  begin TASK MODEL                  Register a request before dispatch
  receipt ID FILE                   Process response JSON or one decoded stream chunk
  stream ID                         Read Chat Completions SSE receipts from stdin
  reconcile ID FILE                 Verify or complete from a generation lookup
  mcp                               Chart tool over local standard input and output
  mcp-research                      Include price, scan and backtest tools
  help   quit                       Commands or exit
Options before command: --demo, --session NAME. Use - for JSON on stdin.";

fn command(db: &mut Connection, root: &Path, s: &str, demo: bool, args: &[&str]) -> Result<()> {
    if swing::cli(db, s, demo, args)? {
        return Ok(());
    }
    match args {
        ["help"] | ["--help"] => output_line!("{HELP}"),
        // Keep the chart runtime in the binary, outside the terminal client's argv.
        ["tv-template"] => output_line!("{}", include_str!("../ui/tradingview.html")
            .replace("<!--OT_ICON-->", include_str!("../ui/icon.svg"))
            .replace("/*TV_LIBRARY*/", include_str!("../ui/vendor/lightweight-charts/lightweight-charts.standalone.production.js"))
            .replace("<!--TV_NOTICE-->", include_str!("../ui/vendor/lightweight-charts/NOTICE"))
            .replace("<!--TV_LICENSE-->", include_str!("../ui/vendor/lightweight-charts/LICENSE"))),
        ["terminal-review"] => output_line!("{}", research::terminal_review(db,s,demo,&read_json("-")?)?),
        ["snapshot"] => output_line!("{}", swing::snapshot(db,s,demo)?),
        ["symbols"] => output_line!("{}", state(db, s, demo)?["symbols"]),
        ["update-daily", symbol, currency, path] => {
            ensure!(!demo, "Cannot mix downloaded prices into simulation");
            chart::import_series(db, s, symbol, currency, read_json(path)?, true)?;
        }
        ["import", symbol, currency, path] => {
            ensure!(!demo, "Cannot mix imported prices into simulation");
            chart::import(db, s, symbol, currency, read_json(path)?)?;
        }
        ["chart", symbol, ..] if args.len() <= 3 => {
            let period = args.get(2).unwrap_or(&"63").parse()?;
            let id = chart::save(db, s, demo, symbol, period, "CLI")?;
            output_line!("Chart #{id}  {symbol}  |  saved locally  |  model cost $0.00");
        }
        ["open", id, ..] | ["fragment", id, ..] if args.len() <= 3 => {
            let id = id.parse()?;
            let html = fragment(db, s, id, "CLI")?;
            let path = args.get(2).map(PathBuf::from).unwrap_or_else(|| {
                root.join(format!("chart-{id}-{}.html", Utc::now().timestamp_millis()))
            });
            if args[0] == "open" {
                export(&path, &chart::document(&html))?
            } else {
                ensure!(demo, "preview fragments are demo only");
                export(&path, &html)?
            }
        }
        ["list"] => {
            for item in state(db, s, demo)?["artifacts"].as_array().unwrap() {
                output_line!(
                    "#{}  {}  {:12}  {} sessions  through {}",
                    item["id"],
                    item["time"].as_str().unwrap(),
                    item["symbol"].as_str().unwrap(),
                    item["period"],
                    item["asof"].as_str().unwrap()
                )
            }
        }
        ["log"] => {
            for e in state(db, s, demo)?["events"]
                .as_array()
                .unwrap()
                .iter()
                .rev()
            {
                output_line!(
                    "{}  {:10} {}",
                    e["time"].as_str().unwrap(),
                    e["event"].as_str().unwrap(),
                    e["detail"].as_str().unwrap()
                )
            }
        }
        ["note", rest @ ..] if !rest.is_empty() => {
            note(db, s, &rest.join(" "))?;
        }
        ["cost"] => {
            let mut bill = ledger::report(db, s)?;
            bill["simulation"] = json!(demo);
            output_line!("{}", serde_json::to_string_pretty(&bill)?)
        }
        ["export-book", path] => export(
            Path::new(path),
            &serde_json::to_string_pretty(&book::state(db, s)?)?,
        )?,
        ["mcp"] | ["mcp-research"] => mcp::run(
            db,
            s,
            demo,
            args[0] == "mcp-research",
            io::stdin().lock(),
            io::stdout().lock(),
        )?,
        ["begin", task, model] => output_line!("{}", ledger::begin(db, s, task, model)?),
        ["stream", id] => {
            ledger::stream(db, id.parse()?, io::stdin().lock())?;
            summary(db, s, demo)?;
        }
        ["receipt", id, path] | ["reconcile", id, path] => {
            ledger::receive(db, id.parse()?, &read_json(path)?, args[0] == "reconcile")?;
            summary(db, s, demo)?;
        }
        _ => bail!("Unknown command or arguments. See help."),
    }
    Ok(())
}
fn note(db: &Connection, s: &str, text: &str) -> Result<()> {
    ensure!(
        !text.trim().is_empty() && text.len() <= 1000 && !text.chars().any(|c| c.is_control()),
        "invalid note"
    );
    log(db, s, "note", text)
}
fn summary(db: &Connection, s: &str, demo: bool) -> Result<()> {
    let cost = ledger::report(db, s)?;
    output_line!(
        "{}{}  |  session ${}  today ${}  month ${} UTC  |  {} pending",
        if demo {
            "SIMULATED  /  "
        } else {
            "OpenRouter  /  "
        },
        s,
        cost["run"].as_str().unwrap(),
        cost["day"].as_str().unwrap(),
        cost["month"].as_str().unwrap(),
        cost["pending"]
    );
    Ok(())
}
fn conversation(path: &Path, s: &str, demo: bool) -> Result<std::process::Command> {
    // Each bundled module has its own argument to stay under Linux's per-string limit.
    // Only the built-in sources are compiled. Prompts are always separate data.
    let mut cmd = std::process::Command::new("/usr/bin/python3");
    cmd.args(["-I","-B","-c",
        "import sys\nfor filename in ('sources','display','candles','computer','markets','sessions','digest','risk_feed','universe','trends','artifacts','web','terminal'):\n    exec(compile(sys.argv.pop(1), filename+'.py', 'exec'))",
        include_str!("../support/sources.py"),
        include_str!("../support/display.py"),
        include_str!("../support/candles.py"),
        include_str!("../support/computer.py"),
        include_str!("../support/markets.py"),
        include_str!("../engines/paper_fund/sessions.py"),
        include_str!("../support/digest.py"),
        include_str!("../support/risk_feed.py"),
        include_str!("../support/universe.py"),
        include_str!("../support/trends.py"),
        include_str!("../support/artifacts.py"),
        include_str!("../support/web.py"),
        include_str!("../support/terminal.py")])
        .arg(std::env::current_exe()?).arg(path).arg(s).arg(if demo {"demo"} else {"research"});
    if let Some(base) = path.parent().and_then(Path::parent) {
        cmd.env("SLMAR_QUANT_HOME", base);
    }
    if demo {
        cmd.env(
            "SLMAR_QUANT_SAMPLE_DIGEST",
            include_str!("../ui/demo-digest.json"),
        );
    }
    Ok(cmd)
}

pub fn cli(args: Vec<String>) -> Result<()> {
    let parts: Vec<_> = args.iter().map(String::as_str).collect();
    let mut parts = &parts[..];
    let mut demo = false;
    let mut s = "desk";
    loop {
        match parts {
            ["--demo", rest @ ..] => {
                demo = true;
                parts = rest;
            }
            ["--session", name, rest @ ..] => {
                label(name)?;
                s = name;
                parts = rest;
            }
            ["--help", ..] => {
                output_line!("{HELP}");
                return Ok(());
            }
            _ => break,
        }
    }
    let mut root = match std::env::var_os("SLMAR_QUANT_HOME") {
        Some(p) => PathBuf::from(p),
        None => PathBuf::from(std::env::var_os("HOME").context("HOME missing")?)
            .join(".local/share/slmar-quant"),
    };
    root.push(if demo { "demo" } else { "research" });
    std::fs::DirBuilder::new()
        .recursive(true)
        .mode(0o700)
        .create(&root)?;
    let path = root.join("desk.sqlite");
    // Make newly created databases private even with a permissive shell umask.
    use std::os::unix::fs::OpenOptionsExt;
    if !path.try_exists()? {
        match std::fs::OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&path)
        {
            Ok(_) => (),
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
            Err(e) => return Err(e.into()),
        }
    }
    ensure!(
        path.symlink_metadata()?.is_file(),
        "Use a regular research database"
    );
    let mut db = open_db(path.to_str().context("invalid data path")?, demo)?;
    if demo {
        chart::seed(&mut db)?;
    }
    if parts.is_empty()
        || matches!(
            parts.first(),
            Some(&"chat") | Some(&"pulse") | Some(&"openalex") | Some(&"tv") | Some(&"tradingview")
        )
    {
        let prompt = if parts.first() == Some(&"chat") {
            &parts[1..]
        } else {
            parts
        };
        drop(db);
        // Keep the entire conversation on the caller's terminal, including Ctrl-C and readline.
        use std::os::unix::process::CommandExt;
        let err = conversation(&path, s, demo)?.args(prompt).exec();
        return Err(err.into());
    }
    if parts != ["console"] {
        return command(&mut db, &root, s, demo, parts);
    }
    output_line!("\n{HELP}\n");
    loop {
        summary(&db, s, demo)?;
        if io::stdin().is_terminal() {
            print!("cwf › ");
            io::stdout().flush()?
        }
        let mut line = String::new();
        if io::stdin().read_line(&mut line)? == 0 {
            break;
        }
        let words: Vec<_> = line.split_whitespace().collect();
        if words.is_empty() {
            continue;
        }
        if matches!(words[0], "quit" | "exit") {
            break;
        }
        if let Err(e) = command(&mut db, &root, s, demo, &words) {
            eprintln!("Error: {e}")
        }
    }
    Ok(())
}

/// Only the authenticated CWF server owns a worker. No separate HTTP service.
#[derive(Default)]
pub struct Worker(std::sync::Mutex<Option<chat::Chat>>);

impl Worker {
    pub fn request(&self, path: &str, data: Value) -> Result<Value> {
        ensure!(
            data.is_object() && data["op"].is_string(),
            "Invalid request"
        );
        chat::request(&self.0, path, "desk", false, data)
    }
}

pub fn portfolio(db: &Connection) -> Result<Value> {
    book::state(db, "desk")
}
