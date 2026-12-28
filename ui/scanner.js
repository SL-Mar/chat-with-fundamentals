"use strict";
// One daily chart, one list. Changing the highlighted row leaves the scanner
// and its filters in place. Model results never replace the rules report.
window.cwfScanner = function ({
  api,
  esc,
  fmt,
  opt,
  gain,
  short,
  btn,
  views,
  info,
  planFor,
  graph,
  alerts,
  safely,
  popup,
}) {
  let area = "",
    days = 21,
    filter = "top",
    term = "",
    active = "",
    report,
    ai = null,
    busy = false,
    prompt = "",
    error = "",
    range = 120;
  let run = 0,
    selection = 0,
    removeChart,
    subset = null,
    source = "",
    queued = "";
  const $ = (q) => document.querySelector(q);
  const fields = {
    momentumPct: "Momentum %",
    weekPct: "5D %",
    dayPct: "1D %",
    close: "Close",
    turnoverM: "Turnover M",
    volumeRatio: "Vol / median",
    belowHighPct: "Below high %",
    aboveLowPct: "Above low %",
  };
  const name = (t) => t?.replace(/\.(US|PA)$/, "");
  const inScanner = () => !!$("#scanner");
  function reset() {
    report = null;
    ai = null;
    filter = "top";
    error = "";
    term = "";
    active = "";
    busy = false;
  }
  function open(q = "") {
    if (!area) area = info().area;
    if (q) {
      if (/\b(?:us|usa|american)\b/i.test(q)) area = "us";
      if (/\b(?:france|french|paris)\b/i.test(q)) area = "fr";
      source = "";
      subset = null;
      prompt = queued = q;
      reset();
    }
  }
  function leave() {
    run++;
    selection++;
    removeChart?.();
    removeChart = null;
    busy = false;
  }
  function ui() {
    const lists = views.lists();
    const options = [
      opt("fr", "France", source || area),
      opt("us", "United States", source || area),
      ...lists.map((l) => opt(l.id, l.label, source)),
    ];
    return `<section id="scanner">
      <div class="scan-heading"><h1>Scanner</h1>
      <select id="scan-area" aria-label="Scanner universe">${options.join("")}</select>
      <div class="tabs">${[5, 21].map((n) => `<button data-period-scan="${n}" class="${days === n ? "active" : ""}" title="Rank by ${n} sessions of momentum">${n}D</button>`).join("")}</div>
      <button id="scan-refresh" class="ghost" title="Reread saved closes" aria-label="Refresh scanner">↻</button>
      <form id="scan-prompt"><input maxlength="600" autocomplete="off" aria-label="Ask the scanner" placeholder="Pick 3 longs within 3% of their 20-day high" value="${esc(prompt)}"><button type="submit" class="primary">Ask AI</button></form></div>
      <div id="scan-summary" role="status">Reading saved daily prices…</div>
      <div class="scan-work"><aside class="scan-side panel">
        <div id="scan-tabs"></div>
        <input id="scan-find" type="search" placeholder="Ticker or sector" aria-label="Find a ticker or sector" value="${esc(term)}">
        <div id="scan-results"></div><small class="scan-keys">↑ ↓ Browse · Enter opens details</small>
      </aside>
      <div id="scan-detail"></div></div></section>`;
  }
  function ranked() {
    if (!report) return [];
    const rows = report.audit.rows;
    const entries = Object.entries(rows);
    if (term.trim())
      return entries.filter(([t, r]) =>
        (t + " " + (r.sector || "")).toLowerCase().includes(term.trim().toLowerCase()),
      );
    if (filter === "AI") return (ai?.picks || []).map((p) => [p.symbol, rows[p.symbol]]).filter(([, r]) => r);
    if (filter === "top")
      return report.baskets.flatMap((g) => g.picks.map((p) => [p.symbol, rows[p.symbol]]));
    const side = filter === "short" ? "short" : "long";
    const sideRows = (s) => entries.filter(([, r]) => r.side === s).sort((a, b) => a[1].order - b[1].order);
    return filter === "all"
      ? [...sideRows("long"), ...sideRows("short"), ...entries.filter(([, r]) => !r.side)]
      : sideRows(side);
  }
  function ruleText() {
    if (!report) return "";
    const r = report.audit.rules;
    return `<span>${report.total} stocks</span> <i>›</i> ${report.coverage} aligned <i>›</i> ${report.eligible} eligible <i>›</i> ${report.baskets.reduce((n, x) => n + x.picks.length, 0)} picks <span class="scan-rule">· ${days}D return · ${r.sector} per sector</span>`;
  }
  function planText() {
    const p = ai.plan;
    return [
      p.side,
      ...p.filters.map(
        (f) => fields[f.field] + " " + { gte: "≥", gt: ">", lte: "≤", lt: "<" }[f.op] + " " + fmt(f.value),
      ),
      fields[p.sort] + (p.descending ? " ↓" : " ↑"),
    ].join(" · ");
  }
  function pool() {
    const columns = Object.keys(fields);
    popup(
      "AI selection",
      `<p>${esc(prompt)}</p><p>${esc(ai.model)} · ${esc(planText())}</p>
      <p>${ai.matched} liquid candidates met these filters. The model saw the first ${ai.pool.length} rows, in this order, and could choose up to ${ai.plan.count}. Highlighted metrics are its cited evidence. Check the interpreted filters against your request.</p>
      <div class="scroll"><table class="pool-audit"><thead><tr><th>Stock</th>${columns.map((k) => `<th>${fields[k]}</th>`).join("")}</tr></thead><tbody>
      ${ai.pool
        .map((r) => {
          const j = ai.picks.findIndex((p) => p.symbol === r.symbol);
          return `<tr><td>${j < 0 ? "" : j + 1 + ". "}${esc(r.symbol)}</td>${columns.map((k) => `<td class="${ai.picks[j]?.evidence.includes(k) ? "pos" : ""}">${fmt(r[k])}</td>`).join("")}</tr>`;
        })
        .join("")}</tbody></table></div>
      <small>Each value is measured on ${esc(ai.date)}. Eligibility includes price, turnover, volume, extreme moves and room for one share. The model’s ordering is a judgment. Scheduled ranks are unchanged.</small>`,
    );
  }
  function summary() {
    const box = $("#scan-summary");
    if (!box || !report) return;
    const isAI = ai && filter === "AI" && !term;
    box.innerHTML = `<div class="scan-funnel"><b class="${report.date !== report.expected ? "warn" : ""}">${esc(report.date)}${report.date !== report.expected ? " · Stale" : ""}</b>
      ${isAI ? `<span>${esc(ai.model)} · ${esc(planText())}</span> <button class="link" id="inspect-pool">${ai.picks.length} picks / ${ai.pool.length} reviewed ↗</button>` : ruleText() + '<button class="link" id="scan-rules">How it ranks ↗</button>'}</div>
      ${error ? `<small class="warn">${esc(error)}</small>` : ""}`;
    if ($("#inspect-pool")) $("#inspect-pool").onclick = pool;
    if ($("#scan-rules")) $("#scan-rules").onclick = () => views.method(report, active);
  }
  function updateList() {
    const container = $("#scan-results");
    const list = ranked();
    if (!container) return;
    summary();
    const entries = [
      ["top", "Picks"],
      ["long", "Long"],
      ["short", "Short"],
      ["all", "All"],
    ];
    if (ai) entries.push(["AI", "AI"]);
    $("#scan-tabs").innerHTML = entries
      .map(
        ([key, title]) =>
          `<button data-filter-scan="${key}" aria-pressed="${!term && key === filter}">${title}</button>`,
      )
      .join("");
    if (!list.some(([t]) => active === t)) active = list[0]?.[0] || "";
    container.innerHTML =
      list
        .map(
          ([t, r], i) => `<button class="scan-stock" data-scan="${esc(t)}" aria-pressed="${t === active}">
      <span class="scan-num ${r.side === "short" ? "neg" : r.side === "long" ? "pos" : ""}">${filter === "AI" && !term ? i + 1 : r.rank ? (r.side === "short" ? "S" : "L") + r.rank : "·"}</span>
      <span><b>${esc(t)}</b><small>${esc(r.sector || "Unclassified")}</small></span><span>${gain(r.momentum)}<small>${r.price ? fmt(r.price) : "No quote"}</small></span></button>`,
        )
        .join("") || '<p class="pad">No matching stocks.</p>';
    if (active) select(active);
    else {
      selection++;
      removeChart?.();
      removeChart = null;
      $("#scan-detail").innerHTML =
        `<div class="pad"><p>${filter === "AI" ? "No verified AI picks. Review the filters or choose Picks." : "Search another symbol or change the list."}</p></div>`;
    }
  }
  function select(t) {
    active = t;
    const id = ++selection;
    const body = $("#scan-detail");
    const r = report.audit.rows[t];
    const visible = $("#scan-results [aria-pressed=true]");
    visible?.setAttribute("aria-pressed", "false");
    const row = $(`[data-scan="${t}"]`);
    row?.setAttribute("aria-pressed", "true");
    row?.scrollIntoView({ block: "nearest", inline: "nearest" });
    const evidence = !term && filter === "AI" ? ai.picks.find((p) => p.symbol === t) : null;
    const facts = evidence ? ai.pool.find((p) => p.symbol === t) : null;
    const why = evidence
      ? evidence.evidence.map((k) => fields[k] + " " + fmt(facts[k])).join(" · ")
      : r.rank
        ? `${r.side === "long" ? "Long" : "Short"} #${r.rank} · Sorted #${r.order} · ${days}D ${gain(r.momentum)} · ${short(r.turnover)} turnover`
        : esc(r.reason);
    removeChart?.();
    removeChart = null;
    body.innerHTML = `<div class="scan-symbol"><div class="line"><strong>${esc(t)}</strong>${btn("watch", info().state.watch.includes(t) ? "★" : "☆", t, "watch")}<small>${esc(r.sector)}</small></div>
       <div class="line"><button class="link" id="why-scan">Why this rank?</button>${btn("ticker", "Details ↗", t, "ghost")}</div></div>
       <div class="scan-explanation">${evidence ? "AI pick · " : ""}${why}</div>
       <div id="scan-plot"><p class="pad">Reading daily bars…</p></div><div id="scan-news"></div>`;
    $("#why-scan").onclick = evidence ? pool : () => views.method(report, t);
    safely(async () => {
      await views.load([t]);
      if (id !== selection || !body.isConnected) return;
      const rec = views.row(t),
        s = rec?.prices;
      const slot = $("#scan-plot");
      if (!s?.tape) {
        slot.innerHTML = `<p class="pad">No stored daily chart for ${esc(t)}. ${btn("buy", "Load prices · 1 credit", "prices:" + t, "link")}</p>`;
        return;
      }
      slot.innerHTML = graph(s, t, s.review);
      if (s.tape.date !== report.date || (r.price && Math.abs(s.tape.close - r.price) > 1e-6))
        body
          .querySelector(".scan-explanation")
          .insertAdjacentHTML("beforeend", ` <b class="warn">· Chart differs from ranking snapshot</b>`);
      removeChart = window.cwfChart($("#chart"), s, planFor(s.review), range, (n) => (range = n), alerts, t);
      const n = rec.news?.[0];
      $("#scan-news").innerHTML =
        `<span class="dot-key">N</span>${n ? `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer">${esc(n.date)} · ${esc(n.title)} ↗</a>` : "<small>No recent saved headline</small>"}${btn("buy", "News · 5 credits", "news:" + t, "link")}`;
    });
  }
  async function ask(q) {
    if (!q || busy || !report) return;
    if (!info().model) {
      error =
        "Start a local Ollama model and refresh Settings to use Ask AI. The rules scanner stays available.";
      summary();
      return;
    }
    if (/\b(?:api[_ -]?(?:token|key)|password|bearer)\s*[:=]|\b[\w-]{30,}\b/i.test(q)) {
      error = "Keep credentials out of the scanner.";
      summary();
      return;
    }
    const generation = run;
    busy = true;
    prompt = q;
    error = "";
    const form = $("#scan-prompt"),
      button = form.querySelector("button");
    button.disabled = true;
    button.textContent = "Selecting…";
    form.querySelector("input").disabled = true;
    try {
      const answer = await api("scan", {
        question: q,
        area,
        days,
        model: info().model,
        date: report.date,
        symbols: subset || [],
      });
      if (generation !== run) return;
      ai = answer;
      active = "";
      filter = "AI";
      term = "";
      $("#scan-find").value = "";
    } catch (e) {
      if (generation !== run) return;
      error = e.message;
      ai = null;
      filter = "top";
    } finally {
      if (generation === run) {
        busy = false;
        button.disabled = false;
        button.textContent = "Ask AI";
        form.querySelector("input").disabled = false;
        updateList();
      }
    }
  }
  async function mount() {
    const id = ++run;
    const scope = views.lists().find((l) => l.id === source);
    if (scope) {
      area = scope.b.area;
      subset = scope.b.symbols;
    } else {
      source = "";
      subset = null;
    }
    function reload() {
      reset();
      leave();
      $("#main").innerHTML = ui();
      mount();
    }
    $("#scan-area").onchange = (e) => {
      area = e.target.value;
      source = "";
      if (!["us", "fr"].includes(area)) source = area;
      reload();
    };
    $("#scan-refresh").onclick = () => {
      views.clear();
      reload();
    };
    document.querySelectorAll("[data-period-scan]").forEach(
      (b) =>
        (b.onclick = () => {
          days = +b.dataset.periodScan;
          reload();
        }),
    );
    $("#scan-find").oninput = (e) => {
      term = e.target.value;
      if (report) updateList();
    };
    $("#scan-tabs").onclick = (e) => {
      const f = e.target.dataset.filterScan;
      if (f) {
        filter = f;
        term = "";
        $("#scan-find").value = "";
        active = "";
        updateList();
      }
    };
    $("#scan-results").onclick = (e) => {
      const t = e.target.closest("[data-scan]")?.dataset.scan;
      if (t) select(t);
    };
    $("#scan-prompt").onsubmit = (e) => {
      e.preventDefault();
      ask(e.target.querySelector("input").value.trim());
    };
    try {
      const result = await api("rank", {
        kind: "longs",
        area,
        days,
        count: 5,
        interval: "1D",
        width: "full",
        symbols: subset || [],
      });
      if (id !== run) return;
      if (report?.date !== result.date) {
        ai = null;
        if (filter === "AI") filter = "top";
      }
      report = result;
      updateList();
      if (queued) {
        const q = queued;
        queued = "";
        ask(q);
      }
    } catch (e) {
      if (id !== run) return;
      $("#scan-summary").textContent = "No daily archive for this market.";
      $(".scan-work").innerHTML =
        `<div class="scan-empty"><h2>Start with your own stocks</h2><p>Create a list and load daily prices. It will appear in the scanner’s market menu.</p>${btn("newList", "Rank my stocks", area, "primary")} ${btn("openPreview", "Explore fictional stocks", "", "ghost")}<small>${esc(e.message)}</small></div>`;
    }
  }
  document.addEventListener("keydown", (e) => {
    if (
      !inScanner() ||
      !report ||
      e.defaultPrevented ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey ||
      e.target.closest("input,textarea,select,dialog,form") ||
      document.querySelector("dialog[open],.placing")
    )
      return;
    if (e.key === "Enter" && active && !e.target.closest("button")) {
      e.preventDefault();
      $("#scan-detail [data-act=ticker]").click();
      return;
    }
    if (!["ArrowUp", "ArrowDown"].includes(e.key)) return;
    const list = ranked();
    const i = list.findIndex(([t]) => t === active);
    const next = list[i + (e.key === "ArrowUp" ? -1 : 1)];
    if (next) {
      e.preventDefault();
      select(next[0]);
    }
  });
  return {
    ui,
    open,
    leave,
    mount,
    invalidate() {
      report = null;
      ai = null;
      error = "";
    },
  };
};
