"use strict";
// Chat turns a market question into a reviewed tool call. All executable
// arguments are re-created and checked by Rust before a credit can be spent.
window.cwfMarket = (env, makeView) => {
  const { $, api, popup, esc, modal, btn, opt, safely, openStock } = env;
  const plain = (q) =>
    q
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/\bu\.s\.?/g, "us");
  const words =
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(
      " ",
    );
  function simple(q) {
    const text = plain(q)
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
    const tokens = text.split(" ");
    const fr = /\b(fr|france|french|paris|francais(?:es?|s)?)\b/.test(text);
    const us = /\b(usa?|american|united states|americain(?:es?|s)?)\b/.test(text);
    if (
      fr === us ||
      !/\b(biggest|largest|highest|smallest|lowest|top|bottom|grandes?|grosses?|petites?|leading)\b/.test(
        text,
      )
    )
      return null;
    const safe =
      "give get find show list tell what which are is of me please can you the who in by with on to for traded listed from exchange stocks stock shares equities companies company names firms firm biggest largest highest smallest lowest top bottom leading market capitalisation capitalisations capitalization capitalizations cap caps large small largest fr france french paris euronext us usa american united states les la le des de en et quelles sont donne moi plus grandes grande grosse grosses petites petite capitalisations francaise francaises francais americaines americains";
    const counts = tokens.filter((w) => /^\d+$/.test(w) || words.includes(w));
    if (counts.length > 1 || tokens.some((w) => !counts.includes(w) && !safe.split(" ").includes(w)))
      return null;
    const k = counts.length ? (/^\d+$/.test(counts[0]) ? Number(counts[0]) : words.indexOf(counts[0])) : 5;
    if (!/\b(biggest|largest|smallest|grandes?|grosses?|petites?|caps?|capitali[sz]ations?)\b/.test(text))
      return null;
    return {
      tool: "screen",
      subject: fr ? "PA" : "US",
      metric: "market_capitalization",
      direction: /\b(smallest|bottom|lowest|petites?)\b/.test(text) ? "asc" : "desc",
      limit: k,
    };
  }
  function wanted(q, company) {
    const t = plain(q);
    if (/^(?:ask (?:for )?(?:eodhd|data)|eodhd|market data)\b/.test(t)) return true;
    if (
      /\b(view|dashboard|blocks?|attach|instead|add a|chart|backtest|simulate|simulation|momentum|watchlist|alert|swing|support|resistance|s\/r)\b/.test(
        t,
      )
    )
      return false;
    if (
      /\b(biggest|largest|highest|lowest|smallest|market ?caps?|market capitali[sz]ations?|large caps?|top gainers|top losers|most traded|grosses?|capitalisations?|gdp|inflation|unemployment|population|ex.dividend|splits?|earnings (?:calendar|date)|ticker for|ticker of|next earnings)\b/.test(
        t,
      )
    )
      return true;
    if (company) return false;
    return (
      /\b(dividends?|yielding|price of|closing price|last close|share price|daily prices|headlines for|earnings for|earnings of|dividend yield|fundamentals for|financials for)\b/.test(
        t,
      ) || /\bnews (?:for|about|on)\b/.test(t)
    );
  }
  let planning = null;
  const click = (id, fn) => {
    const b = $(id);
    if (b) b.onclick = () => safely(fn);
  };
  const review = (p) =>
    `<details><summary>Inspect the request · ${esc(p.name)}</summary><pre>${esc(JSON.stringify(p.args, null, 2))}</pre></details>`;
  function criteria(plan, scope, unit = "") {
    const filters = (plan.query.filters || []).map(({ field, op, value }) => {
      if (field === "sector" || field === "industry") return value;
      const number = Number(value);
      const formatted =
        field === "dividend_yield"
          ? number.toLocaleString("en-US", { style: "percent", maximumFractionDigits: 6 })
          : number.toLocaleString("en-US", { maximumFractionDigits: 8 });
      return `${field.replaceAll("_", " ")} ${op} ${formatted}`;
    });
    const details = [...filters, scope, unit === "%" ? "" : unit].filter(Boolean).join(" · ");
    return `<strong class="market-criteria">${esc(details)}</strong>`;
  }
  function show(plan, m, q, target) {
    const tickers = m.rows.map((r) => r.ticker).filter(Boolean);
    const save = m.rows.length > 0;
    const rank = plan.query.tool === "screen";
    const unit = m.unit || "";
    const singleSector = rank && plan.query.filters?.some((filter) => filter.field === "sector");
    const display = (v, i) => {
      if (v === null || v === "") return "N/A";
      if (typeof v !== "number") return esc(v);
      const exact = v.toLocaleString("en-US", { maximumFractionDigits: 10 });
      if (rank && i === 1) {
        if (unit === "%") {
          const value = v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
          return `<strong title="${esc(exact)}%">${esc(value)}%</strong>`;
        }
        const value =
          Math.abs(v) >= 1e6 ? env.short(v) : v.toLocaleString("en-US", { maximumFractionDigits: 4 });
        return `<strong title="${esc(exact)}">${esc(value)}</strong>`;
      }
      return esc(exact);
    };
    const rows = m.rows
      .map(
        (r, j) =>
          `<tr>${rank ? `<td>${j + 1}</td>` : ""}${tickers.length ? `<td><button class="market-symbol link" data-market-symbol="${esc(r.ticker)}">${esc(r.ticker)}</button></td>` : ""}${r.cells.map((v, i) => `<td>${display(v, i)}${rank && i === 0 && r.cells[2] ? `<small class="market-sector">${esc(r.cells[2])}</small>` : ""}</td>`).join("")}</tr>`,
      )
      .join("");
    popup(
      m.title,
      `<div class="market-answer">
    ${criteria(plan, m.scope, unit)}
    <div class="market-scroll${rank ? " market-ranks" : ""}${singleSector ? " market-one-sector" : ""}"><table><thead><tr>${rank ? "<th>#</th>" : ""}${tickers.length ? "<th>Symbol</th>" : ""}${m.columns.map((s, i) => `<th>${esc(s)}${i === 1 && rank ? (plan.query.direction === "desc" ? " ↓" : " ↑") : ""}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
    <small>EODHD MCP · Retrieved ${esc(m.retrieved)}<br>${esc(m.note)}</small>
    ${review(plan)}
    <div class="actions">${env.info().model ? '<button type="button" id="market-explain">Explain locally</button>' : ""}${save ? '<button type="button" class="primary" id="market-save">' + (target ? "Update View" : "Freeze as View") + "</button>" : ""}${btn("close", "Done")}</div>
    ${save ? "<small>Keeps a local snapshot and the exact query. Each new lookup needs approval.</small>" : ""}
    </div>`,
    );
    click("#market-explain", async () => {
      const b = $("#market-explain");
      if (b.disabled) return;
      const model = env.info().model;
      b.disabled = true;
      b.textContent = "Reading results…";
      const facts = {
        question: rank ? "Explain this ordering and its limits." : q.slice(0, 350),
        title: rank
          ? `${m.columns[1]} · ${plan.query.direction === "desc" ? "highest first" : "lowest first"}`
          : m.title,
        scope: m.scope,
        columns: m.columns,
        unit: rank ? "" : unit,
        rows: [],
      };
      for (const entry of m.rows) {
        const row = rank ? { ticker: entry.ticker, company: entry.cells[0], sector: entry.cells[2] } : entry;
        if (new TextEncoder().encode(JSON.stringify({ ...facts, rows: [...facts.rows, row] })).length > 5100)
          break;
        facts.rows.push(row);
      }
      let result;
      try {
        result = await api("appraise", { kind: "market", model, facts: JSON.stringify(facts) });
      } catch (e) {
        if (!b.isConnected || !modal.open) return;
        b.disabled = false;
        b.textContent = "Explain locally";
        throw e;
      }
      if (!b.isConnected || !modal.open) return;
      const comment = document.createElement("p");
      comment.textContent = model + " · " + result.comment;
      b.closest(".actions").before(comment);
      b.remove();
    });
    modal.querySelectorAll("[data-market-symbol]").forEach(
      (b) =>
        (b.onclick = () =>
          safely(async () => {
            modal.close();
            await openStock(b.dataset.marketSymbol);
          })),
    );
    click("#market-save", async () => {
      modal.close();
      const summary = [
        m.title + " · " + m.retrieved,
        m.columns.join(" · "),
        ...m.rows.map((r) => [r.ticker, ...r.cells].filter((v) => v != null).join(" · ")),
        m.note,
      ].join("\n");
      await makeView(m.title, tickers, { text: q, query: plan.query }, summary, target);
    });
  }
  async function reviewPlan(p, q, source, target) {
    if (p.clarify !== undefined) {
      popup(
        "One detail needed",
        `<p>${esc(p.clarify || "Specify one ticker or market and one measure.")}</p>`,
      );
      return;
    }
    popup(
      p.title,
      `<div class="market-answer">
    <div class="market-question">${esc(q)}</div>
    ${criteria(p, p.scope)}
    <small>${esc(source)} · EODHD MCP · ${p.units} estimated API credit${p.units === 1 ? "" : "s"}<br>Only the parameters below go to EODHD. Coverage depends on your plan.</small>
    ${review(p)}
    <div class="actions">${btn("close", "Cancel")}<button class="primary" type="button" id="market-run">Look up · ${p.units} credit${p.units === 1 ? "" : "s"}</button></div></div>`,
    );
    const run = $("#market-run");
    click("#market-run", async () => {
      if (run.disabled) return;
      run.disabled = true;
      run.textContent = "Checking EODHD…";
      try {
        const result = await api("market_read", { query: p.query, units: p.units, confirmed: true });
        if (run.isConnected && modal.open) show(p, result, q, target);
      } catch (e) {
        if (!run.isConnected || !modal.open) return;
        run.textContent = "Request ended";
        throw e;
      }
    });
  }
  async function hosted(input, providers, q) {
    const selected = providers.coders[0];
    const { preview } = await api("market_plan", {
      ...input,
      model: selected,
      hosted: true,
      confirmed: false,
    });
    popup(
      "Plan a market lookup",
      `<div class="market-answer">
    <label>OpenRouter model<select id="market-model">${providers.coders.map((m) => opt(m, m, selected)).join("")}</select></label>
    <p>One paid model request. The model receives the following input and tool instructions. You review the EODHD lookup separately.</p>
    <pre>${esc(JSON.stringify(preview, null, 2))}</pre>
    <div class="actions">${btn("close", "Cancel")}<button class="primary" id="plan-market">Plan · 1 request</button></div></div>`,
    );
    const b = $("#plan-market");
    click("#plan-market", async () => {
      if (b.disabled) return;
      b.disabled = true;
      b.textContent = "Planning…";
      const model = $("#market-model").value;
      const p = await api("market_plan", { ...input, hosted: true, confirmed: true, model });
      if (b.isConnected && modal.open) await reviewPlan(p, q, model);
    });
  }
  async function ask(q, focus = "", explicit = false, company = false) {
    const providers = env.setup.state();
    if (!providers.canConfigure || (!explicit && !wanted(q, company))) return false;
    if (planning && !planning.signal.aborted) return true;
    if (!q) {
      popup(
        "Ask market data",
        "<p>Type your question in Chat. Try “Show the five largest French companies by market cap” or “What was the last dividend for MC.PA?”</p>",
      );
      return true;
    }
    if (!providers.eodhd) {
      env.setup.open("eodhd");
      return true;
    }
    const draft = simple(q);
    const { area, model } = env.info();
    const input = { question: q, area, focus };
    if (!draft && providers.openrouter && (explicit || !model)) {
      await hosted(input, providers, q);
      return true;
    }
    if (!draft && !model) {
      popup(
        "Choose a question planner",
        `<p>For custom data questions, select a local Ollama model in Settings or connect OpenRouter. Simple market-cap rankings work without a model.</p>${btn("settings", "Settings")}`,
      );
      return true;
    }
    const controller = new AbortController();
    const ticket = crypto.getRandomValues(new Uint32Array(1))[0];
    const { signal } = controller;
    planning = controller;
    popup(
      "Market data",
      `<p id="market-planning" role="status">Preparing a lookup…</p>
      ${draft ? "" : '<small id="market-cancel-hint">Close to cancel. Your question stays in Chat.</small>'}`,
    );
    const marker = $("#market-planning");
    const cancel = () => {
      if (!modal.open) controller.abort();
    };
    modal.addEventListener("close", cancel);
    let timer;
    const valid = () => !signal.aborted && marker.isConnected && modal.open;
    async function progress() {
      if (!valid()) return;
      try {
        const s = await api("model_status", { ticket }, signal);
        if (!s || !valid()) return;
        if (s.ahead > 0) {
          marker.textContent =
            s.ahead === 1
              ? `Queued · Your question is next after ${s.active}.`
              : `Queued · ${s.ahead} tasks ahead. Finishing ${s.active}.`;
        } else {
          marker.textContent = `Preparing your lookup with ${model}…`;
        }
      } catch {
        // A missing progress update must never resubmit or fail the lookup.
      } finally {
        if (valid()) timer = setTimeout(progress, 900);
      }
    }
    if (!draft) timer = setTimeout(progress, 350);
    try {
      const p = await api("market_plan", draft ? { query: draft } : { ...input, model, ticket }, signal);
      if (valid()) await reviewPlan(p, q, draft ? "Direct lookup" : model);
    } catch (e) {
      if (valid()) {
        $("#market-cancel-hint")?.remove();
        marker.textContent = "No market data requested.";
        if (!draft && providers.openrouter) {
          marker.insertAdjacentHTML(
            "afterend",
            '<button id="market-fallback">Review an OpenRouter request</button>',
          );
          click("#market-fallback", () => hosted(input, providers, q));
        }
        throw e;
      }
    } finally {
      clearTimeout(timer);
      modal.removeEventListener("close", cancel);
      controller.abort();
      if (planning === controller) planning = null;
    }
    return true;
  }
  return {
    ask,
    async rerun(view) {
      const { query, text } = view.question;
      const p = await api("market_plan", { query });
      return reviewPlan(p, text, "Saved query · No model", view);
    },
  };
};
