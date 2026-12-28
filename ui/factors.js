"use strict";
// Financial screens use saved snapshots, independently of technical eligibility.
window.cwfFactors = (env) => {
  const { api, esc, fmt, short, opt, popup, safely, openStock, $ } = env;
  const labels = {
    fScore: "Piotroski F-score",
    MarketCapitalization: "Market cap",
    PERatio: "P/E",
    PriceBookMRQ: "Price / book",
    DividendYield: "Dividend yield %",
    ReturnOnEquityTTM: "ROE %",
    ReturnOnAssetsTTM: "ROA %",
    ProfitMargin: "Profit margin %",
    RevenueTTM: "Revenue TTM",
    OperatingMarginTTM: "Operating margin %",
    DilutedEpsTTM: "Diluted EPS",
    QuarterlyRevenueGrowthYOY: "Quarterly sales growth YoY %",
  };
  const patterns = {
    fScore: /\b(?:piotro[vw]?ski(?:[ ’'s-]+f[- ]?scores?)?|f[- ]?scores?)\b/i,
    MarketCapitalization: /\b(?:market )?cap(?:s|itali[sz]ation(?:s)?)?\b/i,
    DividendYield: /\bdividend yields?\b/i,
    PERatio: /\b(?:p\/?e(?: ratios?)?|price to earnings)\b/i,
    PriceBookMRQ: /\b(?:p\/?b|price to book)\b/i,
    ReturnOnEquityTTM: /\b(?:roe|return on equity)\b/i,
    ReturnOnAssetsTTM: /\b(?:roa|return on assets)\b/i,
    ProfitMargin: /\b(?:profit|net) margin\b/i,
    RevenueTTM: /\b(?:sales|revenue)(?: ttm)?\b/i,
    OperatingMarginTTM: /\boperating margin\b/i,
    DilutedEpsTTM: /\b(?:diluted )?eps\b/i,
    QuarterlyRevenueGrowthYOY: /\bquarterly (?:sales|revenue) growth\b/i,
  };
  const ops = { gt: ">", lt: "<", lte: "≤", gte: "≥", eq: "=" };
  const local = () => env.universeStore().items();
  const value = (k, n, row) =>
    k === "fScore"
      ? n + " / 9"
      : ["MarketCapitalization", "RevenueTTM"].includes(k)
        ? short(n) + " " + esc((k === "RevenueTTM" ? row.currency : row.quote) || "")
        : fmt(n);
  const proposed = (question) => {
    const text = question
      .toLowerCase()
      .replace(/[?,!]+|[.]$/g, " ")
      .replace(/\b(one|two|three|four|five|six|seven|eight|nine|ten)\b/g, (w) =>
        String("zero one two three four five six seven eight nine ten".split(" ").indexOf(w)),
      );
    const fields = Object.entries(patterns).filter(([, re]) => re.test(text));
    if (fields.length !== 1) return;
    const [[metric, re]] = fields;
    let rest = text.replace(re, " @ ");
    const filters = [];
    rest = rest.replace(
      /@\s*(?:is\s*)?(>=|<=|>|<|=|≥|≤|above|over|under|below|at least|at most|greater than|less than)\s*(\d+(?:\.\d+)?)\s*(%?)/,
      (_, op, raw, pc) => {
        if (pc && !labels[metric].endsWith("%")) return " unsupported ";
        filters.push({
          field: metric,
          value: Number(raw),
          op: [">=", "≥", "at least"].includes(op)
            ? "gte"
            : ["<=", "≤", "at most"].includes(op)
              ? "lte"
              : [">", "above", "over", "greater than"].includes(op)
                ? "gt"
                : op === "="
                  ? "eq"
                  : "lt",
        });
        return " ";
      },
    );
    const limits = rest.match(/\b\d+\b/g) || [];
    if (limits.length > 1) return;
    const limit = Number(limits[0] || 5);
    const unsupported = rest
      .replace(
        /\b(?:what|which|give|who|display|are|has|have|find|rank|by|on|in|a|an|the|of|top|bottom|list|highest|best|largest|biggest|smallest|lowest|worst|companies|stocks?|names|show|me|and|with|for|please|calculate|their|build|create|dashboard|view|scores?|estimated|based|from|local|saved|only|screen|according|to)\b/g,
        "",
      )
      .replace(/[\s@\d]/g, "");
    if (unsupported || limit < 1 || limit > 20) return;
    return { metric, descending: !/\b(?:bottom|lowest|smallest|worst)\b/.test(text), limit, filters };
  };
  const caption = (p) =>
    [
      `Top ${p.limit} · ${labels[p.metric]} ${p.descending ? "↓" : "↑"}`,
      ...p.filters.map((f) => labels[f.field] + " " + ops[f.op] + " " + f.value),
    ].join(" · ");
  async function propose(clean, item) {
    if (!item) throw Error("Name a saved Universe, for example US 1000 or FR 600.");
    if (!item.total || !item.fundamentals)
      throw Error(item.spec.name + " has no saved fundamentals. Review its update in Universes first.");
    const simple = proposed(clean);
    if (simple) return simple;
    const model = env.info().model;
    if (!model)
      throw Error(
        "I couldn’t verify every filter. Try “Top 5 by ROE in " +
          item.spec.name +
          "” or choose an Ollama model in Settings.",
      );
    return api("factor_plan", { model, question: clean });
  }
  function controls(b) {
    const p = b.factors || { metric: "fScore", descending: true, limit: 5, filters: [] };
    return `<label>Universe<select id="factor-universe">${local()
      .map(({ spec: s }) => opt(s.id, s.name + " · " + s.years + "Y", b.universe || b.area))
      .join("")}</select></label>
   <div class="formgrid"><label>Metric<select id="factor-field">${Object.entries(labels)
     .map(([v, n]) => opt(v, n, p.metric))
     .join(
       "",
     )}</select></label><label>Order<select id="factor-order">${opt("desc", "Highest first", p.descending ? "desc" : "asc")}${opt("asc", "Lowest first", p.descending ? "desc" : "asc")}</select></label></div>
   <label>Rows<input type="number" id="factor-count" value="${p.limit}" min="1" max="20"></label>
   ${p.filters.length ? `<small>${esc(caption(p))}</small><label class="check"><input type="checkbox" id="factor-drop">Clear extra filters</label>` : ""}
   <small>Saved accounts only. Piotroski requires all nine checks. The results show when each record was saved.</small>`;
  }
  function apply(b) {
    const s = local().find((x) => x.spec.id === $("#factor-universe").value)?.spec;
    if (!s) throw Error("Choose an existing Universe.");
    const limit = Number($("#factor-count").value);
    if (!Number.isInteger(limit) || limit < 1 || limit > 20) throw Error("Choose 1 to 20 results.");
    b.universe = s.id;
    b.area = s.area;
    b.symbols = [];
    b.factors = {
      metric: $("#factor-field").value,
      descending: $("#factor-order").value === "desc",
      limit,
      filters: $("#factor-drop")?.checked ? [] : b.factors?.filters || [],
    };
  }
  const cell = (n) => (Number.isFinite(n) ? fmt(n, Math.abs(n) > 1e4 ? 0 : 4) : "Missing");
  function explain(row) {
    const c = row.card;
    popup(
      row.symbol + " · Estimated Piotroski F-score",
      `<div class="factor-checks"><h3>${c.value == null ? "Incomplete · score withheld" : c.value + " / 9"}</h3>
      <p>Annual statements · ${c.periods.map((p) => (p ? esc(p.year) + " (filed " + esc(p.filed || "unknown") + ")" : "Missing year")).join(" · ")}</p>
      ${c.checks.map((t) => `<div><span>${esc(t.name)}<small>${cell(t.left)} ${esc(t.op)} ${cell(t.right)}</small></span><b class="${t.pass == null ? "warn" : t.pass ? "pos" : "muted"}">${t.pass == null ? "Unknown" : t.pass ? "Pass" : "Fail"}</b></div>`).join("")}
      <small>CWF uses net income and changes in shares outstanding as proxies. ROA and cash return use opening assets. Comparisons use the prior fiscal year. The calculations use saved statements, which may have been revised.</small></div>`,
    );
  }
  async function render(node, b) {
    const r = await api("universes", { action: "factors", id: b.universe, plan: b.factors });
    if (!node.isConnected) return;
    const current = new Date().toISOString().slice(0, 10);
    node.innerHTML = `<div class="factor-table"><b>${esc(caption(r.plan))}</b>
     <small>${r.usable} / ${r.members} members with all fields · ${r.matched} matches · ${r.universe.size} target listings</small>
     ${
       r.rows.length
         ? `<div class="factor-scroll"><table><thead><tr><th>Symbol</th><th class="factor-company">Company</th>${r.fields.includes("fScore") ? '<th class="score-grid">Nine checks</th>' : ""}${r.fields.map((k) => `<th>${esc(labels[k])}</th>`).join("")}<th>Saved (UTC)</th></tr></thead><tbody>
     ${r.rows
       .map(
         (
           row,
           i,
         ) => `<tr><td><button class="link" data-fact-stock="${i}">${esc(row.symbol)}</button></td><td class="factor-company">${esc(row.company || "—")}</td>${row.card?.checks ? `<td class="score-grid">${row.card.checks.map((t, j) => `<span class="${t.pass ? "met" : ""}" title="${esc(t.name)} · ${t.pass ? "Pass" : "Fail"}">${j + 1}</span>`).join("")}</td>` : ""}
       ${r.fields.map((k) => `<td>${k === "fScore" ? `<button class="link" data-score="${i}">${value(k, row.values[k], row)} ↗</button>` : value(k, row.values[k], row)}</td>`).join("")}
       <td class="${row.asof < current ? "warn" : ""}">${esc(row.asof)}</td></tr>`,
       )
       .join("")}</tbody></table></div>`
         : `<p>${r.usable ? "No records meet every condition." : "No complete records for this ranking. Check saved accounts and missing fields."}</p>`
     }
     ${r.fields.includes("fScore") ? "<small>Estimated F-score · Select a score to inspect all nine checks.</small>" : ""}
     ${r.missing.length ? `<small>Examples of incomplete records · ${r.missing.map((x, i) => `<button class="link" data-missing="${i}">${esc(x.symbol)}</button>`).join(" ")}</small>` : ""}
     ${r.fields.includes("DividendYield") ? "<small>Reported yields above 0% and below 15% only. Distributions are unverified.</small>" : ""}
     <small>Source · Local EODHD accounts. Missing values and nonpositive valuation multiples are excluded. Monetary amounts use reported currencies.</small></div>`;
    node
      .querySelectorAll("[data-score]")
      .forEach((n) => (n.onclick = () => explain(r.rows[n.dataset.score])));
    node
      .querySelectorAll("[data-missing]")
      .forEach((n) => (n.onclick = () => explain(r.missing[n.dataset.missing])));
    node
      .querySelectorAll("[data-fact-stock]")
      .forEach((n) => (n.onclick = () => safely(() => openStock(r.rows[n.dataset.factStock].symbol))));
  }
  return { labels, controls, apply, render, propose, caption, explain };
};
