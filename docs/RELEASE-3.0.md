# Chat with Fundamentals v3.0.1

A local Rust workspace for discretionary swing trading. Start in Chat, inspect a chart, then save the question or the exact rules you want to run again.

[Illustrated examples](https://github.com/SL-Mar/chat-with-fundamentals/blob/v3.0.1/docs/WORKFLOWS.md) · [Installation and privacy](https://github.com/SL-Mar/chat-with-fundamentals/blob/v3.0.1/README.md) · [Universe coverage and API costs](https://github.com/SL-Mar/chat-with-fundamentals/blob/v3.0.1/docs/UNIVERSES.md)

## Install on Linux

Download **CWF-3.0.1-linux-x86_64.tar.gz** and its **.sha256** file from the release assets. The prebuilt version needs x86-64 Linux, glibc 2.39 or later, the GCC runtime, a browser and `xdg-open`. Run these commands in the download folder.

```sh
sha256sum --check CWF-3.0.1-linux-x86_64.tar.gz.sha256 &&
tar -xzf CWF-3.0.1-linux-x86_64.tar.gz &&
./CWF-3.0.1/CWF
```

Archive SHA-256 is `40815d046d78a4053cf0fbfb1d75d98e647abca88141697c5bc55c03c382c5ce`.

CWF opens a private local browser session. Keep its full address private. Choose **Try the offline demo** for fictional prices or **Use your own data** to connect EODHD. The download includes no account keys, personal market histories or model weights.

## Three ways to start

- In the demo, open **Why this rank?** for `LIRIO.US`. A gain of 14.99% fails two liquidity checks.
- In Chat or a company question, ask **What are the 5 best candidates for swing trading in FR market tomorrow?** CWF checks closing data first. If the close is missing, review the update cost or inspect a clearly dated historical screen.
- In Scanner with a year of daily data, enter **3 longs within 3% of their 52W high**. Rust checks the highest daily high across the last 52 weeks, includes exactly 3% and orders the closest names first. Previously saved screens keep their original definitions. Make a new tab to replace a 20-session closing-high rule.

## What changed

- View the latest expected close, inspect exact gaps, retry only missing daily bars or review an update across all Universes.
- Switch between **1D** and **1H** in Scanner and company charts. The hourly display uses stored data.
- Rank a named Universe by saved financial metrics. Open a Piotroski score for nine checks and their filing dates. Ask **Research: momentum** for local sources and optional hypothesis extraction.
- Inspect an Engle-Granger test alongside both return correlations on a pair. Backtest frozen US and French tabs with a separate historical monthly archive. These are exploratory tests. The archive can have different membership and incomplete delisting coverage. Read the [research and validation guide](https://github.com/SL-Mar/chat-with-fundamentals/blob/v3.0.1/docs/RESEARCH.md).

- **Chat and Market briefing** show dated indexes, futures outside cash hours, cash opening times, sectors, commodities, currencies and highlighted news. Local Ollama can summarize market conditions.
- **Scanner** displays selection rules, exclusions, coverage and the ranking date. Ollama can propose custom filters. Saved rules run locally in Rust.
- **Universes** includes US 1000 and FR 600. Create other lists by market capitalization. **Update** previews the cost. **Confirm download** can use substantial EODHD credits.
- **Charts and Views** include daily candlesticks, three support and resistance grades, dated news, close-based alerts, volume profile, anchored VWAP and stored hourly bars. Add, move, resize and remove linked blocks. Optional OpenRouter requests require individual review.

## Upgrading and limits

Quit the previous desktop session from **Settings**. Back up your private settings and data folders before replacing the executable. Launch with the same profile to reuse keys and Views. The Journal and More tools sections have been removed from the workspace. Older records stay in place.

This release provides a Linux executable and source code. CWF does not stream prices or submit orders. Automatic public market requests can be disabled with `CWF_NO_QUOTES=1`. Cash calendars cover 2026 and 2027. Historical depth depends on venue and subscription. A green Universe certifies the latest daily close only.
