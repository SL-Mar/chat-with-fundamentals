/* SLMar Quant Community. Pure functions, no storage or network access.
 * Bar layout is [ISO date, raw close, volume, adjusted close or null].
 */
"use strict";
const Quant = (() => {
  const limits = {
    capital: [1, 1000000000],
    longs: [0, 5],
    shorts: [0, 5],
    lookback: [5, 126],
    horizon: [1, 60],
    weight: [0.1, 10],
    perSector: [1, 5],
    members: [1, 5000],
    price: [0, 1e7],
    turnover: [0, 1e12],
    volume: [0, 1e10],
    latest: [0, 1e12],
    bars: [63, 126],
  };
  const defaults = {
    capital: 100000,
    longs: 5,
    shorts: 5,
    lookback: 21,
    horizon: 5,
    weight: 3,
    perSector: 2,
    members: 150,
    price: 5,
    turnover: 5000000,
    volume: 50000,
    latest: 1000000,
    bars: 100,
  };
  const markets = {
    US: { currency: "USD", name: "United States", benchmark: "SPY", venue: "US" },
    PA: { currency: "EUR", name: "Paris", benchmark: "CAC", venue: "PA" },
  };
  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  function strategy(values) {
    const rules = {};
    for (const [k, [lo, hi]] of Object.entries(limits)) {
      const n = values[k];
      check(
        Number.isFinite(n) &&
          n >= lo &&
          n <= hi &&
          (["price", "weight"].includes(k) || Number.isSafeInteger(n)),
        `Invalid ${k}. Use ${lo} to ${hi}.`,
      );
      rules[k] = n;
    }
    check(rules.longs + rules.shorts > 0, "Enable at least one side.");
    return rules;
  }
  const median = (values) => {
    const sorted = values.slice().sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[mid] : (sorted[mid] + sorted[mid - 1]) / 2;
  };
  function right(bars, date) {
    let lo = 0,
      hi = bars.length;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (bars[m][0] <= date) lo = m + 1;
      else hi = m;
    }
    return lo;
  }
  function prepare(dataset) {
    const days = new Set();
    const byId = new Map();
    for (const stock of dataset.stocks) {
      byId.set(stock.id, stock);
      for (const row of stock.bars) days.add(row[0]);
    }
    return { ...dataset, days: [...days].sort(), byId };
  }
  const value = (bar) => bar[1] * bar[2];
  const mark = (bar) => bar[3] ?? bar[1];
  function compare(a, b) {
    return a.symbol.localeCompare(b.symbol, "en") || a.id.localeCompare(b.id, "en");
  }

  // Membership for month M only reads bars through the last observed session of M-1.
  // End-of-sample status belongs exclusively to the hindsight comparison.
  function membership(data, rules, asOf, allowed = null) {
    const month = asOf.slice(0, 7);
    const before = data.days.filter((d) => d.slice(0, 7) < month).slice(-126);
    const cutoff = before.at(-1);
    const excluded = [],
      pool = [];
    const keep = allowed ? new Set(allowed) : null;
    const reject = (s, reason) => excluded.push({ symbol: s.symbol, id: s.id, reason });
    for (const s of data.stocks) {
      if (s.symbol === markets[data.market].benchmark) continue;
      if (keep && !keep.has(s.id)) {
        reject(s, "Outside selected list");
        continue;
      }
      if (before.length < 126) {
        reject(s, "Need 126 prior sessions");
        continue;
      }
      const n = right(s.bars, cutoff);
      const rows = s.bars.slice(Math.max(0, n - 126), n).filter((b) => b[0] >= before[0] && b[2] > 0);
      if (rows.length < rules.bars) {
        reject(s, "Short history");
        continue;
      }
      const last = rows.at(-1);
      if (last[0] !== cutoff) {
        reject(s, "Missing decision close");
        continue;
      }
      if (last[1] < rules.price) {
        reject(s, "Below price floor");
        continue;
      }
      const traded = median(rows.slice(-63).map(value));
      if (traded < rules.turnover) {
        reject(s, "Low turnover");
        continue;
      }
      pool.push({
        symbol: s.symbol,
        id: s.id,
        sector: s.sector,
        close: last[1],
        traded,
        bars: rows.length,
      });
    }
    pool.sort((a, b) => b.traded - a.traded || compare(a, b));
    const unique = [],
      seen = new Set();
    for (const m of pool) {
      if (seen.has(m.symbol)) {
        reject(m, "Duplicate ticker");
        continue;
      }
      seen.add(m.symbol);
      unique.push(m);
    }
    const members = unique.slice(0, rules.members);
    for (const m of unique.slice(rules.members)) reject(m, "Below rank limit");
    const survivors = unique
      .filter((m) => data.byId.get(m.id).status === "active")
      .slice(0, rules.members);
    const survivorsSet = new Set(survivors.map((s) => s.id));
    const lost = members.filter((m) => !survivorsSet.has(m.id)).map((m) => m.id);
    return {
      members,
      excluded,
      month,
      cutoff,
      prior: before.length,
      lost,
      eligible: unique.length,
      survivors,
    };
  }

  function seriesAt(stock, days, asOf, periods) {
    if (!stock || periods > days.length) return null;
    const n = right(stock.bars, asOf);
    if (n < periods) return null;
    const rows = stock.bars.slice(n - periods, n);
    if (rows.some((b, i) => b[0] !== days[days.length - periods + i] || b[2] <= 0)) return null;
    return rows;
  }
  const change = (rows, k) => 100 * (mark(rows.at(-1)) / mark(rows.at(-1 - k)) - 1);
  function candidate(stock, days, asOf, r) {
    const rows = seriesAt(stock, days, asOf, Math.max(20, r.lookback + 1, 6));
    if (!rows) return { reason: "Missing bars or volume" };
    const last = rows.at(-1),
      window = rows.slice(-20);
    const turnover = median(window.map(value));
    const volumes = window.map((b) => b[2]);
    if (last[1] < r.price) return { reason: "Below price floor" };
    if (turnover < r.turnover || median(volumes) < r.volume || value(last) < r.latest)
      return { reason: "Liquidity check" };
    // Avoid treating an unadjusted split or a broken series as momentum.
    if (rows.some((b, i) => i > 0 && Math.abs(mark(b) / mark(rows[i - 1]) - 1) > 0.4))
      return { reason: "Large price change" };
    const adv = volumes.reduce((a, b) => a + b, 0) / 20;
    return {
      id: stock.id,
      symbol: stock.symbol,
      sector: stock.sector,
      price: last[1],
      date: asOf,
      momentum: change(rows, r.lookback),
      week: change(rows, 5),
      turnover,
      shareLimit: Math.floor(Math.min(last[2], adv) * 0.001),
      adjusted: last[3] != null,
    };
  }

  function assess(picks, count, budget, cash) {
    const reasons = [];
    const exposure = picks.reduce((v, p) => v + p.shares * p.price, 0);
    if (picks.length !== count) reasons.push(`Only ${picks.length} of ${count} names qualify`);
    if (picks.some((p) => !Number.isSafeInteger(p.shares) || p.shares < 1 || p.shares > p.shareLimit))
      reasons.push("Insufficient liquidity or paper cash");
    if (!Number.isFinite(exposure) || exposure > Math.min(budget * 0.15, cash * 0.5) + 1e-6)
      reasons.push("Exposure exceeds available capital");
    return { exposure, reasons };
  }
  function screen(data, values, asOf, allowed = null, book = {}) {
    const r = strategy(values);
    check(data.days.includes(asOf), "Select an observed session.");
    const days = data.days.filter((d) => d <= asOf);
    const uni = membership(data, r, asOf, allowed);
    const cash = book.cash ?? r.capital;
    check(Number.isFinite(cash) && cash >= 0, "Invalid available paper cash.");
    const excluded = [],
      ranked = [];
    for (const member of uni.members) {
      const c = candidate(data.byId.get(member.id), days, asOf, r);
      if (c.reason) excluded.push({ ...member, reason: c.reason });
      else ranked.push(c);
    }
    const benchmark = markets[data.market].benchmark;
    const proxy = data.stocks.find(
      (s) => s.symbol === benchmark && s.bars.at(-1)?.[0] >= asOf && s.bars[0][0] <= asOf,
    );
    const base = seriesAt(proxy, days, asOf, 6);
    const trend = base ? { symbol: benchmark, day: change(base, 1), week: change(base, 5) } : null;
    const sides = [];
    for (const [side, count, sign] of [
      ["long", r.longs, 1],
      ["short", r.shorts, -1],
    ]) {
      if (!count) continue;
      const budget = Math.min(
        (r.capital * r.weight) / 100,
        (r.capital * 0.15) / count,
        (cash * 0.5) / count,
      );
      const pool = ranked.filter((x) => sign * x.momentum > 0.005 && !(book.held || []).includes(x.id));
      pool.sort(
        (a, b) =>
          (side === "short" ? Number(a.week >= 0) - Number(b.week >= 0) : 0) ||
          sign * (b.momentum - a.momentum) ||
          compare(a, b),
      );
      const sectors = new Map(),
        picks = [];
      for (const x of pool) {
        const sector = x.sector?.toLowerCase();
        if (sector && sectors.get(sector) >= r.perSector) continue;
        sectors.set(sector, (sectors.get(sector) || 0) + 1);
        picks.push({ ...x, shares: Math.min(x.shareLimit, Math.floor(budget / x.price)) });
        if (picks.length === count) break;
      }
      const { reasons, exposure } = assess(picks, count, r.capital, cash);
      if (side === "short" && picks.some((p) => p.week >= 0)) reasons.push("Five-session rebound");
      const sizingOK = reasons.length === 0;
      if (!trend) reasons.push(benchmark + " trend missing");
      else if (sign * trend.day <= 0 || sign * trend.week <= 0)
        reasons.push(benchmark + " trend opposes this side");
      if (picks.some((p) => !p.sector)) reasons.push("Sector coverage incomplete");
      if (data.source === "demo") {
        if (data.market === "PA" && side === "long") reasons.push("Simulated downside news flag");
      } else {
        reasons.push("News, corporate events and policy dates require review");
        if (side === "short") reasons.push("Opening quotes, borrow and margin unverified");
      }
      sides.push({
        side,
        count,
        picks,
        reasons,
        exposure,
        sizingOK,
        pricePass: sizingOK,
        status: reasons.length ? "NO-GO" : "GO",
      });
    }
    return { asOf, uni, ranked, excluded, sides, trend, rules: r };
  }
  return {
    limits,
    defaults,
    markets,
    check,
    median,
    right,
    strategy,
    prepare,
    membership,
    screen,
    assess,
  };
})();
if (typeof module !== "undefined") module.exports = Quant;
