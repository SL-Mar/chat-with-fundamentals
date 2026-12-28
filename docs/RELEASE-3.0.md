# Chat with Fundamentals v3.0

A local swing trading workspace for Linux x86-64. Start with two markets, ask a question and keep the rules or chart you want to use tomorrow.

## What changed

- **Chat** checks US and French indexes on entry, switches to index futures outside cash hours and shows time to the next opening. Quotes carry source times and may be delayed.
- **Scanner** turns a plain-English request into a proposed set of rules. Edit thresholds, inspect the matching stocks and freeze the screen as a tab. Rust performs subsequent rankings locally.
- **Market briefing** combines index and sector performance, volatility, commodities, foreign exchange and flagged headlines. An optional local Ollama model summarizes each market.
- **Universes** adds US 1000, FR 600 and custom lists such as ITA 100. Review data coverage and credit estimates before a manual update.
- **Views** support right-click creation, resizing, rearranging and removal. Freeze an answer with a linked chart or review a saved market query before running it again.
- **Charts** include daily candlesticks, three support and resistance grades, catalyst markers, alerts, volume profile and anchored VWAP. Saved hourly history is available through the chart interval selector.

## Install

Download `CWF-3.0.0-linux-x86_64.tar.gz` and its `.sha256` file into the same folder. Run these commands there.

```sh
sha256sum --check CWF-3.0.0-linux-x86_64.tar.gz.sha256
tar -xzf CWF-3.0.0-linux-x86_64.tar.gz
./CWF-3.0.0/CWF
```

CWF opens a private local browser session. Keep its full address private. Try the offline sample first or connect your own EODHD account in **Settings**. OpenRouter is optional and requires a separate approval for each request. No keys, market histories or model weights come with the download.

## Upgrading

Quit the previous desktop session from **Settings**. Back up your private CWF settings and data folders before replacing the executable. Launch the new executable with the same profile. Existing keys and Views stay on this machine. The Journal and More tools sections have been removed from the workspace. Older records are left in place. A paired phone needs the same build running on its host.

## Coverage and limitations

CWF does not stream prices or submit orders. A missing quote appears as unavailable. Automatic public market requests can be disabled with `CWF_NO_QUOTES=1`. The cash calendars cover 2026 and 2027. Historical depth depends on venue and subscription. A green Universe certifies the latest daily close only. **Confirm download** can consume substantial API credits.

[Installation and privacy](https://github.com/SL-Mar/chat-with-fundamentals#readme) · [Universe coverage and credit examples](https://github.com/SL-Mar/chat-with-fundamentals/blob/main/docs/UNIVERSES.md)
