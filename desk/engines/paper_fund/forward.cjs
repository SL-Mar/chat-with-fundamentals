"use strict";

// forward.mjs
var import_node_fs = require("node:fs");

// src/appraisal.ts
var policy = "screen-1";
function validRules(r) {
  return !!r && ["high", "trend", "low"].includes(r.signal) && typeof r.falling === "boolean" && [r.days, r.hold].every((x) => Number.isInteger(x) && x >= 2 && x <= 60) && [r.target, r.stop, r.volume, r.size].every((x) => Number.isFinite(x) && x >= 0) && r.volume <= 10 && r.stop <= 50 && r.target <= 100 && r.size > 0 && r.size <= 10;
}
function suggest(text) {
  const num = (re, fallback) => Number(text.match(re)?.[1] ?? fallback);
  return {
    signal: /moving average|\bsma\b/i.test(text) ? "trend" : /oversold|reversal|new low|day low/i.test(text) ? "low" : "high",
    days: num(/(\d{1,3})[ -]?(?:days?|sessions?)(?:\s+(?:closing|price))?\s+(?:high|low|moving|breakout|sma)/i, 20),
    volume: /volume/i.test(text) ? num(
      /(\d+(?:\.\d+)?)\s*(?:x|×|times)\s*(?:(?:the|normal|average|usual|median)\s+)*volume/i,
      /twice|double/i.test(text) ? 2 : 1.5
    ) : 0,
    falling: /falling volatility|volatility (?:is )?(?:falls?|falling|declining)|declining volatility/i.test(text),
    hold: num(/(?:hold (?:for )?|next |for |after )(\d{1,3})[ -]?(?:trading )?(?:days?|sessions?)/i, 20),
    stop: num(/(\d+(?:\.\d+)?)%\s*(?:stop|loss)/i, 0),
    target: num(/(\d+(?:\.\d+)?)%\s*(?:profit|gain)/i, 0),
    size: 3
  };
}
function scope(text, m, r) {
  const gaps = [];
  if (!/break[ -]?out|(?:day|session|new|previous|closing) (?:high|low)|moving average|\bsma\b|oversold|reversal/i.test(text))
    gaps.push("Describe a high breakout, a new closing low or a moving average entry before admission.");
  else if (suggest(text).signal !== r.signal)
    gaps.push("The selected entry differs from the proposed signal. Review the hypothesis and submit a matching rule.");
  if (/small[ -]?caps?|market cap|micro[ -]?caps?|capitali[sz]ation|large[ -]?caps?/i.test(text))
    gaps.push("Historical company sizes are unavailable. This test covers the liquid monthly universe. Supply dated market caps or revise the scope.");
  if (/intraday|minutes?|opening range|hourly/i.test(text)) gaps.push("Intraday signals require timestamped bars. This replay only has daily data.");
  if (/\bshort (?:sell|stocks?|shares?|the|positions?)|go short|shorting|options? spread/i.test(text)) gaps.push("Only long stock purchases are modelled.");
  if (m.market !== "fr" && /\b(french|france|paris|cac ?40)\b/i.test(text) || m.market !== "us" && /\b(us|usa|american|united states|nasdaq|s&p)\b/i.test(text))
    gaps.push("The proposed market differs from this dataset. Prepare the correct market before admission.");
  return gaps;
}
var sum = (values) => values.reduce((a, b) => a + b, 0);
function volatility(index, end) {
  const r = index.slice(end - 9, end + 1).map((v, k) => v / index[end - 10 + k] - 1);
  const mean = sum(r) / r.length;
  return Math.sqrt(sum(r.map((x) => (x - mean) ** 2)) / r.length);
}
function pick(m, r, t, a) {
  const rank = m.members[m.dates[t].slice(0, 7)]?.[a.code], today = a.bars[t];
  if (!Number.isInteger(rank) || !today || today[4] || today[2] < m.minimum || today[3] <= 0) return;
  let factor = today[5], adv = 0;
  const prices = [], volumes = [];
  for (let k = 1; k <= Math.max(r.days, 20); k++) {
    const bar = a.bars[t - k];
    if (!bar || bar[4] || bar[2] <= 0 || bar[3] <= 0) return;
    if (k <= 20) adv += bar[3] * factor / 20;
    if (k <= r.days) {
      prices.push((r.signal === "high" ? bar[1] : bar[2]) / factor);
      volumes.push(bar[3] * factor);
    }
    factor *= bar[5];
  }
  volumes.sort((a2, b) => a2 - b);
  const median = (volumes[Math.floor((r.days - 1) / 2)] + volumes[Math.floor(r.days / 2)]) / 2;
  const threshold = r.signal === "high" ? Math.max(...prices) : r.signal === "low" ? Math.min(...prices) : sum(prices) / r.days;
  const edge = (today[2] / threshold - 1) * (r.signal === "low" ? -1 : 1);
  if (edge <= 0 || today[3] < median * r.volume) return;
  return { a, rank, adv, edge, price: today[2], threshold, volume: today[3] / median };
}
function drawdown(curve) {
  let peak = curve[0], worst = 0;
  for (const x of curve) {
    peak = Math.max(peak, x);
    worst = Math.max(worst, 1 - x / peak);
  }
  return worst;
}
function returns(x) {
  return x.slice(1).map((v, i) => v / x[i] - 1);
}
function correlation(x, y) {
  const center = (v) => {
    const mean = sum(v) / v.length;
    return v.map((n) => n - mean);
  };
  const a = center(returns(x)), b = center(returns(y)), scale = Math.sqrt(sum(a.map((v) => v * v)) * sum(b.map((v) => v * v)));
  return scale < 1e-14 ? null : Math.max(-1, Math.min(1, sum(a.map((v, k) => v * b[k])) / scale));
}
function account(m, r, stress, saved) {
  const assets = new Map(m.assets.map((a) => [a.code, a]));
  const positions = /* @__PURE__ */ new Map(), fills = [];
  for (const { code, ...h } of saved?.holdings ?? []) {
    const a = assets.get(code);
    if (!a) throw Error("Missing held instrument");
    positions.set(code, { ...h, a });
  }
  let { cash, nav, peak, friction, missed, stale, braked, halted } = saved ?? {
    cash: m.capital,
    nav: m.capital,
    peak: m.capital,
    friction: 0,
    missed: 0,
    stale: 0,
    braked: false,
    halted: false
  };
  let signals = 0;
  const { costs, limits } = m;
  function fee(rank, buy) {
    return stress * (rank > m.top / 2 ? costs.thin_bps : costs.bps) / 1e4 + (buy && rank <= costs.buy_tax_top ? costs.buy_tax : 0);
  }
  function plan(t, step, allow) {
    const next = step + 1;
    const exits = /* @__PURE__ */ new Map(), buys = [];
    const sectors = /* @__PURE__ */ new Map();
    let invested = 0;
    for (const [code, h] of positions) {
      const perf = h.mark / h.entry - 1;
      const reason = halted ? "Fund brake" : r.stop && perf <= -r.stop / 100 ? "Stop at close" : r.target && perf >= r.target / 100 ? "Target at close" : next - h.since >= r.hold ? "Time exit" : "";
      if (reason) exits.set(code, reason);
      invested += h.shares * h.mark;
      sectors.set(h.a.sector, (sectors.get(h.a.sector) ?? 0) + h.shares * h.mark);
    }
    if (!halted && allow && (!r.falling || volatility(m.index, t) < volatility(m.index, t - 10))) {
      const candidates = m.assets.map((a) => positions.has(a.code) ? void 0 : pick(m, r, t, a)).filter((s) => !!s);
      candidates.sort((a, b) => b.edge - a.edge || a.a.code.localeCompare(b.a.code, "en"));
      signals += candidates.length;
      let budget = cash;
      for (const s of candidates) {
        const sector = s.a.sector, used = sectors.get(sector) ?? 0;
        const max = Math.min(
          nav * Math.min(r.size / 100, limits.name),
          nav * limits.sector - used,
          nav * limits.gross * (braked ? 0.5 : 1) - invested,
          budget / (1 + fee(s.rank, true))
        );
        const qty = Math.floor(Math.min(max / s.price, limits.adv * s.adv));
        if (qty <= 0) continue;
        buys.push({ code: s.a.code, rank: s.rank, qty, threshold: s.threshold, volume: s.volume });
        sectors.set(sector, used + qty * s.price);
        invested += qty * s.price;
        budget -= qty * s.price * (1 + fee(s.rank, true));
      }
    }
    return { signal: m.dates[t], buys, sells: [...exits] };
  }
  function settle({ signal, buys, sells }, next, step) {
    const open = m.dates[next], exits = new Map(sells);
    if (signal !== m.dates[next - 1]) throw Error("Plan belongs to a different session");
    for (const [code, h] of positions) {
      const bar = h.a.bars[next];
      if (!bar || bar[4] === "identity" || bar[4] === "split-mismatch") {
        stale++;
        continue;
      }
      h.shares = Math.round(h.shares * bar[5]);
      h.entry /= bar[5];
      h.mark /= bar[5];
      cash += h.shares * bar[6];
      if (exits.has(code) && bar[0] > 0 && bar[3] > 0) {
        const value = h.shares * bar[0], cost = value * fee(h.rank, false);
        cash += value - cost;
        friction += cost;
        positions.delete(code);
        fills.push({ code, signal, open, side: "Sell", shares: h.shares, price: bar[0], fee: cost, reason: exits.get(code) });
      } else if (!bar[4] && bar[2] > 0) h.mark = bar[2];
      else stale++;
    }
    for (const s of buys) {
      const a = assets.get(s.code), bar = a?.bars[next];
      if (!bar || bar[0] <= 0 || bar[3] <= 0 || ["identity", "split-mismatch"].includes(bar[4])) {
        missed++;
        continue;
      }
      const shares = Math.round(s.qty * bar[5]), value = shares * bar[0], cost = value * fee(s.rank, true);
      if (!shares || value + cost > cash) {
        missed++;
        continue;
      }
      cash -= value + cost;
      friction += cost;
      if (bar[4] || bar[2] <= 0) stale++;
      positions.set(s.code, { a, rank: s.rank, shares, entry: bar[0], since: step, mark: bar[2] > 0 ? bar[2] : bar[0] });
      fills.push({
        code: s.code,
        signal,
        open,
        side: "Buy",
        shares,
        price: bar[0],
        fee: cost,
        reason: r.signal,
        trigger: s.threshold,
        volume: s.volume
      });
    }
    nav = cash + sum([...positions.values()].map((h) => h.shares * h.mark));
    if (!Number.isFinite(nav) || nav <= 0) throw Error("Unusable portfolio mark");
    peak = Math.max(peak, nav);
    halted ||= 1 - nav / peak >= limits.drawdown_flat;
    braked ||= 1 - nav / peak >= limits.drawdown_half;
    return nav;
  }
  const state = () => ({
    cash,
    nav,
    peak,
    friction,
    missed,
    stale,
    braked,
    halted,
    holdings: [...positions].map(([code, { rank, shares, entry, since, mark }]) => ({ code, rank, shares, entry, since, mark }))
  });
  return { state, plan, settle, fills, signals: () => signals };
}
function advance(m, r, prior) {
  const t = m.dates.length - 1, step = prior ? prior.step + 1 : 0;
  if (!validRules(r) || t < 60) throw Error("Invalid rule or missing signal history");
  const book = account(m, r, 1, prior?.state);
  if (prior) book.settle(prior.pending, t, step);
  const pending = book.plan(t, step, true);
  return { step, pending, state: book.state(), fills: book.fills, signals: book.signals() };
}
function replay(m, r, start, end, stress = 1, shadow = false) {
  if (!validRules(r) || start < m.first || end <= start || end >= m.dates.length) throw Error("Invalid rule or replay interval");
  const book = account(m, r, stress), curve = [1];
  for (let t = start; t < end; t++) {
    const plan = book.plan(t, t, shadow || t + 1 + r.hold <= end);
    curve.push(book.settle(plan, t + 1, t + 1) / m.capital);
  }
  const { cash, nav, friction, missed, stale, braked, halted, holdings } = book.state();
  const signals = book.signals(), fills = book.fills;
  const ref = m.nav.slice(start - m.first, end - m.first + 1).map((v) => v / m.nav[start - m.first]);
  const benchmark = m.index.slice(start, end + 1).map((v) => v / m.index[start]);
  const blend = curve.map((x, k) => 0.9 * ref[k] + 0.1 * x);
  const last = (v) => v[v.length - 1] - 1;
  return {
    start: m.dates[start],
    end: m.dates[end],
    intervals: end - start,
    signals,
    missed,
    stale,
    braked,
    halted,
    entries: new Set(fills.filter((f) => f.side === "Buy").map((f) => f.open)).size,
    closed: fills.filter((f) => f.side === "Sell").length,
    friction,
    net: last(curve),
    dd: drawdown(curve),
    reference: last(ref),
    referenceDD: drawdown(ref),
    index: last(benchmark),
    correlation: correlation(curve, ref),
    blend: last(blend),
    blendDD: drawdown(blend),
    cash,
    nav,
    curve,
    benchmark,
    ref,
    fills,
    holdings: holdings.map((h) => ({ code: h.code, shares: h.shares, mark: h.mark, entry: h.entry }))
  };
}
function windows(m) {
  const a = m.first, d = m.dates.length - 1, n = d - a;
  if (n < 59) throw Error("Insufficient research history");
  return { a, b: a + Math.floor(n * 0.4), c: a + Math.floor(n * 0.8), d };
}
var pct = (v) => (v * 100).toFixed(2) + "%";
function appraise(m, r, idea) {
  const { a, b, c, d } = windows(m);
  const development = replay(m, r, a, b), test = replay(m, r, b, c);
  const base = r.volume > 0 ? replay(m, { ...r, volume: 0 }, b, c) : null;
  const stress = replay(m, r, b, c, 2);
  const checks = [];
  const gate = (desk, pass, reason) => checks.push({ desk, pass, reason });
  const gaps = scope(idea, m, r);
  for (const gap of gaps) gate("Mandate", false, gap);
  gate(
    "Backtester",
    test.closed >= 5 && test.entries >= 3,
    test.closed + " complete trades across " + test.entries + " entry dates. Require at least 5 trades on 3 dates."
  );
  gate(
    "Backtester",
    test.net > 0 && test.net > test.index,
    "Net return " + pct(test.net) + " against " + m.benchmark + " at " + pct(test.index) + ". Require a positive return above the benchmark."
  );
  if (base) gate(
    "Backtester",
    test.net > base.net && base.closed >= 5 && !base.stale && !base.holdings.length,
    "Without the volume filter the return was " + pct(base.net) + " on " + base.closed + " completed trades. Require an improvement over a clean control with at least 5 trades."
  );
  gate(
    "Risk",
    !test.stale && !test.holdings.length && !development.stale && !development.holdings.length,
    "Unreliable marks across the first two periods: " + (development.stale + test.stale) + ". Unclosed positions: " + (development.holdings.length + test.holdings.length) + ". Both must be zero."
  );
  gate(
    "Risk",
    !development.halted && !test.halted && test.dd < m.limits.drawdown_half,
    "Validation drawdown " + pct(test.dd) + ". Stay below " + pct(m.limits.drawdown_half) + " and avoid a full brake in either period."
  );
  gate(
    "Risk",
    stress.net > 0 && !stress.halted && !stress.stale && !stress.holdings.length,
    "Doubling trading costs returned " + pct(stress.net) + ". Require a positive clean result without a full brake."
  );
  gate(
    "Portfolio",
    test.correlation !== null && test.correlation < 0.85,
    "Daily correlation to the fund " + (test.correlation === null ? "is undefined" : test.correlation.toFixed(3)) + ". Require a measurable value below 0.85."
  );
  gate(
    "Portfolio",
    test.blendDD <= test.referenceDD + 5e-3,
    "A 90% fund / 10% candidate mix changes drawdown from " + pct(test.referenceDD) + " to " + pct(test.blendDD) + ". Allow at most 0.50 percentage points of deterioration."
  );
  const passed = checks.every((x) => x.pass);
  const verdict = passed ? "Accepted for incubation" : gaps.length || test.closed < 5 || test.entries < 3 ? "Revise and resubmit" : "Rejected";
  const incubation = passed ? replay(m, r, c, d, 1, true) : null;
  return { policy, snapshot: m.id, reference: m.reference, rules: r, verdict, checks, development, test, base, stress, incubation };
}

