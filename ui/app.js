"use strict";
(async () => {
  const $ = (q) => document.querySelector(q),
    $$ = (q) => [...document.querySelectorAll(q)];
  const esc = (v) =>
    String(v ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  const fmt = (x, n = 2) =>
    Number.isFinite(x)
      ? x.toLocaleString("en-US", { minimumFractionDigits: n, maximumFractionDigits: n })
      : "N/A";
  const short = (x) =>
    !Number.isFinite(x)
      ? "N/A"
      : Math.abs(x) >= 1e9
        ? fmt(x / 1e9, 2) + " B"
        : Math.abs(x) >= 1e6
          ? fmt(x / 1e6, 1) + " M"
          : Math.abs(x) >= 1e3
            ? fmt(x / 1000, 1) + " k"
            : fmt(x);
  const sign = (x) => (x > 0 ? "pos" : x < 0 ? "neg" : "muted"),
    pct = (x) => (Number.isFinite(x) ? (x > 0 ? "+" : "") + fmt(x * 100) + " %" : "N/A"),
    gain = (x) => `<span class="${sign(x)}">${pct(x)}</span>`;
  const btn = (a, t, v = "", cl = "") =>
    `<button type="button" class="${cl}" data-act="${a}" data-id="${esc(v)}">${esc(t)}</button>`;
  const opt = (k, l, v) => `<option value="${esc(k)}" ${v === k ? "selected" : ""}>${esc(l)}</option>`;
  const ticker = (t) => btn("ticker", t, t, "ticker"),
    currency = (t) => (/\.(PA|MI|AS|BR)$/.test(t) ? "EUR" : t?.endsWith(".US") ? "USD" : "local currency");
  const metric = (k, v) => `<div><small>${esc(k)}</small><b>${v}</b></div>`;
  const panel = (title, body, action = "") =>
    `<section class="panel"><div class="spread paneltop"><h2>${esc(title)}</h2>${action}</div>${body}</section>`;
  const title = (name, sub, buttons = "") =>
    `<div class="heading"><div><h1>${esc(name)}</h1><p>${esc(sub)}</p></div><div class="actions">${buttons}</div></div>`;
  const table = (heads, rows) =>
    `<div class="scroll"><table><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  const watchButton = (t) =>
    btn("watch", state.watch.includes(t) ? "★" : "☆", t, "watch " + (state.watch.includes(t) ? "on" : ""));
  const main = $("#main"),
    modal = $("#modal");
  const briefingStart = location.hash.endsWith("/brief");
  let token = location.hash.slice(1).replace(/\/brief$/, "");
  if (token) {
    history.replaceState(null, "", "/");
    try {
      sessionStorage.setItem("cwf.session", token);
    } catch {}
  } else {
    try {
      token = sessionStorage.getItem("cwf.session") || "";
    } catch {}
  }
  let db,
    keep = false,
    version = 0,
    models = [],
    model = "",
    automatic = true,
    preferred = null,
    page = briefingStart ? "brief" : "home",
    brief = {},
    area = "fr",
    archive = "",
    focus = "",
    period = "yearly",
    range = 120,
    compare = [],
    thread = [],
    sending = false,
    busy = false,
    pending = false,
    timer;
  let state = { watch: [], stocks: {}, rules: null };
  let desktop = false,
    connected = false,
    artifact = "chart";
  let shared = false,
    browserWatch = [];
  async function syncWatch(change = {}) {
    if (!shared) return;
    const saved = await api("watch", change);
    state.watch = [...new Set([...saved.watch, ...browserWatch.filter((t) => !/[.](US|PA)$/.test(t))])];
  }
  function navigationState(dest) {
    document.body.dataset.view = dest;
    for (const n of $$("nav button")) {
      n.classList.toggle("active", n.dataset.nav === dest);
      if (n.dataset.nav === dest) n.setAttribute("aria-current", "page");
      else n.removeAttribute("aria-current");
    }
  }
  function say(message) {
    $("#notice").textContent = message;
    $("#notice").hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => ($("#notice").hidden = true), 4500);
  }
  function warn(message) {
    const el = modal.open ? $("#problem") : $("#alert");
    el.textContent = message;
    el.hidden = !message;
    if (message && modal.open) el.scrollIntoView({ block: "nearest" });
  }
  function popup(name, html) {
    modal.innerHTML = `<div class="spread"><h2 id="modalHeading">${esc(name)}</h2>${btn("close", "Close", "", "ghost")}</div><div class="stack"><div id="problem" class="error" hidden></div>${html}</div>`;
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
  }
  modal.oncancel = (e) => {
    if (busy) e.preventDefault();
  };
  modal.onclose = () => {
    if (!modal.open) modal.replaceChildren();
  };
  function request(name, body, signal) {
    return fetch("/api/" + name, {
      signal,
      method: "POST",
      headers: { "X-CWF-Session": token, "Content-Type": "application/json" },
      body: JSON.stringify(body),
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
    });
  }
  async function api(name, body = {}, signal) {
    const res = await request(name, body, signal);
    const data = await res.json();
    if (!res.ok) throw Error(data.error || "Request interrupted.");
    return data;
  }
  async function storage() {
    try {
      db = await new Promise((ok, no) => {
        const r = indexedDB.open("cwf-private-v3", 1);
        r.onupgradeneeded = () => r.result.createObjectStore("v3");
        r.onsuccess = () => ok(r.result);
        r.onerror = no;
      });
      const saved = await new Promise((ok, no) => {
        const r = db.transaction("v3").objectStore("v3").get("local");
        r.onsuccess = () => ok(r.result);
        r.onerror = no;
      });
      if (saved) {
        state = saved.state;
        version = saved.version;
        keep = true;
        model = saved.model || "";
      }
    } catch {
      db = null;
      warn("Storage unavailable. This session is temporary.");
    }
  }
  async function persist(clear = false) {
    if (!db || (!keep && !clear)) return;
    const rec = { state: structuredClone(state), version: version + 1, model };
    if (shared) {
      rec.state.watch = browserWatch;
    }
    await new Promise((ok, no) => {
      const tx = db.transaction("v3", "readwrite"),
        st = tx.objectStore("v3"),
        r = st.get("local");
      r.onsuccess = () => {
        if ((r.result?.version || 0) !== version) {
          tx.abort();
          return;
        }
        if (clear) st.delete("local");
        else st.put(rec, "local");
      };
      tx.oncomplete = () => {
        version = clear ? 0 : rec.version;
        ok();
      };
      tx.onabort = () => {
        keep = false;
        no(Error("Unable to save. Check for changes in another tab or low storage."));
      };
    });
  }
  let checkLlm;
  function modelChanged() {
    if (desktop && setup.state().canConfigure) {
      if (checkLlm) return void checkLlm();
      checkLlm = window.cwfLlmStatus({
        button: $("#llmStatus"),
        async read() {
          // A blank selection explicitly disables AI. A failed discovery can be retried.
          const selected = model || (preferred === "off" ? "" : null);
          const result = await api("llm_status", { model: selected });
          return { ...result, model: selected || (preferred === "off" ? "" : preferred) };
        },
      });
    } else {
      $("#status").textContent = model ? "⚙  Settings · Local AI" : "⚙  Settings";
      $("#status").classList.toggle("online", !!model);
    }
  }
  async function getModels() {
    try {
      models = await api("models");
    } catch {
      models = [];
    }
    if (preferred === null) {
      const choice = await api("preferences", { action: "get" }).catch(() => null);
      preferred = choice?.model ?? model;
      automatic = choice?.automatic !== false;
      if (choice?.model === "") preferred = "off";
    }
    model =
      preferred === "off" ? "" : models.includes(preferred) ? preferred : preferred ? "" : models[0] || "";
    modelChanged();
  }
  const setup = window.cwfSetup({
    $,
    btn,
    popup,
    modal,
    affiliate,
    api,
    say,
    render,
    update(on) {
      connected = on;
      const link = $("#connection");
      link.dataset.act = on || !setup.state().canConfigure ? "data" : "setup";
      link.textContent = on
        ? "EODHD · Import data"
        : setup.state().canConfigure
          ? "Set up API keys"
          : "+ Connect EODHD APIs";
      link.title = on
        ? "Local EODHD key found. Review the credit cost before importing."
        : "Use your own keys or try the offline demo.";
    },
  });
  function settings() {
    popup(
      "Settings and privacy",
      `
 ${setup.state().canConfigure ? `<div class="spread key-settings"><span><b>API keys</b><small>${connected ? "EODHD key found" : "Market data optional"}${setup.state().openrouter ? " · OpenRouter key found" : ""}</small></span>${btn("setup", "Manage keys")}</div>` : ""}
 <label>Local model for Chat, Scanner and Views<select id="model">${opt("", "Rules only", model)}${models.map((m) => opt(m, m, model)).join("")}</select></label>
 <label class="check"><input type="checkbox" id="autoBrief" ${automatic ? "checked" : ""}> Prepare local market summaries automatically</label>
 <small>Saved on this computer independently of browser data. These settings apply to new CWF sessions.</small>
 <div class="actions">${btn("models", "Refresh models")}<span class="muted">127.0.0.1 · port 11434</span></div>
 <details><summary>What the models can see</summary>
 <p>Local Ollama uses the current question and selected records, filters or market signals. View generation uses your request and layout. Private note contents stay out of automatic context.</p>
 <p>OpenRouter receives the prompt and context you review. EODHD receives the lookup parameters you approve. No automatic cloud inference. Keep sensitive information out of prompts.</p></details>
 <label class="check"><input id="keep" type="checkbox" ${keep ? "checked" : ""} ${db ? "" : "disabled"}>Remember my data in this browser</label>
 <p>Imported data is stored unencrypted in this browser profile. Keys and conversations are excluded. Your shared watchlist stays on this computer.</p>
 <p>Chat and Market briefing request delayed public quotes from Yahoo Finance and Euronext. The briefing also checks CNBC and MarketWatch for headlines. No account data is sent.</p>
 <p>Saved Views and data explicitly cached by their blocks stay on this computer, separate from browser storage.</p><p>Scheduled briefings stay in CWF’s private folder, independently of this browser. Both times follow Paris time. Prices come from the latest close.</p>
 <div class="spread">${desktop ? btn("quitCwf", "Quit CWF", "", "ghost") : ""}${btn("applySettings", "Save", "", "primary")}</div>
 `,
    );
  }
  function spark(a = []) {
    if (a.length < 2) return "";
    const lo = Math.min(...a),
      h = Math.max(...a) - lo || 1;
    return `<svg class="spark ${sign(a.at(-1) - a[0])}" viewBox="0 0 84 30" aria-hidden="true"><polyline fill="none" stroke="currentColor" stroke-width="1.8" points="${a.map((v, i) => `${1 + (82 * i) / (a.length - 1)},${28 - (26 * (v - lo)) / h}`).join(" ")}"/></svg>`;
  }
  let lookback = 1,
    selectedSector = "";
  function heatmap(b) {
    if (!b.heatmap?.length) return '<div class="box">No sector snapshot in this briefing.</div>';
    const groups = b.heatmap.slice().sort((a, b) => b.mean[lookback] - a.mean[lookback]);
    const days = [1, 5, 21][lookback];
    const current = groups.find((g) => g.sector === selectedSector);
    const names = (current?.members || []).slice().sort((a, b) => b.returns[lookback] - a.returns[lookback]);
    const style = (v) => {
      const strength = Math.abs(v) / Math.sqrt(days);
      return strength < 0.001
        ? "neutral"
        : (v > 0 ? "bull" : "bear") + (strength < 0.005 ? "1" : strength < 0.012 ? "2" : "3");
    };
    return panel(
      "Sector heatmap",
      `<div class="pad stack">
      <div class="spread"><p>${days}D equal-weight returns · ${esc(b.date)} · Select a sector</p>
      ${btn("sector", "All sectors", "", current ? "link" : "active")}</div>
      <div class="tiles">${groups
        .map(
          (
            g,
          ) => `<button data-act="sector" data-id="${esc(g.sector)}" aria-pressed="${g === current}" class="tile ${style(g.mean[lookback])}">
        <span>${esc(g.sector)}</span><b>${pct(g.mean[lookback])}</b><small>${g.members.filter((m) => m.returns[lookback] > 0).length} / ${g.members.length} up</small></button>`,
        )
        .join("")}</div>
      ${
        current
          ? `<div class="spread"><h2>${esc(current.sector)} · ${names.length} stocks</h2><small>Ranked by ${days}D return</small></div>
        <div class="tiles stocks">${names.map((m) => `<button data-act="ticker" data-id="${esc(m.symbol)}" class="tile ${style(m.returns[lookback])}"><span>${esc(m.symbol)}</span><b>${pct(m.returns[lookback])}</b></button>`).join("")}</div>`
          : ""
      }
      <small>Includes all stocks with complete 22-session histories in this universe. Darker cells indicate smaller moves. Open a stock to see the latest available chart.</small></div>`,
      `<div class="tabs">${[1, 5, 21].map((n, i) => btn("lookback", n + "D", i, i === lookback ? "active" : "")).join("")}</div>`,
    );
  }
  function macro(b) {
    const cards = ["us", "fr"]
      .map((k) => brief.report[k])
      .flatMap((m) => (m?.rates || []).map((r) => ({ ...r, stale: r.date !== m.expected })));
    const [long, short] = ["US 10Y", "US 3M"].map((name) => cards.find((c) => c.name === name));
    const spread = long && short && long.date === short.date ? (long.value - short.value) * 100 : null;
    const bp = (x) => (Number.isFinite(x) ? (x > 0 ? "+" : "") + fmt(x, 1) + " bp" : "N/A");
    const events = [
      ...new Set(
        ["us", "fr"]
          .flatMap((m) => brief.report[m]?.notes || [])
          .filter((n) => /^(ECB|Fed|Check the central bank)/.test(n)),
      ),
    ];
    return panel(
      "Macro",
      `<div class="pad stack">
      <div class="rate-cards">${cards
        .map(
          (
            r,
          ) => `<article class="box stack"><div class="spread"><b>${esc(r.name)}</b><small class="${r.stale ? "warn" : ""}">${esc(r.date)}${r.stale ? " · Check date" : ""}</small></div><div class="spread"><strong>${fmt(r.value, 3)}%</strong>${spark(r.history)}</div>
       <small>${bp(r.delta)} over five observations</small></article>`,
        )
        .join("")}
      <article class="box stack"><b>US 10Y minus 3M</b><strong>${bp(spread)}</strong><small>${spread === null ? "Matching observations unavailable" : esc(long.date) + " · " + (spread < 0 ? "Inverted" : spread > 0 ? "Upward sloping" : "Flat")}</small></article></div>
      ${cards.length ? "" : "<p>No local bond yield data in this briefing.</p>"}
      <h2>Next five sessions</h2><p>${events.length ? events.map(esc).join(" · ") : "No Fed or ECB decisions flagged in the stored calendar."}</p>
      <small>Local yields through each market’s last close. One basis point equals 0.01 percentage points. Check the calendar before trading. This view does not change the ranking.</small></div>`,
      `<span class="pill">Local snapshot</span>`,
    );
  }

  function dashboard() {
    return pulse.dashboard();
  }
  const fields = {
    totalRevenue: "Revenue",
    revenueYoY: "Revenue growth",
    grossProfit: "Gross profit",
    grossMargin: "Gross margin",
    operatingIncome: "Operating income",
    operatingMargin: "Operating margin",
    netIncome: "Net income",
    netMargin: "Net margin",
    incomeYoY: "Earnings growth",
    totalCashFromOperatingActivities: "Operating cash flow",
    capitalExpenditures: "Capital expenditure",
    freeCashFlow: "Free cash flow",
    fcfMargin: "Free cash flow margin",
    totalAssets: "Total assets",
    totalLiab: "Liabilities",
    totalStockholderEquity: "Equity",
    cash: "Cash",
    shortLongTermDebtTotal: "Total debt",
    longTermDebt: "Long-term debt",
    currentRatio: "Current ratio",
    debtEquity: "Debt to equity",
    assetTurnover: "Asset turnover",
    fScore: "Estimated F-score out of 9",
    commonStockSharesOutstanding: "Shares outstanding",
    PERatio: "P/E",
    ForwardPE: "Forward P/E",
    PriceSalesTTM: "Price to sales",
    PriceBookMRQ: "Price to book",
    EnterpriseValueEbitda: "EV / EBITDA",
    ReturnOnEquityTTM: "Return on equity",
    DividendYield: "Dividend yield",
  };
  const value = (k, v) =>
    !Number.isFinite(v)
      ? "N/A"
      : /Margin|YoY|ReturnOn|Yield/.test(k)
        ? fmt(v * 100, 1) + " %"
        : k === "fScore"
          ? v + "/9"
          : short(v);
  function finance(profile) {
    if (!profile)
      return `<div class="box stack"><h2>Financials and valuation</h2><p>Add annual and quarterly financials to compare the trend with the balance sheet and cash flow.</p><div>${btn("fundamentals", "Load fundamentals · 10 credits", "", "primary")}</div></div>`;
    const periods = profile[period],
      rows = periods.slice(0, 5),
      snap = profile.snapshot;
    const body = table(
      ["Financials · " + profile.currency, ...rows.map((r) => r.date)],
      Object.keys(fields)
        .filter((k) => rows.some((r) => r.fields[k] != null))
        .map(
          (k) =>
            `<tr><td>${fields[k]}</td>${rows.map((p) => `<td>${value(k, p.fields[k])}</td>`).join("")}</tr>`,
        ),
    );
    const overview = Object.keys(fields)
      .filter((k) => snap[k] != null)
      .map((k) => `<div class="metric"><small>${fields[k]}</small><b>${value(k, snap[k])}</b></div>`)
      .join("");
    return (
      panel(
        "Financials",
        rows.length
          ? body +
              `<div class="panelbottom"><small>Latest known filing · ${esc(rows[0].filed || "N/A")} · EODHD APIs</small></div>`
          : '<p class="pad">Period unavailable.</p>',
        `<div class="tabs">${btn("freq", "Annual", "yearly", period === "yearly" ? "active" : "")}${btn("freq", "Quarterly", "quarterly", period === "quarterly" ? "active" : "")}</div>`,
      ) +
      (overview
        ? panel(
            "Current valuation and ratios",
            `<div class="grid3 pad">${overview}</div>`,
            `<small>${esc(profile.updated)}</small>`,
          )
        : "")
    );
  }
  let removeChart = null;
  let reviews = {};
  const setups = {
    Breakout: "Breakout",
    Breakdown: "Breakdown",
    Pullback: "Pullback",
    Retest: "SMA 20 retest",
    Continuation: "Continuation",
    Mixed: "Mixed trend",
  };
  const phases = {
    Watching: "Watching",
    Confirmed: "Confirmed",
    Invalidated: "Invalidated",
    "Review due": "Review due",
    Expired: "Expired",
    "Check data": "Check prices",
    "Check price history": "Check history",
  };
  async function reviewBatch(m, symbols) {
    if (!shared || !symbols.length) return {};
    try {
      const result = await api("dialog", {
        op: "trend_batch",
        area: m,
        symbols: [...new Set(symbols)].slice(0, 48),
      });
      if (!result.rows) throw Error();
      return Object.fromEntries(result.rows.map((row) => [row.symbol, row]));
    } catch {
      say("Trend checks unavailable. Check your local data.");
      return {};
    }
  }
  async function reviewBrief(data) {
    const checks = {};
    for (const m of ["fr", "us"]) {
      const picks = data.report?.[m]?.baskets?.flatMap((b) => b.picks.map((p) => p.symbol)) || [];
      Object.assign(checks, await reviewBatch(m, picks));
    }
    return checks;
  }
  function reviewFor(t) {
    const s = state.stocks[t];
    if (!s?.tape) return null;
    const r = shared && s.source === "lake" ? reviews[t] : s.review;
    if (!r) return null;
    if (!r.problem && (r.date !== s.tape.date || Math.abs(r.price - s.tape.close) > s.tape.close * 1e-6))
      return { problem: "Latest closes differ. Refresh this stock." };
    return r;
  }
  function planFor(r) {
    if (!r || r.problem) return null;
    if (r.plan) {
      if (!["Watching", "Confirmed"].includes(r.review?.state)) return null;
      return { side: r.plan.side, trigger: r.plan.trigger, stop: r.review.level };
    }
    const side = r.facts?.side;
    return (side === "long" || side === "short") && r.levels?.[side] ? { side, ...r.levels[side] } : null;
  }
  function signal(t, side, stamp) {
    const r = reviews[t];
    if (!r || archive) return "";
    const problem = r.problem || r.date !== stamp;
    const label = problem
      ? r.anomaly
        ? "Gap " + pct(r.anomaly.change)
        : "Check"
      : r.review
        ? phases[r.review.state]
        : r.facts.side !== side
          ? r.facts.side
            ? "Countertrend"
            : "Mixed"
          : setups[r.facts.setup];
    const color = problem ? "warn" : r.facts.side === side ? "pos" : "muted";
    return `<button data-act="ticker" data-id="${esc(t)}" class="signal ${color}">${esc(label)}</button>`;
  }
  function reviewCard(t) {
    const s = state.stocks[t];
    if (!s?.tape) return "";
    const d = s.tape,
      r = reviewFor(t),
      plan = planFor(r);
    const m = t.endsWith(".PA") ? "fr" : "us";
    const ranked =
      !archive &&
      brief.report?.[m]?.date === d.date &&
      brief.report?.[m]?.baskets?.find((b) => b.picks.some((p) => p.symbol === t));
    const pick = ranked?.picks?.find((p) => p.symbol === t);
    const reason = pick
      ? `<p class="selection"><b>${ranked.side === "long" ? "Long" : "Short"} · rank ${ranked.picks.indexOf(pick) + 1}</b> over 21 sessions · ${gain(pick.momentum)}<br>20-day median turnover · ${short(pick.turnover)} ${esc(currency(t))}</p>`
      : "";
    const issue = r?.anomaly
      ? `Move of ${pct(r.anomaly.change)} on ${esc(r.anomaly.date)}. Check prices and corporate actions. Levels are on hold for moves of 15% or more in one session.`
      : esc(r?.problem || "There is too little reliable data to verify these levels.");
    const fact = r?.facts;
    const kind = r?.problem || !r ? "Check prices" : r.plan ? phases[r.review.state] : setups[fact.setup];
    const status = !plan ? "warn" : plan.side === "long" ? "pos" : "neg";
    const detail =
      r?.problem || !r
        ? issue
        : !plan
          ? r.plan
            ? "Tracking ended or price history changed. Check the review."
            : "The averages and slope do not confirm a common direction."
          : `${plan.side === "long" ? "Bullish" : "Bearish"} · ${r.plan ? "Tracking through " + esc(r.plan.dates.at(-1)) : "Setup for 2 to 5 sessions"}`;
    const n = d.close < 1 ? 4 : 2;
    const levels = plan
      ? `<div class="plan-grid">
       <div><small>Trigger</small><strong class="pos">${plan.side === "long" ? "&gt;" : "&lt;"} ${fmt(plan.trigger, n)}</strong></div>
       <div><small>Invalidation</small><strong class="neg">${plan.side === "long" ? "≤" : "≥"} ${fmt(plan.stop, n)}</strong></div>
       </div>
       <p>Closing prices only. ${r.plan ? "Using the saved tracking level." : "Latest high or low and the opposite three-session extreme."}</p>`
      : "";
    const veto = r?.veto ? `<p class="veto">${esc(r.veto)} · See Decisions.</p>` : "";
    return `<section class="panel setup-card"><div class="spread"><h2>Technical setup</h2><span class="pill ${status}">${esc(kind)}</span></div>
       <p class="${r?.problem ? "warn" : ""}">${detail}</p>${levels}${reason}${veto}
       ${Math.abs(fact?.stretch) >= 2 ? '<p class="warn">At least 2 ATR from the 20-day average.</p>' : ""}
       ${plan ? `<div class="actions">${btn("prepare", "Size position", t, "primary")}</div>` : ""}
       </section>`;
  }
  let chartInterval = "1D",
    hourlyRange = 80;
  function graph(s, symbol = focus, analysis = reviewFor(symbol), hours = null) {
    if (!s?.tape)
      return `<div class="box stack"><h3>Daily prices</h3><div>${btn("prices", "Load prices · 1 credit")}</div></div>`;
    const timed = !!hours;
    const t = timed ? hourTape(hours) : s.tape,
      levels = timed ? null : planFor(analysis),
      expected = brief.report?.[symbol.endsWith(".PA") ? "fr" : symbol.endsWith(".US") ? "us" : ""]?.expected,
      stale = !!expected && t.date.slice(0, 10) < expected;
    const interval = timed ? "1H" : "1D";
    const periods = timed
      ? [
          [24, "24"],
          [80, "80"],
          [160, "160"],
          [480, "480"],
        ]
      : [
          [22, "1M"],
          [63, "3M"],
          [120, "6M"],
          [252, "1Y"],
        ];
    const toggle = ["1D", "1H"]
      .map(
        (k) =>
          `<button data-interval="${k}" aria-label="${k === "1D" ? "Daily" : "Hourly"} candles" aria-pressed="${interval === k}">${k}</button>`,
      )
      .join("");
    const n = t.close < 1 ? 4 : 2;
    const study = (k, label) => `<button data-study="${k}" aria-pressed="true">${label}</button>`;
    return `<article class="panel price-panel" data-frame="${interval}">
      <div class="price-head"><div class="line"><strong class="quote">${fmt(t.close, n)}</strong><span class="muted">${esc(currency(symbol))}</span><span data-close-move title="${timed ? "Change since previous hourly bar" : "Daily change"}" class="${sign(t.day)}">${t.day == null ? "" : pct(t.day)}</span>${timed ? "" : alerts.button()}</div>
      <div class="periods"><span class="chart-frame" role="group" aria-label="Candle interval">${toggle}</span>${timed ? "<small>Bars</small>" : ""}${periods.map(([v, label]) => `<button data-period="${v}">${label}</button>`).join("")}
      <button data-expand title="Expand chart" aria-label="Expand chart" aria-pressed="false"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" width="16" height="16" aria-hidden="true"><path d="M3 8V3h5m4 0h5v5M3 12v5h5m4 0h5v-5"/></svg></button></div></div>
      <div class="studies">
        ${[20, 50].map((k) => (t["sma" + k] != null ? study(k, "SMA " + k + " " + fmt(t["sma" + k], n)) : "")).join("")}${window.cwfVolume.controls(timed)}${levels ? study("levels", "Plan") : ""}${alerts.zones()}
      </div>
      <small role="status" class="frame-status" hidden></small>
      <div id="reading" class="candle-info"></div>
      <div id="chart" role="img" aria-label="${timed ? "Hourly" : "Daily"} prices, volume by time and price, VWAP and moving averages for ${esc(symbol)}"></div>
      <div class="chart-meta"><span class="${stale ? "warn" : ""}">${esc(t.date)} · ${timed ? "Saved hourly bars" + (stale ? " · Behind " + esc(expected) : "") : stale ? "Stale · Expected " + esc(expected) : s.source === "lake" ? "Local close" : "EODHD APIs"} · ${esc(symbol)} ${timed ? "" : btn("buy", stale ? "↻ Update · 1 credit" : "↻ 1 credit", "prices:" + symbol, "link")}</span><a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ ↗</a></div>
      ${
        timed
          ? ""
          : `<div class="tape-grid">
        ${metric("5 sessions", gain(t.week))}${metric("21 sessions", gain(t.month))}${metric("ATR 14", fmt(t.atr14, n))}${metric("Volume / 20D", fmt(t.volume_ratio20) + "×")}
      </div>
      ${t.price_gap ? '<p class="warn pad">Possible price discontinuity. Check corporate actions.</p>' : ""}`
      }</article>`;
  }
  function hourTape(rows) {
    const [ts, close] = rows.at(-1),
      previous = rows.at(-2)?.[1];
    const sma = (n) => (rows.length < n ? null : rows.slice(-n).reduce((a, r) => a + r[1], 0) / n);
    return {
      close,
      date: new Date(ts * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC",
      day: previous > 0 ? close / previous - 1 : null,
      sma20: sma(20),
      sma50: sma(50),
    };
  }

  // Scanner and company detail use the same local-only interval switch.
  function mountPrice(stock, symbol, analysis, dailyRange, remember) {
    let box = $("#chart").closest(".price-panel"),
      remove,
      disposed = false,
      request;
    function draw(hours) {
      const data = hours ? { bars: hours, tape: hourTape(hours) } : stock;
      remove = window.cwfChart(
        box.querySelector("#chart"),
        data,
        hours ? null : planFor(analysis),
        hours ? hourlyRange : dailyRange,
        (n) => {
          if (hours) hourlyRange = n;
          else {
            dailyRange = n;
            remember(n);
          }
        },
        alerts,
        symbol,
        box.dataset.frame,
      );
      for (const b of box.querySelectorAll("[data-interval]"))
        b.onclick = () => safely(() => change(b.dataset.interval));
    }
    async function change(to) {
      request?.abort();
      const status = box.querySelector(".frame-status");
      status.hidden = true;
      if (box.dataset.frame === to) {
        chartInterval = to;
        return;
      }
      let hours = null;
      if (to === "1H") {
        const controller = (request = new AbortController());
        status.textContent = "Reading saved hourly bars…";
        status.hidden = false;
        try {
          const answer = await api(
            "intraday",
            { interval: "1h", symbol, storedOnly: true },
            controller.signal,
          );
          if (!answer.hourly?.length) throw Error("No saved hourly bars.");
          hours = answer.hourly;
        } catch (e) {
          if (!controller.signal.aborted && !disposed)
            status.textContent = `${symbol} · ${e.message} Showing 1D.`;
          return;
        }
        if (disposed || controller.signal.aborted || !box.isConnected) return;
      }
      chartInterval = to;
      const expanded = box.classList.contains("enlarged");
      remove();
      const template = document.createElement("template");
      template.innerHTML = graph(stock, symbol, analysis, hours);
      const next = template.content.firstElementChild;
      box.replaceWith(next);
      box = next;
      draw(hours);
      if (expanded) box.querySelector("[data-expand]").click();
    }
    draw(null);
    if (chartInterval === "1H") safely(() => change("1H"));
    return () => {
      disposed = true;
      request?.abort();
      remove();
    };
  }
  function drawCursor() {
    if ($("#chart"))
      removeChart = mountPrice(state.stocks[focus], focus, reviewFor(focus), range, (n) => {
        range = n;
      });
  }
  let simulationDays = 5;
  function scenarios(s) {
    if (!s?.tape) return "";
    return `<section class="panel simulation">
        <div class="spread paneltop"><h2>Monte Carlo</h2><div class="tabs" aria-label="Simulation horizon">
          ${[2, 3, 4, 5].map((d) => btn("mc", d + "D", d, d === simulationDays ? "active" : "")).join("")}
        </div></div>
        <div id="fan" aria-live="polite" class="pad"><p>Simulating paths…</p></div>
      </section>`;
  }
  async function simulate(n, attached = null) {
    const node = attached?.node || $("#fan"),
      s = attached?.stock || state.stocks[focus],
      t = attached?.t || focus;
    if (!node || !s?.bars) return;
    if (!attached) simulationDays = n;
    for (const button of $$("[data-act=mc]")) {
      button.classList.toggle("active", Number(button.dataset.id) === n);
      button.setAttribute("aria-pressed", String(Number(button.dataset.id) === n));
    }
    const key = t + ":" + n;
    node.dataset.run = key;
    if (s.bars.length < 64) {
      node.textContent = "At least 64 closes are required to simulate paths.";
      return;
    }
    try {
      const review = attached ? s.review : reviewFor(t),
        risk = planFor(review);
      // A saved plan has its own live deadline and trailing rule. Do not
      // present fixed barriers as a simulation of that plan.
      const levels = review?.plan ? null : risk;
      const data = await api("simulation", { symbol: t, bars: s.bars.slice(-253), days: n, levels });
      if (!node.isConnected || node.dataset.run !== key || (!attached && t !== focus)) return;
      const { band, spot, loss, above } = data,
        tail = band.at(-1),
        d = spot < 1 ? 4 : 2;
      const points = [[spot, spot, spot, spot, spot], ...band];
      const min = Math.min(...points.map((p) => p[0])),
        max = Math.max(...points.map((p) => p[4]));
      const small = node.clientWidth < 540,
        W = small ? 354 : 680,
        H = small ? 199 : 207,
        edge = W - 78;
      const x = (i) => 14 + ((edge - 14) * i) / n;
      const y = (v) => (max === min ? H / 2 : 17 + ((max - v) * (H - 54)) / (max - min));
      const path = (k) => points.map((p, i) => x(i) + "," + y(p[k]));
      const bandShape = (lo, hi, fill) =>
        `<polygon points="${[...path(lo), ...path(hi).reverse()].join(" ")}" fill="${fill}"/>`;
      const grid = points
        .map(
          (p, i) =>
            `<path d="M${x(i)} 10V${H - 28}" stroke="#283b4c" stroke-dasharray="3 4"/><text x="${x(i)}" y="${H - 7}" text-anchor="middle" fill="#98b1c6">${i ? "D+" + i : "D"}</text>`,
        )
        .join("");
      const labelY = [y(tail[4]), y(tail[2]), y(tail[0])];
      labelY[1] = Math.max(33, Math.min(H - 54, labelY[1]));
      labelY[0] = Math.min(labelY[0], labelY[1] - 18);
      labelY[2] = Math.max(labelY[2], labelY[1] + 18);
      const lines = [4, 2, 0]
        .map((k, i) => {
          const c = i === 1 ? "#67e8c1" : "#95b8ef";
          return `<polyline points="${path(k).join(" ")}" stroke="${c}" stroke-width="${i === 1 ? 2.3 : 1.1}" fill="none"/><circle cx="${edge}" cy="${y(tail[k])}" r="2.8" fill="${c}"/><text x="${W - 2}" y="${labelY[i] + 4}" text-anchor="end" fill="${c}" font-weight="650">${fmt(tail[k], d)}</text>`;
        })
        .join("");
      const dist = tail.map((v) => v / spot - 1);
      const first = data.firstEvent;
      const events = first
        ? `<div class="mc-event">
        <small>First level reached at the close · D+1 to D+${n}</small>
        <div class="mc-counts">${[
          ["trigger", "Confirmation", "pos"],
          ["stop", "Invalidation", "neg"],
          ["pending", "Neither", "muted"],
        ]
          .map(
            ([key, title, cls]) =>
              `<div><small>${title}</small><b class="${cls}">${fmt((100 * first[key]) / data.paths, 1)} %</b></div>`,
          )
          .join("")}</div>
        </div>`
        : "";
      const short = risk?.side === "short";
      const comment = short ? "Above last close" : "Below last close";
      node.innerHTML = `
        <div class="mc-lead"><div><small>Median at D+${n}</small><strong>${fmt(tail[2], d)} ${esc(currency(t))}</strong> ${gain(dist[2])}</div>
        <div><small>${comment}</small><b>${fmt(short ? above : loss, 1)} %</b></div></div>
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Simulated closing prices. The 5th to 95th percentiles range from ${fmt(tail[0], d)} to ${fmt(tail[4], d)}." class="mc-fan">
        ${grid}${bandShape(0, 4, "#183550")}${bandShape(1, 3, "#27557b")}
        <path d="M14 ${y(spot)}H${edge}" stroke="#9aafbd" stroke-dasharray="3 4"/>
        ${lines}<circle cx="14" cy="${y(spot)}" r="3" fill="#d0dfeb"/>
        </svg>
        <div class="mc-key"><span>5th to 95th</span><span>25th to 75th</span><span>Median</span></div>
        <div class="mc-stats"><span>D+${n} · 5th percentile ${gain(dist[0])}</span><span>95th percentile ${gain(dist[4])}</span></div>
        ${events}
        ${data.shock ? '<p class="warn">A daily move of at least 15% appears in this sample. Check corporate actions.</p>' : ""}
        <p class="muted">These frequencies describe simulated paths. They cannot establish the probability of a profitable trade.</p>
        <details><summary>10,000 paths · ${data.periods} historical returns</summary>
          <p>From ${esc(data.first)} to ${esc(data.date)}. Three-session circular blocks sampled with replacement. Prices are ${data.adjusted ? "adjusted and rebased to the last close" : "unadjusted"}. Fixed seed ${data.seed}. Bands show percentiles at each close. ${first ? "Only the first event counts. Confirmation requires a strict break. A close exactly on the invalidation level counts as invalidation. Levels stay fixed. " : ""}Excludes fees, fills and order execution.</p></details>
        `;
    } catch (error) {
      if (node.dataset.run === key) node.textContent = error.message;
    }
  }
  function discussion() {
    const names = Object.keys(state.stocks).filter((t) => t !== focus && state.stocks[t].profile);
    const ideas = [
      ...(state.stocks[focus]?.tape
        ? ["What would invalidate this trend over the next five sessions?", "Simulate 5 sessions"]
        : []),
      ...(state.stocks[focus]?.profile ? ["Does cash flow support net income?"] : []),
    ];
    return `<section class="panel chat-panel"><div class="spread"><h2>Ask about ${esc(focus)}</h2>${thread.length ? btn("resetChat", "Clear", "", "link") : btn("settings", model || "Local tools", "", "link")}</div>
    ${names.length ? `<details><summary>Compare ${esc(compare.join(", "))}</summary>${names.map((n) => `<label class="check"><input type="checkbox" class="peer" value="${esc(n)}" ${compare.includes(n) ? "checked" : ""}>${esc(n)}</label>`).join("")}</details>` : ""}
    <div class="conversation" id="thread">${thread
      .map(
        (
          t,
          i,
        ) => `<article><div class="question">${esc(t.question)}</div><div class="prompt">${esc(t.answer)}</div>
    <small>${t.engine === "rules" ? "Closing price rules · No model" : t.engine === "artifact" ? "Local calculation" : t.engine === "unavailable" ? "Chat unavailable" : "Local Ollama"}</small>
    ${t.engine !== "unavailable" ? btn("freezeReply", "Freeze as View", i, "link") : ""}
    ${["ollama", "unavailable"].includes(t.engine) && !t.evidence.length ? `<div class="ideas">${btn("askIdea", "Support and resistance", "Show support and resistance", "chip")}${btn("flows", "Check data", "", "chip")}${btn("settings", "Settings", "", "chip")}</div>` : ""}
    ${t.evidence.length ? `<details><summary>Cited sources · ${t.evidence.length}</summary><pre>${esc(JSON.stringify(t.evidence, null, 2))}</pre></details>` : ""}</article>`,
      )
      .join("")}</div>
    ${!thread.length ? `<div class="ideas">${ideas.map((q) => btn("askIdea", q, q, "chip")).join("")}</div>` : ""}
    <div class="askbar"><textarea id="question" maxlength="850" rows="2" aria-label="Question" placeholder="Ask a question or request a chart…"></textarea>${btn("ask", sending ? "…" : "Ask", "", "primary")}</div></section>`;
  }
  function company() {
    const s = state.stocks[focus];
    if (!s) return welcome();
    const available = new Set([
      focus,
      ...Object.keys(state.stocks),
      ...["fr", "us"].flatMap(
        (m) => brief.report?.[m]?.baskets?.flatMap((g) => g.picks.map((p) => p.symbol)) || [],
      ),
    ]);
    const r = views.row(focus);
    return `<div class="spread stock-tabs"><div class="line">${fromScanner ? btn("scanner", "← Scanner", "", "ghost") : views.active() ? btn("backView", "← View", "", "ghost") : btn("brief", "← Briefing", "", "ghost")}
    <select aria-label="Stock" id="focus">${[...available].map((t) => opt(t, t, focus)).join("")}</select>${watchButton(focus)}
    <div class="tabs">${[
      ["chart", "Chart"],
      ["finance", "Financials"],
      ["news", "News"],
      ["sim", "Simulation"],
    ]
      .map(([key, title]) => btn("artifact", title, key, artifact === key ? "active" : ""))
      .join("")}</div></div>
    <div class="line">${btn("plan", "Create plan", focus)}</div></div>
    <div class="workspace"><div class="artifacts">${
      artifact === "chart"
        ? graph(s)
        : artifact === "finance"
          ? (r?.company
              ? panel(r.company.name || focus, `<div class="pad">${views.fundamentals(focus)}</div>`)
              : "") + finance(s.profile)
          : artifact === "news"
            ? panel("Headlines", views.newsList(r?.news, focus))
            : scenarios(s) || graph(s)
    }</div>
      <div class="analysis-side">${reviewCard(focus)}${discussion()}</div></div>`;
  }
  function affiliate() {
    return `<p class="terms"><b>Ad</b> · <a href="https://eodhd.com/pricing?via=slmar" target="_blank" rel="noopener noreferrer sponsored">Compare EODHD APIs plans ↗</a><br>Affiliate link. I may earn a commission on eligible subscriptions.</p>`;
  }
  function welcome() {
    const fresh = setup.state().canConfigure && !connected;
    return `<section class="launch-pad" aria-label="Start here">
      <button data-act="${fresh ? "setup" : "firstTicker"}" class="start-action">
      <svg viewBox="0 0 36 32" width="36" height="32" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M7 12v16m10-21v18M27 1v17"/><path fill="#161c1a" d="M4 16h6v7H4zM14 10h6v10h-6zM24 5h6v8h-6z"/></svg>
      <span><b>${fresh ? "Use your own data" : "Open a daily chart"}</b><small>${fresh ? "Set up your API keys" : "Enter a US or Paris ticker"}</small></span></button>
      <button data-act="openPreview" class="start-action">
      <svg viewBox="0 0 36 32" width="36" height="32" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="3" y="4" width="30" height="24" rx="3"/><path d="M3 11h30M14 11v17M18 22l4-4 3 2 4-5"/></svg>
      <span><b>Try the offline demo</b><small>Fictional data · No key needed</small></span></button>
      <div class="line">${btn("newList", "Rank my stocks", "us", "link")}${btn("guide", "Getting started", "", "link")}</div>
    </section>`;
  }
  function guide() {
    popup(
      "Your first View",
      `<h3>1 · Try a screen</h3><p>Switch between longs and shorts, open a chart and inspect the rules behind a rank. The example uses fictional prices. It never writes to your library.</p>
    <div>${btn("openPreview", "Interactive demo")}</div>
    <h3>2 · Rank your own stocks</h3><p>Choose US or France and enter up to 30 symbols. Saving the View is free. Load daily prices when ready. Each symbol uses one API credit. You can add financials and headlines separately.</p>
    <p>${connected ? "CWF found a local key. Review the cost before each import." : "Use your EODHD key to import data. You can also try the public AAPL.US example."}</p>
    ${setup.state().canConfigure ? btn("setup", "Set up API keys") : ""}
    <div class="actions">${btn("newList", "Rank my stocks", "us", "primary")}${btn("demo", "Try public AAPL.US")}</div>
    <h3>3 · Make it yours</h3><p>Add a weekly chart with + Block. Leave the symbol blank to follow the selected row. Drag a grip to reorder. Use Ollama locally or select AI View to review a custom OpenRouter request. For a wider search, open Universes. Update shows the credit estimate for the selected list. In Scanner, review the proposed filters before freezing a tab.</p>${affiliate()}`,
    );
  }
  function requestArtifact(q) {
    const mc = /monte carlo|simulat|scenarios? for|^now \d+ (?:day|session)/i.test(q);
    const d = q.match(/\b([2-5])\s*(?:d|session)/i);
    if (mc) {
      if (!state.stocks[focus].tape) throw Error("Load prices to run a simulation.");
      artifact = "sim";
      simulationDays = d ? Number(d[1]) : 5;
      return (
        "Simulating " +
        simulationDays +
        " sessions for " +
        focus +
        ". The shaded area shows the range of historical scenarios."
      );
    }
    if (/\b(news|headlines?)\b/i.test(q)) {
      artifact = "news";
      return views.row(focus)?.news?.length
        ? "The latest available headlines are in the News panel."
        : "No recent local headlines for " + focus + ". You can update the feed in News.";
    }
    if (/\b(chart|candles?|plot|graph|candlestick)\b/i.test(q) && !/revenue|debt|profit|earnings/i.test(q)) {
      const m = q.match(/\b([136])\s*(?:months?|m)\b/i);
      range = /year|1y/i.test(q) ? 252 : m ? { 1: 22, 3: 63, 6: 120 }[m[1]] : 120;
      artifact = "chart";
      chartInterval = /\b(?:hourly|1\s*h(?:ou)?r?|one[- ]hour)\b/i.test(q) ? "1H" : "1D";
      return chartInterval === "1H"
        ? "Checking saved hourly bars for " + focus + "."
        : "Showing " + focus + " with up to " + range + " daily candles.";
    }
    if (
      /\b(financials?|fundamentals?|margin|earnings|income|balance sheet|revenue|cash flow|valuation|profit|roe|debt)\b/i.test(
        q,
      )
    ) {
      artifact = "finance";
      if (!state.stocks[focus]?.profile || /^(?:show|display|open|list|plot)\b/i.test(q))
        return "The Financials panel shows available figures. Annual and quarterly comparisons require filed statements.";
    }
    return "";
  }
  async function ask() {
    const q = $("#question").value.trim();
    if (!q) throw Error("Enter a question.");
    if (/(?:api[_ -]?(?:token|key)|password|bearer)\s*[:=]|\b[A-Za-z0-9._-]{30,}\b/i.test(q))
      throw Error("Keep keys out of chat. Use the EODHD APIs connection instead.");
    if (sending) return;
    if (await views.buildComparison(q)) return;
    if (await views.buildSwing(q, focus)) return;
    if (await views.askMarket(q, focus, false, true)) return;
    if (/^((ask (the )?)?scan(ner)?\b|pick (me )?(\d|one|two|three|four|five)\b)/i.test(q))
      return startScanner(q.replace(/^(ask (the )?)?scan(ner)?\s*[: ]?\s*/i, ""));
    if (
      /\b(support|resistance|s\/r)\b/i.test(q) &&
      !/\b(news|earnings|revenue|simulation|monte carlo)\b/i.test(q)
    ) {
      const current = focus,
        stock = state.stocks[current];
      if (!stock?.bars?.length) throw Error("Load daily prices to find support and resistance.");
      const { levels } = await api("context", {
        symbol: current,
        bars: stock.bars.slice(-252).map((row) => row.slice(0, 7)),
      });
      if (current !== focus || page !== "company") return;
      const lines = [current + " · " + stock.tape.date];
      for (const field of ["support", "resistance"]) {
        const near = (levels.levels || []).filter((l) => l.kind === field).slice(0, 3);
        lines.push(
          (field === "support" ? "Support" : "Resistance") +
            " · " +
            (near.length
              ? near
                  .map(
                    (l) =>
                      fmt(l.price, stock.tape.close < 1 ? 4 : 2) +
                      " (" +
                      l.strength +
                      ", " +
                      l.dates.length +
                      (l.dates.length === 1 ? " test)" : " tests)"),
                  )
                  .join(", ")
              : "No confirmed level"),
        );
      }
      lines.push(levels.problem || "Select S/R to see the pivot dates and the calculation.");
      artifact = "chart";
      thread.push({ question: q, answer: lines.join("\n"), evidence: [], engine: "artifact" });
      render();
      return;
    }
    const action = requestArtifact(q);
    if (action) {
      thread.push({ question: q, answer: action, evidence: [], engine: "artifact" });
      render();
      return;
    }
    const refs = [focus, ...compare],
      profiles = refs.map(
        (t) =>
          state.stocks[t]?.profile || {
            symbol: t,
            name: "",
            sector: "",
            country: "",
            currency: currency(t),
            quote: currency(t),
            updated: "",
            snapshot: {},
            yearly: [],
            quarterly: [],
          },
      );
    const tapes = Object.fromEntries(
      refs.filter((t) => state.stocks[t]?.tape).map((t) => [t, state.stocks[t].tape]),
    );
    const target = thread,
      request = {
        model,
        question: q,
        bars: state.stocks[focus]?.bars?.slice(-50) || [],
        local_chart: state.stocks[focus]?.source === "lake",
        frequency: period,
        profiles,
        tapes,
        confirmed: true,
        history: thread
          .filter((t) => t.engine === "ollama")
          .slice(-2)
          .map((t) => ({ question: t.question, answer: t.answer.slice(0, 1200) })),
      };
    sending = true;
    const trigger = $("[data-act=ask]");
    trigger.disabled = true;
    trigger.textContent = "Analyzing…";
    try {
      const result = await api("chat", request);
      if (target === thread) {
        thread.push({
          question: q,
          answer: result.text + (result.truncated ? "\nResponse interrupted." : ""),
          engine: result.engine,
          cited: result.cited,
          evidence: result.evidence,
        });
        if (page === "company") render();
      }
    } catch (error) {
      if (target === thread) {
        thread.push({
          question: q,
          answer: error.message || "Unable to read the selected data.",
          engine: "unavailable",
          evidence: [],
        });
        if (page === "company") render();
      }
    } finally {
      sending = false;
      const el = $("[data-act=ask]");
      if (el) {
        el.disabled = false;
        el.textContent = "Ask";
      }
    }
  }

  let discovery = [],
    importing = false,
    cancel = false;
  function dataForm(symbols = "", kind = "prices") {
    discovery = [];
    cancel = false;
    const list = symbols || state.watch.join(", ");
    popup(
      "EODHD APIs market data",
      `<div class="tabs">${["List", "ETF", "US sector"].map((l, i) => btn("source", l, i, i === 0 ? "active" : "")).join("")}</div>
 <div id="findArea" class="stack" hidden></div>
 <label>Symbols · up to 50<textarea id="codes" placeholder="AAPL.US, MSFT.US, SPY.US">${esc(list)}</textarea></label>
 <label>Data to load<select id="kind">${opt("prices", "Daily prices · 1 credit per stock", kind)}${opt("accounts", "Financials and valuation · 10 credits per stock", kind)}${opt("both", "Prices and financials · 11 credits per stock", kind)}</select></label>
 ${connected ? '<span class="muted">Local EODHD key found</span>' : '<label>Personal EODHD APIs key<input type="password" id="key" autocomplete="off" maxlength="160" placeholder="This dialog only"></label>'}
 <label class="save-cache"><input type="checkbox" id="viewCache"> Keep a copy in the shared View library on this computer</label>
 <div id="cost" class="help"></div><small>Confirm before sending symbols and your key to EODHD APIs. Include SPY.US or CAC.PA for the separate Screener.</small>
 <div id="progress" role="status"></div><div class="actions">${btn("load", "Review and load", "", "primary")}${btn("demo", "Public AAPL.US demo")}<button id="stop" data-act="stop" hidden>Stop after this stock</button></div>
 ${affiliate()}`,
    );
    $("#codes").oninput = estimate;
    $("#kind").onchange = estimate;
    estimate();
  }
  function codes() {
    return [
      ...new Set(
        $("#codes")
          .value.toUpperCase()
          .split(/[\s,;]+/)
          .filter(Boolean)
          .map((s) => (s.includes(".") ? s : s + ".US")),
      ),
    ];
  }
  function estimate() {
    const n = codes().length,
      kind = $("#kind").value;
    $("#cost").textContent =
      `${n} stocks · ${n * (kind === "both" ? 11 : kind === "accounts" ? 10 : 1)} estimated credits · Coverage depends on your plan`;
  }
  function source(i) {
    $$("[data-act=source]").forEach((el, j) => el.classList.toggle("active", i === j));
    $("#findArea").hidden = i === 0;
    $("#findArea").innerHTML = !i
      ? ""
      : `${i === 1 ? '<label>ETF<input id="target" value="SPY.US"></label>' : `<label>Sector<select id="target">${["Technology", "Healthcare", "Financial Services", "Industrials", "Energy", "Utilities", "Consumer Cyclical", "Consumer Defensive", "Communication Services", "Basic Materials", "Real Estate"].map((k) => opt(k, k, "Technology")).join("")}</select></label>`}
 <div>${btn("discover", i === 1 ? "Find holdings · 10 credits" : "List companies · 5 credits", i === 1 ? "etf" : "sector")}</div><div id="choices"></div>`;
  }
  function keyValue() {
    if (connected) return "";
    const k = $("#key")?.value.trim() || "";
    if (k.length < 3) throw Error("Enter your EODHD APIs key.");
    return k;
  }
  const quote = (action, target, key, cache = false) =>
    api("data", {
      action,
      target,
      key,
      units: action === "prices" ? 1 : action === "sector" ? 5 : 10,
      cache,
      confirmed: true,
    });
  function loading(on) {
    busy = on;
    $$("dialog button,dialog input,dialog textarea,dialog select").forEach((el) => {
      if (el.id !== "stop") el.disabled = on;
    });
    if ($("#stop")) $("#stop").hidden = !on || !importing;
  }
  async function discover(action) {
    const k = keyValue(),
      v = $("#target").value.trim();
    if (!confirm(`Look up ${v} on EODHD APIs for about ${action === "etf" ? 10 : 5} credits?`)) return;
    loading(true);
    try {
      discovery = await quote(action, v, k);
      $("#choices").innerHTML =
        `<small>Select stocks to add to your list.</small>` +
        discovery
          .map(
            ([sym, name]) =>
              `<label class="check"><input type="checkbox" class="discovery" value="${esc(sym)}" ${codes().includes(sym) ? "checked" : ""}>${esc(sym)} · ${esc(name)}</label>`,
          )
          .join("");
    } finally {
      loading(false);
    }
  }
  async function loadData(demo = false) {
    if (!$("#codes")) dataForm("AAPL.US", "both");
    const names = demo ? ["AAPL.US"] : codes(),
      k = demo ? "demo" : keyValue(),
      kind = demo ? "both" : $("#kind").value,
      cache = !demo && !!$("#viewCache")?.checked;
    if (
      !names.length ||
      names.length > 50 ||
      names.some((n) => !/^[A-Z0-9][A-Z0-9_-]{0,23}\.[A-Z0-9]{1,8}$/.test(n))
    )
      throw Error("Check the symbols and list size.");
    if (new Set([...Object.keys(state.stocks), ...names]).size > 120)
      throw Error("Local limit of 120 stocks. Remove stocks from the screener.");
    if (
      !confirm(
        demo
          ? "Load sample prices and financials for AAPL.US using the EODHD APIs public demo token?"
          : `${$("#cost").textContent}\n${names.join(", ")}${cache ? "\nKeep a copy in the local View library." : ""}\nSend these EODHD APIs requests?`,
      )
    )
      return;
    cancel = false;
    importing = true;
    loading(true);
    if ($("#key")) $("#key").value = "";
    const actions = kind === "both" ? ["prices", "accounts"] : [kind];
    let loaded = 0;
    let failure = "";
    try {
      for (const name of names) {
        if (cancel) break;
        $("#progress").textContent = `${loaded + 1} / ${names.length} · ${name}`;
        for (const op of actions) {
          const x = await quote(op, name, k, cache);
          const prev = state.stocks[name] || {};
          if (op === "prices" && prev.bars?.at(-1)?.[0] > x.tape.date)
            throw Error("Newer prices are already available.");
          state.stocks[name] = op === "prices" ? { ...prev, ...x, source: "api" } : { ...prev, profile: x };
        }
        loaded++;
      }
    } catch (e) {
      failure = e.message;
    } finally {
      importing = false;
      loading(false);
      $("#progress").textContent = "";
      $("#stop").hidden = true;
    }
    if (state.stocks[names[0]]) {
      artifact = kind === "accounts" ? "finance" : "chart";
      focus = names[0];
      thread = [];
      compare = [];
      page = "company";
      await persist();
      if (cache) views.invalidate(names);
      render();
    }
    if (loaded && actions.includes("prices")) await alerts.sync();
    if (failure) throw Error(`${loaded} stocks complete. Import stopped. ${failure}`);
    modal.close();
    say(`${loaded} stocks loaded. Automatic refresh is off.`);
  }
  function riskForm(t, levels = null) {
    const s = state.stocks[t];
    popup(
      "Plan · " + t,
      `<p>Amounts in ${esc(currency(t))}. Last close ${fmt(s?.tape?.close)}. You choose the levels and limits.</p>
 <div class="formgrid"><label>Side<select id="side"><option value="long">Long</option><option value="short">Short</option></select></label>
 ${[
   ["entry", "Trigger"],
   ["stop", "Invalidation"],
   ["target", "Target"],
   ["budget", "Risk budget"],
   ["ceiling", "Maximum exposure"],
 ]
   .map(([k, l]) => `<label>${l}<input id="${k}" type="number" min=".0001" step="any"></label>`)
   .join("")}</div>
 <div class="help" id="size">Whole shares only. An opening gap can push losses beyond your risk budget.</div>
 <div class="actions">${btn("size", "Calculate", t, "primary")}</div>`,
    );
    if (levels) {
      $("#side").value = levels.side;
      $("#entry").value = levels.trigger;
      $("#stop").value = levels.stop;
    }
    modal.oninput = () => {
      if ($("#size")) $("#size").textContent = "Recalculate after editing.";
    };
  }
  async function sizing() {
    const values = Object.fromEntries(
      ["entry", "stop", "target", "budget", "ceiling"].map((k) => [k, Number($("#" + k).value)]),
    );
    values.side = $("#side").value;
    const size = await api("plan", values);
    $("#size").textContent =
      `${size.shares} shares · exposure ${fmt(size.notional)} · estimated risk ${fmt(size.risk)} · potential gain ${fmt(size.gain)} · ${fmt(size.multiple)} R. Excludes gaps and costs.`;
  }
  const alerts = window.cwfAlerts({ api, esc, fmt, say, safely, btn, popup, gain });
  const views = window.cwfViews({
    alerts,
    $,
    $$,
    btn,
    esc,
    opt,
    fmt,
    gain,
    pct,
    short,
    sign,
    metric,
    spark,
    api,
    panel,
    popup,
    say,
    safely,
    render,
    openStock,
    planFor,
    modal,
    welcome,
    setup,
    affiliate,
    batch(on) {
      cancel = false;
      importing = on;
      loading(on);
    },
    stopped: () => cancel,
    simulate,
    macro,
    riskForm,
    dataForm,
    refresh,
    refreshStatus: () => briefing.status(),
    showFlows: (msg) => briefing.flows(msg),
    table,
    info: () => ({ brief, area, archive, connected, focus, state, model, page, automatic }),
    jump(dest) {
      page = dest;
      render();
    },
    universeStore: () => universes,
    checkUniverse: (id, inspect) => universes.check(id, inspect),
    showScanner(q, spec) {
      return startScanner(q, spec);
    },
    async showBrief(m) {
      area = m;
      page = "brief";
      await refresh();
    },
    async askStock(t, q) {
      await openStock(t);
      if (modal.open || !$("#question")) return;
      $("#question").value = q;
      return ask();
    },
    async stockArtifact(t, k) {
      await openStock(t);
      artifact = k;
      render();
    },
    heatmap(b, i) {
      const previous = lookback;
      lookback = [1, 5, 21].indexOf(b.days);
      const html = heatmap(brief.report?.[b.area] || {}).replaceAll(
        'data-act="lookback"',
        'data-act="blockLookback" data-block="' + i + '"',
      );
      lookback = previous;
      return html;
    },
  });
  const universes = window.cwfUniverses({
    api,
    esc,
    popup,
    modal,
    safely,
    say,
    setup,
    show() {
      page = "universes";
      render();
    },
    updated() {
      views.clear();
      scanner.invalidate();
    },
  });
  const pulse = window.cwfPulse({ api, esc, fmt, info: () => ({ model, automatic, page }) });
  const briefing = window.cwfBriefing({
    universes,
    api,
    esc,
    btn,
    views,
    popup,
    info: () => ({ brief, area, archive, connected, model, automatic, page, state, focus }),
  });
  let fromScanner = false;
  const scanner = window.cwfScanner({
    universes,
    api,
    esc,
    fmt,
    opt,
    gain,
    short,
    btn,
    views,
    graph,
    mountPrice,
    safely,
    popup,
    info: () => ({ area, model, state }),
  });
  function startScanner(q = "", spec) {
    scanner.open(q, spec);
    page = "scanner";
    render();
  }
  function render() {
    scanner.leave();
    views.cleanup();
    if (removeChart) {
      removeChart();
      removeChart = null;
    }
    navigationState(page);
    main.innerHTML = {
      home: views.home,
      universes: universes.ui,
      view: views.view,
      brief: dashboard,
      company,
      scanner: scanner.ui,
    }[page]();
    views.mount().catch((e) => warn(e.message));
    pulse.mount(page);
    if (page === "universes") safely(universes.mount);
    if (page === "scanner") scanner.mount().catch((e) => warn(e.message));
    if (page === "company") {
      drawCursor();
      simulate(simulationDays);
      if ($("#thread")) $("#thread").scrollTop = $("#thread").scrollHeight;
    }
  }
  async function refresh(name = "") {
    const res = await api("brief", { name });
    reviews = name ? {} : await reviewBrief(res);
    brief = res;
    archive = name;
    briefing.status();
    if (page === "brief" || page === "home") render();
  }
  async function openStock(t) {
    if (page !== "company") fromScanner = page === "scanner";
    if (modal.open) modal.close();
    await views.load([t], true);
    const rec = views.row(t);
    const existing = state.stocks[t] || {};
    if (!rec?.prices && !existing.tape && !rec?.profile && !existing.profile && !rec?.company)
      return dataForm(t, "prices");
    state.stocks[t] = { ...existing, ...(rec?.prices || {}) };
    if (rec?.profile) state.stocks[t].profile = rec.profile;
    artifact = state.stocks[t].tape ? "chart" : "finance";
    await persist();
    if (shared && state.stocks[t]?.source === "lake") {
      delete reviews[t];
      Object.assign(reviews, await reviewBatch(t.endsWith(".PA") ? "fr" : "us", [t]));
    }
    if (focus !== t) {
      thread = [];
      compare = [];
    }
    focus = t;
    page = "company";
    render();
    window.scrollTo(0, 0);
  }
  async function act(a, v) {
    switch (a) {
      case "universes":
        if (modal.open) modal.close();
        page = "universes";
        break;
      case "flows":
        return briefing.flows();
      case "refreshLocal": {
        const panel = modal.open;
        if (modal.open) modal.close();
        const reloadButtons = document.querySelectorAll(
          '[data-act="refreshLocal"],#flowStatus,#dbMobile button',
        );
        reloadButtons.forEach((el) => (el.disabled = true));
        try {
          views.clear();
          await Promise.all([refresh(), universes.load()]);
          if (page === "company" && focus) {
            await views.load([focus], true);
            const rec = views.row(focus);
            if (rec?.prices?.tape) Object.assign(state.stocks[focus], rec.prices);
            if (rec?.profile) state.stocks[focus].profile = rec.profile;
          }
          if (page === "scanner") scanner.invalidate();
          if (!["home", "brief"].includes(page)) render();
          await alerts.sync();
          const result = await briefing.status();
          const behind = ["fr", "us"].filter(
            (a) => !result?.[a]?.date || result[a].date !== result[a].expected,
          );
          const report = behind.length
            ? "Reread local files. Check the archive dates."
            : "Local data reread · No credits used";
          if (panel || behind.length) await briefing.flows(report);
          else say(report);
        } finally {
          reloadButtons.forEach((el) => (el.disabled = false));
        }
        return;
      }
      case "scanner":
        return startScanner();
      case "audit":
        return views.method(brief.report?.[area], v);
      case "guide":
        return guide();
      case "setup":
        return setup.open(v);
      case "keyEdit": {
        const row = $(`[data-provider="${v}"]`);
        row.querySelector(".key-field").hidden = false;
        row.querySelector("input").focus();
        return;
      }
      case "keySave":
      case "keyForget":
        return setup.change(v, a === "keyForget");
      case "firstTicker":
        if (modal.open) modal.close();
        if (page !== "home") await views.act("home", "");
        $("#compose textarea").placeholder = "Enter a ticker, e.g. AAPL.US or AF.PA";
        $("#compose textarea").focus();
        return;
      case "alerts":
        return alerts.show();
      case "removeAlert":
        return alerts.remove(Number(v));
      case "artifact":
        artifact = v;
        break;
      case "backView":
        return views.back();
      case "close":
        modal.close();
        return;
      case "brief":
        if (modal.open) modal.close();
        await syncWatch();
        views.clear();
        page = "brief";
        return refresh();
      case "company":
        if (focus) return openStock(focus);
        page = "company";
        break;
      case "ticker":
        return openStock(v);
      case "watch":
        if (shared && /\.(US|PA)$/.test(v)) {
          await syncWatch({ action: "watch", ticker: v, on: !state.watch.includes(v) });
          break;
        }
        state.watch = state.watch.includes(v) ? state.watch.filter((t) => t !== v) : [...state.watch, v];
        if (shared) browserWatch = state.watch.filter((t) => !/\.(US|PA)$/.test(t));
        await persist();
        break;
      case "lookback":
        lookback = Number(v);
        break;
      case "sector":
        selectedSector = v;
        break;
      case "area":
        selectedSector = "";
        area = v;
        break;
      case "refresh":
        views.clear();
        return refresh();
      case "quitCwf":
        if (!desktop || !confirm("Quit this CWF session? Unsaved edits in its tabs will be lost.")) return;
        await api("quit", { confirmed: true });
        try {
          sessionStorage.removeItem("cwf.session");
        } catch {}
        modal.close();
        document.body.innerHTML =
          '<main class="home"><div class="chat-welcome"><h1>CWF closed</h1><p>You can close this tab. Open CWF again to start a new session.</p></div></main>';
        return;
      case "settings":
        return settings();
      case "models":
        await getModels();
        return settings();
      case "applySettings": {
        const next = $("#keep").checked;
        if (keep && !next && !confirm("Clear the copy saved by this browser? This session stays open."))
          return;
        const clear = keep && !next;
        keep = next;
        const choice = await api("preferences", {
          action: "save",
          model: $("#model").value,
          automatic: $("#autoBrief").checked,
        });
        preferred = choice.model || "off";
        model = choice.model;
        automatic = choice.automatic;
        modelChanged();
        await persist(clear);
        modal.close();
        break;
      }
      case "data":
        return dataForm("", v === "accounts" ? "accounts" : "prices");
      case "source":
        return source(Number(v));
      case "demo":
        return loadData(true);
      case "load":
        return loadData();
      case "stop":
        cancel = true;
        return;
      case "discover":
        return discover(v);
      case "fundamentals":
        return dataForm(focus, "accounts");
      case "prices":
        return dataForm(focus, "prices");
      case "reload":
        return dataForm(v, "prices");
      case "freq":
        period = v;
        thread = [];
        break;
      case "mc":
        return simulate(Number(v));
      case "askIdea":
        $("#question").value = v;
        return ask();
      case "ask":
        return ask();
      case "freezeReply":
        return views.freezeReply(thread[Number(v)], focus);
      case "resetChat":
        thread = [];
        break;
      case "prepare": {
        const plan = planFor(reviewFor(v));
        if (!plan) throw Error("Refresh levels.");
        return riskForm(v, plan);
      }
      case "plan":
        return riskForm(v);
      case "size":
        return sizing();
      case "remove": {
        if (!confirm(`Remove ${v} and its prices from local storage? Saved Views will stay.`)) return;
        delete state.stocks[v];
        if (v === focus) {
          focus = "";
          thread = [];
        }
        compare = compare.filter((t) => t !== v);
        await persist();
        break;
      }
      default:
        return views.act(a, v);
    }
    render();
  }
  async function safely(fn) {
    try {
      warn("");
      await fn();
    } catch (e) {
      warn(e.message || "Action interrupted.");
    }
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b || b.disabled || (busy && b.dataset.act !== "stop")) return;
    safely(async () => {
      if (b.dataset.act === "blockLookback")
        return views.edit((p) => (p.blocks[Number(b.dataset.block)].days = [1, 5, 21][Number(b.dataset.id)]));
      await act(b.dataset.act, b.dataset.id || "");
      if (b.dataset.nav && !modal.open) window.scrollTo(0, 0);
    });
  });
  // Clear a validation error while typing. A blur-triggered change event
  // would otherwise move the dialog button between pointerdown and click.
  modal.addEventListener("input", () => {
    if (!busy && modal.open) warn("");
  });
  document.addEventListener(
    "change",
    (e) =>
      e.target.matches("#focus,#chooseModel,.discovery,.peer") &&
      safely(async () => {
        const t = e.target;
        if (t.id === "focus") return openStock(t.value);
        if (t.id === "chooseModel") {
          model = t.value;
          modelChanged();
          thread = [];
          await persist();
          render();
        }
        if (t.classList.contains("discovery")) {
          const ids = new Set(codes());
          if (t.checked) ids.add(t.value);
          else ids.delete(t.value);
          $("#codes").value = [...ids].join(", ");
          estimate();
        }
        if (t.classList.contains("peer")) {
          const peers = $$(".peer:checked");
          if (peers.length > 2) {
            t.checked = false;
            throw Error("Select up to three stocks.");
          }
          compare = peers.map((p) => p.value);
          thread = [];
          render();
        }
      }),
  );
  document.addEventListener("keydown", (e) => {
    if (e.target.id === "question" && !e.shiftKey && !e.isComposing && e.key === "Enter") {
      e.preventDefault();
      safely(ask);
    }
  });
  let lastSlot = "";
  async function clock() {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("sv-SE", {
        timeZone: "Europe/Paris",
        hourCycle: "h23",
        hour: "2-digit",
        minute: "2-digit",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        weekday: "short",
      })
        .formatToParts(new Date())
        .map((x) => [x.type, x.value]),
    );
    const ny = Number(parts.hour) >= 15 && !(Number(parts.hour) === 15 && Number(parts.minute) < 30);
    if (!lastSlot) area = ny ? "us" : "fr";
    const id = parts.year + parts.month + parts.day + parts.hour;
    if (
      ["09", "15"].includes(parts.hour) &&
      Number(parts.minute) >= 30 &&
      Number(parts.minute) < 35 &&
      id !== lastSlot
    ) {
      const active = ny ? "us" : "fr";
      const data = await api("brief", {});
      lastSlot = id;
      if (!data.report[active]?.open) return;
      if (["brief", "home"].includes(page) && !archive && !modal.open && !$("#compose textarea")?.value) {
        area = active;
        reviews = await reviewBrief(data);
        brief = data;
        views.clear();
        briefing.status();
        render();
      }
      say("Briefing ready · " + (ny ? "United States" : "France"));
    }
  }
  await safely(async () => {
    const defaults = await api("init");
    if (defaults.pairedSession) token = defaults.pairedSession;
    if (defaults.example) {
      document.body.classList.add("practice");
      document.title = "CWF · Fictional practice session";
    }
    desktop = !!defaults.desktop;
    if (desktop && defaults.providers?.canConfigure) {
      $("#goStation").hidden = false;
      $("#goStation").onclick = () => location.assign("/station");
    }
    setup.sync({ ...defaults.providers, eodhd: !!defaults.eodhd });
    state.rules = defaults.rules;
    await storage();
    shared = defaults.research;
    if (shared) {
      browserWatch = state.watch;
      await syncWatch();
    }
    if (defaults.archiveError) warn("Shared watchlist unavailable.");
    focus = Object.keys(state.stocks)[0] || "";
    await clock();
    lastSlot = lastSlot || "loaded";
    await Promise.all([getModels(), views.init().catch((e) => warn(e.message))]);
    let destination;
    try {
      destination = sessionStorage.getItem("cwf.destination");
      sessionStorage.removeItem("cwf.destination");
    } catch {}
    if (desktop && destination === "scanner") startScanner();
    await refresh();
    void universes.load().catch(() => {});
    await alerts.sync();
    setInterval(() => clock().catch(() => {}), 30000);
    setInterval(() => alerts.sync().catch(() => {}), 60000);
    setInterval(() => {
      if (!document.hidden) briefing.status();
    }, 300000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) briefing.status();
    });
  });
})();
