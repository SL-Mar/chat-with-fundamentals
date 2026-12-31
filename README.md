# Chat with Fundamentals · CWF v3.1

**Start with a market question. Check the rules. Reopen the same chart tomorrow.**

CWF is a local Rust trading station for research. Open an equity, inspect its chart, compare six paper strategies and scan saved US and French prices. Connect TWS or IB Gateway for read-only quotes. CWF does not submit orders.

**The v3.1 source build is experimental.** [Build the station](#build-from-source) or read the [station guide](docs/STATION-V31.md). The published v3.0.1 download opens the classic workspace. The screenshots and demo below show that workspace.

[Download v3.0.1 for Linux](https://github.com/SL-Mar/chat-with-fundamentals/releases/tag/v3.0.1) · [Worked examples](docs/WORKFLOWS.md) · [What’s new in v3.0](docs/RELEASE-3.0.md) · [Universe setup and costs](docs/UNIVERSES.md) · [View SDK](docs/VIEW-SDK.md)

**[Get an EODHD key or compare plans](https://eodhd.com/pricing?via=slmar)** · Affiliate link. I may earn a commission on eligible subscriptions. Check exchange coverage and API costs before subscribing. The practice workspace is free.

![CWF Scanner with daily candles, three grades of price levels, volume and the ranked French list](docs/scanner.png)

*Screenshots use fictional practice data or simulated quotes. No customer accounts or licensed market histories are distributed.*

<details>
<summary>Try the interactive demo without installing CWF</summary>

**[Try the interactive demo](docs/try-cwf.html)** · Use **Download raw file** on GitHub and open `try-cwf.html` in your browser. The demo works offline with 16 fictional companies. No installation, account or API key needed.

[![Interactive swing screen with five ranked companies, a chart for the selected stock, volume and the change in rank since the preceding close](docs/preview.png)](docs/try-cwf.html)

Switch from **21 sessions** to **5 sessions**. See which names entered the list. Open **Why this rank?** and select `LIRIO.US` to see why a large move failed the liquidity checks.

</details>

## Try it in five minutes

### Run the Linux executable

Download the [Linux x86-64 archive](https://github.com/SL-Mar/chat-with-fundamentals/releases/download/v3.0.1/CWF-3.0.1-linux-x86_64.tar.gz) and [checksum](https://github.com/SL-Mar/chat-with-fundamentals/releases/download/v3.0.1/CWF-3.0.1-linux-x86_64.tar.gz.sha256) into one folder. The prebuilt executable needs glibc 2.39 or later, the GCC runtime, a browser and `xdg-open`. Check your version with `getconf GNU_LIBC_VERSION`. The interface and charts are bundled. On older Linux systems, use the source build below. This release has no Windows or macOS installer.

Run these commands in the download folder. The application opens in your browser if verification and extraction succeed.

```sh
sha256sum --check CWF-3.0.1-linux-x86_64.tar.gz.sha256 &&
tar -xzf CWF-3.0.1-linux-x86_64.tar.gz &&
./CWF-3.0.1/CWF
```

1. **Explore without a key.** Choose **Try the offline demo**. Switch between longs and shorts, then open **Why this rank?**. The sample uses fictional data. To disable public quote and headline requests in the surrounding workspace, launch with `CWF_NO_QUOTES=1 ./CWF-3.0.1/CWF`.
2. **Connect your own data.** Choose **Use your own data** or **Settings → Manage keys**. CWF recognizes an existing local EODHD key. Saving a key starts no download. Type `AF.PA` or `AAPL.US` in Chat to review a single daily price import. Keep your keys out of Chat.
3. **Check coverage.** Open **Universes**. The daily count refers to the latest completed session. Check the last saved date separately. **Update** shows the estimated cost. **Confirm download** can spend thousands of credits. For a smaller first test, [rank six stocks](#rank-your-stocks).
4. **Read the market.** Open **Market briefing** for US and French indexes, sectors, commodities, currencies and dated headlines. These public quotes are separate from Scanner history.
5. **Quit or return.** Use **Settings → Quit CWF** to stop the desktop process. Closing a tab leaves it running. Use the same profile to reopen saved Views and Scanner tabs.

![CWF Chat with a French swing question, sample index and futures quotes and cash market status](docs/chat.png)

### Three questions to try

| Ask | Where | What to check |
| --- | --- | --- |
| What are the 5 best candidates for swing trading in FR market tomorrow? | Chat or a company question | FR 600 coverage, then up to five long candidates by 21-session momentum. Open **Why these?** to audit the selection. |
| 3 longs within 3% of their 52W high | Scanner → US 1000 → Build rules | A local rule checks actual daily highs, including exactly 3%, and sorts nearest first. Review each high and date, then **Freeze as tab**. |
| What are the five biggest French caps? | Desktop Chat | Review the Paris listing filter and the EODHD credit estimate before approving the lookup. |

These three prompts work without a language model. The first two use local daily data. The third needs EODHD access for the lookup. See the [illustrated workflows](docs/WORKFLOWS.md) for missing data, price alerts, editable charts, pairs and the difference between a saved answer and a frozen rule.

### Build from source

To compile locally, use Rust 1.89 or newer and a C compiler for the bundled SQLite. Linux is the tested platform.

```sh
git clone --branch main --depth 1 https://github.com/SL-Mar/chat-with-fundamentals.git
cd chat-with-fundamentals
cargo build --release --locked
./target/release/chat-with-fundamentals --station
```

The app opens a private session on this computer. The default address is `127.0.0.1:8766`. CWF tries another local port if needed. Keep the complete link private. **Quit CWF** or Ctrl+C stops the process. Use **Workspace** or start with `--desktop` for Chat, saved Views, the classic scanner and initial data setup. Launching the executable without arguments opens the station.

### Rank your stocks

Choose **Rank my stocks** or type this into Chat.

> Rank AAPL.US, MSFT.US, NVDA.US, AMZN.US, META.US, GOOGL.US for longs over 21 sessions

1. Save a list of up to 30 symbols from one market. Use `.US` for US stocks or `.PA` for Paris. The command above works without a model and saves the View directly. You can also ask for shorts or use five sessions.
2. Select **Load missing** to review daily prices. Six missing symbols cost an estimated six API credits. CWF asks before requesting data from EODHD APIs. Your personal key can be read locally or supplied for that request.
3. Open **Why these?** to see a stock’s actual values alongside the cutoffs. **Changes** compares the current selection with the preceding close. The View opens from saved data. You choose when to update it.

To reuse individual imports, select **Keep a copy in the shared View library** in the import dialog. Quotes in Chat have their own refresh schedule.

### Explore the full workspace with fictional data

![Swing Hunter with daily candles, return, price, financial ratios and dated headlines](docs/swing-watch.png)

*All screenshots show generated examples.* After building CWF, run the following command using Python 3.11 or later. This launches a separate practice workspace with two market archives.

```sh
python3 examples/try_cwf.py
```

1. Select **Swing candidates**. Each row combines daily candles, momentum, the closing price, available financial ratios and a dated headline.
2. Select **Why these?** and enter a symbol. Compare its actual price, turnover, volume and return with the cutoffs. The same panel explains exclusions.
3. Right-click the canvas or select **+ Block**. Choose **Candlestick**, leave the ticker blank and choose **Weekly**. Select a different row to update the linked chart.
4. Drag a grip to reorder blocks. The grip menu also offers move up, move down, edit, duplicate and half width.
5. Open a stock, switch to **Simulation** and try three sessions. Choose **What would invalidate this trend over the next five sessions?** for a rules-based answer with its source.

The practice folder is temporary. Its records disappear when you stop the process. It uses fictional companies, a separate local database and no personal EODHD key. The template and manual editor work without Ollama.

### Bring your own keys

[Compare EODHD plans and create an account](https://eodhd.com/pricing?via=slmar) · Affiliate link. I may earn a commission on eligible subscriptions. You can also use your existing subscription. See the [provider’s API guide](https://eodhd.com/financial-apis/quick-start-with-our-financial-data-apis).

Each provider is optional. The **Settings → Manage keys** dialog saves, replaces or forgets each key separately. An existing private key file is detected automatically. Saving checks the format locally. The first provider request checks access. **Forget key** removes the local file and does not revoke a key at its provider.

| Provider | Used for | Private file on Linux |
| --- | --- | --- |
| [EODHD · affiliate](https://eodhd.com/pricing?via=slmar) | Reviewed data imports and EODHD MCP questions | `~/.config/cwf/eodhd.key` |
| [OpenRouter](https://openrouter.ai/settings/keys) | Custom Views and data planning after review | `~/.config/cwf/openrouter.key` |

Saved keys are unencrypted files with mode `0600`. CWF refuses symlinks, hard links and files open to other users. For an isolated workspace with `CWF_HOME` set, both files live in that directory. The import dialog can also accept a temporary EODHD key. The browser sends the password input to the local Rust process. Saved values are never sent back to the interface, the View database or model prompts. Keep credentials and personal information out of Chat.

**OpenRouter** for **AI View** receives one prompt plus the active market and existing block settings, including symbols, for each confirmed request. The dialog shows the input before sending it. Layout titles, note contents, holdings, stored prices and chat history are excluded from the automatic context. OpenRouter and its selected provider process the approved input remotely. Choose [Qwen3 Coder](https://openrouter.ai/qwen/qwen3-coder) or [GPT‑5.4 Mini](https://openrouter.ai/openai/gpt-5.4-mini) at review. Check current pricing on the model pages. CWF requests [structured output](https://openrouter.ai/docs/guides/features/structured-outputs), blocks automatic retries and validates the result against the [View SDK](docs/VIEW-SDK.md). A declined or failed request leaves the previous View intact. A provider may bill for a response even if it fails validation.

Key management and OpenRouter inference are desktop-only. Practice sessions cannot call the paid coder. Set `CWF_NO_MODEL=1` to disable both local and hosted inference. Market briefings, analysis of loaded accounts, scanner analysis and AI appraisals remain local.

### Ask a market question

Try **What are the five biggest French caps?** in desktop Chat. A direct rule proposes the [stock screener](https://eodhd.com/financial-apis/stock-market-screener-api) on Paris listings, sorted by market capitalization. This is a listing venue filter, so it can include foreign issuers. Check the venue, metric and filters before approving the lookup. A table shows the returned symbols, companies, values, units and retrieval time. The retrieval time describes the request. Individual data points can be older.

For other questions use **Ask data**. Examples include “Which five US technology stocks have the highest dividend yield?”, “What was the last dividend for MC.PA?” and “Show annual inflation in France for the latest five observations.” You can ask the same kinds of questions in the main Chat. Use **AI View** when you want a layout.

**Dividend yield rankings** use reported fractions from the [EODHD screener](https://eodhd.com/financial-apis/stock-market-screener-api). For example, 0.05 displays as 5%. EODHD warns that some secondary listings have scaling errors. CWF requests yields strictly between 0% and 15% and limits US yield rankings to NYSE and Nasdaq. These choices can exclude genuine high payouts. Review the scope and **Inspect the request** before confirming. CWF asks for extra candidates in that same lookup, rechecks the range and filters, removes duplicate symbols and shows up to the number requested. When a US row omits the trading venue, CWF relies on EODHD’s venue filter. For a separate payment history, ask “What was the last dividend for AAPL.US?”

- CWF supports one read per question through [EODHD MCP](https://eodhd.com/lp/eodhd-mcp-server). The nine supported tools cover screening, instrument search, daily prices, dividends, splits, news, earnings dates, company highlights and valuation, and selected macro series. Coverage varies by plan. Some tools make multiple upstream calls. Credit estimates are shown before confirmation.
- Simple market-cap rankings work without a model. Other questions use the selected local Ollama model. With OpenRouter configured, **Ask data** offers a hosted planner. Only the approved question, current date, active market, selected symbol and tool instructions go to the model. The lookup requires separate approval. Market data stays out of hosted inference.
- The Rust client validates the proposed parameters, checks the tool against EODHD's catalog and sends the reviewed arguments using the saved key. Provider errors leave the workspace intact. Check usage before retrying an interrupted request.
- When Ollama is already working, your lookup waits for the current task and runs before queued automatic briefings. Close the progress dialog to cancel. The question stays in Chat. Waiting never triggers a hosted request.
- **Explain locally** asks Ollama to interpret the returned figures. **Freeze as View** saves the reviewed query, question and a local answer excerpt. Up to ten distinct symbols also produce a watchlist and a linked chart. **Run question** reuses the saved parameters without planning again. Check the cost, run the lookup and choose **Update View** to replace the saved answer. Date filters remain fixed.
- The offline demo and paired phone cannot start MCP requests. Scanner membership comes from local Universes or personal lists.

### Review market data costs

| Explicit request | Estimated API credits |
| --- | ---: |
| Daily [prices](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes) | 1 per symbol |
| [Financials](https://eodhd.com/financial-apis/stock-etfs-fundamental-data-feeds) or ETF holdings | 10 per symbol |
| [Headlines](https://eodhd.com/financial-apis/stock-market-financial-news-api) or sector search | 5 per request |
| MCP instrument search, prices, dividends, splits or earnings calendar | 1 per lookup |
| MCP news or market screening | 5 per lookup |
| MCP macro indicator | 10 per lookup |
| MCP company highlights and valuation | 20 estimated for general information and selected sections |
| [Universe hourly bars](https://eodhd.com/financial-apis/intraday-historical-data-api) | 5 per symbol per request |
| [SPY five-minute history](https://eodhd.com/financial-apis/intraday-historical-data-api) | 5 per request |

Check [current limits](https://eodhd.com/financial-apis/api-limits) and your data rights. Opening a View reads local data. Updating a paid source requires confirmation. Missing news means there is no cached coverage for that symbol. It says nothing about whether an event occurred. A date accompanies each available headline.

### Enable local AI

Start Ollama at `127.0.0.1:11434` with an installed local model. We tested `qwen3:8b`. Open **Settings** to refresh the model list. CWF checks for local weights and rejects models advertised as remote. For additional configuration see [Ollama local mode](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features). Use `CWF_NO_MODEL=1` for the rules-only path or `CWF_CPU_ONLY=1` to request CPU inference.

Ask in Chat or select **+** beside **Views**. Try these requests with the corresponding data sources connected.

- “Show me the five strongest US momentum stocks for a swing trade, with candles, financials and news.”
- “Monitor EUR/USD, GBP/USD and the US and French bond yields.”
- “Create a weekly SPY chart and attach an AI critique.”

Simple momentum requests, linked daily, weekly or monthly charts and named FX pairs with yields work directly, even when the model is busy. If you use Ollama without OpenRouter, the local model clarifies your intent and then generates a structured View. With an OpenRouter key, custom requests open the review dialog. **AI View** goes straight to that path even when a shortcut matches. Rust accepts only known blocks, bounded settings and valid symbol formats. Inspect the saved program under **•••**. Generated instructions cannot run arbitrary code, change the ranking engine, place orders or spend credits. Inspect the result after each edit. **Undo** restores the preceding layout during that session.

**Attach AI** adds a short appraisal of the source block. For a chart, CWF also compares two consecutive five-bar moves and checks the latest close against the preceding ten closes. That calculation stays visible even if the AI is unavailable. AI text can be wrong. Check it against the numbers and dates. The daily narrative uses aggregate market signals. Company questions use selected price and financial records, up to three companies and two recent model exchanges. Private note text is excluded from automatic context.

## Read the market at a glance

![Market briefing with illustrative index quotes, sector ETFs, FX, commodity futures and headlines](docs/market-briefing.png)

**Chat** checks the CAC 40 and S&P 500 on entry, when focus returns, at the cash-session boundary and about once a minute while visible. Near-simultaneous requests may share a response for three seconds. During cash hours the cards use the indexes. Outside cash hours they request the front CAC future on Euronext and S&P futures. The countdown refers to the next cash opening. A closed futures venue, delayed vendor or absent quote can leave a last trade or an unavailable card. Hover for the instrument, timestamp and source. These quotes never modify the daily archive or trigger price alerts.

**Market briefing** adds Nasdaq, volatility, the eleven US sector ETFs, commodities, major FX pairs and recent CNBC and MarketWatch headlines from the current Paris day. Highlighting uses words in the headline. A flag can be wrong and does not forecast a move. With automatic summaries enabled, local Ollama receives selected market changes and sector breadth. If it is unavailable or inputs are too old, CWF shows measured changes. Always check the underlying timestamps. The verified exchange calendars run through 2027, using [NYSE](https://www.nyse.com/trade/hours-calendars) and [Euronext](https://www.euronext.com/en/trading/trading-hours-holidays) trading days.

### Check Universe coverage

**Universes** shows membership, the target trading date and separate counts for daily closes, hourly bars, saved accounts and news checks. The two dots in the sidebar track daily coverage of US 1000 and FR 600. **Archive** shows the date of the separate historical files. Its refresh arrow rereads local files. Quotes in Chat have their own timestamps.

For example, if 998 of 1,000 members have the target close, select **Inspect gaps → Review daily gaps only** to see a cost estimate for the two missing closes. Check the last saved date for each ticker. A suspended stock or a delayed provider record can remain a gap after a successful request. To fetch all datasets, use **Update** for one list or **Update all** to process lists in order. Review the [credit estimates](docs/UNIVERSES.md#estimating-credits) first.

![Example of incomplete membership on the two Universe cards with separate coverage counts](docs/universes.png)

The **Database status** panel shows the estimated EODHD cost for each instrument. With a configured local key you can enable **Allow one-click EODHD updates** in that window. In this mode **Load now** immediately confirms a single request for the symbol on that row. It resets on reload. The ordinary refresh arrow never requests EODHD data. A successful news check can return zero recent stories. CWF preserves previously saved headlines with their original dates.

### Read price and volume together

- **Vol** shows the shares reported for each candle. Green and red follow candle direction. They cannot identify who initiated a trade.
- **≈ Profile** groups the visible volume by price on the left. Zoom or pan to change the sample. Hover a band for its price range, estimated volume and share of the total. Gold marks the busiest band, the point of control (POC). CWF distributes each bar’s volume uniformly from low to high. A flat bar goes into one band. The actual trades inside a historical bar are unknown.
- **AVWAP** draws an anchored volume-weighted average price in purple. It starts at the first of the last 21 bars, or the earliest available bar for shorter histories. Select the target beside it, then click a breakout, earnings day or swing low to change the start. CWF remembers your anchor for that symbol and interval until reload. Zooming preserves the anchor.
- **VWAP** on hourly charts restarts at the first available bar of each exchange date. US charts use New York time and European charts use Central European time. It includes any extended hours present. Both historical lines use the [bar average of high, low and close](https://www.tradingview.com/support/solutions/43000652199-vwap-auto-anchored/), weighted by bar volume. A different interval can change the estimate. Missing inputs can disable a study.

### Work from the close

Select **1D** or **1H** on the Scanner or company chart. The hourly view reads up to 2,400 saved bars and displays times in UTC. If the ticker has no hourly history, CWF keeps the daily chart and explains the gap. Load hourly history from **Universes**. Trade plans, price alerts and news markers use daily bars. There is no live stream. Weekly, monthly and SPY minute views are available in saved chart blocks.

<details>
<summary>See an hourly chart with session VWAP and volume profile</summary>

![Fictional 1H candles on the selected Scanner chart](docs/hourly.png)

</details>

### Freeze a Scanner rule

For a rule based on the annual high, try [the 52-week example](docs/WORKFLOWS.md#screen-for-a-52-week-high). The separate 20D field measures distance from the highest close in 20 sessions. A previously frozen tab retains its original field. Create a new tab to use a different measurement.

For a custom rule, enable local Ollama, choose a market, select **5D** or **21D**, then ask **Three strongest longs no more than 3 percent below the 20-day closing high**. The local model proposes a side, result count, sort order and up to five numeric filters. **Edit proposed rules** lets you change a threshold, remove an extra condition or change the sort before saving. Rust recalculates the preview using the same engine as the saved tab. Check the direction, lookback, filters and matches before choosing **Freeze as tab**.

<img src="docs/scanner-rules.png" width="600" alt="Inclusive 52-week high rule with synthetic high prices, dates, distances and the exact ranking order">

This illustration uses an extended fictional series. The standard practice workspace has only 220 sessions. You can also try **3 longs within 3% of the 20D high, highest volume ratio first**. That rule compares closing prices and ranks last volume relative to the 20-session median.

Opening the tab shows the saved rules and reruns them on local prices. The symbols can change. Select the match count to inspect the qualifying rows. **Why this rank?** explains the base calculation. Use **Details** for daily candles, chart alerts, news markers and company analysis. The model never chooses individual symbols for a frozen screen.

### Test a rule and inspect the evidence

Open a frozen US or French tab and select **Backtest**. This optional replay requires a [separate monthly archive](#optional-existing-archives). Check its historical member counts and the fill ledger before interpreting the curve. A current Universe download alone cannot reconstruct former listings. Read the [daily replay method and QuantConnect comparison](docs/RESEARCH.md#replay-a-frozen-rule).

In desktop Chat, try these examples.

| Request | What to inspect |
| --- | --- |
| Top 5 by Piotroski F-score in FR 600 | Select a score for all nine tests, operands and filing dates. Incomplete statements are excluded. |
| Top 3 by P/E in ITA 100 | Uses your saved Italian list and its last imported accounts. Create and update that list first. |
| Compare LUMEN.US and ASTER.US over 60 sessions. | In practice mode, compare the fitted spread, return correlations and cointegration test. Open **Test details & costs**. |
| Research: 52-week high momentum | Search local summaries and your own excerpts. With local Ollama, **Extract hypothesis** returns a proposed test and a supporting quotation. |

See the [research guide](docs/RESEARCH.md) for worked examples, source links and limitations.

## Build a View

Use the **+** beside Views or right-click on the canvas to add a block. Company answers can be saved as a note alongside the stock chart. A saved market lookup also retains its query. Deterministic shortcuts can build an editable layout directly.

Use the trash icon next to a saved View to remove it. When names match, the sidebar and confirmation show a unique number for each View. This removes its layout and notes from the shared library on desktop and phone. Cached prices and fundamentals stay in place. Drag the handle to reorder blocks and the bottom corner to resize them. The block menu also provides size presets. Delete a block with its trash icon and use **Undo** to restore it. The editor supports 16 block types, up to 12 blocks per model-generated layout and 24 per saved View. New data sources and calculations require an implementation in the app.

| Block | What you can do |
| --- | --- |
| Long momentum, Short momentum | Use a saved Universe or a personal US or French list. Choose 1 to 10 results and a lookback of 5 or 21 sessions. Audit every inclusion and exclusion. |
| Watchlist | Compare a fixed list with the same candles, ratios and news. |
| Candlestick | Pan and zoom daily, weekly, monthly or stored hourly charts. Saved SPY data also supports 5, 15, 30 and 60 minute bars in UTC. The final calendar period may be incomplete. |
| Fundamentals, News | Inspect ratios and dated sources. Load statements or update headlines when needed. |
| Monte Carlo, Risk sizing | Compare scenarios, then size a plan using your own risk budget and exposure ceiling. |
| Financial ranking | Rank a saved Universe by one of twelve metrics. Inspect the selected fields, coverage and Piotroski inputs. |
| Pairs | Inspect the spread, ratio, z-score, correlations and costs. On windows of 60 or more shared sessions, check the Engle-Granger test when the fit supports it. The newest close is held out of the fit. |
| Relative performance | Compare two histories on a common base of 100 over YTD, 21, 63, 126 or 252 shared sessions. |
| Foreign exchange, Macro | Compare [ECB reference rates](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html), French and US yields and the US 10Y minus 3M spread. ECB cross rates use EUR and are indicative. OHLC candles require a separate price history. |
| Market briefing, Sector heatmap | Compare both markets or drill into equal-weight sector returns and their constituents. |
| SPY hourly study | Replay historical one-hour windows against three simple baselines. |
| Note | Write down a thesis or an exit condition. |

![Fictional stock with local TradingView candles, price levels and a linked question panel](docs/stock-analysis.png)

The chart uses [TradingView Lightweight Charts™](https://www.tradingview.com/lightweight-charts/) bundled locally. It falls back to closes when genuine OHLC data is unavailable.

## Where the rankings come from

The Scanner starts with the selected Universe. US 1000 and FR 600 rank eligible stocks and ETFs by traded value. Custom Universes rank by market capitalization. See [Universes](docs/UNIVERSES.md) for membership, coverage and manual updates. The current constituents are reused until you choose to refresh membership.

**Personal lists** use only the symbols you selected and the daily prices saved in your View library. No monthly archive or benchmark is required. CWF matches 22 sessions to the latest available completed trading date in the list. A stale or incomplete member stays out with a reason. Returns use adjusted closes, turnover uses raw closes, and sector limits apply only to known sectors. Importing financials can supply missing sector tags. Check the coverage and date before using the results.

**Changes** reruns the same rules as of the preceding close using the history available now. It compares ranks, entries and exits. Personal lists and live Universe rankings require 23 matching sessions for every member to show this comparison. Both dates use the same membership and current sector tags. The separate practice archive can use monthly membership. This comparison can differ from a saved historical bulletin after data revisions.

**Scanner defaults** apply before the optional tab filters. Personal lists share the liquidity, direction and sizing rules below.

1. Require 22 matching sessions and positive closes and volumes. Ranking uses adjusted closes. Legacy local bars with a split or a flagged session can leave gaps.
2. Require a close of at least 5 in listing currency, median 20-day volume of at least 50,000 shares, median 20-day turnover of at least 5 million and latest turnover of at least 1 million. Reject moves above 40% in the ranking window and absolute momentum of 0.005% or less.
3. Rank positive returns highest first. Rank negative returns lowest first, giving priority to stocks also down over five sessions. Break ties by ticker. Limit each known sector to two names per side.
4. Paper sizing must allow at least one share. Cap at 0.1% of the smaller of mean 20-day volume and latest volume, and at the smaller of 3% per name or 15% divided by the requested count from a 100,000-unit paper allocation.
5. Check the setup separately. The close, 20-day and 50-day averages must align and the 20-day average must slope in the same direction over five sessions. A long trigger uses the latest high and invalidation the three-session low. A short reverses the rule. A raw daily move of 15% or more in the 50-session check puts levels on hold.

The Rust [Universe reader](src/universe.rs), [ranking](src/screen.rs), [Scanner](src/scanner/saved.rs), [support and resistance](src/technical.rs) and [trade plan](src/invalidation.rs) show the calculations.

## Experimental trading station

**EODHD archives** supplies saved charts, the US and Paris breakout scans, Paper lab and per-stock Monte Carlo ranges. Use **Workspace → Universes** to set up the lists. **Update universe** previews missing daily and hourly prices and their estimated cost. A separate confirmation starts a purchase. The app installs no schedule.

**IB Live** uses a [read-only TWS or IB Gateway connection](docs/TRADING-STATION.md). Quotes, stock prints and optional depth require appropriate API permissions. The connection starts only when you choose **Connect**. The Dashboard uses public quotes and headlines, which can be delayed, and locally saved interest rates. Set `CWF_NO_PUBLIC_QUOTES=1` to disable these public requests.

Open **Scanner → Build custom rules** to describe a screen. Inspect the proposed rule and matching rows before freezing it as a tab. Local Ollama is optional. See the [archive and analytics guide](docs/STATION-V31.md) for calculation assumptions, missing data and offline tests.

## Optional existing archives

The desktop can seed built-in membership from an existing read-only price archive. The archive also supplies historical breadth and bond yields for legacy blocks. The [example generator](examples/try_cwf.py) shows the required tables. Place `markets.json` in `~/.local/share/cwf/` with paths to your archives.

```json
{
  "fr": "~/market-data/fr/lake.sqlite",
  "us": "~/market-data/us/lake.sqlite"
}
```

`CWF_MARKETS` overrides the configuration file and `CWF_HOME` overrides the private working directory. Keep both data and configuration outside the checkout. The optional snapshot timer reads the existing archives. It never updates a Universe or starts a paid download.

To install the compiled executable in the user’s binary directory, run the following commands.

```sh
install -d ~/.local/bin
install -m 755 target/release/chat-with-fundamentals ~/.local/bin/cwf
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

Open the private HTTPS address on the paired phone. Reopen or refresh an existing shortcut after upgrading. The phone uses the PC’s saved Views and local prices. A paired device can edit shared records and request individual imports using the computer’s connection. Manage keys and start Universe updates from the desktop.

## Privacy and limitations

- Saved questions, scanner rules, Universe history, private notes, research excerpts and cached block data live on this machine in `views.sqlite`. Briefings and SPY history are under `briefs/` and `studies/`. These are private local files without application-level encryption.
- Imported datasets can optionally persist in the current browser profile. Browser storage is specific to the port. Clearing browser storage leaves the View library and saved archives intact.
- The Rust service requests a fixed list of public market symbols from Yahoo Finance and [Euronext](https://live.euronext.com/en/product/index-futures/FCE-DPAR) and public news feeds for the market board. These services see the request and network address. No user key or watchlist is attached. Availability and delay vary. Set `CWF_NO_QUOTES=1` before launch to disable these background requests.
- Use only a trusted personal device. Do not expose the loopback server directly to a network, commit provider data or share a session link.
- CWF does not connect to a broker. Monte Carlo paths omit costs, borrow availability, gaps at execution and slippage. Daily archive replay models an explicit cost per fill. [A stop price does not guarantee a fill](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-15).

## Package the Linux app

On x86-64 Linux, use Python 3.11 or later and the Rust build prerequisites. The packager reads the pinned dependencies and includes the executable, a start guide and the bundled license notices. Use `--offline` when the dependencies are already cached.

```sh
python3 -B desktop/package_linux.py
cd dist
sha256sum --check CWF-3.1.0-dev.1-linux-x86_64.tar.gz.sha256
tar -xzf CWF-3.1.0-dev.1-linux-x86_64.tar.gz
./CWF-3.1.0-dev.1/CWF
```

The archive is local. Building it does not publish a release or include your configured accounts, data or model weights.

## Verify a build

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --release --locked
python3 -B desktop/package_linux.py --offline
python3 -B desktop/test_check_public.py
python3 -B desktop/check_public.py --package dist/CWF-3.1.0-dev.1-linux-x86_64.tar.gz
python3 -B desk/tests/station.py target/release/chat-with-fundamentals
python3 -B desk/tests/universe_queries.py target/release/chat-with-fundamentals
python3 -B desk/tests/baseline.py target/release/chat-with-fundamentals
python3 -B desk/tests/chart_workspace.py target/release/chat-with-fundamentals
python3 -B desk/tests/swing.py target/release/chat-with-fundamentals
python3 -B desk/tests/paired_views.py target/release/chat-with-fundamentals
python3 -B examples/build_preview.py --check
python3 -B desk/tests/first_visit.py target/release/chat-with-fundamentals
python3 -B desk/tests/desktop_setup.py target/release/chat-with-fundamentals
```

The offline preview is built from generated prices using the same Rust engine. Regenerate it with `python3 -B examples/build_preview.py` after changing the preview or ranking logic. `--check` verifies the committed files without replacing them.

The browser checks use Playwright and Chromium. They generate fictional prices, ratios and headlines in a temporary workspace. They check linked blocks, drag and drop, persistence, the audit, market board, simulated costs, Scanner, saved queries, chart alerts and simulation on desktop and phone-sized screens.

Before publishing, stage the intended files and run `python3 -B desktop/check_public.py --range origin/main..HEAD`. This checks the Git index and each commit in the range. Run Gitleaks separately, inspect screenshots, and use only synthetic data for examples. The package builder also checks every bundled file. Automated checks cannot detect every possible secret or copied record.

The application is licensed under [Apache 2.0](LICENSE.md). See [NOTICE](NOTICE) for bundled components. The old web stack in [legacy/v2](legacy/v2/) is retained for reference and is outside the Rust build.