// src/librarian.ts
var edition = "2026-12-19";
var topics = [
  ["Breakouts", /\b(break[ -]?outs?|new highs?|range break|resistance|(?:day|week|month|year) highs?|cassure|plus haut)\b/, "Which prior highs count? Exclude today from the range and specify the earliest possible entry."],
  ["Turnover", /\b(volumes?|turnover|unusual activity|liquidity|illiquid|liquidite)\b/, "Compare the same signal with and without the volume filter. Define normal volume using earlier sessions."],
  ["Momentum", /\b(momentum|winners?|trend\w*|relative strength|continuation|tendance)\b/, "Choose the ranking window, skip period and holding period before looking at results."],
  ["Small companies", /\b(small|micro)[ -]?(cap\w*|companies|firms|stocks)\b|\bpetites capitalisations\b/, "How will you bound order size and estimate spreads in thinly traded shares?"],
  ["Volatility", /\b(vix|volatility|volatilite|vol targeting|low vol|high vol|risk off)\b/, "Define the volatility measure and lag. Does it add anything beyond reducing average equity exposure?"],
  ["Low beta", /\b(beta|defensive|low risk|minimum variance)\b/, "Estimate beta from past returns only. Compare against a simple equity and cash mix with similar exposure."],
  ["Intraday", /\b(intraday|intra day|opening range|hourly|minutes?|first hour)\b/, "What timestamped quotes, trading hours and spread model are required? The daily desk cannot test intraday fills."],
  ["Earnings", /\b(earnings|pead|profit surprises?|resultats|announcement drift)\b/, "When did the surprise become public? Enter only after publication and track revisions separately."],
  ["Rate curve", /\b(sofr|estr|interest rates?|yield curve|term structure|taux|treasur\w+|bond yields?)\b/, "Specify contracts, roll conventions, publication times and the reference portfolio without the curve signal."],
  ["Value", /\b(value investing|value stocks?|cheap stocks?|book to market|book value|price to book)\b/, "Which reporting date makes the valuation ratio observable? Use the accounts available on each decision day."],
  ["France", /\b(paris|france|french|cac ?40|francais\w*)\b/, "Rebuild monthly Paris membership including delisted names. Which investable benchmark matches these stocks?"]
];
var catalogue = [
  {
    tags: ["Breakouts", "Turnover", "Small companies"],
    title: "Volume and Price Patterns Around a Stock\u2019s 52-Week Highs and Lows",
    citation: "Huddart, Lang & Yetman \xB7 2009",
    url: "https://doi.org/10.1287/mnsc.1080.0920",
    finding: "Trading volume increased when prices crossed earlier extremes, especially at smaller firms.",
    limit: "Volume can rise at either boundary. A volume surge alone cannot establish an upward prediction."
  },
  {
    tags: ["Breakouts", "Momentum"],
    title: "The 52-Week High and Momentum Investing",
    citation: "George & Hwang \xB7 2004",
    url: "https://doi.org/10.1111/j.1540-6261.2004.00695.x",
    finding: "How close a price was to its annual high helped explain the returns of momentum portfolios.",
    limit: "Proximity to an annual high and a fresh short-window breakout are different signals."
  },
  {
    tags: ["France", "Small companies", "Momentum", "Value"],
    title: "Scrutinizing Portfolio Strategies and Asset Pricing Models: The French Case",
    citation: "Nasreddine & Lajili Jarjir \xB7 2017",
    url: "https://ideas.repec.org/p/hal/journl/hal-01527875.html",
    finding: "French portfolios from 1981 to 2013 showed stronger size, value and momentum effects in turbulent markets.",
    limit: "Portfolio sorts do not isolate a particular entry signal. Check whether a volatility filter removes useful periods."
  },
  {
    tags: ["Small companies", "Momentum", "Turnover"],
    title: "The Illusory Nature of Momentum Profits",
    citation: "Lesmond, Schill & Zhou \xB7 2004",
    url: "https://www.sciencedirect.com/science/article/pii/S0304405X0300206X",
    finding: "In the authors\u2019 sample, the stocks driving apparent momentum profits were particularly expensive to trade.",
    limit: "A fixed commission can miss the cost of crossing the spread. Stress costs by liquidity group."
  },
  {
    tags: ["Volatility", "Momentum"],
    title: "Momentum Crashes",
    citation: "Daniel & Moskowitz \xB7 2014 \xB7 NBER",
    url: "https://www.nber.org/papers/w20439",
    finding: "The authors identified large momentum losses during rebounds after declines and high volatility.",
    limit: "The long and short sides can behave differently. Isolate losses on the side you would actually hold."
  },
  {
    tags: ["Volatility"],
    title: "Volatility Managed Portfolios",
    citation: "Moreira & Muir \xB7 2016 \xB7 NBER",
    url: "https://www.nber.org/papers/w22208",
    finding: "Taking less risk in volatile periods improved risk-adjusted results for several factors in the study.",
    limit: "Scaling exposure by volatility does not validate any particular VIX futures trigger."
  },
  {
    tags: ["Low beta"],
    title: "Betting Against Beta",
    citation: "Frazzini & Pedersen \xB7 2014",
    url: "https://doi.org/10.1016/j.jfineco.2013.10.005",
    finding: "The authors studied a leveraged low-beta portfolio financed in part by shorting higher-beta assets.",
    limit: "A long-only allocation has different financing, exposure and downside. Check it independently."
  },
  {
    tags: ["Intraday"],
    title: "Market Intraday Momentum",
    citation: "Gao, Han, Li & Zhou \xB7 2018",
    url: "https://doi.org/10.1016/j.jfineco.2018.05.009",
    finding: "In their US index ETF sample, the return through the first half hour helped predict the last half hour.",
    limit: "Different trading venues, single stocks and intraday entry rules need their own high-frequency data."
  },
  {
    tags: ["Earnings"],
    title: "Investor Inattention, Firm Reaction, and Friday Earnings Announcements",
    citation: "DellaVigna & Pollet \xB7 2005 \xB7 NBER",
    url: "https://www.nber.org/papers/w11683",
    finding: "The timing of earnings news was associated with differences in how quickly prices responded.",
    limit: "Check for systematic differences between firms that release news on different days."
  },
  {
    tags: ["Rate curve"],
    title: "The Term Structure of Interest Rates",
    citation: "Shiller & McCulloch \xB7 1987 \xB7 NBER",
    url: "https://www.nber.org/papers/w2341",
    finding: "The review distinguishes forward rates, holding returns and expectations about future rates.",
    limit: "This is background on curve interpretation. It does not test a modern SOFR or \u20ACSTR equity allocation."
  },
  {
    tags: [],
    title: "\u2026 and the Cross-Section of Expected Returns",
    citation: "Harvey, Liu & Zhu \xB7 2014 \xB7 NBER",
    url: "https://www.nber.org/papers/w20592",
    finding: "Testing many factors makes it easier for a weak idea to look significant by chance.",
    limit: "Log every variant, choose a primary test and keep a separate period for confirmation."
  }
];
function review(text) {
  const clean = text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[-‐‑–]/g, " ");
  const hits = topics.filter(([, pattern]) => pattern.test(clean));
  const tags = hits.map(([tag]) => tag);
  const papers = catalogue.map((p) => ({ p, score: p.tags.filter((t) => tags.includes(t)).length })).filter((x) => x.score).sort((a, b) => b.score - a.score).map((x) => x.p);
  if (tags.length === 1 && tags[0] === "France") papers.length = 0;
  const prompts = hits.map(([, , question]) => question);
  if (!papers.length) prompts.push("Which published study addresses the mechanism? Find a source and record what would contradict your idea.");
  prompts.push("Which result after costs would make you abandon this idea? Specify a comparison and a test period.");
  let takeaway = papers.length ? papers[0].finding + " " + papers[0].limit : "";
  if (tags.includes("Breakouts") && tags.includes("Turnover"))
    takeaway = "A spike in volume can accompany a move in either direction. Separate the effect of crossing a high from the effect of unusually high volume. Check whether the annual-high evidence transfers to your chosen time window.";
  else if (tags.includes("Low beta") && tags.includes("Volatility"))
    takeaway = "Selecting lower-beta stocks and reducing exposure when volatility rises change risk in different ways. Test each separately against a matched equity and cash portfolio.";
  else if (tags.includes("Momentum") && tags.includes("Volatility"))
    takeaway = "Compare momentum with and without a volatility filter. Check the rebound periods separately, when momentum has suffered some of its largest losses.";
  return { edition, tags, papers, prompts, takeaway, method: catalogue[catalogue.length - 1] };
}
function validDOI(s) {
  return /^10\.\d{4,9}\/[-.()_/:a-z0-9]+$/i.test(s) && s.length <= 180;
}

