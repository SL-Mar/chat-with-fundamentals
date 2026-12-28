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
    currency = (t) => (t?.endsWith(".PA") ? "EUR" : t?.endsWith(".US") ? "USD" : "local currency");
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
    screenResult = null,
    screenDay = "",
    pending = false,
    market = "US",
    timer;
  let state = { watch: [], plans: [], stocks: {}, books: [], rules: null };
  // IndexedDB holds optional imported datasets. The explicitly configured private
  // workspace owns the journal and watchlist across the owner's PC and phone.
  let desktop = false,
    connected = false,
    artifact = "chart",
    journalTab = "plans",
    regime = "all";
  let shared = false,
    shipping = false,
    archiveError = false,
    ledger = {},
    browserPlans = [],
    browserWatch = [];
  const host = $("#research");
  let deskPromise,
    navigation = 0;
  async function syncJournal(change = {}) {
    if (!shared) return;
    ledger = await api("journal", change);
    state.plans = ledger.plans;
    state.watch = [...new Set([...ledger.watch, ...browserWatch.filter((t) => !/\.(US|PA)$/.test(t))])];
  }
  async function recover() {
    const ids = new Set(ledger.plans.map((p) => p.id));
    const plans = browserPlans
      .filter((p) => !ids.has(p.id))
      .map(({ id, ticker, date, values, note, status }) => ({ id, ticker, date, values, note, status }));
    if (plans.length) await syncJournal({ action: "import", plans });
    for (const ticker of browserWatch) {
      if (/\.(US|PA)$/.test(ticker) && !state.watch.includes(ticker))
        await syncJournal({ action: "watch", ticker, on: true });
    }
    browserPlans = [];
    browserWatch = browserWatch.filter((t) => !/\.(US|PA)$/.test(t));
    await persist();
    say("Import complete. Prices and financials stay in this browser.");
  }
  function navigationState(dest) {
    document.body.dataset.view = dest;
    const isDesk = ["trends", "desk", "shipping"].includes(dest);
    host.hidden = !isDesk;
    $("body").classList.toggle("research-open", isDesk);
    $("main.shell").hidden = isDesk;
    $("footer.shell").hidden = isDesk;
    for (const n of $$("nav button")) {
      n.classList.toggle("active", n.dataset.nav === dest);
      if (n.dataset.nav === dest) n.setAttribute("aria-current", "page");
      else n.removeAttribute("aria-current");
    }
  }
  async function mount() {
    const [module, template] = await Promise.all([
      import("/assets/desk.js"),
      fetch("/assets/desk.html", { credentials: "omit", cache: "no-store" }).then((r) => {
        if (!r.ok) throw Error("Research view unavailable.");
        return r.text();
      }),
    ]);
    const scope = host.shadowRoot || host.attachShadow({ mode: "open" });
    scope.innerHTML = template;
    scope.querySelector('[data-page="shipping"]').hidden = !shipping;
    return module.mountDesk(host, scope, {
      api,
      sync: () => syncJournal().catch((err) => say(err.message)),
      selected: (m, trend) => {
        if (host.hidden) return;
        if (m !== "shipping") area = m;
        page = m === "shipping" ? "shipping" : trend ? "trends" : "desk";
        navigationState(page);
      },
      stock: (t) => safely(() => openStock(t)),
      plan: (t, levels) => riskForm(t, levels),
    });
  }
  async function showDesk(dest, t = "") {
    if (!shared || (dest === "shipping" && !shipping)) throw Error("Module unavailable.");
    if (dest === "trends" && !t && page === "company") t = focus;
    if (t && !/\.(PA|US)$/.test(t)) throw Error("Trend tracking covers Paris and US stocks.");
    const m = dest === "shipping" ? "shipping" : t ? (t.endsWith(".PA") ? "fr" : "us") : area;
    briefing.clear();
    scanner.leave();
    views.cleanup();
    const run = ++navigation;
    deskPromise ||= mount().catch((err) => {
      deskPromise = null;
      throw err;
    });
    const show = await deskPromise;
    if (run !== navigation) return;
    page = dest;
    navigationState(dest);
    await show(m, t || null, dest === "trends");
  }
  function researchJournal() {
    if (!shared) return "";
    const book = ledger.portfolio || {},
      positions = book.trades || [],
      tracked = ledger.tracking || [];
    return (
      (browserPlans.length || browserWatch.some((t) => /\.(US|PA)$/.test(t))
        ? '<div class="help">Earlier browser data found. ' +
          btn("recover", "Import my setups and watchlist into the shared journal") +
          "</div>"
        : "") +
      (tracked.length
        ? panel(
            "Tracked trends",
            table(
              ["Ticker", "Side", "Reference", "Due", "Trigger", "Initial stop", ""],
              tracked.map(
                (p) =>
                  `<tr><td>${ticker(p.ticker)}</td><td>${esc(p.side)}</td><td>${esc(p.date)}</td><td>${esc(p.end)}</td><td>${fmt(p.trigger, 4)}</td><td>${fmt(p.stop, 4)}</td><td>${btn("ticker", "Chart", p.ticker, "link")}</td></tr>`,
              ),
            ),
          )
        : "") +
      panel(
        "Manual portfolio",
        positions.length
          ? table(
              ["Ticker", "Status", "Shares", "Entry", "Stop", "Target"],
              positions.map(
                (p) =>
                  `<tr><td>${ticker(p.symbol)}</td><td>${esc(p.status)}</td><td>${fmt(p.qty, 0)}</td><td>${fmt(p.entry)}</td><td>${fmt(p.stop)}</td><td>${fmt(p.target)}</td></tr>`,
              ),
            )
          : '<p class="pad">No positions recorded. Plans and paper baskets are separate from manual positions.</p>',
        btn("desk", "Decisions", "", "link"),
      )
    );
  }
  function say(message) {
    $("#notice").textContent = message;
    $("#notice").hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => ($("#notice").hidden = true), 4500);
  }
  function warn(message) {
    if (!host.hidden && !modal.open && message) return say(message);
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
      rec.state.plans = browserPlans;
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
    $("#status").textContent = model ? "⚙  Settings · Local AI" : "⚙  Settings";
    $("#status").classList.toggle("online", !!model);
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
 <label class="check"><input type="checkbox" id="autoBrief" ${automatic ? "checked" : ""}> Prepare local market summaries and AI picks automatically</label>
 <small>Saved on this computer independently of browser data. These settings apply to new CWF sessions.</small>
 <div class="actions">${btn("models", "Refresh models")}<span class="muted">127.0.0.1 · port 11434</span></div>
 <details><summary>What the models can see</summary>
 <p>Local Ollama uses the current question and selected records, filters or market signals. View generation uses your request and layout. Journal entries and private note contents stay out of automatic context.</p>
 <p>OpenRouter receives the prompt and context you review. EODHD receives the lookup parameters you approve. No automatic cloud inference. Keep sensitive information out of prompts.</p></details>
 <label class="check"><input id="keep" type="checkbox" ${keep ? "checked" : ""} ${db ? "" : "disabled"}>Remember my data in this browser</label>
 <p>Imported data is stored unencrypted in this browser profile. Keys and conversations are excluded. ${shared ? "Paris and US plans, tracked trends and watchlists are stored separately on the PC. A paired phone can access them when configured. Clearing this checkbox keeps these records." : "This option also stores plans in this browser. Each port has its own storage."}</p>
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
  function baskets(b, paper = false) {
    return `<div class="grid baskets">${b.baskets
      .map((s) => {
        const long = s.side === "long",
          dir = long ? "Longs" : "Shorts",
          color = long ? "pos" : "neg";
        const body = s.picks.length
          ? `<div class="scroll"><table><thead><tr><th>Ticker</th><th class="minichart">Price</th><th>Close</th><th>5D</th><th>${paper ? state.rules.days : 21}D</th></tr></thead><tbody>
 ${s.picks
   .map(
     (
       p,
       i,
     ) => `<tr><td><div class="line">${paper ? i + 1 : btn("audit", String(i + 1), p.symbol, "rank-no")}${ticker(p.symbol)}${watchButton(p.symbol)}</div><div class="stock-info"><small>${esc(p.sector || "Unknown sector")}</small>${paper ? "" : signal(p.symbol, s.side, b.date)}</div></td>
 <td class="minichart">${spark(
   b.paths?.[p.symbol] ||
     state.stocks[p.symbol]?.bars
       ?.filter((r) => r[0] <= b.at)
       .slice(-22)
       .map((r) => r[1]),
 )}</td>
 <td>${fmt(p.price)}</td><td>${gain(p.week)}</td><td><b>${gain(p.momentum)}</b></td></tr>`,
   )
   .join("")}</tbody></table></div>`
          : '<p class="pad">No stocks meet every criterion.</p>';
        return panel(
          (long ? "↗ " : "↘ ") + dir + " · " + s.picks.length,
          body +
            (paper
              ? `<div class="panelbottom"><details><summary>${esc(s.flags[0] || "Review checks")}</summary><ul>${s.flags
                  .slice(1)
                  .map((f) => `<li>${esc(f)}</li>`)
                  .join(
                    "",
                  )}</ul><p>Prices reflect the last close. Check opening conditions separately.</p></details>
 ${s.sized && paper ? btn("follow", "Track on paper", s.side, "link") : ""}</div>`
              : ""),
          paper
            ? `<span class="pill warn">Review</span>`
            : btn("audit", b.original ? "Paper list" : "Rules", s.picks[0]?.symbol || "", "link"),
        );
      })
      .join("")}</div>`;
  }
  let briefingView = "picks",
    lookback = 1,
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
    return briefing.screen(briefingView, heatmap, macro, welcome);
  }
  function watchStrip() {
    return `<div class="spread toolbar"><div class="line"><b>Watchlist</b>${state.watch.length ? state.watch.map(ticker).join("") : "<small>Use ☆ to add a stock to your watchlist.</small>"}</div>${btn("journal", state.plans.length + " plans", "", "link")}</div>`;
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
      const current = (ledger.tracking || [])
        .filter((p) => p.ticker.endsWith(m === "fr" ? ".PA" : ".US"))
        .map((p) => p.ticker);
      Object.assign(checks, await reviewBatch(m, [...picks, ...current]));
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
  function nextSteps() {
    if (archive || !ledger.tracking?.length) return "";
    return `<div class="next-steps"><b>Tracked trends</b>${ledger.tracking
      .map((p) => {
        const r = reviews[p.ticker],
          status = phases[r?.review?.state] || "Review";
        return btn("ticker", p.ticker + " · " + status, p.ticker, "chip");
      })
      .join("")}</div>`;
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
  function graph(s, symbol = focus, analysis = reviewFor(symbol)) {
    if (!s?.tape)
      return `<div class="box stack"><h3>Daily prices</h3><div>${btn("prices", "Load prices · 1 credit")}</div></div>`;
    const t = s.tape,
      levels = planFor(analysis),
      expected = brief.report?.[symbol.endsWith(".PA") ? "fr" : symbol.endsWith(".US") ? "us" : ""]?.expected,
      stale = !!expected && t.date < expected;
    const n = t.close < 1 ? 4 : 2;
    const study = (k, label) => `<button data-study="${k}" aria-pressed="true">${label}</button>`;
    return `<article class="panel price-panel">
      <div class="price-head"><div class="line"><strong class="quote">${fmt(t.close, n)}</strong><span class="muted">${esc(currency(symbol))}</span><span data-close-move class="${sign(t.day)}">${pct(t.day)}</span>${alerts.button()}</div>
      <div class="periods">${[22, 63, 120, 252].map((v, i) => `<button data-period="${v}">${["1M", "3M", "6M", "1Y"][i]}</button>`).join("")}
      <button data-expand title="Expand chart" aria-label="Expand chart" aria-pressed="false"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" width="16" height="16" aria-hidden="true"><path d="M3 8V3h5m4 0h5v5M3 12v5h5m4 0h5v-5"/></svg></button></div></div>
      <div class="studies">
        <b>1D</b>${study(20, "SMA 20 " + fmt(t.sma20, n))}${study(50, "SMA 50 " + fmt(t.sma50, n))}${window.cwfVolume.controls()}${levels ? study("levels", "Plan") : ""}${alerts.zones()}
      </div>
      <div id="reading" class="candle-info"></div>
      <div id="chart" role="img" aria-label="Daily prices, volume by time and price, anchored VWAP and moving averages for ${esc(symbol)}"></div>
      <div class="chart-meta"><span class="${stale ? "warn" : ""}">${esc(t.date)} · ${stale ? "Stale · Expected " + esc(expected) : s.source === "lake" ? "Local close" : "EODHD APIs"} · ${esc(symbol)} ${btn("buy", stale ? "↻ Update · 1 credit" : "↻ 1 credit", "prices:" + symbol, "link")}</span><a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ ↗</a></div>
      <div class="tape-grid">
        ${metric("5 sessions", gain(t.week))}${metric("21 sessions", gain(t.month))}${metric("ATR 14", fmt(t.atr14, n))}${metric("Volume / 20D", fmt(t.volume_ratio20) + "×")}
      </div>
      ${t.price_gap ? '<p class="warn pad">Possible price discontinuity. Check corporate actions.</p>' : ""}</article>`;
  }
  function drawCursor() {
    const node = $("#chart");
    if (node)
      removeChart = window.cwfChart(
        node,
        state.stocks[focus],
        planFor(reviewFor(focus)),
        range,
        (n) => {
          range = n;
        },
        alerts,
        focus,
      );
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
        ) => `<article><div class="question">${esc(t.question)}</div><div class="prompt">${esc(t.answer)}</div>
    <small>${t.engine === "rules" ? "Closing price rules · No model" : t.engine === "artifact" ? "Local calculation" : t.engine === "unavailable" ? "Chat unavailable" : "Local Ollama"}</small>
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
    <h3>3 · Make it yours</h3><p>Add a weekly chart with + Block. Leave the symbol blank to follow the selected row. Drag a grip to reorder. Use Ollama locally or select AI View to review a custom OpenRouter request. Full-market screens require a separate market archive.</p>${affiliate()}`,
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
      return "Showing " + focus + " with up to " + range + " daily candles.";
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
      market = focus.endsWith(".PA") ? "PA" : "US";
      thread = [];
      compare = [];
      screenResult = null;
      screenDay = "";
      page = names.length === 1 ? "company" : "screen";
      await persist();
      if (page === "screen") await recalc();
      if (cache) views.invalidate(names);
      render();
    }
    if (loaded && actions.includes("prices")) await alerts.sync();
    if (failure) throw Error(`${loaded} stocks complete. Import stopped. ${failure}`);
    modal.close();
    say(`${loaded} stocks loaded. Automatic refresh is off.`);
  }
  const knobs = {
    longs: ["Longs", 0, 5],
    shorts: ["Shorts", 0, 5],
    days: ["Momentum · sessions", 5, 126],
    horizon: ["Test · sessions", 1, 60],
    price: ["Minimum price", 0, 10000000],
    liquidity: ["Median turnover", 0, 1e12],
    capital: ["Paper capital", 1, 1e9],
    weight: ["Exposure per stock · %", 0.1, 10],
    sector: ["Stocks per sector", 1, 5],
    limit: ["Monthly universe", 1, 50],
  };
  function strategy() {
    popup(
      "Screening rules",
      `<p>These rules apply to imported data. Daily briefings keep their five long and five short slots.</p><div class="formgrid">${Object.entries(
        knobs,
      )
        .map(
          ([k, [label, min, max]]) =>
            `<label>${label}<input type="number" min="${min}" max="${max}" step="${["price", "weight"].includes(k) ? "any" : "1"}" id="rule-${k}" required value="${state.rules[k]}"></label>`,
        )
        .join("")}</div>
 <p>Zero disables a side. Monthly ranking uses 126 prior sessions. The 20-day median volume must reach 50,000 shares. Exposure is capped at 15% of capital per basket.</p>
 <div class="actions">${btn("saveRules", "Apply", "", "primary")}${btn("defaults", "Reset")}</div>`,
    );
  }
  function stocksFor(m) {
    return Object.entries(state.stocks)
      .filter(([t, s]) => t.endsWith("." + m) && s.bars?.length)
      .map(([symbol, s]) => ({ symbol, sector: s.profile?.sector || "", bars: s.bars }));
  }
  async function recalc() {
    const stocks = stocksFor(market);
    screenResult = null;
    if (!stocks.length) return;
    if (stocks.length > 51) throw Error("Limit the screener to 51 series per market.");
    const journal = state.books.filter((b) => b.market === market);
    screenResult = await api("screen", {
      stocks,
      rules: state.rules,
      benchmark: market === "PA" ? "CAC.PA" : "SPY.US",
      at: screenDay,
      journal,
    });
  }
  function screen() {
    const r = screenResult;
    const names = Object.keys(state.stocks).filter((t) => t.endsWith("." + market));
    return (
      title(
        "Custom screener",
        "Your universe and rules are independent of daily briefings.",
        `<select id="market">${opt("US", "United States", market)}${opt("PA", "Paris", market)}</select>${btn("strategy", "Strategy")}${btn("data", "Add", "", "primary")}`,
      ) +
      `<div class="stack">` +
      (r
        ? `<section class="box spread">
 <div><h2>${r.members.length} members · decision on ${r.cutoff || "N/A"}</h2><p>${state.rules.days} sessions of momentum · testing over ${state.rules.horizon} sessions · ${fmt(r.micros / 1000, 1)} ms</p></div>
 <div class="actions"><input id="asof" type="date" aria-label="Close" value="${r.at}" min="${r.dates[0]}" max="${r.dates.at(-1)}">${btn("last", "Latest")}</div></section>
 <div class="help">Five-session benchmark · ${gain(r.trend?.[1])} · The test uses imported prices, classifications and history. Check events and short-selling conditions separately.</div>
 ${baskets(r, true)}`
        : welcome()) +
      (names.length
        ? panel(
            "My universe",
            table(
              ["Stock", "Last session", "5D", "P/E", "Selection", ""],
              names.map((t) => {
                const s = state.stocks[t];
                return `<tr><td>${ticker(t)} ${watchButton(t)}</td><td>${esc(s.tape?.date || "N/A")}</td><td>${gain(s.tape?.week)}</td><td>${fmt(s.profile?.snapshot?.PERatio)}</td><td>${esc(r?.reasons?.[t] || (r?.members.includes(t) ? "Member" : s.tape ? "Reference" : "No prices"))}</td><td>${btn("remove", "Remove", t, "link")}</td></tr>`;
              }),
            ),
            btn("reload", "Refresh prices", names.join(", "), "link"),
          )
        : "") +
      "</div>"
    );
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
 <label>Thesis and exit condition<textarea maxlength="1200" id="note"></textarea></label>
 <div class="help" id="size">Whole shares only. An opening gap can push losses beyond your risk budget.</div>
 <div class="actions">${btn("size", "Calculate", t)}${btn("savePlan", "Save to journal", t, "primary")}</div>`,
    );
    if (levels) {
      $("#side").value = levels.side;
      $("#entry").value = levels.trigger;
      $("#stop").value = levels.stop;
      $("#note").value = levels.note || "";
    }
    modal.oninput = () => {
      if ($("#size")) $("#size").textContent = "Recalculate after editing.";
    };
  }
  async function sizing(t, save) {
    const values = Object.fromEntries(
      ["entry", "stop", "target", "budget", "ceiling"].map((k) => [k, Number($("#" + k).value)]),
    );
    values.side = $("#side").value;
    const size = await api("plan", values);
    $("#size").textContent =
      `${size.shares} shares · exposure ${fmt(size.notional)} · estimated risk ${fmt(size.risk)} · potential gain ${fmt(size.gain)} · ${fmt(size.multiple)} R. Excludes gaps and costs.`;
    if (save) {
      if (archiveError) throw Error("Journal unavailable. Saving is paused.");
      const draft = {
        id: crypto.randomUUID(),
        date: new Date().toISOString().slice(0, 10),
        ticker: t,
        values,
        note: $("#note").value.trim(),
        status: "Watching",
      };
      if (shared) await syncJournal({ action: "save", plans: [draft] });
      else {
        state.plans.unshift({ ...draft, size });
        await persist();
      }
      modal.close();
      page = "journal";
      journalTab = "plans";
      render();
    }
  }
  let reviewDays = 5;
  function learning() {
    return panel(
      "Briefing review",
      `<div id="review" aria-live="polite" class="pad stack"><p>Reading saved picks…</p></div>`,
      `<div class="tabs" aria-label="Test horizon"><select id="regime" aria-label="Market sentiment">${[
        ["all", "All markets"],
        ["bull", "Bullish"],
        ["mixed", "Mixed"],
        ["bear", "Bearish"],
      ]
        .map(([k, v]) => opt(k, v, regime))
        .join(
          "",
        )}</select>${[2, 3, 4, 5].map((d) => btn("review", d + "D", d, d === reviewDays ? "active" : "")).join("")}</div>`,
    );
  }
  async function loadReview(days) {
    const node = $("#review");
    if (!node) return;
    reviewDays = days;
    for (const button of $$("[data-act=review]")) {
      button.classList.toggle("active", Number(button.dataset.id) === days);
      button.setAttribute("aria-pressed", String(Number(button.dataset.id) === days));
    }
    node.dataset.days = String(days);
    try {
      const result = await api("review", { days, regime });
      if (!node.isConnected || Number(node.dataset.days) !== days) return;
      const samples = result.rows
        .map((row) => {
          const title =
            (row.area === "fr" ? "Paris" : "United States") +
            " · " +
            (row.side === "long" ? "Long" : "Short");
          const diff = Number.isFinite(row.difference)
            ? (row.difference > 0 ? "+" : "") + fmt(row.difference * 100) + " pt"
            : "N/A";
          return `<article class="review-group">
          <div class="spread"><b>${title}</b><small>${row.original ? "Paper portfolio" : "CWF ranking"}</small></div>
          <p>${row.count} complete at D+${days} · ${row.pending} pending · ${row.excluded} excluded</p>
          ${
            row.count
              ? `<div class="metricrow">${metric("All five", gain(row.all))}${metric("Top two", gain(row.leaders))}${metric("Gap", `<span class="${sign(row.difference)}">${diff}</span>`)}${metric("Positive baskets", row.positive + " / " + row.count)}</div>
          <details><summary>Session details</summary>${table(
            ["Published", "End", "Stocks in rank order", "All five", "Top two"],
            row.details.map(
              (r) =>
                `<tr><td>${esc(r.at)}</td><td>${esc(r.end)}</td><td>${esc(r.symbols.join(" · "))}</td><td>${gain(r.all)}</td><td>${gain(r.leaders)}</td></tr>`,
            ),
          )}</details>`
              : ""
          }
        </article>`;
        })
        .join("");
      node.innerHTML = `
        <div><b>Do the top two outperform all five?</b>
        <p>Each review uses the original ranking. Use the results to evaluate the rule. CWF keeps the current settings unchanged.</p></div>
        ${samples ? `<div class="review-groups">${samples}</div>` : "<p>Tracking starts with the first saved briefing. Results appear once prices cover the full test window.</p>"}
        ${result.rejected ? `<p class="warn">${result.rejected} briefings unavailable. Check archived dates and prices.</p>` : ""}
        <details><summary>How to read this review</summary><p>Each market is assessed once per day using its primary briefing. Measurement starts at the close on the publication date and spans ${days} sessions. We weight stocks equally and reverse the sign for shorts. A positive basket has a signed return above zero for the five stocks combined.</p>
         <p>Both groups use the same dates. An incomplete list, revised reference close, missing bar, dividend or split excludes the entire comparison for that side and day. Results use the latest 240 briefings and exclude fees and borrowing costs. The windows overlap. A small sample cannot establish which rule works best.</p></details>`;
    } catch (error) {
      if (Number(node.dataset.days) === days) node.textContent = error.message;
    }
  }
  function journal() {
    const books = state.books.filter((b) => b.market === market);
    return (
      title(
        "Swing journal",
        shared
          ? "Private journal on this PC · Mobile access requires pairing."
          : keep
            ? "Saved in this browser profile."
            : "Temporary session. Enable storage before closing.",
        `<div class="tabs">${[
          ["plans", "Plans"],
          ["review", "Briefing review"],
          ["paper", "Paper baskets"],
        ]
          .map(([k, v]) => btn("journalTab", v, k, k === journalTab ? "active" : ""))
          .join("")}</div>`,
      ) +
      `<div class="stack"><div class="stack" ${journalTab !== "plans" ? "hidden" : ""}>${researchJournal()}${
        state.plans.length
          ? state.plans
              .map((p) => {
                const v = p.values,
                  s = p.size,
                  t = state.stocks[p.ticker]?.tape;
                return panel(
                  p.ticker + " · " + v.side.toUpperCase(),
                  `<div class="pad stack"><p class="prompt">${esc(p.note || "No notes")}</p>
 <div class="metricrow">${metric("Entry", fmt(v.entry))}${metric("Invalidation", fmt(v.stop))}${metric("Target", fmt(v.target))}${metric("Shares", s.shares)}${metric("Risk", fmt(s.risk))}${metric("Reward / risk", fmt(s.multiple) + " R")}</div>
 <div class="spread"><p>${esc(p.date)} · ${currency(p.ticker)} · Close ${fmt(t?.close)} on ${esc(t?.date || "N/A")}</p>
 <div class="actions">${ticker(p.ticker)}${btn("planStatus", p.status === "Watching" ? "Archive" : "Restore", p.id)}</div></div></div>`,
                  `<span class="pill">${esc(p.status)}</span>`,
                );
              })
              .join("")
          : '<div class="box"><p>Open a stock and choose Create plan to record its trigger and invalidation level.</p></div>'
      }
 </div>${journalTab === "review" ? learning() : ""}
 <div ${journalTab !== "paper" ? "hidden" : ""}>${panel(
   "Paper baskets",
   books.length
     ? table(
         ["Date", "Side", "Stocks", "Due", "Status", "Return", "Gross result"],
         books.map((b, i) => {
           const o = screenResult?.outcomes[i];
           return `<tr><td>${b.at}</td><td>${b.side}</td><td>${esc(b.picks.map((p) => p.symbol).join(", "))}</td><td>${b.horizon}D</td><td>${esc(o?.status || "Missing prices")}</td><td>${gain(o?.performance)}</td><td>${fmt(o?.pnl)}</td></tr>`;
         }),
       )
     : `<p class="pad">Pick a past date in the screener and track a paper basket.</p>`,
   `<select id="market">${opt("US", "United States", market)}${opt("PA", "Paris", market)}</select>`,
 )}
 <p>Paper scenarios are independent. Returns exclude fees and borrowing costs. Gaps can exceed the risk budget. The model cannot access these notes.</p></div></div>`
    );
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
    showScanner(q) {
      return startScanner(q);
    },
    async showBrief(m, v) {
      area = m;
      briefing.reset();
      briefingView = briefing.tab(v);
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
  const briefing = window.cwfBriefing({
    api,
    esc,
    opt,
    btn,
    fmt,
    gain,
    spark,
    graph,
    planFor,
    alerts,
    views,
    popup,
    safely,
    render,
    info: () => ({ brief, area, archive, connected, model, automatic, page, state, focus }),
    say,
  });
  let fromScanner = false;
  const scanner = window.cwfScanner({
    api,
    esc,
    fmt,
    opt,
    gain,
    short,
    btn,
    views,
    planFor,
    graph,
    alerts,
    safely,
    popup,
    info: () => ({ area, model, state }),
  });
  function startScanner(q = "") {
    scanner.open(q);
    page = "scanner";
    render();
  }
  function render() {
    briefing.clear();
    scanner.leave();
    views.cleanup();
    if (removeChart) {
      removeChart();
      removeChart = null;
    }
    navigationState(page);
    if (!host.hidden) return;
    ++navigation;
    main.innerHTML = {
      home: views.home,
      view: views.view,
      brief: dashboard,
      company,
      screen,
      journal,
      scanner: scanner.ui,
    }[page]();
    views
      .mount()
      .then(() => {
        if (["home", "brief"].includes(page)) return briefing.prepare();
      })
      .catch((e) => warn(e.message));
    if (page === "brief") briefing.mount();
    if (page === "scanner") scanner.mount().catch((e) => warn(e.message));
    if (page === "journal") loadReview(reviewDays);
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
          briefing.retry();
          await refresh();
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
      case "watchlist":
        return popup("Watchlist", watchStrip());
      case "artifact":
        artifact = v;
        break;
      case "backView":
        return views.back();
      case "journalTab":
        journalTab = v;
        break;
      case "close":
        modal.close();
        return;
      case "recover":
        await recover();
        break;
      case "trends":
      case "desk":
      case "shipping":
        return showDesk(a, v);
      case "brief":
        if (modal.open) modal.close();
        await syncJournal();
        briefing.reset();
        views.clear();
        page = "brief";
        return refresh();
      case "company":
        if (focus) return openStock(focus);
        page = "company";
        break;
      case "screen":
      case "journal":
        if (a === "journal") {
          if (modal.open) modal.close();
          journalTab = "plans";
          await syncJournal();
        }
        screenDay = "";
        await recalc();
        page = a;
        break;
      case "ticker":
        return openStock(v);
      case "watch":
        if (shared && /\.(US|PA)$/.test(v)) {
          await syncJournal({ action: "watch", ticker: v, on: !state.watch.includes(v) });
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
      case "briefView":
        briefingView = briefing.tab(v);
        break;
      case "area":
        selectedSector = "";
        area = v;
        briefing.reset();
        break;
      case "refresh":
        views.clear();
        briefing.retry();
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
        $("#status").textContent = model ? "⚙  Settings · Local AI" : "⚙  Settings";
        $("#status").classList.toggle("online", !!model);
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
      case "review":
        return loadReview(Number(v));
      case "mc":
        return simulate(Number(v));
      case "askIdea":
        $("#question").value = v;
        return ask();
      case "ask":
        return ask();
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
      case "savePlan":
        return sizing(v, a === "savePlan");
      case "planStatus": {
        const item = state.plans.find((p) => p.id === v);
        const status = item.status === "Watching" ? "Archived" : "Watching";
        if (shared) await syncJournal({ action: "status", id: v, revision: item.revision, status });
        else {
          item.status = status;
          await persist();
        }
        break;
      }
      case "strategy":
        return strategy();
      case "defaults": {
        const r = (await api("init")).rules;
        for (let k in r) $("#rule-" + k).value = r[k];
        return;
      }
      case "saveRules": {
        const next = {};
        for (const k in knobs) {
          const el = $("#rule-" + k);
          if (!el.reportValidity()) return;
          next[k] = Number(el.value);
        }
        if (next.longs + next.shorts === 0) throw Error("Enable at least one side.");
        state.rules = next;
        await recalc();
        await persist();
        modal.close();
        break;
      }
      case "last":
        screenDay = "";
        await recalc();
        break;
      case "follow": {
        const basket = screenResult.baskets.find((b) => b.side === v);
        if (!basket?.sized) throw Error("Incomplete selection.");
        const at = screenResult.at,
          horizon = state.rules.horizon;
        if (
          state.books.some(
            (b) =>
              b.at === at &&
              b.market === market &&
              b.side === v &&
              JSON.stringify(state.rules) === JSON.stringify(b.rules),
          )
        )
          throw Error("Already tracked.");
        if (!confirm("Track this basket with outstanding checks? No orders will be sent.")) return;
        state.books.unshift({
          market,
          at,
          side: v,
          picks: basket.picks,
          flags: basket.flags,
          horizon,
          rules: state.rules,
        });
        screenDay = "";
        await recalc();
        await persist();
        page = "journal";
        journalTab = "paper";
        break;
      }
      case "remove": {
        if (
          !confirm(
            `Remove ${v} and its prices from local storage? Journal notes will stay. Tests using this stock will become unavailable.`,
          )
        )
          return;
        delete state.stocks[v];
        if (v === focus) {
          focus = "";
          thread = [];
        }
        compare = compare.filter((t) => t !== v);
        await persist();
        await recalc();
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
    if (!e.target.closest("#extras summary")) $("#extras").open = false;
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
      e.target.matches("#regime,#archive,#market,#focus,#chooseModel,#asof,.discovery,.peer") &&
      safely(async () => {
        const t = e.target;
        if (t.id === "regime") {
          regime = t.value;
          return loadReview(reviewDays);
        }
        if (t.id === "archive") return refresh(t.value);
        if (t.id === "market") {
          market = t.value;
          screenDay = "";
          await recalc();
          render();
        }
        if (t.id === "focus") return openStock(t.value);
        if (t.id === "chooseModel") {
          model = t.value;
          thread = [];
          await persist();
          render();
        }
        if (t.id === "asof") {
          screenDay = t.value;
          await recalc();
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
    if (e.key === "Escape") $("#extras").open = false;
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
        briefing.retry();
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
    setup.sync({ ...defaults.providers, eodhd: !!defaults.eodhd });
    state.rules = defaults.rules;
    await storage();
    // Translate legacy status codes without modifying the owner's notes.
    for (const plan of state.plans) {
      if (plan.status === "À suivre") plan.status = "Watching";
      if (plan.status === "Archivé") plan.status = "Archived";
    }
    shared = defaults.research;
    shipping = defaults.shipping;
    archiveError = defaults.archiveError;
    if (shared) {
      browserPlans = state.plans;
      browserWatch = state.watch;
      await syncJournal();
      $("#extras").hidden = false;
      for (const id of ["desk", "trends", ...(shipping ? ["shipping"] : [])])
        $(`[data-nav="${id}"]`).hidden = false;
    }
    if (archiveError) warn("Shared archive unavailable. Check the research folder before saving a plan.");
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && shared && page === "journal" && !modal.open)
        safely(async () => {
          await syncJournal();
          if (page === "journal") render();
        });
    });
    focus = Object.keys(state.stocks)[0] || "";
    await clock();
    lastSlot = lastSlot || "loaded";
    await Promise.all([getModels(), views.init().catch((e) => warn(e.message))]);
    await refresh();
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
