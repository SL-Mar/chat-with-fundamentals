# CWF research tools

For a single stock in v3.1, open [Station → Research](STATION-V31.md#interpret-the-research-panel) to see quarterly results, news and 5, 21 or 63-session simulations together. This guide covers the additional research tools available under **Workspace**.

The examples use fictional data. A screen describes the records that satisfy a rule. It cannot tell you whether the next trade will be profitable.

## Rank financial strength

Ask **Top 5 by Piotroski F-score in ITA 5** after creating and updating an Italian Universe of five. Substitute your own list, for example **FR 600**. A block ranks only that list’s saved accounts. The table shows how many members have all inputs, when their records were saved and how many pass the conditions. Select a score to inspect each calculation. Try **Piotroski F-score for LUMEN.MI** with a matching saved company.

![Five fictional Italian members with four complete scorecards and an incomplete record](factors.png)

The nine checks adapt [Piotroski’s financial strength study](https://www.ivey.uwo.ca/media/3775523/value_investing_the_use_of_historical_financial_statement_information.pdf). The original study investigates high book-to-market firms. CWF does not apply that restriction automatically. Each passed check contributes one point. If an operand is absent, CWF withholds the total.

| Group | Checks |
| --- | --- |
| Profitability | Positive net income over opening assets, positive operating cash flow over opening assets, rising return on assets and cash return above accounting return |
| Funding | Lower long-term debt over average assets, higher current ratio and no increase in shares outstanding |
| Efficiency | Higher gross margin and higher revenue over opening assets |

The [calculation](../src/accounts.rs) uses net income and changes in shares outstanding as proxies. Buybacks, corporate actions, restatements and differing accounting conventions can affect them. Comparing consecutive years with opening assets requires three annual balance sheets. Check the filing dates. A saved snapshot can contain later revisions, so this score is unavailable in the historical replay.

Other examples include **Top 3 by P/E in US 1000** and **Top 5 by ROE in BEL 20**. Create a custom list before asking for it. For a combined request, try **Top 5 by ROE with price to earnings below 18 and profit margin above 10 percent in FR 600** with a local Ollama model. Check the interpreted thresholds and ranking direction above the rows. [Rust](../src/universe/factors.rs) applies numeric filters to locally stored members and breaks ties by ticker. It excludes missing fields, nonpositive P/E and P/B, and reported dividend yields outside the open interval from 0% to 15%. That last screen is an outlier guard. It does not validate distribution amounts.

## Read the two legs of a pair

In the practice workspace, ask **Compare LUMEN.US and ASTER.US over 60 sessions.** Select **Test details & costs** and compare the same pair on 120 sessions. A common currency and comparable trading hours make the interpretation easier. CWF does not convert currencies.

![Fictional pair with a spread, bands, two return correlations and a cointegration test](demo-pairs.png)

1. **Check the data.** The engines align dates and use the same price basis for both legs. Inspect the raw or adjusted label. Corporate actions can distort raw prices.
2. **Read the fit.** CWF regresses the first price on the second with an intercept. The slope is the hedge ratio β. The displayed spread is A − βB. The z-score compares the latest spread with its fitted mean and population standard deviation. The newest shared close is excluded from fitting, bands and the residual test. Reversing the legs generally changes the fit.
3. **Separate co-movement from reversion.** Pearson correlations use daily simple returns over the selected window and the latest 20 sessions, including the newest return. The Engle-Granger test instead asks whether the fitted residual rejects a unit root, assuming both price series are integrated of order one. CWF does not verify that assumption. A high correlation alone cannot establish reversion.
4. **Read uncertainty.** The residual regression has no extra constant. AIC selects the lag on a common sample before a refit on all usable observations. Critical values use [MacKinnon’s table 2 for two series with a constant](https://econ.queensu.ca/faculty/mackinnon/working-papers/qed_wp_1227.pdf). A statistic below the 5% critical value rejects the no-cointegration null at that level. This is not a probability that the pair will profit. The 20-session window is too short. Degenerate fits are withheld.
5. **Compare costs.** Half-life is shown only when the 5% test passes and the estimated AR(1) slope lies strictly between 0 and 1. Enter a total round-trip cost in basis points of gross exposure. The remaining distance to the fitted mean is hypothetical. Borrow, liquidity, tax, structural breaks and the risk of searching many pairs remain.

The [Rust implementation](../src/pairs/engle_granger.rs) was compared with [statsmodels coint](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.coint.html) 0.14.6 on six synthetic fixtures. A [Stanford class project](https://web.stanford.edu/class/msande448/2020/Final_presentations/gr1.pdf) discusses pairs strategies. The [distance method studied by Gatev and colleagues](https://www.nber.org/papers/w7032) is a different formation rule.

## Replay a frozen rule

1. Configure a [local historical archive](WORKSPACE.md#optional-existing-archives). It must include trading sessions, monthly membership, prices, sectors, dividends and splits. The regular Universe download contains the current selection. It does not build historical membership.
2. Open **Scanner**, select US 1000 or FR 600 and freeze a supported rule. For example, try **3 longs within 3% of the 20D high, highest volume ratio first**. Open the saved tab and choose **Backtest**.
3. Select 2, 3 or 5 sessions and 0 to 100 basis points **per side**. Choose **Run locally**. Check the dates, archive membership range, aligned count and positions. Expand the decisions and fill ledger to audit the run. The screenshot uses a small fictional archive.

![Illustrative replay on a fictional twelve-member archive with assumed costs](replay.png)

The [daily engine](../src/scanner/replay.rs) looks at up to 126 recent holding sessions, aligned to complete holding cycles. At each signal close, the scanner uses that month’s archived membership and bars through the signal date. A 52-week filter also requires the longer high-price history. It does not consult the newly downloaded live list. Start with 100,000 units of cash. Whole shares are sized at the signal close, capped at 3,000 units per name and subject to the scanner size limit. Overnight gaps can change actual exposure.

Enter at the next available scheduled open and exit at the open after the selected number of sessions. Re-entering the same name incurs both fills. Fees apply to the absolute traded value of every fill. Holders entering the ex-date receive cash on longs and owe it on shorts. The curve marks positions at the close and ends with cash after the final exit. Missing sessions, missing membership for a signal, unverified prices or an unresolved split on a held name can prevent a result. A blocked position is never silently discarded.

**Limits.** The monthly archive can differ from the current Universe and can be smaller. Check how constituents were chosen, when that choice was known, historical classifications, inactive securities and delisting proceeds. A membership date alone does not establish a survivorship-free test. The replay has no intraday paths, stop fills, borrow constraints, funding costs, slippage or market impact. There is no fundamental snapshot replay. A universe with poor data coverage can give a misleading result even if the replay finishes. See [QuantConnect’s research guidance on bias](https://www.quantconnect.com/docs/v2/writing-algorithms/key-concepts/research-guide).

### Execution cross-check with QuantConnect

An independent local harness used QuantConnect.Common 2.5.18356, [EquityFillModel](https://www.quantconnect.com/docs/v2/writing-algorithms/reality-modeling/trade-fills/supported-models/equity-model), MarketOnOpenOrder and SecurityPortfolioModel.ProcessFill with regular New York market hours. It supplied identical synthetic data, zero slippage, signed quantities and a fee of five basis points per fill. The first cycle bought 150 at 20 and sold at 23. The second sold short 120 at 22 and covered at 27. Both systems started at 100,000.

| Item | CWF and QuantConnect |
| --- | ---: |
| Opening fills compared | 4 |
| Daily equity observations compared | 12 |
| Total fees | 6.165 |
| Final cash and equity | 99,843.835 |

This checks fill arithmetic, cash, positions and daily marks for the fixture. The fee was supplied explicitly. It does not validate the data, signal selection, historical membership or profitability. The [regression tests](../src/scanner/replay.rs) include the synthetic prices, expected marks, a future-price change, a split and an unavailable exit. Run `cargo test --locked --lib scanner::replay::tests` to repeat them without a brokerage account.

## Turn a passage into a hypothesis

In desktop Chat, enter **Research: 52-week high momentum**. The local [SQLite FTS5 index](https://www.sqlite.org/fts5.html) ranks matching terms with BM25 and gives title matches more weight. It contains five original summaries with links to their sources. It does not download journal articles. **Add an excerpt** stores text you are authorized to use in the local workspace. **Remove excerpt** removes it from the search index.

With a local model selected, choose **Extract hypothesis** on a relevant passage. The model receives that passage. CWF requires a supporting quote found exactly in the selected text and shows a proposed test and failure risk. The quotation check cannot establish that the interpretation is correct. The result runs no code and changes no rules.

For example, compare the [52-week high momentum paper](https://onlinelibrary.wiley.com/doi/10.1111/j.1540-6261.2004.00695.x) with the [local high-price definition](WORKFLOWS.md#screen-for-a-52-week-high). Preselect a holding horizon, benchmark and cost assumption before testing. A five-session variant requires its own validation. Keep an untouched later period for checking that decision.

[Return to CWF](../README.md)