// src/notebook.ts
var latest = (idea) => idea.history[idea.history.length - 1];
var current = (idea) => latest(idea)?.text === idea.draft.trim();
function ready(idea) {
  return current(idea) && !!idea.rationale.trim() && idea.references.every((r) => r.note.trim()) && (review(idea.draft).papers.length > 0 || idea.references.length > 0);
}
var field = (x, max) => typeof x === "string" && x.length <= max;
var date = (x) => field(x, 24) && Number.isFinite(Date.parse(x)) && new Date(x).toISOString() === x;
function validIdea(i) {
  return i && (i.trial === void 0 || !!i.trial && !!i.submitted && field(i.trial.snapshot, 64) && /^[a-f0-9]{64}$/.test(i.trial.snapshot) && field(i.trial.policy, 32) && date(i.trial.at) && validRules(i.trial.rules)) && field(i.draft, 2e3) && field(i.rationale, 1800) && Array.isArray(i.history) && i.history.length <= 50 && i.history.every((r) => r && field(r.text, 2e3) && r.text.trim() && field(r.author, 36) && date(r.date)) && Array.isArray(i.references) && i.references.length <= 12 && i.references.every((r) => r && field(r.title, 350) && r.title.trim() && field(r.doi, 180) && validDOI(r.doi) && field(r.note, 1e3)) && (i.submitted === "" || date(i.submitted) && ready(i));
}
function proposalIdea(text) {
  if (text.length > 1e6) throw Error("Proposal too large");
  const raw = JSON.parse(text);
  const i = {
    draft: raw.hypothesis,
    history: raw.revisions,
    references: raw.ownerSources,
    submitted: raw.submitted,
    rationale: raw.ownerRationale
  };
  if (raw.format !== "quantcity.proposal.1" || !validIdea(i) || !i.submitted || raw.author !== latest(i).author || raw.librarian?.edition !== edition) throw Error("Invalid proposal");
  return i;
}

