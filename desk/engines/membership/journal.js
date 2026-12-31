"use strict";
// Journal entries are self-contained. Rechecking an old observation never
// replaces its opening prices, members, strategy or already settled outcome.
const Journal = ((Q) => {
  function snapshot(dataset, profile, run, side, stamp) {
    const card = run.sides.find((x) => x.side === side);
    Q.check(card && card.picks.length, "No names to record.");
    return JSON.parse(
      JSON.stringify({
        stamp,
        source: dataset.source,
        market: dataset.market,
        dataId: dataset.id,
        name: dataset.name,
        profile: profile.name,
        strategyId: profile.id,
        rules: run.rules,
        entry: run.asOf,
        cutoff: run.uni.cutoff,
        membership: run.uni.members.map((m) => m.id),
        trend: run.trend,
        ...card,
      }),
    );
  }
  function evaluate(entry, data, through = data.days.at(-1)) {
    Q.check(data.id === entry.dataId && data.market === entry.market, "Wrong universe.");
    const dates = data.days.filter((d) => d > entry.entry && d <= through);
    const complete = dates.length >= entry.rules.horizon;
    const day = dates[Math.min(dates.length, entry.rules.horizon) - 1];
    if (!day) return { state: "Waiting", day: entry.entry, pnl: 0, ret: 0 };
    const sign = entry.side === "long" ? 1 : -1;
    const changes = [];
    for (const pick of entry.picks) {
      const stock = data.byId.get(pick.id);
      if (!stock || stock.symbol !== pick.symbol) return { state: "Missing listing", day };
      const index = Q.right(stock.bars, entry.entry) - 1;
      const start = stock.bars[index];
      if (!start || start[0] !== entry.entry || start[1] !== pick.price)
        return { state: "Revised history", day };
      const bars = stock.bars.slice(index + 1, index + 1 + Math.min(dates.length, entry.rules.horizon));
      if (bars.at(-1)?.[0] !== day || bars.some((b, i) => b[0] !== dates[i] || b[2] <= 0))
        return { state: "Missing close", day };
      if (bars.some((b, i) => Math.abs(b[1] / (i ? bars[i - 1] : start)[1] - 1) > 0.4))
        return { state: "Review price jump", day };
      const exit = bars.at(-1)[1];
      changes.push({
        symbol: pick.symbol,
        exit,
        ret: sign * 100 * (exit / pick.price - 1),
        pnl: sign * pick.shares * (exit - pick.price),
      });
    }
    return {
      state: complete ? "Closed" : "Open",
      day,
      changes,
      pnl: changes.reduce((a, b) => a + b.pnl, 0),
      ret: changes.reduce((a, b) => a + b.ret, 0) / changes.length,
    };
  }
  function settle(entries, data) {
    for (const e of entries) {
      if (e.dataId !== data.id || e.outcome?.state === "Closed") continue;
      e.outcome = evaluate(e, data);
    }
  }
  function visibleOutcome(entry, data, asOf) {
    return entry.outcome.day > asOf ? evaluate(entry, data, asOf) : entry.outcome;
  }
  function account(entries, dataId, profileId, capital, asOf, data = null) {
    const trades = entries.filter(
      (e) => e.dataId === dataId && e.strategyId === profileId && e.transaction,
    );
    const closed = trades.filter((e) => e.outcome?.state === "Closed" && e.outcome.day <= asOf);
    const pending = trades.filter((e) => e.entry <= asOf && !closed.includes(e));
    const realized = closed.reduce((x, e) => x + e.outcome.pnl, 0);
    const reserved = pending.reduce((x, e) => x + e.exposure, 0);
    const marked = pending
      .map((e) => (data ? visibleOutcome(e, data, asOf) : e.outcome))
      .filter((o) => o.day === asOf && Number.isFinite(o.pnl));
    const unrealized = marked.length === pending.length ? marked.reduce((x, o) => x + o.pnl, 0) : null;
    return {
      realized,
      reserved,
      unrealized,
      capital,
      cash: Math.max(0, capital + realized - reserved),
      held: pending.flatMap((e) => e.picks.map((p) => p.id)),
      future: trades.some((e) => e.entry > asOf),
      open: pending.length,
      closed: closed.length,
    };
  }
  function record(entries, entry, data, transaction = false) {
    const existing = entries.find(
      (x) =>
        x.dataId === entry.dataId &&
        x.strategyId === entry.strategyId &&
        x.entry === entry.entry &&
        x.side === entry.side,
    );
    Q.check(!existing, "Already recorded for this date and strategy. Open the journal.");
    const a = account(entries, data.id, entry.strategyId, entry.rules.capital, entry.entry);
    if (transaction) {
      Q.check(!a.future, "Use a later date or a new strategy to run a different history.");
      Q.check(entry.sizingOK, "The selection must pass size and liquidity checks for a paper replay.");
      Q.check(!entry.picks.some((p) => a.held.includes(p.id)), "An existing position overlaps.");
      Q.check(
        !Q.assess(entry.picks, entry.count, entry.rules.capital, a.cash).reasons.length,
        "Paper checks failed.",
      );
    }
    return { ...entry, transaction, outcome: evaluate(entry, data) };
  }
  return { snapshot, evaluate, settle, account, record, visibleOutcome };
})(typeof module !== "undefined" ? require("./core.js") : Quant);
if (typeof module !== "undefined") module.exports = Journal;
