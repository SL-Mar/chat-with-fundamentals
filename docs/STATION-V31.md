# CWF v3.1 station guide

**Experimental source build** · [Build and launch](../README.md#build-from-source) · [Stable v3.0.1 workspace](WORKSPACE.md) · [Broker setup](TRADING-STATION.md)

Follow one fictional stock, **LUMEN.US**, from a market overview to a live quote. All six screenshots use [generated fixtures](BUILD.md#reproduce-the-six-station-screenshots). Prices, companies, financials and headlines are illustrative. No broker account or market subscription supplied these images.

## First session

Run `target/release/chat-with-fundamentals --station`. A private browser tab opens. A fresh installation has no price archive. The default watchlist supplies names only.

1. Choose **Workspace → Settings → Manage keys** to configure your data provider. Open [Universes](UNIVERSES.md) for the initial US or French membership and imports. Review the estimate before committing credits.
2. Select **Station** to return. Use **Update universe** for a price-only review of existing members. Read the daily and hourly counts independently. Automatic updates are off by default.
3. Choose **EODHD archives** to inspect saved data. You can scan, replay strategies and run scenarios without TWS or a language model. A live subscription is optional.
4. Use **Quit CWF** to stop the server. Closing the tab leaves the desktop process running.

## Read the dashboard

![Market overview with fictional index changes, commodity futures, currency pairs, Treasury yields, sector ETFs, news and session calendar](station/dashboard.png)

Seven of eleven sector ETFs are up. The header shows **+42.0 bp** because the 10-year yield is 4.14% and the 2-year is 3.72%. One number describes market breadth and the other describes the slope of the US yield curve. Neither establishes the relative value of stocks and bonds.

Choose a row to check its source, instrument and time. The US cash market is open in this example. Paris has closed, so the French row shows futures. Quotes and headlines may be delayed. The calendar lists exchange openings and closings in UTC. It omits macroeconomic releases. **Refresh** rereads the board. It leaves the stock archive unchanged.

With the local model off, the board highlights the largest moves. **Unrated** means no usable sentiment label was produced. Enable automatic summaries and headline sentiment separately under the gear. An AI summary deserves the same timestamp check as a quote.

## Find the trigger

Choose **Scanner**. **1D** checks completed daily bars. **1H** checks hourly bars through the last covered cash session. A date and coverage count appear for each market. The demonstration uses eight symbols in each. A partial list can have every available row covered while membership is still incomplete.

![CWF Scanner, including one stock matching an inside bar, a squeeze and a gap](station/scanner.png)

Read **Gap and hold**. LUMEN opened at 99.32 and its low of 98.71 stayed above the previous high of 97.38. The close of 105.40 finished 8.24% above that threshold. **Inside bar** uses the parent high of 97.60 and reports 7.99% for the same close. **Above** always refers to the level in that row. Multiple matches can describe the same underlying price move.

| Setup | Condition at the selected bar |
| --- | --- |
| 20-bar high or 55-bar high | Close exceeds the highest high of the preceding 20 or 55 bars. The trigger bar is excluded. |
| Bollinger squeeze | The prior band width ranked in the bottom fifth of its last 60 values and the close clears the prior upper band. |
| Inside bar | The preceding bar fits strictly inside its parent’s range and the new close clears the parent high. |
| Volume breakout | The close clears repeated resistance on at least 1.5 times the previous 20 bars’ median volume. |
| Gap and hold | The open and low both exceed the previous high. |

The counter includes every match. Each card displays up to five. Choose a row to inspect the chart. For a different test, use **Build custom rules** and follow [the custom scanner workflow](WORKFLOWS.md#turn-a-sentence-into-a-scanner-tab).

## Read the stock chart

![LUMEN daily candlesticks with Bollinger bands, moving averages, VWAP, support, company events and reported financials](station/station.png)

The **+9.09%** beside LUMEN uses the previous close of 96.62. The **20-day high** at right includes the current bar’s high of 105.86. The scanner uses prior highs when determining breakouts. That distinction explains how a stock can trigger a high breakout and still close below the high shown on the chart.

- Use the grip to reorder the watchlist. The row menu can move or remove an item. Use **Undo** to recover a recent removal. Arrow keys move the selection.
- Switch between **1D**, **1H** and **1W**. The moving-average lengths count bars. On a weekly chart, SMA 20 covers 20 weekly observations.
- Drag to pan, use **+** and **−** to change the window, then **Latest** to return. **Levels** uses repeated pivots in the visible range. Zooming can change the levels.
- On daily bars, click an **N** for news or **E** for a filing. A number groups several events. Publication timing alone cannot explain a price move.
- **P/E** reads the latest saved valuation. Compare its update date with the selected company’s reporting period. A current quote can sit beside an older financial statement.

## Compare the six paper tests

![Paper lab showing the same comparison period and six distinct equity curves for LUMEN](station/paper-lab.png)

**Paper lab** tests SMA 20/50, close above VWAP, a 20-bar channel breakout, Bollinger re-entry, RSI recovery and a MACD crossover. Each panel starts at 100. Green tracks the rule, blue tracks buy and hold. Cards are ordered by signal recency. Changing the interval reruns the rules.

The VWAP card shows 58 entries and 58 exits, with **Buy next open** pending. The 20-bar breakout also signals entry. Bollinger re-entry signals an exit. They answer different questions about the same close. The simulation waits for a later opening price before changing its position. A missing VWAP can leave exposure unchanged.

Compare the path as well as the ending value. The SMA crossover reached a 32.5% drawdown in the pictured run. The MACD result comes from seven completed trades. This small, selected period cannot establish which rule will perform best in another period. Costs and taxes are excluded.

## Interpret the Research panel

![Research panel with 10,000 simulated paths and the 63-session range alongside valuation and news](station/research.png)

Select **1W**, **1M** or **3M** for 5, 21 or 63 trading sessions. Research always starts from the saved daily close. At 63 sessions the 5th and 95th percentiles are 89.10 and 138.63. These are endpoint percentiles. A path can temporarily fall below its daily shaded band and finish inside the final range.

The current example uses 252 daily returns. The model can only resample moves in that history. Check the last saved date, adjustments and gaps before relying on the distribution. Quarterly trends, valuation and headlines provide separate context and do not enter the path generator.

## Read a live quote

![Simulated IBKR session with quote status per symbol, a one-minute chart, five levels of depth and the DEMO tape](station/ibkr.png)

The simulated bid is 106.43 and the ask is 106.45. **Spread** returns 0.02. The live example shows **106.44** while the saved daily close remains **105.40**. ATLAS is marked **Delayed** on the same connection. The SMA 200 is still warming up because fewer than 200 minute bars have accumulated.

Select **IB Live** to open the [connection controls](TRADING-STATION.md#start-the-data-service). Authentication stays in TWS or IB Gateway. Changing back to **EODHD archives** keeps the connection open. Use the connection button to disconnect. The **TWS** tab controls optional side-by-side window placement. The gear controls CWF settings.

## Troubleshooting

| Symptom | Check first |
| --- | --- |
| The station is missing | Check `--version`. Build v3.1 and start it with `--station`. The v3.0.1 download opens the classic workspace. |
| Fresh prices but a **Gaps** badge | Compare configured list size, actual membership and interval counts. A list of eight demo stocks is smaller than the configured universe. |
| A blank hourly chart or missing daily VWAP | Check hourly coverage and data quality. Truncated sessions can lack the full set of bars needed for VWAP. |
| A match is missing | Check the market, interval, session date and covered count. A card lists at most five matches. |
| No intraday chart after connecting | Check the selected contract’s live status and **Time & sales**. A new stream starts empty. Stock trade subscriptions are separate from quotes. |
| Research has no simulation | Check for at least 64 daily closes, consistent adjustments, positive volume and any extreme price changes. |
| No yield spread | The archive needs two observations from the same date. The header labels a 10Y minus 3M fallback when a 2Y match is absent. |

## Local LLM

The **Local LLM** button appears in the station header and above Settings in the classic workspace. Click to see the last check, memory status and the number of CWF requests in progress or waiting. **Check again** repeats the metadata check. The desktop checks every 30 seconds while visible and every five seconds with the panel open. It skips Ollama when the model is disabled. Choose a model, automatic summaries and headline labels under the station gear. Summary text can be inaccurate. When generation is unavailable the board uses simple price comparisons.

The desktop session calls `llm_status` on its own local server. It checks the [installed models](https://docs.ollama.com/api/tags), verifies the selected [local model details](https://docs.ollama.com/api/show) and looks for the same digest in [running models](https://docs.ollama.com/api/ps). Standby means installed and unloaded. Loaded confirms residency only. Busy describes this CWF process's generation queue, across all its models. It cannot measure work sent directly by other apps. No prompt, provider data request, generation or model download is involved.

## Two sources

EODHD supplies the stored research series. The [read-only TWS bridge](TRADING-STATION.md) supplies live quotes, optional market depth and individual trades. Research results and saved bars never use broker ticks. The station withholds stale, frozen, delayed or unavailable Level 1 prices.

**TWS** lists eligible native Trader Workstation windows on Linux X11. With the station tab focused, choose one [Mosaic window](https://www.ibkrguides.com/traderworkstation/custom-layouts.htm) to place beside CWF. This optional action requires a monitor work area at least 1,360 pixels wide and system Python 3 with PyGObject, GDK 3 and libwnck 3 introspection. The window manager controls placement. Use the restore action during the same session. CWF stores the previous geometry in memory. TWS owns its login, panels and trading controls. Other desktops can use ordinary window tiling. The connection button controls the broker socket. The gear controls CWF preferences.

## A single archive for CWF and QuantCoder

CWF can provide price coverage and frozen exports to a second local client using the same profile. The Rust executable owns the API key and writes the shared price archive. The built-in lists are US 1000 and FR 600. This workflow leaves membership, accounts, news and other Universes unchanged. The older historical research lake remains read-only. A missing list requires initial selection through [Universes](UNIVERSES.md). CWF runs independently of QuantCoder.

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

The `station_rates` endpoint reads saved US rates through the completed session. Calculations use matching observation dates for [10Y minus 2Y](https://fred.stlouisfed.org/series/T10Y2Y) and [10Y minus 3M](https://www.newyorkfed.org/research/capital_markets/ycfaq.html). Both spreads use basis points. A negative slope indicates inversion of that segment. [Contango](https://www.cmegroup.com/education/courses/introduction-to-ferrous-metals/what-is-contango-and-backwardation) describes the futures curve. The separate [valuation comparison](https://www.federalreserve.gov/publications/files/financial-stability-report-20260508.pdf#page=15) requires a forward index P/E and matching real ten-year yield. The desktop withholds that estimate if either input is missing. The header uses 10Y minus 2Y when available and labels the 10Y minus 3M fallback. Without matching maturities the slope is unavailable.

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
