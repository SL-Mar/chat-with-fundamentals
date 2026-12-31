# CWF v3.1 station and shared prices

Build with `cargo build --release --locked` and start `target/release/chat-with-fundamentals --station`. This experimental desktop build opens a private browser tab. Use **Quit CWF** to stop its local server. No scheduler is installed.

## First session

1. Open **Workspace → Universes** for data setup. Check list membership and review the cost before importing data. **Station** returns to the same desktop session. The watchlist starts with example symbols. Its rows use your actual saved prices or report missing data.
2. Select **EODHD archives** for daily, hourly or aggregated weekly charts. Select a chart event to inspect its dated headline or filing. Drag a watchlist grip to reorder. The row menu also supports moving, removing and undoing. **Update universe** reviews US and French price coverage.
3. **Scanner** checks both markets at 1D or 1H. Select a match to view the chart. **Build custom rules** opens the classic scanner where a local model can draft a rule. Inspect its filters, lookback, ranking and results before saving.
4. **Paper lab** simulates six fixed setups for the selected stock. **Research** combines company data, saved news and daily Monte Carlo ranges. Both keep using saved prices if the feed selector changes.
5. **Dashboard** shows indices, commodities, currency pairs, US sector ETFs, saved rates, news and upcoming US and Paris exchange sessions. The calendar covers market hours only. Public data can be delayed or missing. Check the source and time in each group. Public requests can be disabled with `CWF_NO_PUBLIC_QUOTES=1`.
6. **IB Live** opens the local connection controls when offline. See [market data setup](TRADING-STATION.md) before connecting. Authentication stays inside TWS or IB Gateway. Changing the chart source keeps the chosen connection open until you disconnect, quit or the idle timeout expires.

## Local LLM

The **Local LLM** button appears in the station header and above Settings in the classic workspace. Click to see the last check, memory status and the number of CWF requests in progress or waiting. **Check again** repeats the metadata check. The desktop checks every 30 seconds while visible and every five seconds with the panel open. It skips Ollama when the model is disabled. Choose a model, automatic summaries and headline labels under the station gear. Summary text can be inaccurate. When generation is unavailable the board uses simple price comparisons.

