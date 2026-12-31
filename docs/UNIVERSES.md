# Universes

## Which update do I need?

| Task | Use this control |
| --- | --- |
| First import, membership changes, accounts or headlines | **Workspace → Universes** in v3.1, or **Universes** in v3.0.1 |
| Review missing daily and hourly prices for existing US and France members | **Station → Update universe** in v3.1. Choose US, France or both. Review the target sessions, gaps and credit estimate. |
| Read quotes from a broker | [IB Live](TRADING-STATION.md) in v3.1. A broker quote never fills a historical gap. |

The [shared price updater](STATION-V31.md#a-single-archive-for-cwf-and-quantcoder) requires complete list membership and a configured EODHD key for purchases. The estimate alone requests no prices. The steps below describe the wider **Workspace** importer.

A Universe is a named set of securities and a requested history window. The desktop stores the data locally. Chat quotes and the news feed in Market briefing are independent of these downloads.

## Your first update

1. In **Settings → Manage keys**, connect EODHD or use the existing private key on this machine.
2. Open **Universes**. The first two cards are **US 1000** and **FR 600**. Choose **Update** to inspect the proposed dates, membership selection, request counts and credit estimate.
3. For an example with fewer names, create a Universe, choose Italy, set the count to 100 and keep the ten-year default. **Create Universe** adds **ITA 100** locally. It uses no credits.
4. To refresh prices and coverage, select **Update**. If the list already exists, choose **Include membership refresh** to rank the constituents again. Check the revised estimate. **Confirm download** starts the work. Leave CWF running. You can stop further requests and resume later.
5. Return to the coverage card. Check the target date and all four counts. **Inspect gaps** lists missing closes and the latest saved day for each affected listing. **Review daily gaps only** estimates a smaller request for those symbols. A successful request can still leave a gap if the provider has no valid bar for that date.

**Update all** shows a combined estimate before you confirm. CWF updates the lists in sequence and reuses shared records. If the scope would exceed the approved estimate, review a fresh estimate. Another desktop process using this build and profile cannot start a second update during the run. Keep one desktop instance open until it finishes. You can cancel further requests and review what remains later.

The separate **Archive** status in the sidebar refers to an optional historical file. Refreshing that indicator rereads local data without spending API credits. Universe updates do not rewrite that historical file.

## How membership works

| List | Selection | Target history |
| --- | --- | --- |
| US 1000 | 1,000 most liquid eligible US listings | 10 years |
| FR 600 | 600 most liquid eligible Paris listings | 10 years |
| Custom | Largest reported market capitalizations on a supported exchange | 1 to 20 years, default 10 |

Built-ins use traded value over the latest 20 completed exchange sessions. For each symbol CWF sums raw close times volume, with no contribution for missing sessions. Dividing by the same 20 sessions gives the same order. Equal totals use ticker order. Stocks and ETFs share the ranking. Membership differs from Scanner eligibility, which requires aligned bars and additional price and liquidity checks.

CWF can seed the built-ins from an existing read-only market database. The first remote selection uses the exchange listing and bulk daily files. A normal update keeps existing constituents. An empty list, an explicit membership refresh or a short list on a later close can trigger reselection. Check the **Refresh membership** line in the estimate. A shorter provider result cannot silently replace a longer saved list.

Custom lists support the US, France, Italy, Belgium and the Netherlands. CWF requests up to 1,000 listings in descending [reported market capitalization](https://eodhd.com/financial-apis/stock-market-screener-api) and filters for eligible listings on the chosen exchange. ETFs without a reported market cap can be missing. Sparse venues and incomplete provider coverage may return fewer names. A frozen screen keeps its Universe reference. A later membership refresh can therefore change which securities it considers.

## Reading the status

- **Green** means every requested constituent has a daily bar for the latest completed cash session in that market. During trading the target is normally the previous session. The target advances at the cash cutoff, including supported half days. Weekends and market holidays are skipped.
- **Incomplete membership** means the list has fewer names than requested. A missing-close count identifies members without a bar on the target day. **Stale** means there is daily history but no member has the required close. **No daily bars** means membership exists without a saved close. **Not loaded** means there are no constituents. Compare the daily count with the target. An exchange may have closed before the provider has published its bars.
- **Hourly** counts symbols with saved hourly data reaching at least the target session date. The importer skips the current unfinished hour. Hourly charts show up to the latest 2,400 bars in UTC. The history span is a separate measure of how far back the saved data starts, allowing a week around the requested date. It does not certify every intervening hour.
- **Fundamentals** counts saved metric snapshots. Available fields depend on the instrument. **News checked** counts symbols with a recorded news check, including successful checks with no headlines. The update requests up to 30 stories per symbol over seven dates. These are current snapshots, not ten years of accounts or headlines.
- CWF reuses data for the same symbol across Universes. Removing a custom list keeps the downloaded data. A saved scan referencing a removed list needs that definition again.

## Estimating credits

CWF estimates against [EODHD API limits](https://eodhd.com/financial-apis/api-limits) and displays a review before the update. A fully empty ten-year history estimates 1 credit for daily bars, 5 for hourly bars, 10 for financials and 5 for news per instrument. Selecting a built-in list from scratch estimates an additional 2,001 credits. A 100-name custom list adds 6. With this schedule the first complete requests would have the following ceilings in CWF.

| Universe | Membership | Symbol data | Estimated total |
| --- | ---: | ---: | ---: |
| US 1000 | 2,001 | 21,000 | 23,001 |
| FR 600 | 2,001 | 12,600 | 14,601 |
| ITA 100 | 6 | 2,100 | 2,106 |

For example, ITA 100 needs one exchange listing request and a screener lookup estimated at five credits, then up to 100 × (1 + 5 + 10 + 5) credits for the four datasets. This gives 6 + 2,100 = 2,106 estimated credits. A normal refresh can cost less when records are already current.

The ten-year setting is a request window. [EODHD lists one-hour historical coverage from October 2020](https://eodhd.com/financial-apis/intraday-historical-data-api) for US equities and other exchanges. A successful response may be shorter than the requested window. Daily history, hourly history, current financial metrics and recent headlines have different coverage.

These are request estimates. Provider accounting and plan limits apply. Check [hourly availability](https://eodhd.com/financial-apis/intraday-historical-data-api) for your venue. Twenty years can require two hourly requests per instrument. Newly listed companies, suspended instruments and ETFs can have limited history or missing fields.

CWF checks the plan again before the first request. It skips records that are already current, requests a full daily range when prices need updating, and overlaps the last saved hourly date when extending the hourly series. Responses are deduplicated by instrument and timestamp. Completed downloads remain available if a request is interrupted. Five consecutive coverage errors stop that job. Check your subscription and the missing records before resuming.

[Worked examples](WORKFLOWS.md) · [Back to setup](../README.md) · [Universe code](../src/universe.rs) · [Update code](../src/universe/refresh.rs) · [Scanner code](../src/scanner/saved.rs)
