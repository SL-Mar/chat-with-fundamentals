# Chat with Fundamentals 3.0

**Which stocks made the list, what changed since yesterday, and why?**

Chat with Fundamentals is an open-source Rust app for swing traders. Describe a View in plain English, inspect the rules behind every rank and reopen it at the next close. Calculations run locally. An optional local Ollama model can build a layout, summarize both markets and choose from a list of eligible stocks.

**[Try the interactive demo](docs/try-cwf.html)** · Use **Download raw file** on GitHub and open `try-cwf.html` in your browser. The demo works offline with 16 fictional companies. No installation, account or API key needed.

[![Interactive swing screen with five ranked companies, a chart for the selected stock, volume and the change in rank since the preceding close](docs/preview.png)](docs/try-cwf.html)

Switch from **21 sessions** to **5 sessions**. See which names entered the list. Open **Why this rank?** and select `LIRIO.US` to see why a large move failed the liquidity checks.

## Try it in five minutes

For the full local app, build with Rust 1.89 or newer and a C compiler for the bundled SQLite. Linux is the tested platform.

```sh
git clone https://github.com/SL-Mar/chat-with-fundamentals.git
cd chat-with-fundamentals
cargo build --release --locked
./target/release/chat-with-fundamentals --desktop
```

Keep this process running. The app opens a private session on this computer. The default address is `127.0.0.1:8766`. With `--desktop`, CWF chooses another local port if needed. Use the complete link printed by the program and keep it private. Ctrl+C stops the process.

### Rank your stocks

Choose **Rank my stocks** or type this into Chat.

> Rank AAPL.US, MSFT.US, NVDA.US, AMZN.US, META.US, GOOGL.US for longs over 21 sessions

1. Save a list of up to 30 symbols from one market. Use `.US` for US stocks or `.PA` for Paris. The command above works without a model and saves the View directly. You can also ask for shorts or use five sessions.
2. Select **Load missing** to review daily prices. Six missing symbols cost an estimated six API credits. CWF asks before requesting data from EODHD APIs. Your personal key can be read locally or supplied for that request.
3. Open **Why these?** to see a stock’s actual values alongside the cutoffs. **Changes** compares the current selection with the preceding close. The View opens from saved data. You choose when to update it.