The desktop session calls `llm_status` on its own local server. It checks the [installed models](https://docs.ollama.com/api/tags), verifies the selected [local model details](https://docs.ollama.com/api/show) and looks for the same digest in [running models](https://docs.ollama.com/api/ps). Standby means installed and unloaded. Loaded confirms residency only. Busy describes this CWF process's generation queue, across all its models. It cannot measure work sent directly by other apps. No prompt, provider data request, generation or model download is involved.

## Two sources

EODHD supplies the stored research series. The [read-only TWS bridge](TRADING-STATION.md) supplies live quotes, optional market depth and individual trades. Research results and saved bars never use broker ticks. Display each source and the actual time of its most recent observation. A stale, frozen, delayed or unavailable stream has no current price.

**TWS** lists eligible native Trader Workstation windows on Linux X11. With the station tab focused, choose one [Mosaic window](https://www.ibkrguides.com/traderworkstation/custom-layouts.htm) to place beside CWF. This optional action requires a monitor work area at least 1,360 pixels wide and system Python 3 with PyGObject, GDK 3 and libwnck 3 introspection. The window manager controls placement. Use the restore action during the same session. CWF stores the previous geometry in memory. TWS owns its login, panels and trading controls. Other desktops can use ordinary window tiling. The connection button controls the broker socket. The gear controls CWF preferences.

## A single archive for CWF and QuantCoder

The two clients use the same local CWF profile. The Rust executable owns the API key and writes the shared price archive. The built-in lists are US 1000 and FR 600. This workflow leaves membership, accounts, news and other Universes unchanged. The older historical research lake remains read-only. A missing list requires initial selection through [Universes](UNIVERSES.md).

A coverage check runs locally without requesting data. Select `us`, `fr` or `both`.

```sh
target/release/chat-with-fundamentals --price-archive preview both
```

The returned plan gives the target exchange session, market close, time eligible for an automatic attempt, membership count, last check hour in UTC, price coverage, request count and credit estimate. The last check hour is the most recent check of any member. A market is complete only if the expected number of members and both coverage counts match. A valid daily close and each expected hourly timestamp require positive OHLC and volume with consistent bounds. A missing middle hour leaves a gap. These checks cover the target session. They do not prove an unbroken historical series.

- For desktop reviews, POST to the existing protected `/api/universes` endpoint with `action=pricePreview` and the selected `id`. A separately confirmed `priceStart` requires the entire unchanged plan, the same scope and `confirmed=true`. Use the existing progress and cancel actions. The local command equivalent for a confirmed purchase takes the original JSON plan on standard input. A modified plan is rejected. Keep the key inside CWF.
- The lock is shared with the existing Universe importer and spans the whole update. Read the resulting coverage even after a successful download. The provider may have no bar for an illiquid or suspended listing. Completed downloads survive interruption.
- The [EODHD credit schedule](https://eodhd.com/financial-apis/api-limits) estimates one credit per daily series and five per hourly series. For 1,600 names requiring both, the estimate is 9,600 credits across 3,200 requests. This excludes separate membership or fundamental-data work. Never start a paid run from a preview.
- The automatic path is dormant. Its policy checks the cash close in the exchange time zone, holidays and short sessions through 2027. The first attempt waits 185 minutes for [daily](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes) and [intraday](https://eodhd.com/financial-apis/intraday-historical-data-api) publication. Each outstanding combination of session, symbol and interval is eligible for one further attempt at least four hours later. Before each request the local ledger reserves credits against the automatic daily ceiling, which resets at midnight UTC. A failed request may leave a conservative reservation. Other clients and manual purchases can spend additional credits. No update service starts with the UI.
- To preserve inputs for a new QuantCoder run, the optional `--price-archive freeze` command takes the market scope and a new private SQLite filename. It copies only membership and stored price series in one read transaction. Use a new path for each run. A successful export contains a manifest with the snapshot time, counts and a content hash. Require a successful exit and a manifest. Retain the file hash alongside the run. Membership is today's selected list. Historical point-in-time studies still require a separately dated membership history, security identifiers, corporate actions and information availability dates. Never rewrite a historical selection with today's members.

## Station data and analytics

The desktop `stationBars` action on `/api/universes` accepts a single market and either a symbol or a scan interval. A symbol returns up to 1,250 daily and 2,400 hourly records in chronological order. A scan page selects up to 32 names at a time and returns the last 85 bars through a specified completed session. Keep the date fixed across pages, pass the returned `next` as `offset`, and report omitted names. If a price update has started, restart a scan after it completes. Always show the date when inspecting a historical session.

The station math asset supports 20, 50 and 200-bar simple averages, 20-bar Bollinger bands at two population standard deviations, session VWAP and repeated pivot levels. VWAP estimated from hourly bars uses high, low and close divided by three, weighted by volume. It is an approximation. The daily value is withheld for truncated sessions, including short days without a full set of regular hours. Missing data can affect which presets are comparable. The calculations use price bars as supplied. Verify splits and missing bars before interpreting results.

Paper lab compares six long-or-cash presets on daily and hourly bars. It tests a 20/50 moving-average crossover, close versus VWAP, a 20-bar channel breakout, Bollinger re-entry, RSI recovery and a MACD crossover. Signals are evaluated at the close. Execution uses the next available open. Each curve starts with 100 and has a matched buy-and-hold series. Results exclude fees, slippage, financing, dividends and tax. The newest signal is listed first. There is no order submission. The station chooses the latest saved session at or before the completed close for each market and interval. It pins that date across pages, reports coverage and flags an older session. US and French dates can differ. The cards rank matches by percentage above the trigger. Moves of 100% or more appear in amber for review.

Scanner checks 20-bar and 55-bar highs, a Bollinger squeeze, an inside-bar breakout, repeated resistance with volume and an upside gap that holds. Each compares the selected bar against earlier observations. A historical result is dated to that session.

The local `headline_sentiment` endpoint accepts a verified local model and up to twelve title and subject pairs. It returns Bullish, Bearish, Neutral or Unrated for each headline. Missing or invalid inference returns Unrated. Labels describe the headline's apparent implications for the named subject. They are fallible and cannot establish the cause of a price change.

The `station_rates` endpoint reads saved US rates through the completed session. Calculations use matching observation dates for [10Y minus 2Y](https://fred.stlouisfed.org/series/T10Y2Y) and [10Y minus 3M](https://www.newyorkfed.org/research/capital_markets/ycfaq.html). Report both in basis points. A negative slope indicates inversion of that segment. [Contango](https://www.cmegroup.com/education/courses/introduction-to-ferrous-metals/what-is-contango-and-backwardation) describes the futures curve. The separate [valuation comparison](https://www.federalreserve.gov/publications/files/financial-stability-report-20260508.pdf#page=15) requires a forward index P/E and matching real ten-year yield. If either is missing, suppress the estimate. The header uses 10Y minus 2Y when available and labels the 10Y minus 3M fallback. Without matching maturities the slope is unavailable.

## Per-stock Monte Carlo in Research

The desktop request to `/api/universes` uses `action=researchScenarios`, `id=us` or `id=fr`, and the selected stock's `symbol`. It reads only saved daily prices through that market's latest completed cash session. The response includes both the observation date and target date. Mark earlier data as stale. Switching to IB Live leaves this simulation on its daily basis.

The existing Rust engine produces 10,000 paths with the same seed across horizon changes. Research starts at 21 sessions and also shows 5 and 63 sessions. Use the same path set for all three. The original short-term simulation keeps its two to five session options and optional barriers.

The sample uses up to 253 daily closes and requires at least 64. Use adjusted closes when all are present, rebased to the last raw close. Identify a fully unadjusted sample, reject mixed coverage, and review any single move of 15% or more. A change of 55% or more blocks the calculation. Dates must increase and volume must be positive. Check gaps in the saved series separately.

Each path multiplies the last close by sampled gross returns. Each draw selects a starting position at random and takes three consecutive returns, wrapping to the start at the end of the sample. This preserves short runs of adjacent moves. `band[d-1]` contains the 5th, 25th, 50th, 75th and 95th percentiles at session `d`. The two shaded regions are pointwise ranges. They do not measure how many whole trajectories stay between the bounds. `horizons` counts paths ending below, at or above the starting close. Equal outcomes stay separate.

The paths describe a repeat of historical behavior under the model. Distributions are sensitive to sample dates and gaps and cannot anticipate new earnings, price shocks or changing market conditions. No trading signal, cost model, order or subscription is attached.

## Offline verification

```sh
cargo test --locked --offline
node --test desk/tests/engine_check/station.test.cjs
cargo build --locked --offline --release
python3 -I -B desk/tests/price_archive.py target/release/chat-with-fundamentals
python3 -I -B desk/tests/ibkr_feed.py target/release/chat-with-fundamentals
python3 -B desk/tests/station.py target/release/chat-with-fundamentals
```

The station browser test requires Python 3, Playwright and its Chromium browser. It creates a temporary profile, generates both markets locally and tests connection and disconnection using a fictional TWS socket. The price check uses a synthetic temporary profile without keys. Live checks and provider purchases require separate actions.
