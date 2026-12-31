# CWF worked examples

For the **v3.1 station**, start with [a breakout, a paper test and a Monte Carlo comparison](STATION-V31.md). The ten examples below use **Workspace** in v3.1 and the classic interface in the [stable v3.0.1 release](../README.md#run-the-linux-executable).

Start with the outcome you want. All screenshots and example prices on this page are fictional. CWF does not submit orders.

| Goal | Start in | What you need |
| --- | --- | --- |
| [Explain an exclusion](#explain-an-exclusion) | Offline demo | A browser |
| [Prepare a French shortlist](#prepare-a-french-shortlist) | Chat or a company question | FR 600 daily data or the practice workspace |
| [Screen for a 52-week high](#screen-for-a-52-week-high) | Scanner | A full year of daily highs |
| [Turn a sentence into a Scanner tab](#turn-a-sentence-into-a-scanner-tab) | Scanner | Local Ollama and daily prices |
| [Review a setup and place an alert](#review-a-setup-and-place-an-alert) | Scanner chart | Daily prices, plus optional news |
| [Build a linked weekly chart](#build-a-linked-weekly-chart) | Views | A momentum list or watchlist |
| [Compare France and the US](#compare-france-and-the-us) | Chat | Two daily histories |
| [Inspect a pairs spread](#inspect-a-pairs-spread) | Chat | Two daily histories |
| [Check the largest Paris listings](#check-the-largest-paris-listings) | Desktop Chat | EODHD screener access |
| [Create an Italian Universe](#create-an-italian-universe) | Universes | No key to preview costs |

The [installation guide](../README.md#run-the-linux-executable) covers the Linux download, verification and first launch. Each example below identifies the data it uses. You can stop at an estimate without paying for a lookup.

## Explain an exclusion

On the welcome screen choose **Try the offline demo**. You can also download the [standalone HTML file](try-cwf.html) using **Download raw file** on GitHub and open it locally.

1. Select **Longs** and **21 sessions**. The first stock is `LUMEN.US`. Change to **5 sessions**. `POLAR.US` moves into first place and `VERDE.US` joins the top five.
2. Return to **21 sessions** and open **Why this rank?**. Choose `LIRIO.US` in the dropdown.
3. Its gain is **14.99%**. The checklist explains why it is absent from the top five.

| Check | LIRIO.US | Minimum | Outcome |
| --- | ---: | ---: | --- |
| Last close | 108.53 | 5.00 | Pass |
| Median volume over 20 sessions | 24,373 | 50,000 | Fail |
| Median turnover over 20 sessions | 2,701,375 | 5,000,000 | Fail |
| Latest turnover | 2,567,820 | 1,000,000 | Pass |

A single liquid session cannot offset the two failed median tests. Change to **Shorts** to see how the sort changes.

![Fictional LIRIO.US with the failed volume and turnover checks](demo-audit.png)

### Practice with the full interface

The standalone demo has 16 fixed examples. The full practice workspace uses a different, generated dataset with 220 sessions per market. From the [source checkout](../README.md#build-from-source), after the release build, use Python 3.11 or later.

```sh
python3 examples/try_cwf.py
```

Look for the **Practice** banner. The French shortlist, linked chart, paired spread and 63-session comparison work here. A full 52-week scan needs more history. Ctrl+C in the terminal ends the practice process and discards its temporary Views. Start the regular executable to use your own workspace.

## Prepare a French shortlist

Paste this into **Chat** or a question box on a stock such as `FR.PA`.

> What are the 5 best candidates for swing trading in FR market tomorrow?

“Tomorrow” means preparation for the next session. The default is **up to five longs by 21-session momentum**. The ticker on the open chart does not limit this market request. No model or paid lookup is needed.

1. Check the date first. The regular app checks **FR 600** for the latest completed cash close. The practice workspace uses its smaller sample.
2. If there are no constituents or daily bars, choose **Review update** to inspect the estimate. If the last close is missing but older data exists, **Inspect** with a date opens that historical screen. **Cancel** leaves the library unchanged.
3. With some current prices, compare the aligned count with the total. Only members with the required 22 matching closes can qualify. A partial list can omit an otherwise strong candidate. [Universe status](UNIVERSES.md#reading-the-status) describes the coverage measures.
4. Open **Why these?** and enter a symbol to see the two adjusted closes, return, liquidity tests and reason for selection or exclusion. For example, 110 divided by 100 minus one gives a 10% return. A known sector can contribute at most two names per side.
5. Check the setup and dated headline in the row. The rank uses prices, volume and the documented filters. A high rank alone says nothing about whether the setup is aligned.

![Practice workspace showing five fictional French candidates with candles, financial metrics and dated news](demo-france.png)

Repeat the same question to reopen the matching single-block View. For the other direction, try **Which three US shorts for the next session by 5-day momentum?** The **5D** and **21D** settings are historical return windows.

**Example of stale data.** Suppose FR 600 shows 600 constituents, 600 with daily history, and 0 daily bars due for the latest close. The list is populated. Check the date of the last saved bar and the provider’s publication time before requesting an update. A current quote in Chat cannot fill missing daily history.

## Screen for a 52-week high

Open **Scanner**, choose **US 1000**, select **21D**, then enter the following and choose **Build rules**.

> 3 longs within 3% of their 52W high

CWF recognizes this request directly in Rust, including when Ollama is off. Check for **Below 52W high % ≤ 3** and an upward sort arrow. Smaller distances rank first. The **21D** setting still determines the momentum direction. The high uses its own window.

- The window includes the scan date and the preceding 363 calendar days. CWF requires a valid reported high for each scheduled trading date and a matching final close. It excludes incomplete histories. The preview shows the date range, session count and coverage.
- The calculation is `100 × (highest high − closing price) / highest high`. It uses reported daily highs and closes. Check corporate actions when comparing prices across a split. The high date is the most recent date that reached that value.
- The separate **Below 20D closing high %** field uses the highest closing price over 20 sessions. A tab saved with this older field keeps its original meaning. Enter the new prompt and save a new tab to use the 52-week rule.

Assume all three fictional stocks pass the other filters.

| Stock | 52-week high | Close | Below high | Result |
| --- | ---: | ---: | ---: | --- |
| A | 100 | 99 | 1% | First |
| B | 100 | 97 | 3% | Included at the limit |
| C | 100 | 96.99 | 3.01% | Excluded |

Check the preview, enter a **Tab name** such as `Near yearly highs` and select **Freeze as tab**. If no eligible history covers the full window, CWF disables saving this rule. Inspect daily coverage in **Universes**. On a saved tab, click the rule summary or **Why this rank?** to see the high date, distance and sector decisions.

[Calculation and tests](../src/scanner/year.rs) · [NYSE schedule](https://ir.theice.com/press/news-details/2024/NYSE-Group-Announces-2025-2026-and-2027-Holiday-and-Early-Closings-Calendar/default.aspx) · [Additional US closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx) · [Euronext calendars](https://www.euronext.com/en/trading/trading-hours-holidays)

## Turn a sentence into a Scanner tab

With [local Ollama enabled](WORKSPACE.md#enable-local-ai), select **US 1000** and **21D** in **Scanner**. Try this request.

> Three strongest long candidates by 21 day momentum no more than 3 percent below the high

1. Choose **Build rules**. Inspect the proposal before saving it. For this example the intended high is the **20-session closing high**.
2. Open **Edit proposed rules**. Set **Long**, **Top 3**, **Momentum %** descending and one filter for **Below 20D closing high % ≤ 3**. Remove any extra conditions. Check the refreshed match count and closing date.
3. Enter `Recent breakouts` in **Tab name** and choose **Freeze as tab**. Open it again after updating the Universe. The tab reruns those rules on local data, including the base eligibility checks and sector cap.

The model proposes a rule once. Rust evaluates it. The match count can exceed three because the limit and sector cap apply after filtering. The [ranking guide](WORKSPACE.md#where-the-rankings-come-from) and [Scanner code](../src/scanner/saved.rs) explain the two steps.

## Review a setup and place an alert

Select a row in **Scanner** and use the arrow keys to browse other names. Verify the chart date against the date of the ranking.

1. Choose **S/R**. Start with **Major only**, then switch to **All strengths**. Inspect the pivot dates. CWF may hide closely spaced lines at the current zoom. The strength reflects observed tests of a price zone.
2. Select a news marker below a candle if available. Compare the publication date and headline with the price move. A marker indicates timing. It cannot establish causation.
3. Compare **Vol** under each candle with **≈ Profile** beside the price axis. The first is reported volume per bar. The profile estimates how much traded at each price by distributing each bar’s volume across its range. Re-anchor **AVWAP** on a candle of interest.
4. Choose **Track** and click at a price on the chart. Drag the tag to change the level or select **×** to delete it. With a last close of 100, a level at 103 triggers on a later imported daily close at or above 103. An intraday high of 104 followed by a close of 102 does not trigger it.
5. Choose **Details** and ask **What would invalidate this trend over the next five sessions?** Check the data and the stated level. If available, use **Freeze as View** to keep a dated answer alongside a chart. The saved note stays fixed as chart data changes.

Workspace alerts are local and one-shot. Update saved prices to check later closes. The [v3.1 IBKR stream](TRADING-STATION.md) is separate and leaves the archive and these close-based alerts unchanged.

## Build a linked weekly chart

1. Open a momentum View. In the full practice workspace you can start with **Swing candidates** on **Chat**.
2. Right-click the canvas or click **+ Block**. Select **Candlestick**, leave **Symbol** empty, choose **Weekly**, then **Add block**.
3. Click the second ticker in the list. The chart header changes to that symbol and says **linked**. Enter a specific symbol in the block settings to pin it.
4. Drag the handle to reorder the chart. Drag a lower corner to resize it. The trash icon removes a block, and **Undo** restores the last layout in the current session.

An explicit symbol is useful for a permanent benchmark. A linked symbol lets you review one stock after another without rebuilding the View.

## Compare France and the US

In **Chat**, ask the following.

> Compare the French and US markets on a common base over 63 sessions.

CWF uses `CAC.PA` and `SPY.US` as ETF proxies. The chart needs 64 shared closes. It divides each price by that instrument’s first shared close and multiplies by 100. If the lines finish at 106 and 102, the first series leads by four percentage points.

For the current year, ask **Compare the French and US markets YTD on a common base.** You need a common year-end close within ten days before January 1 and a shared close this year. If the practice series starts too late, select **63D**. The comparison uses raw closes in listing currencies, without dividends or currency conversion. The two exchanges close at different times.

## Inspect a pairs spread

In the full practice workspace, ask the following.

> Compare LUMEN.US and ASTER.US over 60 sessions.

Open **Spread** and select **Test details & costs**. CWF fits the hedge ratio on the preceding shared closes. The spread is the first price minus the hedge ratio times the second. **Ratio** divides the first price by the second. Switch to **120D** to see how sensitive the fit is to the sample.

![A fictional two-stock spread with a fitted hedge ratio, z-score and return correlation](demo-pairs.png)

In this example the spread is 1.82 standard deviations above its fitted mean, while return correlation is only 0.01. The two observations answer different questions. A large deviation alone gives no assurance that the spread will revert. Check the residual test against its critical values and change the estimated trading costs. The [research guide](RESEARCH.md) explains the fit, cost assumptions and daily archive replay.

## Check the largest Paris listings

Connect EODHD in **Settings → Manage keys**. In desktop **Chat**, ask the following.

> What are the five biggest French caps?

Open **Inspect the request**. Check for Paris listings and market capitalization in descending order. The listing venue can include foreign issuers. If that is the scope you want, choose **Look up** after reviewing the estimate of five credits. Confirm the units, source and retrieval date in the result.

**Freeze as View** keeps the result and the exact query. **Run question** opens the review again. After another approved lookup, **Update View** replaces the snapshot. Simply reopening a View does not buy another result.

## Create an Italian Universe

Open **Universes → + Universe**. Choose Italy, **100** listings and **10** years. Choose **Create Universe**. This creates **ITA 100** locally. Unlike the US and French liquidity lists, custom Universes use reported market capitalization.

Choose **Update** to preview membership and each dataset. A new ITA 100 with no saved data is estimated at up to **2,106 credits**. Close the dialog to stop here. **Confirm download** starts the provider requests. See [coverage and estimated costs](UNIVERSES.md#estimating-credits) before downloading.

## What changes tomorrow

| Saved item | Stays fixed | Can change |
| --- | --- | --- |
| Frozen Scanner tab | Universe reference, lookback, thresholds, sort and limit | Members after reselection, eligible rows and ranks |
| Momentum View | Block settings | Dated data, matches and current chart |
| Company answer | Saved note | Linked chart and available data |
| Market lookup | Last saved snapshot and query | Result after a reviewed rerun and **Update View** |
| Alert | Selected level until edited | Trigger state after later closes become available |

[Return to installation](../README.md) · [Universe reference](UNIVERSES.md) · [View SDK](VIEW-SDK.md)