**Ad · [Compare EODHD APIs plans](https://eodhd.com/pricing?via=slmar)**

I may earn a commission on eligible subscriptions. The offline demo and practice workspace are free. Check plan coverage before subscribing.

To try a single symbol online, open **More tools → Getting started → Try public AAPL.US** for the [EODHD APIs public demo](https://eodhd.com/financial-apis/quick-start-with-our-financial-data-apis). To reuse imports from the separate **Data** dialog in your Views, select **Keep a copy in the shared View library** before confirming.

### Explore the full workspace with fictional data

![Swing Hunter with daily candles, return, price, financial ratios and dated headlines](docs/swing-watch.png)

*All screenshots show generated examples.* After building CWF, run the following command using Python 3.11 or later. This launches a separate practice workspace with two market archives.

```sh
python3 examples/try_cwf.py
```

1. Select **Find five swing candidates**. Each row combines daily candles, momentum, the closing price, available financial ratios and a dated headline.
2. Select **Why these?** and enter a symbol. Compare its actual price, turnover, volume and return with the cutoffs. The same panel explains exclusions.
3. Right-click the canvas or select **+ Block**. Choose **Candlestick**, leave the ticker blank and choose **Weekly**. Select a different row to update the linked chart.
4. Drag a grip to reorder blocks. The grip menu also offers move up, move down, edit, duplicate and half width.
5. Open a stock, switch to **Simulation** and try three sessions. Choose **What would invalidate this trend over the next five sessions?** for a rules-based answer with its source.

The practice folder is temporary. Its records disappear when you stop the process. It uses fictional companies, a separate local database and no personal EODHD key. The template and manual editor work without Ollama.

### Configure the local key once

On Linux, CWF reads the personal token from `~/.config/cwf/eodhd.key`. The file must have no group or other permissions. Symlinks are refused. To set up a new file without putting the value in your command history, use Bash.

```bash
install -d -m 700 "$HOME/.config/cwf"
(
  set -o noclobber
  umask 077
  read -rsp 'EODHD token (hidden) ' cwf_token
  printf '\n'
  printf '%s\n' "$cwf_token" > "$HOME/.config/cwf/eodhd.key"
)
```

Restart CWF. **EODHD APIs connected** means it found a usable local file. It does not check your subscription until you request data. The local token stays out of the browser and the model. For an isolated workspace with `CWF_HOME` set, CWF looks for `eodhd.key` in that folder. When the file is absent, the import dialog can take a temporary key.

| Explicit request | Estimated API credits |
| --- | ---: |
| Daily [prices](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes) | 1 per symbol |
| [Financials](https://eodhd.com/financial-apis/stock-etfs-fundamental-data-feeds) or ETF holdings | 10 per symbol |
| [Headlines](https://eodhd.com/financial-apis/stock-market-financial-news-api) or sector search | 5 per request |
| [SPY five-minute history](https://eodhd.com/financial-apis/intraday-historical-data-api) | 5 per request |

Check [current limits](https://eodhd.com/financial-apis/api-limits) and your data rights. Opening a View reads local data. Updating a paid source requires confirmation. Missing news means there is no cached coverage for that symbol. It says nothing about whether an event occurred. A date accompanies each available headline.

### Enable local AI

Start Ollama at `127.0.0.1:11434` with an installed local model. We tested `qwen3:8b`. Open **Settings** to refresh the model list. CWF checks for local weights and rejects models advertised as remote. For additional configuration see [Ollama local mode](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features). Use `CWF_NO_MODEL=1` for the rules-only path or `CWF_CPU_ONLY=1` to request CPU inference.

Ask in Chat or select **+ New View**. Try these requests with the corresponding data sources connected.

- “Show me the five strongest US momentum stocks for a swing trade, with candles, financials and news.”
- “Monitor EUR/USD, GBP/USD and the US and French bond yields.”
- “Create a weekly SPY chart and attach an AI critique.”

Simple momentum requests, linked daily, weekly or monthly charts and named FX pairs with yields work directly, even when the model is busy. For custom Views the same local model handles two roles. It clarifies your intent, then generates a structured View. Rust accepts only known blocks, bounded settings and valid symbol formats. Inspect the saved program under **•••**. Generated instructions cannot run arbitrary code, change the ranking engine, place orders or spend credits. Inspect the result after each edit. **Undo** restores the preceding layout during that session.

**Attach AI** adds a short appraisal of the source block. For a chart, CWF also compares two consecutive five-bar moves and checks the latest close against the preceding ten closes. That calculation stays visible even if the AI is unavailable. AI text can be wrong. Check it against the numbers and dates. The daily narrative uses aggregate market signals. Company questions use selected price and financial records, up to three companies and two recent model exchanges. Journal entries and private note text are excluded.

## Start with the latest close

1. **Check Database** in the sidebar or the phone header. Its date is the previous expected trading session when both archives are current. Amber text identifies issues with archive dates, ETF prices or benchmark news. Open it for the actual and expected dates, usable stock counts and the selected stock. Saved Views also flag loaded stocks with missing or outdated closes. Check the last import date separately from the price or publication date.
2. **Press ↻** beside Database to reread the local market archives, update the active chart and recheck alerts. CWF also checks the status every five minutes while visible and when you return to the window. If an archive remains stale, its importer must finish first. The stock scanner reads the full archive. Downloading an ETF updates that instrument only.
3. **Choose Market briefing** and switch between France, the US, Longs and Shorts. Select a row to change charts. Select its rank for evidence, or its ticker for the company and Chat. The date and usable stock count tell you which session and universe you are viewing.
4. **Open Scanner** for the full selection. Use the arrow keys to browse and Enter to open a company. Inspect exclusions or try “Pick three US longs within 3% of their 20-day closing high, favor strong 21-day momentum.” Check the interpreted filters, candidate table and highlighted fields before using a result.
5. **Use the chart** to review daily OHLC, volume, moving averages and recent news. Hover over a line to highlight its tests. Click it for the dates or use **S/R** to inspect every level and change the strength filter. Solid lines mark major levels, dashed lines intermediate and dotted lines minor. Numbers such as S1 and R2 indicate proximity to the last close. **Show every line** reveals levels hidden to prevent overlaps at the current zoom. Round news markers open the dated sources and close changes. A matching date alone does not establish a catalyst.
6. **Set a price alert** with **Track** and a click or tap on the chart. On desktop you can also right-click a price and confirm the level. Drag its label to move it. Use × to remove it. Alerts compare future saved daily closes with the fixed threshold. An intraday crossing can pass without an alert. The desktop app checks every minute while running and the optional briefing task checks at its scheduled time.

The **Database status** panel shows the estimated EODHD cost for each instrument. With a configured local key you can enable **Allow one-click EODHD updates** in that window. In this mode **Load now** immediately confirms a single request for the symbol on that row. It resets on reload. The ordinary refresh arrow never requests EODHD data. A successful news check can return zero recent stories. CWF preserves previously saved headlines with their original dates.

### Read price and volume together

- **Vol** shows the shares reported for each candle. Green and red follow candle direction. They cannot identify who initiated a trade.
- **≈ Profile** groups the visible volume by price on the left. Zoom or pan to change the sample. Hover a band for its price range, estimated volume and share of the total. Gold marks the busiest band, the point of control (POC). CWF distributes each bar’s volume uniformly from low to high. A flat bar goes into one band. The actual trades inside a historical bar are unknown.
- **AVWAP** draws an anchored volume-weighted average price in purple. It starts at the first of the last 21 bars, or the earliest available bar for shorter histories. Select the target beside it, then click a breakout, earnings day or swing low to change the start. CWF remembers your anchor for that symbol and interval until reload. Zooming preserves the anchor.
- **VWAP** on historical intraday SPY charts starts over at the first available bar of each New York date. It includes any extended hours present. Both historical lines use the [bar average of high, low and close](https://www.tradingview.com/support/solutions/43000652199-vwap-auto-anchored/), weighted by bar volume. A different interval can change the estimate. Missing inputs can disable a study.

### Follow one stock live

Choose the source under **Live** before you connect. Both modes use one EODHD WebSocket for the whole workspace.

- **Trades** is the default. Each execution updates the candle, traded volume and VWAP.
- **Midpoint** draws each one-minute candle from the average of the best bid and ask on the connected venue. The candle can move between executions. Bid and ask lines show the spread. The strip gives the price and displayed size on each side. **Quotes** counts updates during that minute. A change in size alone leaves the candle at the same price.

Midpoint prices are indicative. They can differ from your broker’s quotes or a price you can execute. A valid two-sided quote is needed. Bid and ask lines disappear for quotes older than a minute. History, studies, volume, alerts and the original chart stay separate. Use **Stop live → Live** to change source.

Open **AAPL.US → Live → Free demo stream** outside practice mode to test the connection. For your own subscription, choose **Live → Start live** on a US or Paris stock. For subscriber streams, the Rust app sends your local key directly to EODHD over a secure WebSocket. The browser only receives the resulting figures and connection status. Check [EODHD streaming access and symbol coverage](https://eodhd.com/financial-apis/new-real-time-data-api-websockets) for your plan.

**Read Ping and price age separately.** Ping is the round trip from CWF to EODHD. A quick reply confirms the connection. The age beside the price is measured from the trade or quote timestamp. The [European feed](https://eodhd.com/financial-apis/new-real-time-data-api-websockets) covers the BXE, CXE and DXE books at Cboe Europe. A trade on Euronext Paris can be missing from this feed. The US feed covers Cboe EDGX. Neither provides every execution across the market.

CWF checks the socket every ten seconds. If eight seconds pass without a matching reply or a valid market update during the check, CWF drops the socket and retries on the same streaming slot. It retries twice, after two and four seconds. A connection lasting 90 seconds restores both retries. A quiet symbol stays connected while replies keep arriving. If prices keep coming but a reply is missing, **Ping unconfirmed** replaces the old round-trip time. No extra history request is needed for these checks.

**Check the timestamp.** An open socket can receive a price from an earlier minute on connection. CWF shows it as a reference and tells you how old it was on arrival. It stays out of current candles, volume and VWAP. The age keeps ticking while the feed is quiet. Multiple older updates can indicate delayed delivery. A single old price alone cannot establish a fixed delay. On a quiet feed, **Switch to midpoint** replaces the trade subscription with quotes for the same symbol. **Switch to trades** goes back. These actions restart the live chart on one socket.

**Live opens on 1m.** The current minute has its own price scale. Trades mode includes volume bars. The ring marks the last observed price. It pulses on fresh trades or changes to the midpoint. **Forming** counts down to the next minute. Use **Daily** or the original interval to check the wider move, then **1m** to return. Changing the chart interval keeps the selected stream connected. Times on the minute chart are local.

In Trades mode, select **Include up to 120 recent 1-minute bars** before connecting for context. This makes one extra [EODHD history request](https://eodhd.com/financial-apis/new-real-time-data-api-websockets) if your plan allows it. You can also choose **Load recent bars** on the connected chart without restarting Live. Closed historical bars remain available while you wait for a new trade. The free trade demo includes this request. History stays in memory and contributes nothing to the live trade count, volume or VWAP. Minutes with no reported trades stay blank and gaps over 30 minutes are compressed. If the history request fails, live trades can still draw the chart.

In Trades mode, the first execution starts a **partial candle**. A blue ring marks the price while the high and low are equal. The candle can stay flat when trading is sparse. Check the trade count and time in the live strip. Every received trade updates the candle and its volume, including executions between screen updates. Today’s values cover the observed portion of the session. Weekly and monthly candles also include prior saved days in the same period.

The trade strip shows the latest execution, share count, local time, observed volume and VWAP. CWF divides the sum of each execution price times its share count by the total shares received. Coverage is limited to Cboe EDGX for US names and Cboe Europe for covered Paris names. Other venues and trades before the connection are missing. Reconnecting or changing the trading date restarts both totals. After a minute without a fresh trade, the price line disappears.

Choose **Stop live** or leave the chart to disconnect and restore the saved bars. CWF permits one upstream WebSocket per local workspace, including demo streams and separate app windows. Starting another chart in the same window switches the stream. If another window is live, choose **Live → Move live here**. CWF disconnects that stream, restores the old chart and opens the new one. The free demo has its own **Move demo here** button. If the other window runs an older build, use **Stop live** there and **Try again** here. CWF keeps trades in memory. Saved candles, studies, rankings, support and resistance, and closing-price alerts use the saved history.

### AI and rules

**Settings** saves your model choice and the automatic briefing option on this computer. Choose **Rules only** to keep model inference off. With automatic briefings enabled, opening Chat or Market briefing asks the local model for a market summary and separate daily ideas. The rules remain visible while it works. Selecting a stock keeps the chart in place when the model finishes.

For each market CWF starts from the eligible 21-session ranking, checks that one share fits, and takes up to nine names per side with at most two per known sector. The model reviews the supplied rows and can return up to five per side. Rust checks identifiers, side, sector count and cited metric names. **How AI chose these stocks** opens the pool and highlights the cited metrics. The ordering is a model judgment. The **Momentum rules** or **Paper shortlist** tab shows the separate original selection. Neither the saved briefing nor its recorded outcomes are rewritten by AI.

Try “Compare the evolution of the two main indexes FR and US with a common reference YTD” from Chat or a stock. CWF plots CAC.PA and SPY.US as explicitly labelled ETF proxies. Both start at 100 on the last common close before January. Only shared dates are included. Prices stay in their listing currencies without dividend or currency adjustments. The [View SDK](docs/VIEW-SDK.md) describes the supported operations and validation.

## Build a View

Use the trash icon next to a saved View to remove it. When names match, the sidebar and confirmation show a unique number for each View. This removes its layout and notes from the shared library on desktop and phone. The journal and data stay in place. Drag the handle to reorder blocks and the bottom corner to resize them. The block menu also provides size presets. Delete a block with its trash icon and use **Undo** to restore it. The editor supports 16 block types, up to 12 blocks per model-generated layout and 24 per saved View. New data sources and calculations require an implementation in the app.

| Block | What you can do |
| --- | --- |
| Long momentum, Short momentum | Choose your own list or a market archive, France or the US, 1 to 10 results, and a 5 or 21 session lookback. Audit every inclusion and exclusion. |
| Watchlist | Compare a fixed list with the same candles, ratios and news. |
| Candlestick | Pan and zoom daily, weekly or monthly charts. Saved SPY data also supports 5, 15, 30 and 60 minute bars in UTC. The final calendar period may be incomplete. |
| Fundamentals, News | Inspect ratios and dated sources. Load statements or update headlines when needed. |
| Monte Carlo, Risk sizing | Compare scenarios, then size a plan using your own risk budget and exposure ceiling. |
| Pairs | Inspect the historical hedge spread or ratio, fitted mean, two standard deviation bands, crossings, z-score and correlation. The latest close is held out of the fit. This does not test cointegration. |
| Relative performance | Compare two histories on a common base of 100 over YTD, 21, 63, 126 or 252 shared sessions. |
| Foreign exchange, Macro | Compare [ECB reference rates](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html), French and US yields and the US 10Y minus 3M spread. ECB cross rates use EUR and are indicative. OHLC candles require a separate price history. |
| Market briefing, Sector heatmap | Compare both markets or drill into equal-weight sector returns and their constituents. |
| SPY hourly study | Replay historical one-hour windows against three simple baselines. |
| Note | Write down a thesis or an exit condition. |

![Fictional stock with local TradingView candles, price levels and a linked question panel](docs/stock-analysis.png)

The chart uses [TradingView Lightweight Charts™](https://www.tradingview.com/lightweight-charts/) bundled locally. It falls back to closes when genuine OHLC data is unavailable.

## Where the rankings come from

The scheduled rules briefing shows five longs and five shorts per market when enough stocks qualify. A momentum View saves its market, universe and lookback. An optional same-date paper shortlist can supply membership and display order for the scheduled briefing. CWF labels that source and shows its rank separately. Earlier portfolio exclusions are not inferred.

**Personal lists** use only the symbols you selected and the daily prices saved in your View library. No monthly archive or benchmark is required. CWF matches 22 sessions to the latest available completed trading date in the list. A stale or incomplete member stays out with a reason. Returns use adjusted closes, turnover uses raw closes, and sector limits apply only to known sectors. Importing financials can supply missing sector tags. Check the coverage and date before using the results.

**Changes** reruns the same rules as of the preceding close using the history available now. It compares ranks, entries and exits. A personal list requires 23 matching sessions for every name and uses today's list and sector tags for both dates. A market View uses each date's monthly membership. This comparison can differ from a saved historical bulletin after data revisions.

**Market archives** use the following rules. Personal lists share the liquidity, direction and sizing rules below.

1. Read up to 1,500 members of the current monthly universe, excluding the benchmark. Require 22 matching sessions, positive closes and volumes, and no flagged rows or splits. Reinvest cash dividends for ranking.
2. Require a close of at least 5 in listing currency, median 20-day volume of at least 50,000 shares, median 20-day turnover of at least 5 million and latest turnover of at least 1 million. Reject moves above 40% in the ranking window and absolute momentum of 0.005% or less.
3. Rank positive returns highest first. Rank negative returns lowest first, giving priority to stocks also down over five sessions. Break ties by ticker. Limit each known sector to two names per side.
4. Paper sizing must allow at least one share. Cap at 0.1% of the smaller of mean 20-day volume and latest volume, and at the smaller of 3% per name or 15% divided by the requested count from a 100,000-unit paper allocation.
5. Check the setup separately. The close, 20-day and 50-day averages must align and the 20-day average must slope in the same direction over five sessions. A long trigger uses the latest high and invalidation the three-session low. A short reverses the rule. A raw daily move of 15% or more in the 50-session check puts levels on hold. Tracked plans retain their own rules.

The broader score uses one-day and five-day benchmark direction, the fraction advancing and the fraction above the 20-day average. Each contributes +25, 0 or −25, with half the universe as the breadth threshold. A score of +50 or more is bullish. At −50 or less it is bearish. Coverage below 90% or a missing benchmark leaves the score unavailable.

The Rust [market reader](src/brief.rs), [ranking](src/screen.rs), [support and resistance](src/technical.rs) and [trade plan](src/invalidation.rs) show the calculations. The separate **Paper backtest** uses your imported series and editable filters. It requires the benchmark and a 126-session pre-month history.

## Full-market setup and schedule

For your own data, a key allows individual imports. Full-market rankings, breadth and yields require separately maintained local SQLite archives. The [example generator](examples/try_cwf.py) shows the required tables. Place `markets.json` in `~/.local/share/cwf/` with paths to your archives.

```json
{
  "fr": "~/market-data/fr/lake.sqlite",
  "us": "~/market-data/us/lake.sqlite"
}
```

The archives open read-only. Keep ingestion separate. Optional `boards` points to an existing paper selection folder. `CWF_MARKETS` overrides the configuration file and `CWF_HOME` overrides the private working directory. A compatible private `research.json` can reference an existing local research journal. See [workspace](src/workspace.rs). Keep these files outside the checkout.

| Paris time | Saved snapshot |
| --- | --- |
| 09:30 | France with both sentiment readings |
| 15:30 | US with both sentiment readings |

These are last-close snapshots. Check the displayed trading date, holiday and stale-price warnings. The Paris clock stays fixed through daylight-saving transitions. The built-in [Paris](https://www.euronext.com/en/trading/trading-hours-holidays) and [NYSE](https://www.nyse.com/trade/hours-calendars) closure lists cover 2026 and 2027. Verify the [Fed](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) and [ECB](https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html) schedules after September 2027.

The app checks the clock while running. On Linux, this optional user timer stores the first snapshot during each five-minute slot while the user manager is active. The timer never calls the model or the internet. Opening Chat or the briefing generates commentary from the measured snapshot when Ollama is available.

```sh
install -d ~/.local/bin ~/.config/systemd/user
install -m 755 target/release/chat-with-fundamentals ~/.local/bin/cwf
install -m 644 desktop/cwf-brief.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now cwf-brief.timer
systemctl --user list-timers cwf-brief.timer
```

### Paired Android access

The optional paired-phone service uses an existing private Tailscale Serve route on HTTPS port 8450 forwarding to loopback port 8787. It requires the same owner and the pinned Android device. The regular desktop address is local to the PC. Never expose the backend directly.

On a machine with that route already configured, install the binary as above. Install the helper and user unit with the following commands. For a new pairing, replace the example name with the Android device name. If this machine already has a verified phone pairing at `~/.config/cwf/phone.json`, skip the pairing command.

```sh
install -Dm700 desk/tools/phone_service.py ~/.local/lib/cwf/phone_service.py
install -Dm644 desktop/cwf-phone.service ~/.config/systemd/user/cwf-phone.service
/usr/bin/python3 -I -B ~/.local/lib/cwf/phone_service.py --pair ANDROID_DEVICE_NAME
systemctl --user daemon-reload
systemctl --user enable --now cwf-phone.service
```

Open the private HTTPS address on the paired phone. Reopen or refresh an existing shortcut after upgrading. The phone uses the PC's saved Views and configured journal. The paired device can edit shared records and request data using the PC's connection.

## What improves over time

**Journal → Briefing review** compares the first two names with the whole equal-weight side at two to five later closes. Filter by initial market sentiment. It uses saved snapshots, excludes incomplete paths and shows the sample size. Rules only change through explicit edits.

**Monte Carlo** resamples historical returns in three-session blocks across 10,000 seeded paths. A barrier test checks which closing level was reached first. Scenario frequencies depend on the input sample. They cannot establish future profitability.

**SPY hourly study** fits a ridge model on 60 to 120 earlier sessions. It compares next-hour errors with an unchanged price, the historical mean and continuation. Only complete windows enter the test. The study is historical, has a limited exchange calendar and never feeds the daily ranking.

## Privacy and limitations

- View definitions, private notes and explicitly cached block data are stored on this machine in `views.sqlite`. Briefings and SPY history are under `briefs/` and `studies/`. These are private local files without application-level encryption.
- Imported datasets can optionally persist in the current browser profile. Browser storage is specific to the port. A configured private journal is separate. Clearing browser storage leaves the View library and saved archives intact.
- Use only a trusted personal device. Do not expose the loopback server directly to a network, commit provider data or share a session link.
- CWF does not connect to a broker. Simulations omit costs, borrow availability, gaps at execution and slippage. [A stop price does not guarantee a fill](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-15).

## Verify a build

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --release --locked
python3 -B desk/tests/swing.py target/release/chat-with-fundamentals
python3 -B desk/tests/paired_views.py target/release/chat-with-fundamentals
python3 -B examples/build_preview.py --check
python3 -B desk/tests/first_visit.py target/release/chat-with-fundamentals
```

The offline preview is built from generated prices using the same Rust engine. Regenerate it with `python3 -B examples/build_preview.py` after changing the preview or ranking logic. `--check` verifies the committed files without replacing them.

The browser checks use Playwright and Chromium. It generates fictional prices, ratios and headlines in a temporary workspace. It checks linked blocks, drag and drop, persistence, the audit, layout, charts, simulation and journal on desktop and phone-sized screens.

The application is licensed under [Apache 2.0](LICENSE.md). See [NOTICE](NOTICE) for bundled components. The old web stack in [legacy/v2](legacy/v2/) is retained for reference and is outside the Rust build.
