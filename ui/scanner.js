"use strict";
// Store plans, never tickers selected by a model. Re-evaluate only on local data.
window.cwfScanner = function ({
  api,
  universes,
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
  let tabs = [],
    frozen = 0,
    universeId = "";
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
    belowHighPct: "Below 20D closing high %",
    aboveLowPct: "Above 20D closing low %",
    below52wHighPct: "Below 52W high %",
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
    if (!universeId && !subset) universeId = area;
    if (q) {
      if (/\b(?:us|usa|american)\b/i.test(q)) area = "us";
      if (/\b(?:fr|france|french|paris)\b/i.test(q)) area = "fr";
      frozen = 0;
      universeId = area;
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
    const options = universes
      .items()
      .map(({ spec: s }) =>
        opt(s.id, s.name + (s.order === "liquidity" ? "" : " · " + s.years + "Y"), universeId),
      );
    if (!options.length) options.push(opt("fr", "FR 600", universeId), opt("us", "US 1000", universeId));
    options.push(...lists.map((l) => opt(l.id, l.label, source)));
    if (!universeId && frozen) options.push(opt("fixed", "Frozen tickers", "fixed"));
    return `<section id="scanner">
      <div class="scan-heading"><h1>Scanner</h1>
      <select id="scan-area" aria-label="Scanner universe">${options.join("")}</select>
      <div class="tabs">${[5, 21].map((n) => `<button data-period-scan="${n}" class="${days === n ? "active" : ""}" title="Rank by ${n} sessions of momentum">${n}D</button>`).join("")}</div>
      <button id="scan-refresh" class="ghost" title="Reread saved closes" aria-label="Refresh scanner">↻</button>
      <form id="scan-prompt"><input maxlength="600" autocomplete="off" aria-label="Ask the scanner" placeholder="3 longs within 3% of the 20-day high, highest volume first" value="${esc(prompt)}"><button type="submit" class="primary">Build rules</button></form></div>
      <div class="scan-strip"><div id="saved-scans" aria-label="Saved scans"></div><div id="scan-summary" role="status">Reading saved daily prices…</div></div>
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
    const matches = ([t, r]) =>
      (t + " " + (r.sector || "")).toLowerCase().includes(term.trim().toLowerCase());
    if (frozen)
      return (ai?.picks || []).map((p) => [p.symbol, rows[p.symbol]]).filter((x) => x[1] && matches(x));
    if (term.trim()) return entries.filter(matches);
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
  function planText(p = ai.plan) {
    return [
      "Up to " + p.count + " · " + p.side,
      ...p.filters.map(
        (f) => fields[f.field] + " " + { gte: "≥", gt: ">", lte: "≤", lt: "<" }[f.op] + " " + String(f.value),
      ),
      fields[p.sort] + (p.descending ? " ↓" : " ↑"),
    ].join(" · ");
  }
  function baseRules(r) {
    const rules = r.audit.rules;
    return `${rules.days}D momentum · Price ≥ ${rules.price} · Median traded value ≥ ${short(rules.liquidity)} · Median volume ≥ ${short(r.audit.minVolume)} · Max ${rules.sector} per named sector per side`;
  }
  function coverage(r) {
    const y = r.yearHigh;
    if (!y) return "";
    return `${y.from} to ${y.end} · Highest daily high over ${y.sessions} sessions · ${y.usable}/${y.total} complete histories on the requested side. ${y.total - y.usable} excluded.${y.usable ? "" : " Check daily coverage in Universes."}`;
  }
  function highText(row) {
    return row?.high52w
      ? `Close ${fmt(row.close)} · High ${fmt(row.high52w)} on ${row.high52wDate} · ${fmt(row.below52wHighPct, 4)}% below`
      : "";
  }
  function pool() {
    const columns = Array.from(
      new Set([
        ai.plan.sort,
        ...ai.plan.filters.map((f) => f.field),
        "momentumPct",
        "volumeRatio",
        "turnoverM",
      ]),
    );
    popup(
      "Frozen rules",
      `<p>${esc(planText())}</p><small>${esc(baseRules(report))}. Only eligible stocks with room for one share qualify. Ties use ticker order.</small>
      ${report.yearHigh ? `<p>${esc(coverage(report))}</p>` : ""}
      <p>${ai.picks.length} picks from ${ai.matched} matches · ${esc(report.date)} · First ${ai.pool.length} rows shown</p>
      <div class="scroll"><table class="pool-audit"><thead><tr><th>Symbol</th>${report.yearHigh ? "<th>Close</th><th>52W high</th><th>High date</th>" : ""}${columns.map((k) => `<th>${fields[k]}</th>`).join("")}<th>Decision</th></tr></thead><tbody>
      ${ai.pool
        .map((r) => {
          const i = ai.picks.findIndex((p) => r.symbol === p.symbol);
          return `<tr><td>${esc(r.symbol)}</td>${report.yearHigh ? `<td>${fmt(r.close)}</td><td>${fmt(r.high52w)}</td><td>${esc(r.high52wDate)}</td>` : ""}${columns.map((k) => `<td>${fmt(r[k])}</td>`).join("")}<td>${i >= 0 ? "Pick " + (i + 1) : r.capped ? "Sector cap" : "Below cutoff"}</td></tr>`;
        })
        .join("")}</tbody></table></div><button id="base-audit">Inspect eligibility</button>`,
    );
    $("#base-audit").onclick = () => views.method(report, active);
  }
  function summary() {
    const box = $("#scan-summary");
    if (!box || !report) return;
    const date = `<b class="${report.date !== report.expected ? "warn" : ""}">${esc(report.date)}${report.date !== report.expected ? " · Stale" : ""}</b>`;
    box.innerHTML = error
      ? `<small class="warn">${esc(error)}</small>`
      : `<div class="scan-funnel">${date}
    ${frozen && ai ? `<button class="link scan-formula" id="inspect-pool" title="${esc(planText())}">${esc(planText())} · ${ai.picks.length}/${ai.matched} ↗</button>` : ruleText() + '<button class="link" id="scan-rules">How it ranks ↗</button>'}</div>`;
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
    if (frozen) entries.splice(0, entries.length, ["frozen", "Matches · " + list.length]);
    $("#scan-tabs").innerHTML = entries
      .map(
        ([key, title]) =>
          `<button data-filter-scan="${key}" aria-pressed="${frozen ? true : !term && key === filter}">${title}</button>`,
      )
      .join("");
    if (!list.some(([t]) => active === t)) active = list[0]?.[0] || "";
    container.innerHTML =
      list
        .map(
          ([t, r], i) => `<button class="scan-stock" data-scan="${esc(t)}" aria-pressed="${t === active}">
      <span class="scan-num ${r.side === "short" ? "neg" : r.side === "long" ? "pos" : ""}">${frozen ? ai.picks.findIndex((p) => p.symbol === t) + 1 : r.rank ? (r.side === "short" ? "S" : "L") + r.rank : "·"}</span>
      <span><b>${esc(t)}</b><small>${esc(r.sector || "Unclassified")}</small></span><span>${gain(r.momentum)}<small>${r.price ? fmt(r.price) : "No quote"}</small></span></button>`,
        )
        .join("") || '<p class="pad">No matching stocks.</p>';
    if (active) select(active);
    else {
      selection++;
      removeChart?.();
      removeChart = null;
      $("#scan-detail").innerHTML =
        `<div class="pad"><p>${frozen ? "No matches. The frozen rules are unchanged." : "Search another symbol or change the list."}</p></div>`;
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
    const evidence = frozen ? ai.picks.find((p) => p.symbol === t) : null;
    const facts = evidence ? ai.pool.find((p) => p.symbol === t) : null;
    const why = evidence
      ? [
          highText(facts),
          ...evidence.evidence
            .filter((k) => k !== "below52wHighPct")
            .map((k) => fields[k] + " " + fmt(facts[k])),
        ]
          .filter(Boolean)
          .join(" · ")
      : r.rank
        ? `${r.side === "long" ? "Long" : "Short"} #${r.rank} · Sorted #${r.order} · ${days}D ${gain(r.momentum)} · ${short(r.turnover)} turnover`
        : esc(r.reason);
    removeChart?.();
    removeChart = null;
    body.innerHTML = `<div class="scan-symbol"><div class="line"><strong>${esc(t)}</strong>${btn("watch", info().state.watch.includes(t) ? "★" : "☆", t, "watch")}<small>${esc(r.sector)}</small></div>
       <div class="line"><button class="link" id="why-scan">Why this rank?</button>${btn("ticker", "Details ↗", t, "ghost")}</div></div>
       <div class="scan-explanation">${evidence ? "Rule match · " : ""}${why}</div>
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
  function changeUniverse(id) {
    const spec = universes.items().find((x) => x.spec.id === id)?.spec;
    const l = views.lists().find((l) => l.id === id);
    area = spec?.area || l?.b.area || id;
    source = l ? id : "";
    subset = l ? [...l.b.symbols] : null;
    universeId = l ? "" : id;
    frozen = 0;
    prompt = "";
    queued = "";
    reset();
  }
  function reload() {
    reset();
    leave();
    $("#main").innerHTML = ui();
    void mount();
  }
  function showTabs() {
    const strip = $("#saved-scans");
    strip.innerHTML =
      `<button data-saved="0" aria-pressed="${!frozen}">Default</button>` +
      tabs
        .map(
          ({ id, scan }) =>
            `<span><button data-saved="${id}" aria-pressed="${id === frozen}" title="${esc(scan.name + " · " + planText(scan.plan))}">${esc(scan.name)}</button>${frozen === id ? `<button class="remove-scan" aria-label="Delete saved scan" data-delete-scan="${id}">×</button>` : ""}</span>`,
        )
        .join("");
    strip.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
    strip.onclick = (e) =>
      safely(async () => {
        if (e.target.dataset.deleteScan) {
          const id = Number(e.target.dataset.deleteScan);
          if (!confirm("Delete this saved scan? Market data will stay.")) return;
          await api("scans", { action: "delete", id, confirmed: true });
          frozen = 0;
          changeUniverse(universeId || area);
          reload();
          return;
        }
        if (e.target.dataset.saved === undefined) return;
        frozen = Number(e.target.dataset.saved);
        if (!frozen) changeUniverse(universeId || area);
        prompt = "";
        reload();
      });
  }
  async function ask(q) {
    if (!q || busy || !report) return;
    if (!info().model && !/\b52\s*[-‑–]?\s*w/i.test(q)) {
      error = "Choose a local Ollama model in Settings to create rules. Saved scans still work.";
      summary();
      return;
    }
    if (/\b(?:api[_ -]?(?:token|key)|password|bearer)\s*[:=]|\b[\w-]{30,}\b/i.test(q)) {
      error = "Keep credentials out of the scanner.";
      summary();
      return;
    }
    let next = area;
    if (/\b(?:US|USA|United States|American)\b/i.test(q)) next = "us";
    if (/\b(?:FR|France|French|Paris)\b/i.test(q)) next = "fr";
    if (next !== area) {
      changeUniverse(next);
      queued = q;
      prompt = q;
      return reload();
    }
    const generation = run;
    busy = true;
    prompt = q;
    error = "";
    summary();
    const form = $("#scan-prompt"),
      button = form.querySelector("button");
    button.disabled = true;
    button.textContent = "Reading…";
    form.querySelector("input").disabled = true;
    try {
      const data = await api("scan", { question: q, area, days, model: info().model });
      if (generation !== run) return;
      const title = `${days}D ${data.plan.side === "both" ? "Both" : data.plan.side === "short" ? "Short" : "Long"} · ${fields[data.plan.sort]}`;
      const scan = {
        version: 1,
        name: title,
        plan: data.plan,
        area,
        days,
        universe: universeId,
        symbols: subset || [],
      };
      await reviewScan(scan, q, data.model, generation);
    } catch (e) {
      if (generation === run) {
        error = e.message;
        summary();
      }
    } finally {
      if (generation === run) {
        busy = false;
        button.disabled = false;
        button.textContent = "Build rules";
        form.querySelector("input").disabled = false;
      }
    }
  }
  async function reviewScan(scan, q, model, generation) {
    const preview = await api("scans", { action: "run", scan });
    if (generation !== run) return;
    const p = scan.plan;
    const options = (set, v) =>
      Object.entries(set)
        .map(([k, label]) => opt(k, label, v))
        .join("");
    const compare = { gte: "≥", gt: ">", lte: "≤", lt: "<" };
    const name = $("#scan-area").selectedOptions[0].textContent;
    const caption = () => esc(name + " · " + planText(p));
    const outcome = ({ report: r, result }) => {
      const texts = result.picks.map(({ symbol }) => {
        const row = result.pool.find((x) => x.symbol === symbol);
        return symbol + (row?.high52w ? " · " + highText(row) : "");
      });
      return [
        r.date +
          (r.date === r.expected ? "" : " · Stale · Expected " + r.expected) +
          " · " +
          result.matched +
          " matches",
        coverage(r),
        texts.length ? texts.join(r.yearHigh ? "\n" : ", ") : "No picks",
      ]
        .filter(Boolean)
        .join("\n");
    };
    popup(
      "Freeze scanner rules",
      `<p>${esc(q)}</p>
      <div class="scan-review"><b id="proposed-rules">${caption()}</b>
      <small>${esc(baseRules(preview.report))}. Ties use ticker order.</small></div>
      <p id="proposed-results" aria-live="polite">${esc(outcome(preview))}</p>
      <details class="rule-editor"><summary>Edit proposed rules</summary>
      <div class="line"><select aria-label="Direction" id="rule-side">${options({ long: "Long", short: "Short", both: "Both" }, p.side)}</select>
      <select aria-label="Result count" id="rule-count">${[1, 2, 3, 4, 5].map((i) => opt(String(i), "Top " + i, String(p.count))).join("")}</select>
      <select aria-label="Sort field" id="rule-sort">${options(fields, p.sort)}</select>
      <select aria-label="Order" id="rule-order">${options({ desc: "↓", asc: "↑" }, p.descending ? "desc" : "asc")}</select></div>
      <div id="rule-filters"></div><button id="rule-add" class="link">+ Filter</button></details>
      <label>Tab name<input maxlength="40" id="freeze-name" required value="${esc(scan.name)}"></label>
      <small>${esc(model)} proposed these rules. Check each threshold. The saved tab runs locally without AI.</small>
      <div class="actions"><button data-act="close">Edit request</button><button id="freeze-scan" class="primary">Freeze as tab</button></div>`,
    );
    const submit = $("#freeze-scan"),
      output = $("#proposed-results"),
      editor = $(".rule-editor");
    const unavailable = (x) => x.report.yearHigh && x.report.yearHigh.usable === 0;
    submit.disabled = !!unavailable(preview);
    let revision = 0;
    const renderFilters = () => {
      $("#rule-filters").innerHTML = p.filters
        .map(
          (f, i) => `<div class="line">
        <select aria-label="Metric">${options(fields, f.field)}</select><select aria-label="Comparison">${options(compare, f.op)}</select>
        <input aria-label="Threshold" type="number" step="any" value="${esc(f.value)}" required>
        <button data-drop="${i}" aria-label="Remove filter" class="ghost">×</button></div>`,
        )
        .join("");
      $("#rule-add").disabled = p.filters.length >= 5;
    };
    renderFilters();
    function read() {
      p.side = $("#rule-side").value;
      p.count = Number($("#rule-count").value);
      p.sort = $("#rule-sort").value;
      p.descending = $("#rule-order").value === "desc";
      p.filters = Array.from(editor.querySelectorAll("#rule-filters .line"), (row) => {
        const [k, op, value] = row.children;
        return { field: k.value, op: op.value, value: value.valueAsNumber };
      });
    }
    async function update() {
      const id = ++revision;
      submit.disabled = true;
      if (editor.querySelector(":invalid")) {
        output.textContent = "Enter a numeric threshold.";
        return;
      }
      read();
      $("#proposed-rules").textContent = name + " · " + planText(p);
      output.textContent = "Checking local matches…";
      try {
        const checked = await api("scans", { action: "run", scan });
        if (id !== revision || !output.isConnected) return;
        output.textContent = outcome(checked);
        submit.disabled = !!unavailable(checked);
      } catch (e) {
        if (id === revision) output.textContent = e.message;
      }
    }
    editor.onchange = update;
    editor.oninput = () => {
      submit.disabled = true;
      revision++;
    };
    editor.onclick = (e) => {
      if (e.target.dataset.drop === undefined && e.target.id !== "rule-add") return;
      read();
      if (e.target.id === "rule-add") p.filters.push({ field: "weekPct", op: "gt", value: 0 });
      else p.filters.splice(Number(e.target.dataset.drop), 1);
      renderFilters();
      update();
    };
    $("#freeze-name").select();
    submit.onclick = () =>
      safely(async () => {
        if (submit.disabled || !$("#freeze-name").reportValidity()) return;
        scan.name = $("#freeze-name").value.trim();
        submit.disabled = true;
        let saved;
        try {
          saved = await api("scans", { action: "save", scan });
        } finally {
          submit.disabled = false;
        }
        if (!inScanner() || generation !== run) return;
        $("dialog[open]")?.close();
        tabs = saved.items;
        frozen = saved.saved;
        prompt = "";
        reload();
      });
  }
  async function mount() {
    const id = ++run;
    try {
      const [all, saved] = await Promise.all([universes.load(), api("scans", { action: "list" })]);
      if (id !== run) return;
      tabs = saved.items;
      const def = tabs.find((r) => r.id === frozen)?.scan;
      if (def) {
        area = def.area;
        days = def.days;
        universeId = def.universe;
        source = "";
        subset = def.symbols.length ? def.symbols : null;
      } else if (frozen) {
        changeUniverse(area === "us" ? "us" : "fr");
      }
      $("#main").innerHTML = ui();
      showTabs();
      $("#scan-area").onchange = (e) => {
        changeUniverse(e.target.value);
        reload();
      };
      $("#scan-refresh").onclick = () => {
        views.clear();
        reload();
      };
      document.querySelectorAll("[data-period-scan]").forEach(
        (b) =>
          (b.onclick = () => {
            if (frozen) {
              if (!confirm("Switch to a new scan? The saved tab will keep its lookback.")) return;
              changeUniverse(universeId || area);
            }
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
      if (universeId && !all.some((x) => x.spec.id === universeId))
        throw Error("The saved Universe is unavailable.");
      const result = frozen
        ? await api("scans", { action: "run", id: frozen })
        : {
            report: await api("rank", {
              kind: "longs",
              area,
              days,
              count: 5,
              interval: "1D",
              width: "full",
              symbols: subset || [],
              ...(universeId ? { universe: universeId } : {}),
            }),
          };
      if (id !== run) return;
      report = result.report;
      ai = result.result || null;
      updateList();
      if (queued) {
        const q = queued;
        queued = "";
        void ask(q);
      }
    } catch (e) {
      if (id !== run) return;
      $("#scan-summary").textContent = "Daily data unavailable";
      $(".scan-work").innerHTML =
        `<div class="scan-empty"><h2>Choose your Universe</h2><p>${esc(e.message)}</p>${btn("universes", "Open Universes", "", "primary")} ${btn("newList", "Use my own stocks", area, "ghost")}</div>`;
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
    universe: changeUniverse,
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
