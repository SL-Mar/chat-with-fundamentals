# Chat with Fundamentals · CWF v3.1

CWF is a local Rust trading station for US and French equities. Find a breakout, inspect the chart and company accounts, then compare six trading rules on the same stock. Connect Interactive Brokers for **read-only market data**. CWF cannot place orders.

**[Build v3.1 from source](#build-from-source)** · [Illustrated walkthrough](docs/STATION-V31.md) · [Connect IBKR](docs/TRADING-STATION.md) · [Stable Linux download v3.0.1](#run-the-linux-executable)

![CWF v3.1 station showing the fictional LUMEN chart, dated events, watchlist, company results and daily levels](docs/station/station.png)

*The running v3.1 desktop, populated with fictional data. The [screenshot generator](examples/station_screenshots.py) uses a temporary profile, simulated public quotes and a simulated broker feed.*

## Which version should I open?

| Version | How to start | What opens |
| --- | --- | --- |
| **v3.1** · experimental · `3.1.0-dev.1` | [Build the current source](#build-from-source) | The station shown above. Select **Workspace** for Chat, saved Views, custom rules and data setup. |
| **v3.0.1** · stable Linux build | [Download the release](https://github.com/SL-Mar/chat-with-fundamentals/releases/tag/v3.0.1) | The classic workspace. The station and IBKR feed first appear in v3.1. |
| **Offline demo** · no installation | [Download the HTML demo](docs/try-cwf.html) with **Download raw file** and open it locally | Practice ranking 16 fictional companies in the classic interface. No key required. |

## From a breakout to a paper test

### 1. Check what triggered the match

Select **Scanner** and **1D** or **1H**. Check the session date and coverage above the cards. The scanner compares each close with earlier bars, counts all matches and shows the five furthest above each threshold.

![Six breakout screens for two fictional lists, with LUMEN at the top of Gap and hold](docs/station/scanner.png)

Look at **LUMEN.US**. One close, **105.40**, produces three different percentages.

| Reading | Reference | What changed |
| --- | ---: | --- |
| Station **+9.09%** | 96.62 | Change from the previous close |
| Gap and hold **+8.24%** | 97.38 | Distance above the previous high. Even the day’s low of 98.71 stayed above it. |
| Bollinger squeeze **+2.39%** | 102.94 | Distance above the previous upper band after a period of narrow bands |

Select a row to inspect the stock. Turn **Levels** and **Events** on to see repeated pivots and dated news or filings. For a different screen, choose **Build custom rules**, review the generated filters and save a rule to rerun on local data.

### 2. Compare the same dates and execution rules

**Paper lab** starts every strategy and its buy-and-hold comparison at 100. The stock just closed above its 20-bar high. The card says **Buy next open**, so that new entry has yet to earn a return. The strategy finished at 111.65 while buy and hold finished at 117.89.

![Paper lab showing six automatic strategies, their equity curves, signal dates, trade counts and drawdowns](docs/station/paper-lab.png)

Check drawdown and turnover alongside the final value. The VWAP example made 58 entries and 58 exits. Its curve excludes fees, slippage, dividends and tax. Switch to **1H** to run the same rules on hourly bars.

### 3. Examine the range of outcomes

Open **Research** for accounts, valuation, headlines and 10,000 simulated paths. The 63-session example has a median ending price of 110.74, yet 35.2% of simulated paths end below 105.40. Those numbers describe resampled history. New market conditions can produce outcomes outside the bands.

![Fictional LUMEN research with a 63-session price distribution, quarterly trends, valuation and dated headlines](docs/station/research.png)

[See the resampling method and data checks](docs/STATION-V31.md#per-stock-monte-carlo-in-research) · [Explore custom rules, financial screens and replays](docs/RESEARCH.md)

## Which prices am I looking at?

![Dashboard with fictional index and sector performance, commodity futures, currencies, Treasury yields, news and the exchange calendar](docs/station/dashboard.png)

Seven of eleven sector ETFs are up. The header’s **+42.0 bp** measures something different. Subtract the US 2-year Treasury yield (3.72%) from the 10-year yield (4.14%) to get the slope between those maturities. Check the date on each series before comparing markets.

| Surface | Data and timing | What to check |
| --- | --- | --- |
| [Dashboard](docs/STATION-V31.md#read-the-dashboard) | Public quotes and news, saved Treasury yields, exchange sessions | Quotes can be delayed. Select a row for its source and timestamp. |
| [EODHD archives](docs/UNIVERSES.md) | Saved daily and hourly prices. Weekly charts aggregate daily bars. | Check for stale dates and gaps. Scanner, Paper lab and Research continue to use saved prices while IB Live is selected. |
| [IB Live](docs/TRADING-STATION.md) | TWS or IB Gateway quotes, optional stock depth and prints | The socket and the quote have separate statuses. Check each symbol’s permissions. Minute candles accumulate during the subscription. |

![IB Live with a simulated bid and ask, one-minute candles, five depth levels and fictional trades marked DEMO](docs/station/ibkr.png)

*Simulated feed. LUMEN has a quote while ATLAS shows Delayed. The two rows share one connection. Switch back to archives for historical prices. Use the TWS connection button to disconnect.*

## Build from source

Use Rust 1.89 or newer, a C compiler for bundled SQLite and a browser. Linux is the tested platform.

```sh
git clone --branch main --depth 1 https://github.com/SL-Mar/chat-with-fundamentals.git
cd chat-with-fundamentals
cargo build --release --locked
./target/release/chat-with-fundamentals --version
./target/release/chat-with-fundamentals --station
```

The desktop opens a private browser tab on this computer. Keep the full session URL private. Use **Quit CWF** or Ctrl+C to stop the server. Closing the tab alone leaves it running.

- **New profile** · Empty charts mean the profile has no saved bars. Use **Workspace → Settings → Manage keys** for EODHD, then **Universes** to review membership, history and cost. A smaller [personal list](docs/WORKSPACE.md#rank-your-stocks) is a useful first test of the classic workspace.
- **Existing lists** · **Update universe** previews missing US and French daily and hourly prices. Check the estimate before confirming a purchase. Starting CWF installs no automatic download schedule.
- **Local AI** · [Ollama is optional](docs/WORKSPACE.md#enable-local-ai). The header shows availability. Rules and numerical studies work without a model. Review generated text against the underlying dates and figures.
- **Classic startup** · Use `--desktop` for the workspace. For a temporary practice database, run `python3 examples/try_cwf.py` after building.

[Compare EODHD plans](https://eodhd.com/pricing?via=slmar) · Affiliate link. I may earn a commission on eligible subscriptions. Check API credits and exchange coverage before subscribing.

## Run the Linux executable

The stable **v3.0.1** build opens the classic workspace. Download the [Linux x86-64 archive](https://github.com/SL-Mar/chat-with-fundamentals/releases/download/v3.0.1/CWF-3.0.1-linux-x86_64.tar.gz) and its [SHA-256 checksum](https://github.com/SL-Mar/chat-with-fundamentals/releases/download/v3.0.1/CWF-3.0.1-linux-x86_64.tar.gz.sha256) into the same directory. It requires glibc 2.39 or later, the GCC runtime, a browser and `xdg-open`.

```sh
sha256sum --check CWF-3.0.1-linux-x86_64.tar.gz.sha256 &&
tar -xzf CWF-3.0.1-linux-x86_64.tar.gz &&
./CWF-3.0.1/CWF
```

Choose **Try the offline demo** for fictional data. [Classic workspace guide](docs/WORKSPACE.md) · [Worked examples](docs/WORKFLOWS.md) · [v3.0 release notes](docs/RELEASE-3.0.md)

## Privacy and documentation

Keep keys, browser session links, research archives and broker screenshots outside the repository. Local keys and research files are unencrypted. Public market requests are enabled by default. In v3.1, `CWF_NO_PUBLIC_QUOTES=1` disables the public board requests, `CWF_NO_QUOTES=1` also disables broker access and `CWF_NO_MODEL=1` disables model calls. Review any paid import or hosted request separately.

| I want to… | Read |
| --- | --- |
| Follow a stock across all six station screens | [Station guide](docs/STATION-V31.md) |
| Check a stale quote, depth permission or TWS connection | [Interactive Brokers guide](docs/TRADING-STATION.md) |
| Understand membership, history and credit estimates | [Universes](docs/UNIVERSES.md) |
| Build custom layouts and inspect ranking logic | [Workspace](docs/WORKSPACE.md) · [View SDK](docs/VIEW-SDK.md) |
| Protect credentials, reproduce screenshots or verify a package | [Privacy and publication checks](SECURITY.md) · [Build and verification](docs/BUILD.md) |

[Apache 2.0](LICENSE.md) · [Component notices](NOTICE) · [Legacy source](legacy/v2/)
