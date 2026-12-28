"use strict";
window.cwfViews = function (env) {
  const {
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
    jump,
    openStock,
    planFor,
    modal,
  } = env;
  let items = [],
    active = null,
    selected = "",
    lastMessage = "",
    prior = "",
    designing = false,
    previousProgram = null;
  let epoch = 0,
    charts = [],
    editing = -1,
    editor = null,
    inputDraft = "";
  const labels = {
    longs: "Long momentum",
    shorts: "Short momentum",
    candles: "Candlestick",
    fundamentals: "Fundamentals",
    news: "News",
    simulation: "Monte Carlo",
    pairs: "Pairs",
    comparison: "Relative performance",
    forex: "Foreign exchange",
    macro: "Macro",
    briefing: "Market briefing",
    heatmap: "Sector heatmap",
    risk: "Risk sizing",
    note: "Note",
    study: "SPY hourly study",
    watchlist: "Watchlist",
    factors: "Financial ranking",
  };
  const icons = {
    longs: "↗",
    factors: "≣",
    shorts: "↘",
    candles: "╫",
    fundamentals: "▤",
    news: "◎",
    simulation: "⋔",
    pairs: "⇄",
    comparison: "≋",
    forex: "$",
    macro: "∿",
    briefing: "◫",
    heatmap: "▦",
    risk: "±",
    note: "✎",
    study: "◷",
    watchlist: "☆",
  };
  const blocks = Object.keys(labels);
  const intervals = {
    "1D": "Daily",
    "1W": "Weekly",
    "1M": "Monthly",
    "5m": "5 minutes",
    "15m": "15 minutes",
    "30m": "30 minutes",
    "1h": "1H · Hourly",
  };
  const market = (m) => ({ fr: "France", us: "US", it: "Italy", nl: "Netherlands", be: "Belgium" })[m] || m;
  const symbolRe = /^[A-Z0-9][A-Z0-9_-]{0,23}\.[A-Z0-9]{1,8}$/;
  const rows = new Map(),
    reports = new Map(),
    annotations = new Map();
  let headline = null,
    studyData = null,
    fx = null;
  const defaultPair = ["SPY.US", "AAPL.US"];
  const top = (m) => env.info().brief.report?.[m]?.baskets?.[0]?.picks?.[0]?.symbol;
  const defaultStock = () => selected || env.info().focus || top(env.info().area) || "SPY.US";
  const model = () => env.info().model;
  const block = (kind, props = {}) => ({
    kind,
    area: env.info().area,
    width: "full",
    count: 5,
    days: kind === "simulation" ? 5 : kind === "pairs" ? 60 : kind === "comparison" ? 0 : 21,
    interval: "1D",
    symbols:
      kind === "forex"
        ? ["EURUSD.FOREX", "GBPUSD.FOREX", "USDJPY.FOREX"]
        : kind === "comparison"
          ? ["CAC.PA", "SPY.US"]
          : kind === "pairs"
            ? defaultPair
            : [],
    note: "",
    appraisal: false,
    ...props,
  });
  const sdk = window.cwfSDK(env, block);
  const excerpt = (s) =>
    Array.from(s).length > 2500 ? Array.from(s).slice(0, 2480).join("") + "\n[Excerpt]" : s;
  async function freeze(name, symbols, question, summary, target) {
    const list = [...new Set(symbols)];
    const linked = list.length > 0 && list.length <= 10;
    const note = excerpt([question?.text, summary].filter(Boolean).join("\n\n"));
    const program = target
      ? structuredClone(target.program)
      : {
          name: Array.from(name.trim()).slice(0, 52).join("") || "Saved answer",
          blocks: linked ? [block("watchlist", { symbols: list }), block("candles")] : [],
        };
    if (target && linked) {
      const table = program.blocks.find((b) => b.kind === "watchlist");
      if (table) table.symbols = list;
    }
    const snapshot = program.blocks.find((b) => b.kind === "note" && b.note.startsWith("Saved answer\n"));
    const content = excerpt("Saved answer\n" + note);
    if (snapshot) snapshot.note = content;
    else program.blocks.push(block("note", { note: content }));
    const out = await api("views", {
      action: "save",
      program,
      question,
      id: target?.id || 0,
      rev: target?.rev || 0,
    });
    items = out.items;
    sidebar();
    enter(
      items.find((v) => v.id === out.saved),
      linked ? list[0] : "",
      "Saved locally.",
    );
  }
  const financial = window.cwfFactors(env);
  const papers = window.cwfPapers(env);
  const marketChat = window.cwfMarket(env, freeze);
  async function buildComparison(q) {
    const p = sdk.compile(q);
    if (!p) return false;
    const existing = items.find(
      (v) =>
        v.program.blocks.length === 1 &&
        v.program.blocks[0].kind === "comparison" &&
        v.program.blocks[0].symbols.join() === p.blocks[0].symbols.join() &&
        v.program.blocks[0].days === p.blocks[0].days,
    );
    if (existing) {
      enter(existing);
      return true;
    }
    const out = await api("views", { action: "save", program: p, id: 0, rev: 0 });
    items = out.items;
    enter(items.find((v) => v.id === out.saved));
    return true;
  }
  const momentum = (b) => ["longs", "shorts"].includes(b.kind);
  const localMarket = (area) => !!env.info().brief.report?.[area]?.audit;
  const current = () => active?.program;
  const connected = () => env.info().connected;
  const valid = (n) => n.isConnected;
  const caption = (b) =>
    labels[b.kind] +
    (b.universe
      ? " · " +
        (env
          .universeStore()
          .items()
          .find((u) => u.spec.id === b.universe)?.spec.name || b.universe)
      : momentum(b) && b.symbols.length
        ? " · My " + market(b.area) + " list"
        : ["longs", "shorts", "heatmap"].includes(b.kind)
          ? " · " + market(b.area)
          : "");
  function sameName(v) {
    return v.id && items.some((item) => item.id !== v.id && item.program.name === v.program.name);
  }
  function viewLabel(v) {
    return sameName(v) ? v.program.name + " #" + v.id : v.program.name;
  }
  function deleteIcon(v) {
    const label = esc("Delete View “" + viewLabel(v) + "”");
    return `<button type="button" class="view-delete" data-act="deleteView" data-id="${v.id}" title="${label}" aria-label="${label}"></button>`;
  }
  function sidebar() {
    $("#viewList").innerHTML = items
      .map((v) => {
        const isCurrent = active?.id === v.id && env.info().page === "view";
        return `<div class="view-entry${isCurrent ? " current" : ""}">
          <button type="button" class="view-open${isCurrent ? " active" : ""}" data-act="view" data-id="${v.id}" title="${esc(viewLabel(v))}"${isCurrent ? ' aria-current="page"' : ""}><i aria-hidden="true">${icons[v.program.blocks[0]?.kind] || "◇"}</i><span>${esc(v.program.name)}</span>${sameName(v) ? `<small class="copy-id">#${v.id}</small>` : ""}</button>
          ${deleteIcon(v)}
        </div>`;
      })
      .join("");
  }
  async function deleteSavedView(id) {
    const target = id ? items.find((item) => item.id === id) : active;
    if (!target?.id) return;
    const label = viewLabel(target);
    if (
      !confirm(
        `Delete “${label}” and its notes? This removes the View on all paired devices. Your market data will stay.`,
      )
    )
      return;
    try {
      const out = await api("views", { action: "delete", id: target.id, rev: target.rev, confirmed: true });
      items = out.items;
    } catch (error) {
      await init();
      throw error;
    }
    if (modal.open) modal.close();
    if (active?.id === target.id) {
      previousProgram = null;
      if (env.info().page === "view") {
        document.body.classList.remove("rail-open");
        enterHome();
      } else {
        active = null;
        selected = "";
        sidebar();
        if (env.info().page === "company") render();
      }
    } else {
      sidebar();
      // Keep the open View's label in sync without rebuilding charts or in-progress edits.
      const title = $(".view-head .view-name");
      if (title && active?.id) {
        title.textContent = viewLabel(active);
        const trash = $(".view-head .view-delete");
        if (trash) trash.outerHTML = deleteIcon(active);
      }
    }
    if (env.info().page === "home" && $("#resumeView")) render();
    say("Deleted “" + label + "”.");
  }
  async function init() {
    items = (await api("views", { action: "list" })).items;
    sidebar();
  }
  let nextScroll = 0;
  function lists() {
    return items.flatMap((v) =>
      v.program.blocks
        .map((b, j) => ({ b, j }))
        .filter(({ b }) => momentum(b) && b.symbols.length)
        .map(({ b, j }) => ({ id: v.id + "-" + j, label: viewLabel(v) + (j ? " · " + (j + 1) : ""), b })),
    );
  }
  const grid = window.cwfGrid({ current, edit, move, safely, blockOptions });
  function cleanup() {
    restoreChart?.();
    grid.reset();
    epoch++;
    for (const c of charts) c.remove();
    charts = [];
    reports.clear();
    $("#blockMenu").hidden = true;
  }
  function enter(item, select = "", message = "") {
    active = item;
    selected = select;
    lastMessage = message;
    prior = "";
    previousProgram = null;
    inputDraft = "";
    jump("view");
  }
  async function save(program, base = active, remember = true) {
    const out = await api("views", { action: "save", program, id: base?.id || 0, rev: base?.rev || 0 });
    items = out.items;
    sidebar();
    if (active !== base) return;
    if (remember) previousProgram = base?.program;
    nextScroll = base?.id
      ? program.blocks.length > base.program.blocks.length
        ? "last"
        : $("#canvas")?.scrollTop || 0
      : 0;
    active = items.find((v) => v.id === out.saved);
    if (["home", "view"].includes(env.info().page)) jump("view");
  }
  function edit(fn) {
    const p = structuredClone(current());
    fn(p);
    return save(p);
  }
  function compose(landing = false) {
    return `<form class="composer ${landing ? "landing" : ""}" id="compose">
   <textarea rows="${landing ? 2 : 1}" maxlength="850" aria-label="Ask CWF" placeholder="${landing ? "Ask about a stock or describe a View…" : "Change this View or ask about a stock…"}">${esc(inputDraft)}</textarea>
   <div class="spread">${landing ? btn("blockPicker", "＋ Block", "", "ghost") : btn("blockPicker", "＋", "", "ghost")}
   ${landing ? (env.setup.state().canConfigure ? btn("askMarket", "Ask data", "", "ghost market-prompt") : `<small class="engine">${esc(model() || "Local tools")}</small>`) : ""}
   ${env.setup.state().coders?.length ? btn("cloudView", "AI View", "", "coder-trigger") : ""}
   <button type="submit" class="send" aria-label="Send request" ${designing ? "disabled" : ""}>${designing ? "…" : "↑"}</button></div></form>`;
  }
  function measured(b) {
    const parts = ["us", "fr"]
      .map((k) => {
        const x = b.report?.[k];
        if (x?.score == null) return "";
        const n = Math.round((100 * x.up) / x.coverage);
        return `${market(k)} · ${x.tone.toLowerCase()} with ${n}% advancing`;
      })
      .filter(Boolean);
    return parts.join(". ") + (parts.length ? "." : "");
  }
  function summary(inBrief = false) {
    const b = env.info().brief;
    const facts = measured(b);
    if (!facts) return "";
    return `<div class="opinion" data-summary><div class="spread">${inBrief ? "" : '<button class="link" data-act="brief">Market briefing ↗</button>'}<small>Market signals</small></div><p>${esc(facts)}</p></div>`;
  }
  async function outlook() {
    const { brief, archive } = env.info();
    const all = $$("[data-summary]");
    if (!env.info().automatic || !model() || !all.length || !brief.basis || !measured(brief)) return;
    const key = model() + brief.basis;
    if (headline?.key !== key)
      headline = { key, promise: api("outlook", { model: model(), basis: brief.basis, name: archive }) };
    all.forEach((el) => (el.querySelector("small").textContent = "Summarizing locally…"));
    try {
      const v = await headline.promise;
      for (const el of all)
        if (valid(el) && key === model() + env.info().brief.basis) {
          el.querySelector("p").textContent = v.summary;
          el.querySelector("small").textContent = v.model + " · AI";
        }
    } catch {
      for (const el of all)
        if (valid(el)) el.querySelector("small").textContent = "Quantitative summary · AI unavailable";
      if (headline?.key === key) headline = null;
    }
  }
  const ideas = [
    [
      "longs",
      "Swing candidates",
      "Show the 5 strongest US momentum stocks for a swing trade, with candles, financials and news.",
    ],
    ["forex", "FX and yields", "Build an FX and macro View with EUR/USD, GBP/USD, USD/JPY and bond yields."],
    ["pairs", "Compare stocks", "Compare AAPL.US and MSFT.US over 60 sessions."],
  ];
  function recentList() {
    const saved = items
      .slice()
      .reverse()
      .find((item) => item.program.blocks.some((b) => momentum(b) && b.symbols.length));
    if (!saved) return env.welcome();
    const list = saved.program.blocks.find((b) => momentum(b) && b.symbols.length);
    return `<section class="resume-list">
      <button id="resumeView" data-act="view" data-id="${saved.id}" type="button">
       <span class="resume-name"><strong>${esc(viewLabel(saved))}</strong><span>Open View ↗</span></span>
       <small>${market(list.area)} · ${list.kind} · ${list.days} sessions · ${list.symbols.length} symbols</small>
       <span class="resume-data" aria-live="polite">Reading saved prices…</span>
      </button>
      <div class="line">${btn("newList", "Rank a new list", list.area, "link")}${btn("guide", "Getting started", "", "link")}</div>
    </section>`;
  }
  async function resume() {
    const card = $("#resumeView");
    if (!card) return;
    const target = card.querySelector(".resume-data");
    const list = items
      .find((item) => item.id === Number(card.dataset.id))
      ?.program.blocks.find((b) => momentum(b) && b.symbols.length);
    if (!list) return;
    try {
      const r = await api("rank", list);
      if (!valid(card)) return;
      if (!r.coverage) {
        target.textContent = r.missing?.length
          ? "Ready to load daily prices"
          : "Check prices and missing dates";
        return;
      }
      const top = r.baskets.find((g) => g.side + "s" === list.kind).picks[0];
      const change = movement(r, list);
      target.innerHTML = `<span>${top ? `<b>${esc(top.symbol)}</b> ${gain(top.momentum)}` : "No matches"}${change ? " · " + esc(change.label) : ""}</span><small class="${r.date !== r.expected ? "warn" : ""}">${esc(r.date)}${r.date !== r.expected ? " · Stale" : ""}</small>`;
    } catch {
      target.textContent = "Open your list to check saved data.";
    }
  }
  function home() {
    const { brief, area } = env.info();
    const days = ["fr", "us"].map((k) => brief.report?.[k]).filter((x) => x?.date);
    const stock = top(area) || Object.keys(env.info().state.stocks)[0];
    const closeDates = [...new Set(days.map((x) => x.date))]
      .sort()
      .map((d) =>
        new Date(d + "T12:00Z").toLocaleDateString("en-GB", {
          day: "numeric",
          month: "short",
          timeZone: "UTC",
        }),
      )
      .join(" / ");
    return `<div class="home"><div class="chat-welcome">
   <div class="hello-mark"><svg viewBox="0 0 42 42" width="46" height="46" fill="none" stroke="currentColor" stroke-width="2.8" aria-hidden="true"><path d="M32 29A16 16 0 1 1 34 12"/><path d="M14 26V17M21 28V12M28 24V16M35 32V21"/></svg><small class="cwf-version">v3.0</small></div>
   <h1>What are you watching?</h1>
   <div class="answer" aria-live="polite">${esc(lastMessage)}</div>
   ${compose(true)}
   ${days.length ? `<div class="suggestions"><button data-act="scanner"><strong>⌗</strong> Scan charts</button>${ideas.map(([key, title], i) => `<button data-act="idea" data-id="${i}"><strong>${icons[key]}</strong>${title}</button>`).join("")}</div>` : ""}
   ${days.length ? "" : recentList()}
   <section class="home-brief"><div class="pulse-heading"><button class="link" data-act="brief">Market briefing ↗</button><small>Local times · Quotes may be delayed</small></div>
   <div data-pulse><small>Checking markets…</small></div>
   ${days.length && measured(brief) ? `<div class="breadth-caption"><span>Daily breadth · ${esc(closeDates)}</span> ${esc(measured(brief))}</div>` : ""}</section>
   ${stock || days.length ? `<div class="quick">${stock ? btn("ticker", stock, stock, "link") + " · " : ""}${days.length ? btn("newList", "Rank my stocks", area, "link") + " · " + btn("guide", "Getting started", "", "link") : btn("demo", "Try public AAPL.US", "", "link")}</div>` : ""}</div></div>`;
  }
  function view() {
    const p = current(),
      empty = !p.blocks.length;
    // Fill available space only on automatic rows. Manual sizes take priority.
    const spans = p.blocks.map((b) => grid.size(b).span);
    const auto = p.blocks.every((b) => !b.appraisal && !grid.size(b).height);
    const row =
      auto &&
      spans.reduce((sum, span) => sum + span, 0) === 6 &&
      p.blocks.some((b) => b.kind === "candles" || momentum(b));
    const kinds = p.blocks.map((b) => b.kind).join();
    const pair = auto && kinds === "pairs,candles,candles" && spans.join() === "6,3,3";
    const study = auto && kinds === "candles,news,simulation" && spans.join() === "4,4,2";
    const layout = empty ? "blank" : row ? "single-row" : pair ? "pair-layout" : study ? "stock-layout" : "";
    return `<div class="view-head"><div class="line"><button class="view-name" data-act="rename" title="Rename View">${esc(viewLabel(active))}</button>${active.question ? btn("rerunQuery", "Run question", "", "link") : `<small>${active.id ? "Saved locally" : "Draft"}</small>`}</div>
   <div class="line">${previousProgram ? btn("undo", "Undo", "", "ghost") : ""}${!empty ? btn("refreshView", "↻", "", "ghost") : ""}${btn("blockPicker", "＋ Block", "", "primary")}${active?.id ? deleteIcon(active) : ""}${btn("viewMenu", "•••", "", "ghost")}</div></div>
   <div id="canvas" class="${layout}">${
     empty
       ? `<div class="blank-hint"><h2>Start with a question or a block</h2><p>Right-click anywhere here to add a chart, table or note.</p>
   <div class="suggestions">${ideas.map(([k, t], i) => `<button data-act="idea" data-id="${i}"><strong>${icons[k]}</strong>${t}</button>`).join("")}</div>${btn("blockPicker", "＋ Browse blocks", "", "link")}</div>`
       : p.blocks
           .map(
             (b, i) => `<article class="view-block ${b.width}" data-index="${i}" data-kind="${b.kind}">
   <div class="block-top"><button class="handle" type="button" data-act="blockOptions" data-id="${i}" title="Drag to move or click for options" aria-label="Move or edit block">⠿</button>
   <strong>${esc(caption(b))}</strong><span class="binding"></span>
   <div class="block-controls">${b.kind === "candles" ? intervalSelect(b, i) : ""}${["longs", "shorts"].includes(b.kind) ? btn("why", "Why these?", i, "link") : ""}
   ${!["note", "risk", "briefing", "factors"].includes(b.kind) ? btn("attach", b.appraisal ? "✧ AI on" : "✧ AI", i, b.appraisal ? "active" : "ghost") : ""}
   ${b.kind === "candles" ? `<button type="button" data-act="expandBlock" data-id="${i}" aria-label="Expand chart" title="Expand chart" aria-pressed="false" hidden><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" width="17" height="17" aria-hidden="true"><path d="M3 8V3h5m4 0h5v5M3 12v5h5m4 0h5v-5"/></svg></button>` : ""}
   <button type="button" class="ghost" data-act="blockOptions" data-id="${i}" aria-label="Edit ${esc(caption(b))} block" title="Edit block or set size">•••</button>
   ${grid.controls(i, esc(caption(b)))}</div></div>
   <div class="block-body">
   <div class="block-content" aria-live="polite"><small>Reading data…</small></div>
   ${b.appraisal && !["note", "risk", "briefing"].includes(b.kind) ? `<section class="appraisal"><small>✧ AI appraisal · ${esc(caption(b))}</small><p>Waiting for evidence…</p></section>` : ""}</div>${grid.corner(i, esc(caption(b)))}</article>`,
           )
           .join("")
   }
   </div><div class="bottom-chat"><div class="answer" aria-live="polite">${esc(lastMessage)}</div>${compose()}</div>`;
  }
  // Temporarily move the existing chart into a native modal. The grid keeps
  // its scroll position, and the saved block dimensions never change.
  let restoreChart = null;
  function expandChart(i) {
    if (restoreChart) return restoreChart();
    const el = $(`.view-block[data-index="${i}"]`);
    const button = el?.querySelector("[data-act=expandBlock]");
    if (!button || !el.querySelector(".tv-slot")) return;
    const slot = document.createElement("div");
    slot.style.height = el.getBoundingClientRect().height + "px";
    slot.style.gridColumn = getComputedStyle(el).gridColumn;
    const overlay = document.createElement("dialog");
    overlay.className = "expanded-chart";
    overlay.setAttribute("aria-label", "Expanded candlestick chart");
    el.replaceWith(slot);
    overlay.append(el);
    document.body.append(overlay);
    const label = (title, on) => {
      button.title = title;
      button.setAttribute("aria-label", title);
      button.setAttribute("aria-pressed", String(on));
    };
    label("Collapse chart", true);
    restoreChart = () => {
      restoreChart = null;
      overlay.close();
      slot.replaceWith(el);
      overlay.remove();
      label("Expand chart", false);
      button.focus({ preventScroll: true });
    };
    overlay.oncancel = (e) => {
      e.preventDefault();
      restoreChart?.();
    };
    overlay.showModal();
    button.focus({ preventScroll: true });
  }
  function intervalSelect(b, i) {
    return `<select data-grain="${i}" aria-label="Chart interval">${Object.entries(intervals)
      .filter(
        ([v]) =>
          b.symbols[0] === "SPY.US" || v === "1h" || v.endsWith("D") || v.endsWith("W") || v.endsWith("M"),
      )
      .map(([k, v]) => opt(k, v, b.interval))
      .join("")}</select>`;
  }
  function localTemplate(i) {
    return [
      { name: "Swing Hunter", blocks: [block("longs", { area: "us" })] },
      { name: "FX & macro", blocks: [block("forex"), block("macro")] },
      { name: "Pairs monitor", blocks: [block("pairs", { symbols: ["AAPL.US", "MSFT.US"] })] },
    ][i];
  }
  function answer(s) {
    lastMessage = s;
    const n = $(".answer");
    if (n) n.textContent = s;
  }
  function extract(q) {
    const names = q.toUpperCase().match(/\b[A-Z0-9_-]{1,18}\.(?:US|PA|MI|AS|BR|FOREX)\b/g) || [];
    const known = [
      ...new Set([
        ...Object.keys(env.info().state.stocks),
        ...["us", "fr"].flatMap((m) => Object.keys(env.info().brief.report?.[m]?.audit?.rows || {})),
        "SPY.US",
        "CAC.PA",
      ]),
    ];
    const words = q.match(/\b[A-Z]{2,6}\b/g) || [];
    if (!names.length)
      for (const word of words) {
        if (["AI", "FX", "MC", "US", "ETF", "SMA", "ATR", "LLM", "USD", "EUR"].includes(word)) continue;
        const match = known.find((t) => t === word + ".US") || known.find((t) => t === word + ".PA");
        if (match) names.push(match);
      }
    return [...new Set(names)];
  }
  // Keep the common screens available while a local model is starting or busy.
  // A market-wide shortlist can be requested while a single company is open.
  // Keep the grammar bounded so an unsupported filter is never silently dropped.
  function swingProgram(q, fallback) {
    if (/\b[\w-]+\.(?:pa|us|mi|as|br)\b/i.test(q)) return;
    let text = q
      .trim()
      .toLowerCase()
      .replace(/[,?!.]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (!/\b(momentums?|longs?|shorts?|swing)\b/.test(text)) return;
    const window = text.match(/\b(?:over |by |using |last )?(5|21)[ -]?(?:d|days?|sessions?)\b/);
    if (window) text = text.replace(window[0], " ").replace(/\s+/g, " ").trim();
    const words = text.split(" ");
    const allowed =
      "what which are would be can you please give list select pick find show me make a an build create the with and for of on in stocks stock names best strongest weakest top bottom momentum momentums long longs short shorts us usa american fr france paris french market swing trade trades trading candidates picks opportunities candles candlesticks news latest headlines financials fundamentals view today tomorrow next session day".split(
        " ",
      );
    const counts = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"];
    const numbers = words.filter((w) => counts.includes(w) || /^(?:[1-9]|10)$/.test(w));
    if (numbers.length !== 1 || !words.every((w) => allowed.includes(w) || w === numbers[0])) return;
    const us = /\b(us|usa|american)\b/.test(text);
    const fr = /\b(fr|france|french|paris)\b/.test(text);
    const short = /\b(weakest|bottom|shorts?)\b/.test(text);
    if ((fr && us) || (short && /\b(longs?|strongest)\b/.test(text))) return;
    const area = fr ? "fr" : us ? "us" : fallback;
    if (!["fr", "us", "it", "nl", "be"].includes(area)) return;
    const count = Number(numbers[0]) || counts.indexOf(numbers[0]);
    const days = Number(window?.[1] || 21);
    const name = market(area) + (short ? " shorts" : " momentum") + " · " + days + "D";
    return { name, blocks: [block(short ? "shorts" : "longs", { area, count, days })] };
  }
  async function buildSwing(q, ticker = "") {
    const fallback = ticker.endsWith(".PA") ? "fr" : ticker.endsWith(".US") ? "us" : env.info().area;
    const store = env.universeStore();
    if (!store.items().length) await store.load();
    const isScreen =
      /\b(momentums?|longs?|shorts?|swing|rank|screen|scan(?:ner)?|top|bottom|best|largest|highest|lowest|smallest|biggest|best|worst|picks?|candidates?|piotroski|f[- ]?scores?|universe|stocks?|companies|market caps?|dividend yield)\b/i.test(
        q,
      );
    const named = /(?<![.\w])(?:us|fr|ita|nld|bel|nl)\s*[- ]?\d{1,4}\b/i.test(q);
    if (!isScreen && !named) return false;
    const { item, explicit, clean } = store.resolve(q);
    const spec = item?.spec;
    const area = spec?.area || fallback;
    const wantsScore = /\b(?:piotro[vw]?ski|f[- ]?score)\b/i.test(q);
    if (wantsScore && !item) {
      const match = q.match(
        /^\s*(?:(?:what is|show(?: me)?|calculate|give me)\s+)?(?:the\s+)?(?:estimated\s+)?(?:piotro[vw]?ski(?:[ ’'s-]+f[- ]?score)?|f[- ]?score)\s+(?:(?:of|for)\s+)?([a-z0-9._-]+\.(?:US|PA|MI|BR|AS))\s*[?.!]*$/i,
      );
      if (match) {
        financial.explain(await api("universes", { action: "scorecard", symbol: match[1].toUpperCase() }));
        return true;
      }
    }
    if (
      explicit &&
      /\b(?:coverage|status|stale|missing|freshness|how many (?:stocks|members|listings))\b/i.test(q)
    ) {
      store.detail((await store.load()).find((x) => x.spec.id === spec.id));
      return true;
    }
    if (
      (wantsScore || explicit) &&
      !/\b(?:momentum|longs?|shorts?|swing|trades?|candles?|backtest)\b/i.test(q)
    ) {
      const target = item || store.items().find((x) => x.spec.id === area);
      const plan = await financial.propose(clean, target);
      const b = block("factors", { universe: target.spec.id, area: target.spec.area, factors: plan });
      const program = { name: target.spec.name + " · " + financial.labels[plan.metric], blocks: [b] };
      const existing = items.find(
        (v) =>
          v.program.blocks.length === 1 &&
          v.program.blocks[0].kind === "factors" &&
          v.program.blocks[0].universe === b.universe &&
          financial.caption(v.program.blocks[0].factors) === financial.caption(plan),
      );
      const out = existing ? null : await api("views", { action: "save", program, id: 0, rev: 0 });
      if (out) items = out.items;
      enter(
        existing || items.find((v) => v.id === out.saved),
        "",
        "Local accounts · " + financial.caption(plan),
      );
      return true;
    }
    const p = swingProgram(clean, area);
    if (!p) {
      if ((explicit || spec) && /\b(?:longs?|shorts?|swing|momentum|scanner|scan)\b/i.test(q) && spec) {
        if (await env.checkUniverse(spec.id, () => env.showScanner(clean, spec)))
          env.showScanner(clean, spec);
        return true;
      }
      if (explicit)
        throw Error(
          "I couldn’t verify those filters in " +
            spec.name +
            ". Try a momentum screen or a ranking by a saved financial metric.",
        );
      return false;
    }
    if (spec && spec.id !== area) {
      p.blocks[0].universe = spec.id;
      p.name = spec.name + " · " + p.blocks[0].kind + " · " + p.blocks[0].days + "D";
    }
    if (await env.checkUniverse(spec?.id || area, () => openSwing(p, true))) await openSwing(p, false);
    return true;
  }
  async function openSwing(p, historical) {
    const first = p.blocks[0];
    const existing = items.find(({ program }) => {
      const [b] = program.blocks;
      return (
        program.blocks.length === 1 &&
        b.kind === first.kind &&
        !b.symbols.length &&
        b.area === first.area &&
        b.universe === first.universe &&
        b.count === first.count &&
        b.days === first.days
      );
    });
    let target = existing;
    if (!target) {
      const out = await api("views", { action: "save", program: p, id: 0, rev: 0 });
      items = out.items;
      target = items.find((v) => v.id === out.saved);
    }
    const message =
      (historical ? "Historical screen · Up to " : "Next session · Up to ") +
      first.count +
      (first.kind === "longs" ? " longs" : " shorts") +
      " by " +
      first.days +
      "-session momentum. Based on saved closes. Check the date and setup before trading.";
    enter(target, "", message);
  }
  // Leave unsupported constraints to the conversational editor.
  function quickView(q, base) {
    const text = q
      .trim()
      .toLowerCase()
      .replace(/[,?!.]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (base?.program?.blocks.length) {
      // Append a private note without asking a model to rebuild the other blocks.
      if (
        /^(?:keep (?:the |my )?(?:current |existing )?(?:dashboard|view|blocks|layout) (?:and )?)?(?:add|append|attach) (?:a |one )?(?:blank |empty |private )?note(?: block)?(?: for (?:my |a )?(?:trading )?(?:thesis|ideas|plan))?$/.test(
          text,
        )
      ) {
        const p = structuredClone(base.program);
        p.blocks.push(block("note"));
        return p;
      }
      const match = text.match(
        /^add (?:a |an )?(daily|weekly|monthly) (?:candlestick |candle )?chart (?:linked to|for) (?:the )?selected (?:stock|row|symbol)(?: keep (?:the )?(?:existing )?ranking)?$/,
      );
      if (!match) return;
      const p = structuredClone(base.program);
      p.blocks.push(block("candles", { interval: { daily: "1D", weekly: "1W", monthly: "1M" }[match[1]] }));
      return p;
    }
    const pair = q
      .trim()
      .match(
        /^(?:compare|pair|pairs|spread(?: between)?|(?:test |check )?(?:correlation|cointegration)(?: and (?:correlation|cointegration))?(?: between| of| for)?)\s+([\w-]+\.(?:US|PA|MI|AS|BR))\s*(?:\/|,| and | vs | with )\s*([\w-]+\.(?:US|PA|MI|AS|BR))(?:\s+over\s+(20|60|120|252)\s+sessions)?[.?]?$/i,
      );
    if (pair && pair[1].toUpperCase() !== pair[2].toUpperCase())
      return {
        name: "Pairs monitor",
        blocks: [
          block("pairs", {
            symbols: [pair[1].toUpperCase(), pair[2].toUpperCase()],
            days: Number(pair[3] || 60),
          }),
        ],
      };
    // Keep an explicit list separate from a broad-market request.
    const request = q
      .trim()
      .match(
        /^rank\s+([A-Z0-9_-]+\.(?:US|PA)(?:[,\s]+[A-Z0-9_-]+\.(?:US|PA))*)(?:\s+for\s+(longs|shorts))?(?:\s+over\s+(5|21)\s+sessions)?[.?]?$/i,
      );
    if (request) {
      const symbols = [...new Set(request[1].toUpperCase().split(/[,\s]+/))];
      const area = symbols[0].endsWith(".PA") ? "fr" : "us";
      if (
        symbols.length > 30 ||
        symbols.some((s) => !symbolRe.test(s) || !s.endsWith(area === "us" ? ".US" : ".PA"))
      )
        throw Error("Rank up to 30 symbols from one market per list.");
      return {
        name: "My swing list",
        blocks: [
          block(request[2]?.toLowerCase() || "longs", { area, symbols, days: Number(request[3] || 21) }),
        ],
      };
    }
    const fx = text.match(/\b[a-z]{3}\/[a-z]{3}\b/g) || [];
    if (
      fx.length &&
      fx.length <= 10 &&
      /\b(macro|yields?)\b/.test(text) &&
      text
        .split(" ")
        .every(
          (w) =>
            fx.includes(w) ||
            "monitor show track create build make a an me the view to for with and fx forex macro bond yield yields"
              .split(" ")
              .includes(w),
        )
    ) {
      const p = localTemplate(1);
      p.blocks[0].symbols = [...new Set(fx.map((v) => v.replace("/", "").toUpperCase() + ".FOREX"))];
      return p;
    }
  }
  async function send(q, i = -1) {
    if (designing || !q.trim()) return;
    if (/(?:api[_ -]?(?:token|key)|password|bearer)\s*[:=]|\b[A-Za-z0-9._-]{30,}\b/i.test(q))
      throw Error("Keep keys out of chat. Use the EODHD APIs connection instead.");
    if (i < 0 && (await papers(q))) return;
    if (await buildComparison(q)) return;
    if (i < 0 && (await buildSwing(q))) return;
    if (i < 0 && (await marketChat.ask(q, selected))) return;
    const base = active;
    const scan = q.match(
      /^(?:ask (?:the )?scanner|scan(?:ner)?|pick (?:me )?(?=(?:\d|one|two|three|four|five)))\s*[:\s]\s*(.+)$/i,
    );
    if (!base && (scan || /^pick (?:me )?(?:\d|one|two|three|four|five)\b/i.test(q))) {
      inputDraft = "";
      return env.showScanner(scan ? scan[1] : q);
    }
    const names = extract(q);
    if (!base && names.length === 1 && q.toUpperCase() === names[0]) return openStock(names[0]);
    const stock = names[0] || selected;
    const requestView =
      /\b(view|dashboard|blocks?|create|build|add|remove|instead|monitor|attach|show me the (top|best)|momentums?|rank|top|strongest|weakest|macro|forex|pairs?|side by side)\b/i.test(
        q,
      );
    if (
      i < 0 &&
      !base &&
      !requestView &&
      /market (brief|sentiment)|^(news|headlines|heatmap|briefing)\b/i.test(q) &&
      !names.length
    ) {
      return env.showBrief(env.info().area);
    }
    if (
      i < 0 &&
      !requestView &&
      stock &&
      names.length < 2 &&
      (!base || /\?|what|why|explain|how |invalidate/i.test(q))
    ) {
      return env.askStock(stock, q);
    }
    if (i >= 0) {
      if (i === 0 && !(await env.checkUniverse("us", () => openSwing(localTemplate(0), true)))) return;
      inputDraft = "";
      answer("");
      if (i === 0 && !base?.program?.blocks.length) {
        // Older installations used "Swing watch" for the starter list.
        const hunter = ["swing hunter", "swing watch"]
          .map((name) =>
            items.find(
              (v) =>
                v.program.name.trim().toLowerCase() === name &&
                v.program.blocks.some(
                  (b) =>
                    b.kind === "longs" &&
                    b.area === "us" &&
                    b.days === 21 &&
                    b.count === 5 &&
                    !b.symbols.length,
                ),
            ),
          )
          .find(Boolean);
        if (hunter) return enter(hunter);
      }
      const preset = localTemplate(i);
      const existing = items.find(
        (v) =>
          v.program.name === preset.name &&
          v.program.blocks.length === preset.blocks.length &&
          v.program.blocks.every((b, j) =>
            Object.keys(preset.blocks[j]).every(
              (key) => JSON.stringify(b[key]) === JSON.stringify(preset.blocks[j][key]),
            ),
          ),
      );
      if (!base && existing) return enter(existing);
      return save(preset);
    }
    const quick = quickView(q, base);
    if (quick) {
      prior = "";
      inputDraft = "";
      answer("Saved locally · " + quick.blocks.map(caption).join(" + "));
      return save(quick, base);
    }
    if (base?.program.blocks.some((b) => b.universe))
      throw Error(
        "Use block settings to edit this Universe, or ask a new question with the list name. Your saved scope is unchanged.",
      );
    if (env.setup.state().openrouter) return reviewCloud(q);
    if (!model()) {
      answer(
        env.setup.state().coders?.length
          ? "For a custom layout, choose AI View to set up OpenRouter, or choose + Block to build it here."
          : "No View model is active. Choose + Block to build a custom layout here.",
      );
      return;
    }
    return generate(
      base,
      {
        model: model(),
        current: base?.program?.blocks.length ? base.program : null,
        question: q,
        area: env.info().area,
        previous: prior,
      },
      false,
    );
  }

  let preferredCoder = "";
  async function reviewCloud(q) {
    if (designing) return;
    const providers = env.setup.state();
    if (!providers.coders?.length) return;
    if (!providers.openrouter) return env.setup.open("openrouter");
    if (!q) {
      const field = $("#compose textarea");
      const example = active?.program?.blocks.length
        ? "Add a weekly AAPL.US chart next to the daily chart. Keep the existing blocks."
        : "Build a daily AAPL.US chart with weekly candles and recent headlines side by side below it.";
      field.value = inputDraft = example;
      field.focus();
      field.select();
      answer("Edit this example or describe your own View. Choose AI View to review the request.");
      return;
    }
    const base = active;
    const field = $("#compose textarea");
    const model = providers.coders.includes(preferredCoder) ? preferredCoder : providers.coders[0];
    const request = {
      model,
      question: q,
      current: base?.program?.blocks.length ? base.program : null,
      area: env.info().area,
    };
    const { preview } = await api("view_coder", { ...request, confirmed: false });
    if (base !== active || !valid(field) || field.value.trim() !== q) return;
    const symbols = [...new Set(preview.current.flatMap((b) => b.symbols))];
    popup(
      base?.program?.blocks.length ? "Edit this View" : "Build a View",
      `
      <section class="coder-review">
       <p>One paid request to OpenRouter and the selected model provider. The price depends on the model and token use.</p>
       <label>View coder<select id="cloud-model">${providers.coders.map((m) => opt(m, m, model)).join("")}</select></label>
       <div class="prompt-review">${esc(preview.request)}</div>
       <details><summary>What will be sent · ${preview.current.length} blocks${symbols.length ? " · " + symbols.length + " symbols" : ""}</summary>
       <p>Your prompt, active market and these layout settings go with the CWF block instructions. Remove private details from the prompt.</p>
       <pre>${esc(JSON.stringify(preview, null, 2))}</pre></details>
       <small>Saved prices, note text and the EODHD key stay on this computer. The coder can compose the 16 supported block types. It cannot run arbitrary code or buy data.</small>
       <div class="actions">${btn("close", "Cancel")}<button class="primary" type="button" id="confirm-coder">${base?.program?.blocks.length ? "Update" : "Build"} View · 1 request</button></div>
      </section>`,
    );
    $("#confirm-coder").onclick = () =>
      safely(async () => {
        if (base !== active || !valid(field) || field.value.trim() !== q)
          throw Error("The View changed. Reopen the request.");
        preferredCoder = $("#cloud-model").value;
        modal.close();
        await generate(base, { ...request, model: preferredCoder, confirmed: true }, true);
      });
  }
  async function generate(base, request, cloud) {
    if (designing) return;
    const q = request.question;
    designing = true;
    answer(cloud ? "Building your View with " + request.model + "…" : "Designing your View locally…");
    const field = $("#compose textarea");
    if (field) {
      field.value = q;
      field.disabled = true;
      $("#compose .send").disabled = true;
    }
    try {
      const res = await api(cloud ? "view_coder" : "design", request);
      if (base !== active || !valid(field)) return;
      prior = cloud ? "" : q.slice(0, 600) + " " + res.message;
      answer(
        res.program
          ? "Built by " + request.model + " · " + res.program.blocks.map(caption).join(" + ")
          : res.message,
      );
      inputDraft = "";
      field.value = "";
      if (res.program) {
        selected = "";
        // Keep hand-tuned sizes when Chat preserves a block.
        const old = [...(base?.program.blocks || [])];
        for (const b of res.program.blocks) {
          const j = old.findIndex(
            (x) => x.kind === b.kind && x.width === b.width && x.symbols.join() === b.symbols.join(),
          );
          if (j >= 0) b.size = old.splice(j, 1)[0].size;
        }
        popup(
          base?.id ? "Review changes" : "Freeze as View",
          `<p>${esc(q)}</p><strong>${esc(res.program.name)}</strong>
          <ol>${res.program.blocks.map((b) => `<li>${esc(caption(b))} ${esc(b.symbols.join(", "))}</li>`).join("")}</ol>
          <div class="actions">${btn("close", "Cancel")}<button class="primary" id="freeze-view">${base?.id ? "Apply changes" : "Freeze as View"}</button></div>`,
        );
        inputDraft = q;
        field.value = q;
        $("#freeze-view").onclick = () =>
          safely(async () => {
            if (base !== active) return;
            modal.close();
            inputDraft = "";
            field.value = "";
            await save(res.program, base);
          });
      } else if (res.message) {
        $(".answer")?.insertAdjacentHTML(
          "beforeend",
          ' <button id="freeze-answer" class="link">Freeze as View</button>',
        );
        const button = $("#freeze-answer");
        if (button) button.onclick = () => safely(() => freeze(q, [], undefined, q + "\n\n" + res.message));
      }
    } catch (e) {
      answer(e.message + " Use + Block to edit manually.");
    } finally {
      designing = false;
      const f = $("#compose textarea");
      if (f) {
        f.disabled = false;
        $("#compose .send").disabled = false;
      }
    }
  }

  function method(b, focus = "") {
    const a = b?.audit;
    if (!a)
      return popup(
        "Selection rules",
        "<p>This archive predates saved selection records. No reasons were reconstructed.</p>",
      );
    const r = a.rules;
    const source = b.personal
      ? (b.universe || "Personal list") +
        " · " +
        b.coverage +
        " of " +
        b.total +
        " stocks have 22 matching sessions. Uses cached adjusted closes for returns and raw closes for price and turnover. Sector limits apply only where a sector is known. Missing sector for " +
        b.unknownSector +
        " of the matched symbols. No market benchmark is assumed."
      : b.original
        ? "The original paper portfolio supplied the shortlist and final order. The checks above apply within that list. Earlier exclusions by that portfolio are unavailable here."
        : "The universe is the monthly membership in the local archive, up to 1,500 stocks. The benchmark is excluded.";
    const picks = b.baskets.flatMap((g) => g.picks.map((p) => p.symbol));
    const keys = [...new Set([...picks, ...Object.keys(a.rows)])];
    const options = keys.map((t) => `<option value="${esc(t)}">${esc(a.rows[t].reason)}</option>`).join("");
    popup(
      "Why these stocks?",
      `<div class="stack"><p>${esc(a.from)} to ${esc(a.last)} · ${keys.length} stocks · ${b.eligible} eligible</p>
   <div class="audit-funnel"><b>${b.personal ? esc(b.universe || "Personal list") : b.original ? "Saved paper shortlist" : "Full monthly universe"}</b> · ${r.days}D return · ${r.sector} per sector per side<br>${b.original ? "The paper portfolio sets membership and final order. Earlier portfolio exclusions are unavailable." : "Longs sort highest first. Shorts prioritize negative five-day returns, then sort lowest first."}</div>
   <div class="audit-picks">${picks.map((t) => btn("trace", t, t, "chip")).join("")}</div>
   <label>Inspect any included or excluded symbol<input id="auditTicker" list="auditList" autocomplete="off" placeholder="Type a symbol"></label><datalist id="auditList">${options}</datalist><div id="trace"></div>
   <h3>How the sort works</h3><p>Longs rank by highest positive ${r.days}-session return. Shorts rank by most negative return, putting stocks down over five sessions first. Ties use ticker order. ${b.personal ? "Returns use provider adjustments." : "Dividends are reinvested."} At most ${r.sector} stocks from each named sector per side.</p>
   <p>${esc(source)}</p>
   <p>Paper size uses the smaller of ${r.weight}% per name and 15% divided by the number requested, on ${fmt(r.capital, 0)} in listing currency. Shares are capped at 0.1% of the smaller of last volume and mean 20-day volume. At least one share must fit.</p>
   <p>A separate 50-session check can withhold levels for a daily move of 15% or more. News, valuation ratios and AI commentary have no vote in this ranking. A sector tag can affect the diversification cap.</p>
   <details><summary>Market sentiment and warnings</summary><p>The signs of the benchmark over one and five sessions, the share advancing versus half, and the share above the 20-day average versus half each contribute +25, 0 or −25. At least 90% coverage is required. Bullish from +50, bearish from −50.</p>
   ${b.baskets.map((x) => `<p>${esc(x.side)} · ${esc(x.flags.join(" · "))}</p>`).join("")}</details></div>`,
    );
    function trace(s) {
      const t = s.toUpperCase().trim(),
        item = a.rows[t] || a.rows[t + (b.area === "fr" ? ".PA" : ".US")];
      $$(".audit-picks .chip").forEach((el) =>
        el.setAttribute("aria-pressed", String(!!item && item === a.rows[el.dataset.id])),
      );
      if (!item) {
        $("#trace").textContent = "Outside this universe.";
        return;
      }
      const field = (k, actual, test, ok) =>
        `<div><span>${k}</span><b>${actual}</b><small class="${ok ? "pos" : "warn"}">${ok ? "✓" : "×"} ${test}</small></div>`;
      const omitted = Object.entries(a.rows)
        .filter(([, x]) => item.rank && x.side === item.side && x.order < item.order && !x.rank)
        .sort((a, b) => a[1].order - b[1].order);
      $("#trace").innerHTML =
        `<div class="stack">${item.startMark ? `<div class="rank-math"><small>Adjusted values · ${esc(item.startDate)} to ${esc(a.last)}</small><b>${fmt(item.endMark, 4)} ÷ ${fmt(item.startMark, 4)} − 1 = ${gain(item.momentum)}</b></div>` : ""}
        ${omitted.length ? `<div><b>Skipped ahead of this stock</b>${omitted.map(([name, r]) => `<p>${esc(name)} · ${gain(r.momentum)} · ${esc(r.reason)}</p>`).join("")}</div>` : ""}<div class="line"><strong class="${item.rank ? "pos" : "warn"}">${esc(item.reason)}</strong>${item.rank ? " · " + esc(item.side) + " #" + item.rank : ""}${item.order ? " · sort position " + item.order : ""}${item.sourceRank ? " · source #" + item.sourceRank : ""}</div><p>${esc(item.sector)} · ${item.bars || 0} of 22 closes ${esc(item.at || "")}</p>
      ${item.price ? `<div class="checks">${field("Close", fmt(item.price), "≥ " + r.price, item.price >= r.price)}${field("Median volume · 20D", fmt(item.volume, 0), "≥ " + fmt(a.minVolume, 0), item.volume >= a.minVolume)}${field("Median turnover · 20D", fmt(item.turnover, 0), "≥ " + short(r.liquidity), item.turnover >= r.liquidity)}${field("Latest turnover", fmt(item.latest, 0), "≥ " + short(r.liquidity * 0.2), item.latest >= r.liquidity * 0.2)}${field("Largest daily move", pct(item.largest), "≤ " + pct(a.maxMove), item.largest <= a.maxMove)}${field("Return · " + r.days + "D", pct(item.momentum), "absolute > " + fmt(a.minChange * 100, 3) + "%", Math.abs(item.momentum) > a.minChange)}</div><p>5D ${gain(item.week)} · Volume cap ${item.sizeLimit ?? "N/A"} shares · Paper size ${item.paperShares ?? "N/A"}</p>` : ""}</div>`;
    }
    const input = $("#auditTicker");
    input.oninput = () => trace(input.value);
    $$('[data-act="trace"]').forEach(
      (el) =>
        (el.onclick = () => {
          input.value = el.dataset.id;
          trace(input.value);
        }),
    );
    input.value = focus || picks[0] || keys[0] || "";
    trace(input.value);
  }
  function newsList(entries, t, live = true, check = rows.get(t)?.newsCheck) {
    return `<div class="headlines"><div class="spread"><b>${esc(t)}</b>${live ? btn("buy", "Update news · 5 credits", "news:" + t, "link") : ""}</div>
    ${live && check ? `<small class="${check.count ? "" : "warn"}">Checked ${esc(check.date)} · ${check.count ? check.count + " recent results" : "No recent stories returned"}${!check.count && entries?.length ? " · Showing saved stories" : ""}</small>` : ""}
    ${entries?.length ? entries.map((n) => `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer"><small>${n.symbol ? esc(n.symbol) + " · " : ""}${esc(n.date)} · ${esc(n.host)}</small><span>${esc(n.title)} ↗</span></a>`).join("") : "<p>No dated headlines in the past seven days.</p>"}</div>`;
  }
  function briefingNews() {
    const { brief, archive } = env.info();
    return `<div class="grid brief-news">${["fr", "us"]
      .map((k) => brief.report[k])
      .filter((m) => m?.benchmark)
      .map((b) => {
        const fallback = b.related?.length
          ? newsList(b.related, "Stocks in the selection", false)
          : !archive && !b.headlines?.length
            ? `<div class="pad stack"><small>ETF coverage can be sparse. Check a company directly.</small><div class="line">${b.baskets
                .flatMap((g) => g.picks.slice(0, 2))
                .map((p) => btn("buy", p.symbol + " · 5 credits", "news:" + p.symbol, "link"))
                .join("")}</div></div>`
            : "";
        return panel(market(b.area), newsList(b.headlines, b.benchmark, !archive, b.newsCheck) + fallback);
      })
      .join("")}</div>`;
  }
  async function load(tickers, reload = false) {
    const names = [...new Set(tickers.filter((t) => t && symbolRe.test(t) && (reload || !rows.has(t))))];
    for (let i = 0; i < names.length; i += 10) {
      const data = await api("records", { symbols: names.slice(i, i + 10) });
      for (const [t, r] of Object.entries(data)) {
        const held = env.info().state.stocks[t];
        if (held?.profile && (!r.profile || held.profile.updated > r.profile.updated))
          r.profile = held.profile;
        if (held?.tape?.date > (r.prices?.tape?.date || "")) r.prices = held;
        rows.set(t, r);
      }
    }
  }
  function facts(t) {
    const r = rows.get(t),
      f = r?.profile?.snapshot;
    const original = r?.company?.metrics || {};
    const updated = r?.profile?.updated;
    const newer = !!f && (!r?.company?.date || updated >= r.company.date);
    const get = (k, s) => (newer ? f?.[s] : original[k]);
    return {
      asof: newer ? updated : r?.company?.date,
      values: [
        ["P/E", get("pe", "PERatio"), false],
        ["Margin", get("profit_margin", "ProfitMargin"), true],
        ["ROE", get("roe", "ReturnOnEquityTTM"), true],
        ["Revenue YoY", get("revenue_growth", "QuarterlyRevenueGrowthYOY"), true],
        ["P/B", get("pb", "PriceBookMRQ"), false],
        ["Forward P/E", get("pe_forward", "ForwardPE"), false],
        ["FCF yield", newer ? null : original.fcf_yield, true],
        ["EV / EBITDA", get("ev_ebitda", "EnterpriseValueEbitda"), false],
      ].filter((x) => Number.isFinite(x[1])),
    };
  }
  function fundamentals(t, mini = false) {
    const { asof, values } = facts(t);
    if (!values.length) return btn("buy", "Add financials · 10 credits", "accounts:" + t, "link");
    return `<div class="fund-grid">${values
      .slice(0, mini ? 2 : 8)
      .map(([k, v, p]) => metric(k, p ? fmt(v * 100, 1) + "%" : fmt(v, 1) + "×"))
      .join("")}</div><small>${esc(asof || "Date unavailable")}</small>`;
  }
  function newsLead(t) {
    const h = rows.get(t)?.news?.[0];
    return h
      ? `<a class="headline" href="${esc(h.link)}" target="_blank" rel="noopener noreferrer"><span>${esc(h.title)}</span><small>${esc(h.host)} · ${esc(h.date)}</small></a>`
      : `<small>No cached headline</small>${btn("buy", "Fetch news · 5 credits", "news:" + t, "link")}`;
  }
  function candles(bars, n = 28, study) {
    const data = (bars || []).slice(-n);
    if (
      data.length < 2 ||
      data.some(
        (b) => !(b[4] > 0 && b[6] > 0 && b[5] >= Math.max(b[1], b[4]) && b[6] <= Math.min(b[1], b[4])),
      )
    )
      return spark(data.map((b) => b[1])) || "<small>Prices missing</small>";
    const lo = Math.min(...data.map((x) => x[6])),
      hi = Math.max(...data.map((x) => x[5]));
    const y = (v) => 3 + ((hi - v) * 51) / (hi - lo || 1);
    const guides = ["support", "resistance"]
      .map((k) => study?.levels?.find((l) => l.kind === k && l.price >= lo && l.price <= hi))
      .filter(Boolean)
      .map(
        (l) =>
          `<line class="mini-level" x1="0" x2="100%" y1="${y(l.price)}" y2="${y(l.price)}" stroke="${l.kind === "support" ? "#5ef6c6" : "#ff8b98"}" stroke-width="1.5" stroke-dasharray="4 2"><title>${l.strength} ${l.kind} ${fmt(l.price)}</title></line>`,
      )
      .join("");
    return `<svg class="candles" viewBox="0 0 ${data.length * 6} 58" preserveAspectRatio="none" role="img" aria-label="Daily candles through ${esc(data.at(-1)[0])}">${guides}${data.map(([d, c, , a, o, h, l], i) => `<g class="${c >= o ? "pos" : "neg"}"><title>${esc(d)} · O ${fmt(o)} · H ${fmt(h)} · L ${fmt(l)} · C ${fmt(c)}</title><path stroke="currentColor" d="M${6 * i + 3} ${y(h)}V${y(l)}"/><rect x="${6 * i + 1}" y="${Math.min(y(o), y(c))}" width="4" height="${Math.max(Math.abs(y(o) - y(c)), 1)}" fill="currentColor"/></g>`).join("")}</svg>`;
  }
  function movement(report, b) {
    const previous = report?.previous;
    if (!previous) return;
    const before = previous[b.kind],
      now = report.baskets.find((g) => g.side + "s" === b.kind).picks.map((p) => p.symbol);
    const joined = now.filter((t) => !before.includes(t)),
      left = before.filter((t) => !now.includes(t));
    const delta = (t) => (before.includes(t) ? before.indexOf(t) - now.indexOf(t) : null);
    const changed = now.filter((t) => delta(t)).length;
    return {
      before,
      now,
      delta,
      joined,
      left,
      label:
        joined.length || left.length
          ? joined.length + " in · " + left.length + " out"
          : changed
            ? changed + " moved"
            : "Unchanged",
    };
  }
  function showChanges(i) {
    const r = reports.get(i),
      b = current().blocks[i],
      m = movement(r, b);
    if (!m) return;
    const rows = [...m.now, ...m.left].map((t) => {
      const from = m.before.indexOf(t) + 1,
        to = m.now.indexOf(t) + 1,
        delta = from - to;
      const explanation = !to
        ? r.audit.rows[t]?.reason === "Selected"
          ? "Changed side"
          : r.audit.rows[t]?.reason || "Outside current universe"
        : !from
          ? "Entered"
          : delta > 0
            ? "Up " + delta
            : delta < 0
              ? "Down " + -delta
              : "Held";
      return `<tr><td>${btn("why", t, i + ":" + t, "link")}</td><td>${from || "·"}</td><td>${to || "·"}</td><td class="${!to ? "warn" : !from ? "pos" : sign(delta)}">${esc(explanation)}</td></tr>`;
    });
    popup(
      "Since the previous close",
      `<p>${esc(caption(b))} · ${b.days} sessions · ${esc(r.previous.date)} to ${esc(r.date)}</p>
      ${rows.length ? env.table(["Symbol", "Then", "Now", "Change"], rows) : "<p>No selections at either close.</p>"}
      <small>Recalculated with this View’s current rules and available history. Coverage went from ${r.previous.coverage}/${r.previous.total} to ${r.coverage}/${r.total}. ${r.personal ? "Both snapshots use the same list and current sector tags." : "Each date uses its own monthly universe."} Select a symbol to inspect the latest checks.</small>`,
    );
  }
  function listTools(r, b, i) {
    if (r.universe) {
      const stale = r.date !== r.expected;
      const partial = r.coverage < r.total || r.total < r.target;
      return `<div class="list-tools"><span class="${stale || partial ? "warn" : ""}">${esc(r.universe)} · ${esc(r.date)}${stale ? " · Stale · Expected " + esc(r.expected) : ""} · ${r.coverage}/${r.total} aligned${r.total < r.target ? " · " + r.target + " requested" : ""}</span></div>`;
    }
    if (!r.personal) return "";
    const n = r.missing?.length || b.symbols.length;
    const units = n + " credit" + (n === 1 ? "" : "s");
    return `<div class="list-tools"><span>${r.missing?.length === b.symbols.length ? "List saved · " + n + " symbols" : r.coverage + " of " + r.total + " histories aligned"} ${r.coverage && r.unknownSector ? `<small> · ${r.unknownSector} without sector</small>` : ""}</span><div class="line">${btn("configure", "Edit list", i, "link")}${btn("listPrices", r.missing?.length ? "Load " + n + " missing · " + units : "Update prices · " + units, i, "link")}</div></div>`;
  }
  function linkedChart() {
    return current()?.blocks.findIndex((b) => b.kind === "candles" && !b.symbols.length) ?? -1;
  }
  function selectStock(symbol) {
    const linked = current().blocks.some(
      (b) => ["candles", "fundamentals", "risk", "news", "simulation"].includes(b.kind) && !b.symbols.length,
    );
    if (!linked) return openStock(symbol);
    selected = symbol;
    if (linkedChart() >= 0) nextScroll = "chart";
    render();
  }
  function rankRows(names, report, b, i) {
    const pick = linkedChart() >= 0 ? "selectStock" : "ticker";
    const cc = (t) => rows.get(t),
      m = movement(report, b);
    const titles = report ? `${b.days}D return` : "5D return";
    const n = names.filter((t) => !cc(t)?.news?.length).length;
    const financials = names.filter((t) => !facts(t).values.length).length;
    const liquidity = report && financials === names.length,
      setups = report && n === names.length;
    const missingContext = report && !!(financials || n);
    const matches =
      report &&
      names.filter((t) => {
        const s = cc(t)?.prices;
        return (
          s?.tape?.date === report.date &&
          s?.tape?.close === report.audit.rows[t]?.price &&
          !s?.review?.problem &&
          planFor(s?.review)?.side === report.audit.rows[t]?.side
        );
      }).length;
    const summary = report
      ? `${matches} of ${names.length} setups match the trend`
      : "Select a stock to inspect it";
    return `${report ? `<button class="rank-path" data-act="why" data-id="${i}">${report.total} stocks › ${report.eligible} eligible › ${names.length} picks · ${b.days}D ${b.kind === "longs" ? "highest first" : "lowest first, 5D decliners first"} · Max ${report.audit.rules.sector} per sector ↗</button>` : ""}${report ? listTools(report, b, i) : ""}<div class="rank-table${liquidity && setups ? " price-only" : ""}"><div class="rank-grid grid-head"><span>Stock</span><span>28 sessions</span><span>${titles}</span><span>Close / Setup</span><span>${liquidity ? "Median turnover" : "Fundamentals"}</span><span>${setups ? "Setup / Trigger" : "Latest headline"}</span></div>
   ${names
     .map((t, j) => {
       const r = cc(t),
         s = r?.prices,
         rec = report?.audit?.rows?.[t],
         v = s?.tape;
       const test = s?.review,
         plan = planFor(test);
       const status = test?.problem
         ? `<small class="warn" title="${esc(test.problem)}">${test?.anomaly ? "Check gap" : "Check prices"}</small>`
         : plan
           ? `<small>${rec?.side && rec.side !== plan.side ? "Countertrend" : (plan.side === "long" ? "Long" : "Short") + " stop " + fmt(plan.stop)}</small>`
           : `<small>${v ? "Mixed" : "Missing close"}</small>`;
       const same = !report || (v?.date === report.date && v?.close === rec?.price);
       const technical = same && !test?.problem && test?.facts?.setup;
       const trigger = technical && plan && plan.side === rec?.side ? plan.trigger : null;
       return `<div class="rank-grid stock-row ${t === selected ? "selected" : ""}" data-stock="${esc(t)}">
      <div><div class="line">${report ? btn("why", String(j + 1), i + ":" + t, "rank-no") : ""}${btn(pick, t, t, "ticker")}</div><small>${m && m.delta(t) !== 0 ? `<span class="rank-delta ${m.delta(t) === null ? "pos" : sign(m.delta(t))}">${m.delta(t) === null ? "New" : (m.delta(t) > 0 ? "↑" : "↓") + Math.abs(m.delta(t))}</span>` : ""}${rec?.sector || r?.company?.name ? esc(rec?.sector || r?.company?.name) : report ? `<span class="slot-number">#${j + 1} · </span>${b.days}D` : esc(v?.date)}</small></div>
      <button data-act="${pick}" data-id="${esc(t)}" aria-label="View ${esc(t)}" class="mini">${candles(s?.bars, 28, r?.levels)}</button>
      <div><b>${gain(rec?.momentum ?? v?.week)}</b><small>${b.days === 21 && report ? "5D " + pct(rec?.week) : "1D " + pct(v?.day)}</small></div>
      <div><b>${fmt(rec?.price ?? v?.close)}</b>${same ? status : '<small class="warn">Check data</small>'}</div>
      <div>${liquidity ? `<b>${short(rec.turnover)}</b><small>${short(rec.volume)} shares · 20D</small>` : report && !facts(t).values.length ? "<small>No ratios saved</small>" : fundamentals(t, true)}</div>
      <div>${setups ? `<b>${esc(technical || (same ? "No setup" : "Check data"))}</b><small>${trigger ? "Trigger " + fmt(trigger) : "No aligned trigger"}</small>` : report && !r?.news?.length ? "<small>No saved headline</small>" : newsLead(t)}</div></div>`;
     })
     .join(
       "",
     )}</div><div class="rank-foot"><small>${report ? esc(report.date) + " · " + report.eligible + " eligible · " + (report.date === report.expected ? "Last close" : "Stale close") : "Local snapshots"} · ${summary}</small>
   <div class="line">${m ? btn("changes", "Changes · " + m.label, i, "link") : ""}${missingContext ? btn("context", "Add news or financials", i, "link") : n ? btn("fillNews", "News · " + 5 * n + " credits", i, "link") : ""}</div></div>`;
  }
  function aggregate(bars, interval) {
    if (interval === "1D") return bars;
    const out = new Map(),
      minutes = { "5m": 5, "15m": 15, "30m": 30, "1h": 60 }[interval];
    for (const r of bars) {
      const [d, c, v, , o, h, l] = r;
      let stamp;
      if (minutes) {
        const open = Math.floor(d / 86400) * 86400;
        stamp = open + 1800 + Math.floor((d - open - 1800) / (minutes * 60)) * minutes * 60;
      } else {
        const date = new Date(d + "T00:00:00Z");
        if (interval === "1W") date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7));
        stamp = interval === "1M" ? d.slice(0, 7) : date.toISOString().slice(0, 10);
      }
      if (!out.has(stamp)) out.set(stamp, [minutes ? stamp : d, c, v, null, o, h, l, 1]);
      else {
        const a = out.get(stamp);
        a[1] = c;
        a[2] += v;
        a[5] = Math.max(a[5], h);
        a[6] = Math.min(a[6], l);
        a[7]++;
      }
    }
    return [...out.values()].filter((r) => !minutes || r[7] === minutes / 5);
  }
  function plot(node, bars, ticker, tape, interval) {
    const fxPair = ticker.endsWith(".FOREX");
    const tv = window.LightweightCharts;
    const timed = typeof bars[0][0] === "number";
    const complete = bars.every(
      (r) => r[4] > 0 && r[6] > 0 && r[5] >= Math.max(r[4], r[1]) && r[6] <= Math.min(r[4], r[1]),
    );
    const c = tv.createChart(node, {
      autoSize: true,
      layout: {
        background: { type: tv.ColorType.Solid, color: "#141414" },
        textColor: "#a5a5a5",
        attributionLogo: true,
      },
      grid: { vertLines: { color: "#1e1e1e" }, horzLines: { color: "#252525" } },
      rightPriceScale: { borderVisible: false },
      timeScale: {
        lockVisibleTimeRangeOnResize: true,
        timeVisible: timed,
        secondsVisible: false,
        borderColor: "#292929",
        rightOffset: 2,
      },
      handleScroll: { vertTouchDrag: false, mouseWheel: false },
      handleScale: { mouseWheel: false, pinch: true },
    });
    // The alert controller is detached before this chart is discarded.
    const precision = fxPair ? 5 : bars.at(-1)[1] < 1 ? 4 : 2;
    const priceFormat = { type: "price", precision, minMove: 10 ** -precision };
    const s = complete
      ? c.addSeries(tv.CandlestickSeries, {
          upColor: "#42c9a0",
          downColor: "#f17779",
          wickUpColor: "#42c9a0",
          wickDownColor: "#f17779",
          borderVisible: false,
          priceFormat,
        })
      : c.addSeries(tv.LineSeries, { color: "#7cb4fc", priceFormat });
    const data = bars.map(([time, close, , , open, high, low]) =>
      complete ? { time, open, high, low, close } : { time, value: close },
    );
    s.setData(data);
    const volumeStudy = window.cwfVolume.mount(node, c, s, bars, priceFormat, ticker, interval);
    let hovered;
    const volumes = new Map(bars.map((r) => [r[0], r[2]]));
    const compactVol = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
    const length = Math.min(90, bars.length);
    const gap = Math.max(2, (length * 54) / Math.max(100, node.clientWidth - 128));
    c.timeScale().setVisibleLogicalRange({ from: Math.max(-1, bars.length - 90), to: bars.length + gap });
    const text = node.parentNode.querySelector(".ohlc");
    function read() {
      const bar = hovered || data.at(-1);
      const d = timed
        ? new Date(bar.time * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC"
        : bar.time;
      text.textContent =
        d +
        "    " +
        (complete
          ? ["open", "high", "low", "close"]
              .map((k) => k[0].toUpperCase() + " " + fmt(bar[k], precision))
              .join("    ")
          : "Close " + fmt(bar.value, precision));
      const volume = volumes.get(bar.time);
      if (Number.isFinite(volume) && volume > 0) text.textContent += "    Vol " + compactVol.format(volume);
    }
    c.subscribeCrosshairMove((p) => {
      hovered = p.seriesData.get(s);
      read();
    });
    read();
    const detach = env.alerts.bind(
      node,
      c,
      s,
      ticker,
      tape,
      node.parentNode.querySelector(".track-price"),
      bars,
      interval,
    );
    charts.push({
      remove() {
        detach();
        volumeStudy.remove();
        c.remove();
      },
    });
  }

  function rates(b) {
    const series = (t) => {
      const [x, y] = [t.slice(0, 3), t.slice(3, 6)];
      return Object.entries(fx?.value || {})
        .filter(([, v]) => v[x] > 0 && v[y] > 0)
        .sort()
        .map(([d, v]) => [d, v[y] / v[x]]);
    };
    return `<div class="pad stack"><div class="fx-grid">${b.symbols
      .map((t) => {
        const data = series(t),
          last = data.at(-1);
        const market = rows.get(t)?.prices?.bars;
        return `<div class="fx-item"><div class="spread"><b>${esc(t.slice(0, 3) + "/" + t.slice(3, 6))}</b>${data.length > 1 ? gain(last[1] / data.at(-2)[1] - 1) : ""}</div>
      <div class="spread"><strong>${fmt(last?.[1], t.includes("JPY") ? 3 : 5)}</strong>${spark(data.map((x) => x[1]))}</div>
      <small>${esc(last?.[0] || "No ECB fixing")}</small>
      ${market ? candles(market) + `<small>EODHD APIs · ${esc(market.at(-1)[0])}</small>` : document.body.classList.contains("practice") ? "" : btn("buy", "Add candles · 1 credit", "prices:" + t, "link")}</div>`;
      })
      .join("")}</div>
      <div class="spread"><small><a target="_blank" rel="noopener noreferrer" href="https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html">ECB reference rates ↗</a> · Daily change · Cross rates via EUR</small>${document.body.classList.contains("practice") ? "<small>Offline practice</small>" : btn("ecb", "Update ECB", "", "link")}</div></div>`;
  }
  function studyHtml(v) {
    const download = btn("buy", "Refresh SPY · 5 credits", "spy_hour:SPY.US", "link");
    if (!v || v.empty)
      return `<div class="pad stack"><p>Test next-hour returns on SPY. Use historical five-minute bars or try a synthetic example.</p><div class="actions">${btn("sample", "Synthetic example")}${download}</div></div>`;
    const s = v.scores;
    return `<div class="stack pad"><div class="spread"><strong class="${s.improvement > 0 ? "pos" : "warn"}">${v.mode === "sample" ? "Synthetic demo · " : ""}${s.improvement > 0 ? "Model beat unchanged price" : "No improvement over unchanged price"}</strong>${download}</div>
    <p>${esc(v.start)} to ${esc(v.end)} · ${s.n} one-hour windows · ${v.days.length} test sessions</p>
    <div class="metricrow">${metric("Model", fmt(s.mae) + " bp")}${metric("No change", fmt(s.unchanged) + " bp")}${metric("Historical mean", fmt(s.drift) + " bp")}${metric("Continuation", fmt(s.momentum) + " bp")}</div>
    <small>Average absolute error in basis points. Lower is better. Each point is 0.01%.</small>
    ${env.table(
      ["New York", "Windows", "Model", "Unchanged", "Δ error"],
      v.byHour.map(
        ({ time, stats: a }) =>
          `<tr><td>${esc(time)}</td><td>${a.n}</td><td>${fmt(a.mae)}</td><td>${fmt(a.unchanged)}</td><td class="${sign(a.improvement)}">${fmt(-a.improvement)}</td></tr>`,
      ),
    )}
    <details><summary>Latest historical tests</summary>${env.table(
      ["Date", "Time", "Trained through", "Predicted bp", "Actual bp"],
      v.recent.map(
        (r) =>
          `<tr><td>${esc(r.date)}</td><td>${esc(r.time)}</td><td>${esc(r.trainedThrough)}</td><td>${fmt(r.prediction)}</td><td>${fmt(r.actual)}</td></tr>`,
      ),
    )}</details>
    <p>Ridge regression trains on ${v.trainingDays} to ${v.maxDays} earlier sessions. It uses the preceding hour of returns, range, position, variation and volume. ${v.skipped} windows excluded. ${v.missingDays} missing sessions. No fees or live execution.</p></div>`;
  }
  async function study() {
    if (!studyData) studyData = await api("hourly", { mode: "saved" });
    popup("SPY · One-hour replay", studyHtml(studyData));
  }
  function direction(returnValue) {
    if (!Number.isFinite(returnValue)) return "unavailable";
    return returnValue > 0 ? "up" : returnValue < 0 ? "down" : "flat";
  }
  function chartReading(el, data, ticker, interval) {
    const closes = data.slice(-11).map((row) => row[1]);
    const box = el.querySelector(".appraisal");
    if (!box) return "";
    const local = document.createElement("div");
    local.className = "chart-reading";
    box.prepend(local);
    if (closes.length < 11 || closes.some((c) => !Number.isFinite(c) || c <= 0)) {
      local.textContent = "Need eleven valid closes to compare two five-bar moves.";
      return "";
    }
    const last = closes[10];
    const recent = last / closes[5] - 1;
    const previous = closes[5] / closes[0] - 1;
    const before = closes.slice(0, 10);
    const position = last > Math.max(...before) ? "above" : last < Math.min(...before) ? "below" : "inside";
    local.textContent = `Calculated · Last 5 bars ${pct(recent)} · Previous 5 ${pct(previous)} · Latest close ${position} the prior 10-close range.`;
    // The local model only needs the measured directions. Keep exact values and
    // equal-length window comparisons on screen even when commentary is withheld.
    return JSON.stringify({
      ticker,
      interval: intervals[interval],
      recentMove: direction(recent),
      precedingMove: direction(previous),
      windows: "equal length",
      latestClose: position + " the preceding range of closes",
    });
  }
  async function appraisal(el, b, data) {
    const node = el.querySelector(".appraisal p");
    if (!node || !valid(node)) return;
    if (!model()) {
      node.textContent = "Start local Ollama to read this block.";
      return;
    }
    if (!data || data.length < 8) {
      node.textContent = "Waiting for enough source data.";
      return;
    }
    const req = { kind: b.kind, model: model(), facts: data.slice(0, 1650) };
    const key = JSON.stringify(req);
    if (!annotations.has(key)) {
      if (annotations.size >= 60) annotations.delete(annotations.keys().next().value);
      annotations.set(key, api("appraise", req));
    }
    node.textContent = "Reading this block locally…";
    try {
      const x = await annotations.get(key);
      node.textContent = x.comment;
    } catch (e) {
      annotations.delete(key);
      node.textContent = e.message;
    }
  }
  async function mounted(el, b, i) {
    const node = el.querySelector(".block-content");
    const t = b.symbols[0] || selected || top(b.area) || env.info().focus;
    if (["candles", "risk", "simulation"].includes(b.kind)) el.dataset.names = t || "";
    const one = ["candles", "news", "simulation", "risk", "fundamentals"].includes(b.kind);
    if (one) {
      if (!t) {
        node.innerHTML = `<p class="pad">Choose a symbol in block settings. ${btn("configure", "Edit", i)}</p>`;
        return;
      }
      el.querySelector(".binding").innerHTML =
        btn("ticker", t, t, "link") + (b.symbols.length ? "" : " · linked");
      await load([t]);
    }
    if (!valid(el)) return;
    const row = rows.get(t),
      stock = row?.prices;
    let input = "";
    switch (b.kind) {
      case "factors":
        return financial.render(node, b);
      case "longs":
      case "shorts":
      case "watchlist": {
        const r = reports.get(i),
          names = r ? r.baskets.find((x) => x.side + "s" === b.kind).picks.map((p) => p.symbol) : b.symbols;
        if (!names.length) {
          const m = movement(r, b);
          node.innerHTML = `${listTools(r, b, i)}<div class="rank-empty">${
            b.symbols.length && r.personal && r.missing.length === b.symbols.length
              ? `<strong>Ready to rank your stocks</strong><p>${esc(b.symbols.join("  ·  "))}</p><small>Load daily prices to run the ${b.days}-session screen. You’ll review the cost before connecting to EODHD APIs.</small>`
              : `<p>${r.coverage ? "No " + b.kind + " passed all checks" : "No symbols have 22 aligned closes"} for ${esc(r.date)}. ${r.date !== r.expected ? "Prices are stale." : ""}</p><div class="line">${btn("why", "Inspect exclusions", i, "link")}${m ? btn("changes", "Changes · " + m.label, i, "link") : ""}</div>`
          }</div>`;
          return;
        }
        el.dataset.names = names.join(",");
        await load(names);
        node.innerHTML = rankRows(names, r, b, i);
        input = JSON.stringify(
          names.map((t) => ({
            ticker: t,
            rankingDirection: direction(r?.audit?.rows[t]?.momentum),
            fiveSessionDirection: direction(rows.get(t)?.prices?.tape?.week),
            priceCheck: rows.get(t)?.prices?.review?.problem
              ? "hold"
              : planFor(rows.get(t)?.prices?.review)?.side || "mixed",
            period: b.days,
            hasHeadline: Boolean(rows.get(t)?.news?.length),
          })),
        );
        break;
      }
      case "candles": {
        const timed = /[hm]$/.test(b.interval);
        const intraday = timed ? await api("intraday", { interval: b.interval, symbol: t }) : null;
        if (timed && intraday.empty) {
          node.innerHTML = `<p class="pad">No SPY five-minute history. ${btn("buy", "Load SPY · 5 credits", "spy_hour:SPY.US", "link")}</p>`;
          return;
        }
        const data =
          intraday?.hourly ?? aggregate(timed ? intraday.reverse() : stock?.bars || [], b.interval);
        if (!data.length) {
          node.innerHTML = btn("buy", "Add " + t + " prices · 1 credit", "prices:" + t);
          return;
        }
        if (!valid(node)) return;
        const expected =
          env.info().brief.report?.[t.endsWith(".PA") ? "fr" : t.endsWith(".US") ? "us" : ""]?.expected;
        const date = stock?.tape?.date;
        const behind = !timed && date && expected && date < expected;
        node.innerHTML = `<div class="block-chart-head"><div class="ohlc"></div>${window.cwfVolume.controls(timed)}${env.alerts.zones() + (!timed && stock?.tape ? env.alerts.button() : "")}</div><div class="tv-slot"></div><div class="chart-meta"><small class="${behind ? "warn" : ""}">${esc(t)} · ${intervals[b.interval]} · ${timed ? "Historical · UTC" : esc(date || "Through last available close")} ${behind ? btn("buy", "Stale · Update 1 credit", "prices:" + t, "link") : ""}</small><a target="_blank" rel="noopener noreferrer" href="https://www.tradingview.com/lightweight-charts/">TradingView Lightweight Charts™ ↗</a></div>`;
        plot(node.querySelector(".tv-slot"), data, t, stock?.tape, b.interval);
        if (el.querySelector(".tv-slot canvas")) el.querySelector("[data-act=expandBlock]").hidden = false;
        input = chartReading(el, data, t, b.interval);
        if (!input) {
          const note = el.querySelector(".appraisal p");
          if (note) note.textContent = "Waiting for enough chart history.";
          return;
        }
        break;
      }
      case "fundamentals":
        node.innerHTML = `<div class="pad stack"><b>${esc(row?.company?.name || row?.profile?.name || t)}</b>${fundamentals(t)}<div>${btn("stockArtifact", "Open statements", t + ":finance", "link")}</div></div>`;
        break;
      case "news":
        node.innerHTML = newsList(row?.news, t);
        break;
      case "simulation":
        if (stock?.bars?.length >= 64) {
          node.classList.add("simulation", "pad");
          await env.simulate(b.days, { node, stock, t });
        } else node.innerHTML = btn("buy", "Load " + t + " history · 1 credit", "prices:" + t);
        break;
      case "comparison":
        await load(b.symbols);
        if (!valid(node)) return;
        input = await sdk.plot(
          node,
          b,
          i,
          b.symbols.map((t) => rows.get(t)?.prices?.bars || []),
          charts,
        );
        break;
      case "pairs":
        await load(b.symbols);
        if (!valid(node)) return;
        input = await window.cwfPair(
          node,
          b,
          i,
          b.symbols.map((t) => rows.get(t)?.prices?.bars || []),
          env,
          charts,
        );
        break;
      case "forex":
        await load(b.symbols);
        if (!fx && !document.body.classList.contains("practice")) fx = await api("fx", { action: "read" });
        node.innerHTML = rates(b);
        break;
      case "macro":
        node.innerHTML = env.macro();
        break;
      case "briefing":
        node.innerHTML = summary() || "<p>No local breadth data.</p>";
        outlook();
        break;
      case "heatmap":
        node.innerHTML = env.heatmap(b, i);
        break;
      case "risk": {
        const plan = planFor(stock?.review);
        node.innerHTML = `<div class="pad stack">${plan ? `<div class="metricrow">${metric("Trigger", fmt(plan.trigger))}${metric("Invalidation", fmt(plan.stop))}</div>` : "<p>No verified levels. Enter your own prices to size this position.</p>"}<div>${btn("viewRisk", "Size " + t, t, "primary")}</div></div>`;
        break;
      }
      case "study":
        if (!studyData) studyData = await api("hourly", { mode: "saved" });
        node.innerHTML = studyHtml(studyData);
        break;
      case "note":
        node.innerHTML = `<textarea data-memo="${i}" maxlength="2500" placeholder="My thesis and what would change it…" aria-label="Private note">${esc(b.note)}</textarea>`;
        break;
    }
    if (valid(node)) void appraisal(el, b, input || node.innerText);
  }
  async function mount() {
    sidebar();
    if (env.info().page !== "view") {
      if (env.info().page === "home") void resume();
      await outlook();
      return;
    }
    const n = epoch,
      p = current();
    const elements = $$(".view-block");
    grid.mount(elements, p.blocks);
    const scroll = nextScroll;
    nextScroll = 0;
    for (const [i, b] of p.blocks.entries()) {
      if (!["longs", "shorts", "watchlist"].includes(b.kind)) continue;
      try {
        const r = b.kind === "watchlist" ? null : await api("rank", b);
        if (n !== epoch) return;
        reports.set(i, r);
        const names = r
          ? r.baskets.find((x) => x.side + "s" === b.kind).picks.map((x) => x.symbol)
          : b.symbols;
        if (!selected && names.length) selected = names[0];
      } catch (e) {
        if (n !== epoch) return;
        elements[i].querySelector(".block-content").innerHTML =
          `<div class="rank-empty"><p>${esc(e.message)}</p><div class="line">${b.symbols.length ? "" : btn("universes", "Open Universes", "", "primary")}${btn("personalize", b.symbols.length ? "Edit list" : "Use my own list", i, "link")}${btn("guide", "Getting started", "", "link")}</div></div>`;
      }
    }
    await Promise.all(
      p.blocks.map(async (b, i) => {
        if (["longs", "shorts"].includes(b.kind) && !reports.has(i)) return;
        try {
          await mounted(elements[i], b, i);
        } catch (e) {
          elements[i].querySelector(".block-content").textContent = e.message;
        }
      }),
    );
    if (n === epoch && scroll && $("#canvas")) {
      const canvas = $("#canvas");
      if (scroll === "chart") elements[linkedChart()]?.scrollIntoView({ block: "nearest" });
      else if (scroll === "last") elements.at(-1)?.scrollIntoView({ block: "nearest" });
      else canvas.scrollTop = scroll;
    }
  }

  function menu() {
    return `<div class="picker">${blocks.map((k) => `<button data-act="pickBlock" data-id="${k}"><i>${icons[k]}</i> ${labels[k]}</button>`).join("")}</div>`;
  }
  function picker() {
    popup(
      "Add a block",
      menu() + "<small>Drag the grip to move a block. Drag its lower corner to resize it.</small>",
    );
  }
  let freshList = false;
  function configure(b, i = -1, personal = false) {
    freshList = personal && i < 0;
    editor = b;
    editing = i;
    const k = b.kind,
      many = ["watchlist", "pairs", "comparison", "forex"].includes(k),
      fixed = ["candles", "news", "fundamentals", "risk", "simulation"].includes(k);
    const periods = {
      simulation: [2, 3, 4, 5],
      pairs: [20, 60, 120, 252],
      comparison: [0, 21, 63, 126, 252],
      longs: [5, 21],
      shorts: [5, 21],
      heatmap: [1, 5, 21],
    }[k];
    const symbols = many || momentum(b) ? b.symbols.join(", ") : b.symbols[0] || "";
    const local = momentum(b) && (personal || !!b.symbols.length || (i < 0 && !localMarket(b.area)));
    const links = current()?.blocks.some((x) => ["watchlist", "longs", "shorts"].includes(x.kind));
    const set = Array.from(
      new Set([
        defaultStock(),
        ...Object.keys(env.info().state.stocks),
        ...["us", "fr"].flatMap((m) => Object.keys(env.info().brief.report?.[m]?.audit?.rows || {})),
      ]),
    );
    popup(
      local ? "Rank my stocks" : labels[k],
      `
      ${
        momentum(b)
          ? `<div class="formgrid"><label>Universe<select id="bScope">${opt("list", "My list", local ? "list" : "archive")}${opt("archive", "Market Universe", local ? "list" : b.universe || "archive")}${env
              .universeStore()
              .items()
              .filter((x) => x.spec.order === "capitalization")
              .map(({ spec: s }) => opt(s.id, s.name + " · " + s.years + "Y", local ? "list" : b.universe))
              .join("")}</select></label>
      <label>Direction<select id="bKind">${opt("longs", "Longs", k)}${opt("shorts", "Shorts", k)}</select></label></div>
      <div id="listEntry" class="stack" ${local ? "" : "hidden"}><label>Symbols · up to 30 in one market<textarea id="listNames" rows="2" autocomplete="off" maxlength="950" spellcheck="false">${esc(symbols)}</textarea></label>
      <small id="listHint"></small></div><div class="formgrid">`
          : ""
      }
      ${["longs", "shorts", "heatmap"].includes(k) ? `<label>Market<select id="bMarket">${opt("us", "United States", b.area)}${opt("fr", "France", b.area)}</select></label>` : ""}
      ${["longs", "shorts"].includes(k) ? `<label>Number of stocks<input id="bCount" type="number" min="1" max="10" value="${b.count}"></label>` : ""}
      ${periods ? `<label>${k === "simulation" ? "Simulation horizon" : "Lookback"}<select id="bDays">${periods.map((d) => opt(d, d ? d + " sessions" : "Year to date", b.days)).join("")}</select></label>` : ""}
      ${momentum(b) ? "</div>" : ""}
      ${
        many || fixed
          ? `<label>${many ? "Symbols, separated by commas" : "Symbol"}<input id="bSymbol" list="bNames" maxlength="280" value="${esc(symbols || (links || many ? "" : defaultStock()))}" placeholder="${many ? "AAPL.US, MSFT.US" : "Follow selected stock"}"></label>
      <datalist id="bNames">${set.map((t) => `<option value="${esc(t)}"></option>`).join("")}</datalist>
      ${fixed ? `<small>Leave blank to follow the selected momentum or watchlist row.</small>` : ""}`
          : ""
      }
      ${
        k === "candles"
          ? `<label>Interval<select id="bInterval">${Object.entries(intervals)
              .map(([v, n]) =>
                opt(v, n + (v.endsWith("m") ? " · SPY.US" : v === "1h" ? " · Universe" : ""), b.interval),
              )
              .join("")}</select></label>`
          : ""
      }
      ${k === "note" ? `<label>Private note<textarea id="bNote" rows="4" maxlength="2500">${esc(b.note)}</textarea></label>` : ""}
      ${k === "factors" ? financial.controls(b) : ""}
      <label>Width<select id="bWidth">${[
        ["6", "Full"],
        ["4", "Two thirds"],
        ["3", "Half"],
        ["2", "Third"],
      ]
        .map(([n, l]) => opt(n, l, String(grid.size(b).span)))
        .join("")}</select></label>
      ${momentum(b) ? '<small id="scopeNote"></small>' : ""}
      <div class="actions">${btn("commitBlock", i < 0 ? "Add block" : "Apply", "", "primary")}</div>`,
    );
    if (momentum(b)) {
      const field = $("#listNames");
      function explain() {
        const list = $("#bScope").value === "list";
        const fr = $("#bMarket").value === "fr";
        $("#bMarket").closest("label").hidden = !list && $("#bScope").value !== "archive";
        $("#listEntry").hidden = !list;
        field.placeholder = fr ? "MC.PA, OR.PA, AIR.PA" : "AAPL.US, MSFT.US, NVDA.US";
        $("#listHint").textContent =
          "Separate symbols with commas or spaces. We add " + (fr ? ".PA" : ".US") + " if needed.";
        $("#scopeNote").textContent = list
          ? "Uses saved prices on this computer. Saving costs no credits. You can load missing prices separately for 1 credit per stock."
          : "Uses the selected Universe’s saved daily closes.";
        if (i < 0)
          $('[data-act="commitBlock"]').textContent =
            list && (freshList || !current()?.blocks.length) ? "Save my View" : "Add block";
      }
      if (freshList) {
        $("#bScope").closest("label").hidden = true;
        $("#bWidth").closest("label").hidden = true;
        $("#bKind").closest(".formgrid").prepend($("#bMarket").closest("label"));
      }
      $("#bScope").onchange = explain;
      $("#bMarket").onchange = explain;
      explain();
      if (local) field.focus();
    }
    if ($("#bSymbol")) $("#bSymbol").select();
  }
  async function commitBlock() {
    const b = { ...editor };
    if (b.kind === "factors") financial.apply(b);
    if ($("#bMarket")) b.area = $("#bMarket").value;
    if ($("#bCount")) {
      b.count = Number($("#bCount").value);
      if (!Number.isInteger(b.count) || b.count < 1 || b.count > 10)
        throw Error("Choose 1 to 10 stocks per side.");
      b.kind = $("#bKind").value;
      b.symbols = [];
      delete b.universe;
      const scope = $("#bScope").value;
      if (!["archive", "list"].includes(scope)) {
        const u = env
          .universeStore()
          .items()
          .find((x) => x.spec.id === scope);
        if (!u) throw Error("The selected Universe is unavailable.");
        b.universe = scope;
        b.area = u.spec.area;
      }
      if (scope === "list") {
        const suffix = b.area === "fr" ? ".PA" : ".US";
        b.symbols = [
          ...new Set(
            $("#listNames")
              .value.toUpperCase()
              .split(/[\s,;]+/)
              .filter(Boolean)
              .map((t) => (t.includes(".") ? t : t + suffix)),
          ),
        ];
        if (
          !b.symbols.length ||
          b.symbols.length > 30 ||
          b.symbols.some((t) => !symbolRe.test(t) || !t.endsWith(suffix))
        )
          throw Error("Enter 1 to 30 distinct " + suffix + " symbols. Choose one market per list.");
      }
    }
    if ($("#bDays")) b.days = Number($("#bDays").value);
    if ($("#bNote")) b.note = $("#bNote").value;
    if ($("#bInterval")) b.interval = $("#bInterval").value;
    grid.set(b, Number($("#bWidth").value), grid.size(b).height);
    if ($("#bSymbol"))
      b.symbols = [
        ...new Set(
          $("#bSymbol")
            .value.trim()
            .toUpperCase()
            .split(/[,\s]+/)
            .filter(Boolean)
            .map((t) => t.replace("/", ""))
            .map((t) => (t.includes(".") ? t : t + (b.kind === "forex" ? ".FOREX" : ".US"))),
        ),
      ];
    if (b.kind === "candles" && b.interval.endsWith("m") && b.symbols[0] !== "SPY.US")
      throw Error("Minute bars require SPY.US.");
    if (["pairs", "comparison"].includes(b.kind) && b.symbols.length !== 2)
      throw Error("Choose two distinct symbols.");
    if (freshList) {
      const out = await api("views", {
        action: "save",
        program: { name: "My swing list", blocks: [b] },
        id: 0,
        rev: 0,
      });
      items = out.items;
      modal.close();
      return enter(items.find((v) => v.id === out.saved));
    }
    if (!active || env.info().page !== "view")
      active = {
        program: {
          name: momentum(b) && b.symbols.length ? "My swing list" : labels[b.kind],
          blocks: [],
        },
      };
    await edit((p) => {
      if (!p.blocks.length && p.name === "Untitled View") p.name = caption(b);
      if (editing < 0) p.blocks.push(b);
      else p.blocks[editing] = b;
    });
    modal.close();
  }
  function move(from, to) {
    if (from === to || to < 0 || to >= current().blocks.length) return;
    return edit((p) => p.blocks.splice(to, 0, p.blocks.splice(from, 1)[0]));
  }
  function blockOptions(i) {
    const b = current().blocks[i];
    popup(
      caption(b),
      `<div class="actions">${btn("configure", "Edit block", i, "primary")}
    ${i ? btn("moveUp", "↑ Up", i) : ""}${i < current().blocks.length - 1 ? btn("moveDown", "↓ Down", i) : ""}
    ${btn("cloneBlock", "Duplicate", i)}
    ${btn("removeBlock", "Remove", i, "neg")}</div>
    <div class="line"><small>Width</small>${[
      [2, "Third"],
      [3, "Half"],
      [4, "Two thirds"],
      [6, "Full"],
    ]
      .map(([s, l]) => btn("setSpan", l, i + ":" + s, grid.size(b).span === s ? "active" : ""))
      .join("")}</div>
    <div class="line"><small>Height</small>${btn("autoSize", "Fit content", i)}${btn("setHeight", "Compact", i + ":290")}${btn("setHeight", "Tall", i + ":520")}</div><details><summary>Inspect saved rules</summary><pre>${esc(JSON.stringify({ ...b, note: undefined }, null, 2))}</pre></details>`,
    );
  }
  const purchaseCosts = { news: 5, accounts: 10, prices: 1, spy_hour: 5 };
  let purchasing = false;
  function purchase(tasks) {
    if (purchasing || !tasks.length) return;
    if (document.body.classList.contains("practice"))
      throw Error("Practice is offline. Start your own workspace to load market data.");
    const kind = tasks[0][0];
    const inStatus =
      modal.open &&
      tasks.length === 1 &&
      [...document.querySelectorAll(".flow-list [data-act=buy]")].some(
        (b) => b.dataset.id === tasks[0].join(":"),
      );
    const instant =
      inStatus && connected() && $("#oneClick")?.checked && ["news", "prices", "spy_hour"].includes(kind);
    const label = {
      news: "Headlines",
      accounts: "Company financials",
      prices: "Daily prices",
      spy_hour: "SPY intraday prices",
    }[kind];
    if (!label || tasks.some(([op, t]) => op !== kind || !symbolRe.test(t)))
      throw Error("Review your symbols.");
    const cost = tasks.length * purchaseCosts[kind];
    const units = cost + " credit" + (cost === 1 ? "" : "s");
    popup(
      instant ? "Updating data" : "Review data request",
      `<div class="order-summary"><strong>${label}</strong><span>${units}</span></div>
      <p class="order-symbols">${tasks.map(([, t]) => esc(t)).join(" · ")}</p>
      <small>${tasks.length} × ${purchaseCosts[kind]} estimated API credits. CWF sends these symbols to EODHD APIs and saves the results on this computer for your Views. No automatic purchases or refreshes.</small>
      ${connected() ? '<small class="pos">Local EODHD APIs key ready</small>' : '<label>Personal EODHD APIs key<input type="password" id="listKey" autocomplete="off" maxlength="160" placeholder="This request only"></label>'}
      <div id="listProgress" role="status"></div>
      <div class="line"><button class="primary" type="button" id="runPurchase">Load now · ${units}</button>
      <button id="stop" type="button" data-act="stop" hidden>Stop after this symbol</button></div>
      ${connected() ? "" : env.affiliate()}`,
    );
    const submit = () =>
      safely(async () => {
        if (purchasing) return;
        const key = $("#listKey")?.value.trim() || "";
        if (!connected() && !/^[a-zA-Z0-9._-]{3,160}$/.test(key))
          throw Error("Enter a valid EODHD APIs key.");
        if ($("#listKey")) $("#listKey").value = "";
        purchasing = true;
        env.batch(true);
        let done = 0,
          newsCount = 0,
          stamp = "",
          notice = "";
        try {
          for (const [op, t] of tasks) {
            if (env.stopped()) break;
            $("#listProgress").textContent = `Loading ${t} · ${done + 1} of ${tasks.length}`;
            const result = await api("data", {
              action: op,
              target: t,
              units: purchaseCosts[op],
              key,
              confirmed: true,
              cache: op !== "spy_hour",
            });
            done++;
            if (op === "news")
              newsCount += result.filter(
                (n) => Date.parse(n.date) >= Date.parse(new Date().toISOString().slice(0, 10)) - 6 * 86400000,
              ).length;
            if (op === "prices") stamp = result.tape.date;
            if (op === "spy_hour") studyData = result;
            else {
              rows.delete(t);
              const held = env.info().state.stocks[t];
              if (held && op === "accounts") held.profile = result;
              if (held && op === "prices" && !(held.tape?.date > result.tape.date))
                Object.assign(held, result, { source: "api" });
              await load([t]);
            }
          }
          modal.close();
          const message =
            kind === "news" && done
              ? newsCount
                ? newsCount + " recent headlines returned."
                : "Checked the feed. No recent headlines returned. Saved stories kept."
              : kind === "prices" && stamp
                ? "Latest delivered close · " + stamp
                : `Saved ${done} of ${tasks.length} requests.`;
          if (inStatus) notice = message;
          else say(message);
        } catch (error) {
          $("#listProgress").textContent =
            `Saved ${done} of ${tasks.length}. Close to review the saved data.`;
          if (done) $("#runPurchase").hidden = true;
          throw error;
        } finally {
          purchasing = false;
          env.batch(false);
          if (done && kind === "spy_hour" && !inStatus) await study();
          else if (done) {
            if (kind === "prices") await env.alerts.sync();
            if (["home", "brief"].includes(env.info().page)) await env.refresh(env.info().archive);
            else {
              render();
              env.refreshStatus();
            }
            if (notice) await env.showFlows(notice);
          }
        }
      });
    if (instant) {
      $("#runPurchase").hidden = true;
      return submit();
    }
    $("#runPurchase").onclick = submit;
  }
  function closeAnd(fn) {
    modal.close();
    return fn();
  }
  async function act(a, v) {
    const i = Number(v);
    switch (a) {
      case "rail":
        document.body.classList.toggle(matchMedia("(max-width:950px)").matches ? "rail-open" : "collapsed");
        return;
      case "fullscreen":
        if (document.fullscreenElement) return document.exitFullscreen();
        return document.documentElement.requestFullscreen();
      case "home":
        enterHome();
        return;
      case "askMarket":
        return marketChat.ask($("#compose textarea").value.trim(), selected, true);
      case "openPreview": {
        popup("Interactive demo", `<div id="preview" data-connected="${connected() ? "yes" : "no"}"></div>`);
        window.cwfPreview($("#preview"), true);
        return;
      }
      case "selectStock":
        return selectStock(v);
      case "newList":
        return configure(block("longs", { area: v === "fr" ? "fr" : "us" }), -1, true);
      case "newView":
        enter({ program: { name: "Untitled View", blocks: [] } });
        $("#compose textarea").focus();
        return;
      case "expandBlock":
        return expandChart(i);
      case "cloudView":
        return reviewCloud($("#compose textarea").value.trim());
      case "idea":
        return send(ideas[i][2], i);
      case "view": {
        await init();
        const found = items.find((r) => r.id === i);
        if (!found) throw Error("View removed in another window.");
        rows.clear();
        fx = null;
        enter(found);
        return;
      }
      case "undo":
        if (previousProgram) {
          const copy = previousProgram;
          previousProgram = null;
          return save(copy, active, false);
        }
        return;
      case "viewMenu":
        return popup(
          viewLabel(active),
          `<div class="actions">${btn("rename", "Rename")}${btn("cloneView", "Duplicate")}${active.id ? btn("deleteView", "Delete View", "", "neg") : ""}</div><details><summary>Inspect all rules</summary><pre>${esc(JSON.stringify(current(), (k, x) => (k === "note" ? undefined : x), 2))}</pre></details>`,
        );
      case "rename":
        return popup(
          "Rename View",
          `<label>Name<input id="viewTitle" maxlength="52" value="${esc(current().name)}"></label><div>${btn("nameView", "Save", "", "primary")}</div>`,
        );
      case "nameView": {
        const title = $("#viewTitle").value.trim();
        await edit((p) => (p.name = title));
        modal.close();
        return;
      }
      case "cloneView": {
        const copy = structuredClone(current());
        copy.name = (copy.name + " copy").slice(0, 52);
        active = null;
        modal.close();
        return save(copy);
      }
      case "deleteView":
        return deleteSavedView(i);
      case "pairDays": {
        const [index, d] = v.split(":").map(Number);
        return edit((p) => (p.blocks[index].days = d));
      }
      case "reverse":
        return edit((p) => p.blocks[i].symbols.reverse());
      case "blockPicker":
        return picker();
      case "pickBlock":
        return configure(block(v));
      case "configure":
        return configure(current().blocks[i], i);
      case "commitBlock":
        return commitBlock();
      case "blockOptions":
        return blockOptions(i);
      case "attach":
        return edit((p) => (p.blocks[i].appraisal = !p.blocks[i].appraisal));
      case "setSpan":
      case "setHeight":
      case "autoSize": {
        const [index, val] = v.split(":").map(Number);
        return closeAnd(() =>
          edit((p) => {
            const b = p.blocks[index],
              s = grid.size(b);
            grid.set(
              b,
              a === "setSpan" ? val : s.span,
              a === "setHeight" ? val : a === "autoSize" ? 0 : s.height,
            );
          }),
        );
      }
      case "moveUp":
        return closeAnd(() => move(i, i - 1));
      case "moveDown":
        return closeAnd(() => move(i, i + 1));
      case "cloneBlock":
        return closeAnd(() => edit((p) => p.blocks.splice(i, 0, structuredClone(p.blocks[i]))));
      case "removeBlock": {
        const b = current().blocks[i];
        if (b.kind === "note" && b.note && !confirm("Delete this note and its text from the View?")) return;
        if (modal.open) modal.close();
        await edit((p) => p.blocks.splice(i, 1));
        return say(caption(b) + " removed. Use Undo to restore it.");
      }
      case "changes":
        return showChanges(i);
      case "personalize":
        return configure(current().blocks[i], i, true);
      case "listPrices": {
        const r = reports.get(i);
        if (!r?.personal) return;
        return purchase(
          (r.missing.length ? r.missing : current().blocks[i].symbols).map((t) => ["prices", t]),
        );
      }
      case "why": {
        const [key, t] = v.split(":");
        return method(reports.get(Number(key)), t);
      }
      case "marketOpen":
        return env.showBrief(v);
      case "buy":
        return purchase([v.split(":")]);
      case "context": {
        const names = $('.view-block[data-index="' + i + '"]').dataset.names.split(",");
        const news = names.filter((t) => !rows.get(t)?.news?.length).length;
        const accounts = names.filter((t) => !facts(t).values.length).length;
        return popup(
          "Add context",
          `<p>Choose just the records you need. You’ll see the estimated total before any request.</p><div class="context-grid">
        ${names.map((t) => `<div><strong>${esc(t)}</strong>${rows.get(t)?.news?.length ? "<small>News saved</small>" : btn("buy", "News · 5", "news:" + t, "link")}${facts(t).values.length ? "<small>Ratios saved</small>" : btn("buy", "Financials · 10", "accounts:" + t, "link")}</div>`).join("")}</div>
        <div class="actions">${news > 1 ? btn("fillNews", "All missing news · " + news * 5 + " credits", i) : ""}${accounts > 1 ? btn("fillFacts", "All missing financials · " + accounts * 10 + " credits", i) : ""}</div>
        <small>Amounts are API credits. Availability depends on your plan. Loading sector tags can change the sector cap.</small>`,
        );
      }
      case "fillFacts": {
        const n = $('.view-block[data-index="' + i + '"]').dataset.names.split(",");
        return purchase(n.filter((t) => !facts(t).values.length).map((t) => ["accounts", t]));
      }
      case "fillNews": {
        const n = $('.view-block[data-index="' + i + '"]').dataset.names.split(",");
        return purchase(n.filter((t) => !rows.get(t)?.news?.length).map((t) => ["news", t]));
      }
      case "ecb":
        fx = await api("fx", { action: "refresh" });
        render();
        if (modal.open && $(".flow-list")) return env.showFlows();
        env.refreshStatus();
        say("ECB rates updated.");
        return;
      case "study":
        return study();
      case "sample":
        studyData = await api("hourly", { mode: "sample" });
        return study();
      case "stockArtifact": {
        const [t, k] = v.split(":");
        return env.stockArtifact(t, k);
      }
      case "viewRisk":
        return env.riskForm(v, planFor(rows.get(v)?.prices?.review));
      case "rerunQuery":
        return marketChat.rerun(active);
      case "refreshView":
        rows.clear();
        fx = null;
        studyData = null;
        await env.refresh();
        return render();
      case "trace":
        return;
    }
  }
  function enterHome() {
    active = null;
    lastMessage = "";
    prior = "";
    selected = "";
    inputDraft = "";
    jump("home");
  }
  document.addEventListener("contextmenu", (e) => {
    if (
      !["view", "home"].includes(env.info().page) ||
      modal.open ||
      e.target.closest("input,textarea,button,a,select,#rail,.tv-slot")
    )
      return;
    if (!e.target.closest("main")) return;
    e.preventDefault();
    const el = $("#blockMenu");
    el.innerHTML = `<b>Add a block</b>${menu()}`;
    el.hidden = false;
    el.style.left = Math.max(8, Math.min(innerWidth - el.offsetWidth - 8, e.clientX)) + "px";
    el.style.top = Math.max(8, Math.min(innerHeight - el.offsetHeight - 8, e.clientY)) + "px";
  });
  document.addEventListener("click", (e) => {
    $("#blockMenu").hidden = true;
    if (e.target.closest("#rail [data-act]:not([data-act=rail],[data-act=deleteView])"))
      document.body.classList.remove("rail-open");
    const row = e.target.closest("[data-stock]");
    if (row && !e.target.closest("button,a")) safely(() => selectStock(row.dataset.stock));
  });
  document.addEventListener("submit", (e) => {
    if (e.target.id === "compose") {
      e.preventDefault();
      safely(() => send($("#compose textarea").value.trim()));
    }
  });
  document.addEventListener("input", (e) => {
    if (e.target.matches("#compose textarea")) inputDraft = e.target.value;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $("#blockMenu").hidden = true;
      document.body.classList.remove("rail-open");
    }
    if (e.key === "Enter" && !e.shiftKey && e.target.matches("#compose textarea") && !e.isComposing) {
      e.preventDefault();
      safely(() => send(e.target.value.trim()));
    }
    if (e.key === "Enter" && e.target.id === "viewTitle") {
      e.preventDefault();
      safely(() => act("nameView", ""));
    }
  });
  document.addEventListener("change", (e) => {
    if (e.target.hasAttribute("data-grain"))
      safely(() => edit((p) => (p.blocks[Number(e.target.dataset.grain)].interval = e.target.value)));
    if (
      e.target.hasAttribute("data-memo") &&
      e.target.value !== current().blocks[+e.target.dataset.memo].note
    )
      safely(() => edit((p) => (p.blocks[Number(e.target.dataset.memo)].note = e.target.value)));
  });
  return {
    home,
    view,
    init,
    cleanup,
    mount,
    act,
    method,
    summary,
    briefingNews,
    buildComparison,
    buildSwing,
    askMarket: marketChat.ask,
    freezeReply: (reply, symbol) =>
      freeze(
        symbol + " · " + reply.question,
        [symbol],
        undefined,
        reply.question + "\n\n" + reply.answer + "\n\n" + JSON.stringify(reply.evidence),
      ),
    load,
    facts,
    fundamentals,
    newsList,
    invalidate: (names) => names.forEach((t) => rows.delete(t)),
    row: (t) => rows.get(t),
    active: () => active,
    lists,
    clear: () => {
      rows.clear();
      fx = null;
      studyData = null;
    },
    visiblePrices: async () => {
      const symbols = new Set();
      for (const [i, b] of (current()?.blocks || []).entries()) {
        if (
          !["longs", "shorts", "candles", "risk", "simulation", "comparison", "pairs", "watchlist"].includes(
            b.kind,
          )
        )
          continue;
        if (b.kind === "candles" && /[mh]$/.test(b.interval)) continue;
        const el = document.querySelector('[data-index="' + i + '"].view-block');
        for (const t of [...b.symbols, ...(el?.dataset.names || "").split(",")]) {
          if (/\.(US|PA)$/.test(t)) symbols.add(t);
        }
      }
      // A status click can race the first render after clearing the price cache.
      // Resolve the symbols before calling an absent price missing.
      await load([...symbols]);
      return [...symbols].map((t) => [t, rows.get(t)?.prices?.tape?.date]);
    },
    back: () => jump("view"),
    sidebar,
    edit,
  };
};
