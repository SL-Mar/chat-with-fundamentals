# CWF View SDK

A View stores the instructions to recompute its blocks from the data available when opened. Each saved revision has an ordered program. Chat, the manual block editor and the local compiler share [Rust validation](../src/views.rs). A generated View has at most 12 blocks. A manually edited View can hold 24.

## Example

Ask “Compare the French and US markets YTD on a common base.” CWF can create this program directly from either Chat or a company question.

```json
{
  "name": "France vs US · YTD",
  "blocks": [
    {
      "kind": "comparison",
      "area": "fr",
      "count": 5,
      "days": 0,
      "symbols": ["CAC.PA", "SPY.US"],
      "interval": "1D",
      "width": "full",
      "appraisal": false
    }
  ]
}
```

The renderer loads both price series and passes dated closes to the [comparison study](../src/sdk.rs). YTD requires a shared close within ten days before January 1 and at least one shared observation during the year. Each line is scaled by its own initial close. Gaps are never filled. The two example instruments are ETF proxies for the markets. No currency conversion, dividends or adjustment for differences in closing times is applied.

For a shorter example, ask “Compare the French and US markets on a common base over 63 sessions.” The block uses `days: 63` and needs 64 shared closes. See [the worked comparison](WORKFLOWS.md#compare-france-and-the-us).

## Block fields

| Field | Constraints |
| --- | --- |
| `kind` | One of the operations below |
| `area` | `fr` or `us`. Named Universe blocks also support `it`, `be` and `nl`. |
| `universe` | Existing list ID for a momentum or financial ranking, for example `it-100-10` for ITA 100 with ten years |
| `factors` | Financial ranking only. Set `metric`, `descending`, `limit` and `filters`. Each filter contains `field`, `op` and a numeric `value`. |
| `count` | 1 through 10, normally 5 |
| `days` | Lookback or horizon for the chosen operation, normally 21 |
| `symbols` | Exchange-qualified symbols. Empty on a linked block means follow the selection. |
| `interval` | `1D`, `1W`, `1M`, `1h` or a supported SPY minute interval |
| `width` | `full` or `half` |
| `size` | Optional object with `span` of 2, 3, 4 or 6 columns and `height` of 0 for automatic sizing or 180 through 1600 pixels |
| `appraisal` | Optional boolean for qualitative analysis of the source block |
| `note` | Up to 2,500 characters, only for a note |

| Operations | Inputs |
| --- | --- |
| `longs`, `shorts` | 5 or 21 sessions. Use the whole market or up to 30 unique symbols on one exchange. |
| `candles` | One linked or explicit instrument. Hourly candles read the selected security’s saved Universe history. Minute bars require explicit SPY.US at 5m, 15m or 30m. SPY can also aggregate its saved minute bars to 1h. |
| `fundamentals`, `news`, `risk` | A linked stock or one symbol |
| `simulation` | A linked stock or one symbol and 2 through 5 sessions |
| `factors` | A named Universe and a validated financial ranking with 1 to 20 results and up to five numeric filters. See [field definitions](../src/universe/factors.rs). |
| `pairs` | Two distinct symbols and 20, 60, 120 or 252 sessions for the [spread and ratio study](../src/pairs.rs) |
| `comparison` | Two distinct symbols and 0 for YTD or 21, 63, 126 or 252 sessions |
| `forex` | One to ten currency pairs such as EURUSD.FOREX |
| `heatmap` | 1, 5 or 21 sessions |
| `watchlist` | One to ten symbols |
| `briefing`, `macro`, `study`, `note` | No symbols |

## How the View builder works

Common commands use a direct parser. With Ollama, the selected local model first decides whether it can build a View. A second structured call compiles a complete program.

**AI View** uses a separate, optional [OpenRouter compiler](../src/views/coder.rs). A local preview constructs the outbound input from the request, active market and an explicit list of layout fields. A confirmed call asks for one complete [structured response](https://openrouter.ai/docs/guides/features/structured-outputs) with a build decision, message, name and blocks. If a capability is missing the model can return a clarification with no blocks. The API accepts only the models offered by CWF. The desktop app uses a fixed endpoint, no redirects and no automatic retries. Opening a saved View does not invoke OpenRouter.

Both routes return a program using the same operations. Rust checks it before saving. Personal list membership is edited manually. Private note text is removed before compilation and restored on the computer. Existing block sizes are retained when a matching block survives an edit.

The language has no operation for shell commands, SQL, arbitrary JavaScript, URLs, credential access, paid imports or orders. CWF requires a separate user action to request a paid feed. A new calculation needs a coded study, input validation, unit tests and a renderer. The model cannot install new operations. Use **Inspect saved rules** in the block menu to check the actual program after an edit.

## Frozen questions and studies

A saved market lookup holds the original question text and a validated [market query](../src/market.rs) next to the View revision, outside the block program. The local library stores an answer excerpt in a Note and can link a watchlist to a chart. Renaming or resizing a block keeps the saved question. Removing the View removes its question in the same SQLite transaction. Opening a View never submits the saved query. **Run question** revalidates the parameters, displays the cost and waits for confirmation. **Update View** replaces the snapshot and updates a linked result list.

A Scanner tab is a separate versioned [rule definition](../src/scanner/saved.rs). It references a Universe or an explicit list, lookback, side, count, sort and numeric predicates. The model receives the request and context once. Changes to the proposal preview and every later replay use local Rust code.

## Offline checks

From the repository root with the Rust toolchain, Python and Playwright installed, run the following commands.

```sh
cargo test --locked --workspace
cargo build --locked
python3 -B desk/tests/baseline.py target/debug/chat-with-fundamentals
python3 -B desk/tests/chart_workspace.py target/debug/chat-with-fundamentals
python3 -B desk/tests/swing.py target/debug/chat-with-fundamentals
python3 -B desk/tests/desktop_setup.py target/debug/chat-with-fundamentals
```

The browser tests use temporary workspaces. The one-click credit test intercepts the request locally with a mock feed.
