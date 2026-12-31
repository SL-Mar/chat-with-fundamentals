# Interactive Brokers with CWF v3.1

[Build the experimental source](../README.md#build-from-source) and use **Station → IB Live**. The stable v3.0.1 download supports the classic workspace. For charts, Scanner and Paper lab see the [station guide](STATION-V31.md).

![Simulated IB feed in CWF with LUMEN live, ATLAS delayed, five levels of depth and a time and sales tape](station/ibkr.png)

*Fictional session. The source selector, price status and TWS connection are separate. A port number confirms which socket was selected. Check each symbol’s data status before reading its price.*

## Three checks after connecting

1. **Connection** shows the local socket. A port alone cannot distinguish a paper session from a live account.
2. **Quote** shows the selected symbol’s status and UTC receipt time. In the example ATLAS is delayed and has no current displayed price. LUMEN has bid and ask data.
3. **Streams** have separate permissions. Time and sales supplies stock prints for 1, 5 and 15-minute bars. Enable market depth separately. Spot FX has bid and ask quotes only.

## Data sources

| Task | Input | Lifetime |
| --- | --- | --- |
| Daily and hourly research, fundamentals and scanners | Existing EODHD refresh and cache, with the usual cost preview | Existing CWF storage |
| Current stock and spot currency quotes | TWS or IB Gateway streaming market data | Desktop process memory |
| Optional time and sales, one-minute bars and five levels of SMART depth | Selected stock only, subject to permissions | Current selection and connection |
| Historical membership, walk-forward tests and benchmark comparisons | Saved local data or fictional fixtures | Explicit offline report files |

There is no order entry, account query, position import, news entitlement request or IBKR backfill. The client never asks for a password. It does not open a second Client Portal or Web API session. IBKR documents [session restrictions](https://www.interactivebrokers.com/support/faq/content/use-another-trading-application-ibkr-29082425). TWS and IB Gateway share the same socket workflow.

## Start the data service

1. Sign in directly to [Trader Workstation](https://www.interactivebrokers.com/en/trading/download-tws.php) or IB Gateway. Use the paper environment for initial checks.
2. In [API settings](https://www.interactivebrokers.com/docs/tws-api/doc/api-settings) enable ActiveX and Socket Clients. Keep **Read-Only API** and **Allow connections from localhost only** enabled. Verify the displayed socket port. Typical TWS ports are 7497 for paper and 7496 for live. Gateway commonly uses 4002 for paper and 4001 for live. The port alone does not establish account type.
3. Check [API data permissions](https://www.interactivebrokers.com/docs/market-data/tws-data-vs-api-data) and [acknowledgement](https://www.interactivebrokers.com/docs/market-data/compliance/api-acknowledgement). Seeing prices in TWS alone does not establish entitlement for the API. No subscriptions are purchased by CWF.
4. From the repository root, build and run the experimental desktop server. This command suppresses the public market board and public news requests. The server waits for a separate connect action.

```sh
cargo build --locked --release
CWF_NO_PUBLIC_QUOTES=1 target/release/chat-with-fundamentals --station --port 0
```

Choose **IB Live**, verify the port and client ID, then choose **Connect**. For stocks the station requests a live quote and a stream of individual trades for the selection. Use **Turn off** beside Time & sales to stop the trade stream. Depth starts off. Spot FX uses quotes only. Click the connection button to disconnect.

Keep the local URL and session secret private. Setting `CWF_NO_QUOTES` disables the broker endpoint as well. A custom localhost port can be allowed at process startup with `CWF_IBKR_PORT` in the range 1024 through 65535. Example and paired-phone sessions cannot start a feed. The Rust adapter uses the unofficial MIT [ibapi 6.3.1](https://docs.rs/ibapi/6.3.1/ibapi/) client, which requires server protocol 213 or later.

### Verify one authorized streaming quote

After signing in, use the actual API socket port shown in TWS and a symbol covered by your market data permissions. This optional diagnostic starts a private temporary desktop process, requests one Level 1 stream, then disconnects within about 35 seconds. It prints connection state, protocol and the names of populated fields. It omits prices, account identifiers and session secrets. Exit status zero requires an explicit live callback and at least one recent price. A quiet or closed market can leave this unverified. The example uses the usual TWS paper port.

```sh
python3 -I -B desk/tests/ibkr_feed.py target/release/chat-with-fundamentals --live-port 7497 --symbol AAPL.US
```

To verify a moving feed independently of stock exchange hours, check a spot currency pair during its trading session. The optional `--require-change` flag requires two distinct live values of the same price field within the observation window. The diagnostic only prints the names of fields that changed. It never falls back to delayed or frozen prices.

```sh
python3 -I -B desk/tests/ibkr_feed.py target/release/chat-with-fundamentals --live-port 7497 --symbol EURUSD.FOREX --require-change
```

| Result | Interpretation |
| --- | --- |
| Connected, awaiting price | TWS reported the live data type. Wait for a fresh bid, ask or last trade during the instrument’s session. |
| Live, changed field | A second value for that field was observed. This confirms movement for this contract alone. |
| IBKR 10089 | [IBKR reports missing API coverage](https://www.interactivebrokers.com/docs/tws-api/doc/error/codes) for the requested data. Verify the Market Data API Acknowledgement and the listing’s off-platform subscription in Client Portal. An exchange opening does not grant API permissions. |
| Delayed, frozen or stale | CWF withholds the affected prices. Check the market session, subscription and connection before retrying. |

## Desktop integration contract

Use the existing same-origin, session-protected JSON POST to `/api/terminal`. Send a nonzero, unused client ID between 1 and 32767. All connections use IPv4 loopback. A sample paper request follows.

```json
{
  "action": "connect",
  "port": 7497,
  "client": 37,
  "watch": {
    "symbols": ["AAPL.US", "AIR.PA"],
    "selected": "AAPL.US",
    "trades": false,
    "depth": false
  }
}
```

- Send `{"action":"status"}` while viewing. Read `phase`, `server`, `error`, `quotes`, `tape` and `book` separately. A connected socket alone says nothing about price freshness.
- Use `watch` with a complete replacement watch object to change the active list. Choose 1 to 16 distinct symbols and select one of them. The adapter maps US stocks to SMART in USD and Paris stocks to SMART with [SBF](https://www.interactivebrokers.com/support/faq/content/sbf-41563457) as the primary exchange in EUR. Ambiguous contracts need manual review.
- CWF currency symbols such as `EURUSD.FOREX` use the IDEALPRO cash contract, with three letters for each distinct currency. Both `trades` and `depth` must be false when selecting spot FX. Stock and FX quotes can share a watchlist. IBKR describes [spot currency eligibility](https://www.interactivebrokers.com/support/faq/content/market-data-package-need-see-74608048) separately from [market data subscription requirements](https://www.interactivebrokers.com/docs/market-data/requirements).
- End with `{"action":"disconnect"}`. The app closes an unattended stream after 90 seconds. Disconnect before switching ports. After a lost connection, start a new one. There is no automatic login or reconnect.

[Streaming quotes](https://www.interactivebrokers.com/docs/tws-api/doc/md/streaming-data) require an explicit live market data type. [Delayed or frozen](https://www.interactivebrokers.com/docs/tws-api/doc/md/delayed-data) prices are suppressed. Bid, ask and last expire independently after 30 seconds. Receipt time measures local freshness. It cannot certify exchange latency. The last trade timestamp, when available, supplies another age check.

[Tick-by-tick Last](https://www.interactivebrokers.com/docs/tws-api/doc/md/live-ticks) starts without history. CWF keeps at most 50 trades and 390 observed one-minute bars. It leaves gaps empty. [SMART depth](https://www.interactivebrokers.com/docs/tws-api/doc/md/market-depth) uses a separate subscription. A book reset clears the book. A broken sequence stops its stream. The adapter starts up to eight lines per second and leaves 16 seconds between requests for the same trade stream. IBKR limits still apply. Inspect [IBKR error codes](https://www.interactivebrokers.com/docs/tws-api/doc/error/codes) for permissions, competing sessions, pacing and depth limits.

## Offline research

Use Python 3.11 or later and a current Node.js runtime for the screening engine. The commands below run from a source checkout. They never request market data or submit trades. Review generated reports as paper research. Supply paths to your own local inputs. Keep private data, reports and journals outside version control.

```sh
python3 -I -B desk/tools/research_lab.py screen --market fr --demo --top 25 --as-of 2022-06-01
python3 -I -B desk/tools/research_lab.py screen --market us --views "$VIEWS" --universe us --top 100
python3 -I -B desk/tools/research_lab.py screen --market fr --csv "$LISTINGS" --as-of 2022-06-01
python3 -I -B desk/tools/research_lab.py lean --market fr --data "$LEAN_ROOT" --start 2018-01-01 --out "$LEAN_REPORT"
python3 -I -B desk/tools/research_lab.py walk --market us --state "$PAPER_STATE" --start 2026-01-05 --test 2026-09-01 --end 2026-12-04 --out "$WALK_REPORT"
python3 -I -B desk/tools/research_lab.py scorecard --market us --journal "$JOURNAL" --benchmarks "$RETURNS" --end 2026-12-04
```

- SLMar Quant Community screens use the prior month’s final observed session for membership. The fictional example selects 25 listings and identifies nine excluded by the survivor filter. Paper observations use only subsequent sessions for evaluation. A current CWF `views.sqlite` list cannot reconstruct extinct listings. That mode uses daily rows only, reports this gap and suppresses the survivor comparison. For historical listing data use a single-market CSV with `market,currency,listing_id,ticker,date,close,volume,status`, optionally followed by `sector,adjusted_close`. Use stable IDs and mark status as `active`, `ended` or `stale`.
- EODHD LEAN Lake builds monthly all-listed and survivors-only cohorts from an existing LEAN data root. The report states liquidity, plausibility and delisting assumptions. A survivor comparison depends on coverage of delisted securities. The equal-weight calculation is an illustration before costs.
- QuantCity walk-forward tests copy a local `lake.sqlite` into a fresh output directory. They fit on trailing 126-session blocks and apply selected parameters for up to 63 subsequent sessions on a continuous paper ledger. The input must already contain a prepared history, including warm-up data. Review the number of folds and missing benchmarks before interpreting results. Both `lean` and `walk` require a new output directory and refuse to overwrite a run.
- QuantCity scorecards verify a local paper journal against dated index returns in a CSV with `series,currency,start,end,return_pct,source`. Use SPX and SPTR in USD or PX1 and PX1GR in EUR. Gaps or mismatched windows leave comparisons empty. The bundled exchange calendar covers 2026 and 2027.
- CWF already includes the local SLMar Quant research desk and trend tools. These additions preserve selected standalone calculations. Legacy user interfaces, vendor caches, account data, upload tools and repository histories remain separate. The original component licenses are listed in [NOTICE](../NOTICE).

## Reproduce the offline checks

```sh
cargo test --locked --offline --workspace
cargo build --locked --offline --release
python3 -B desk/tests/ibkr_feed.py target/release/chat-with-fundamentals
PYTHONPATH=desk/engines PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -B -m pytest -q -p no:cacheprovider desk/tests/engine_check
node --test desk/tests/engine_check/membership.test.js
```

The default loopback test uses a fictional TWS socket and the actual desktop executable. It checks the permitted messages, FX price changes, delayed data, permission errors, depth resets, cancellation, lost connections and desktop guards. Verify each licensed market independently.