// forward.mjs
function admit(m, memo) {
  const { trial, report } = memo;
  if (m.synthetic || memo.synthetic !== false || memo.format !== "quantcity.memo.1" || memo.config !== m.config || memo.market !== m.market || memo.journal !== m.journal || trial.snapshot !== m.id || trial.policy !== policy || !validRules(trial.rules))
    throw Error("The decision does not match this committee snapshot.");
  const keys = ["signal", "days", "volume", "falling", "hold", "stop", "target", "size"];
  if (Object.keys(trial.rules).length !== keys.length || keys.some((k) => !Object.hasOwn(trial.rules, k)))
    throw Error("Unexpected trading rule fields.");
  const idea = proposalIdea(JSON.stringify(memo.proposal));
  const result = appraise(m, trial.rules, idea.draft);
  if (!result.incubation || report.verdict !== result.verdict || report.snapshot !== m.id || JSON.stringify(report.rules) !== JSON.stringify(trial.rules))
    throw Error("The committee has not accepted this proposal for incubation.");
  return { idea: idea.draft, rules: trial.rules, policy, snapshot: m.id, through: m.dates.at(-1) };
}
try {
  const input = JSON.parse((0, import_node_fs.readFileSync)(0, "utf8"));
  const value = input.memo ? admit(input.market, input.memo) : advance(input.market, input.rules, input.prior);
  process.stdout.write(JSON.stringify(value));
} catch (e) {
  process.stderr.write(e.message.slice(0, 200));
  process.exitCode = 1;
}
