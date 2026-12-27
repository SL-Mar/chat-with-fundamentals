"use strict";
const panel = $("panel");
let panelId = 0,
  activeDesk = "us";
function selectPanel(id) {
  panelId++;
  activeDesk = id;
  for (const b of $("areas").children)
    b.setAttribute("aria-pressed", String(id === b.dataset.page));
  releaseAnswer();
  panel.replaceChildren();
  scrollbox.scrollTop = 0;
  if (innerWidth < 800) rail(false);
  return panelId;
}
function intro(root, kicker, title, caption) {
  root.append(el("small", "overline", kicker), el("h1", "", title));
  if (caption) root.append(el("p", "muted", caption));
}
function actions(root, items) {
  const line = el("div", "chips");
  for (const [name, fn] of items) line.append(btn(name, fn, "chip"));
  root.append(line);
  return line;
}
function equityPanel(root, data, area) {
  const market = area === "fr" ? ".PA" : ".US";
  data.rows = data.rows.filter((q) => q.symbol.endsWith(market));
  if (data.regions)
    data.regions = data.regions.filter((r) => r.name === (area === "fr" ? "Paris" : "US"));
  intro(
    root,
    statusInfo.demo ? "Synthetic market" : "Daily close · local database",
    deskTitles[area] + " · stocks",
    fmt(data.rows.length, 0) +
      " listings · Select a ticker to open its chart or start a full review.",
  );
  actions(root, [
    [
      "Swing screen",
      () =>
        draftQuestion(
          area === "fr"
            ? "Find three Paris longs for five days"
            : "Find three US longs for five days",
          true,
        ),
    ],
    ["Market pulse", () => ask("pulse")],
    ["Journal", () => ask("book")],
    ["Paper search", () => draftQuestion("OpenAlex intraday momentum")],
    ["Risk limits", () => ask("risk limits")],
  ]);
  if (!statusInfo.demo) {
    const ops = el("details", "method");
    ops.append(el("summary", "", "Update daily prices"));
    ops.append(
      el(
        "p",
        "muted",
        "Enter up to 12 tickers with .US or .PA. Each symbol uses one EODHD daily request. Existing financials keep their original dates.",
      ),
    );
    if (statusInfo.hasKey) {
      const form = el("form", "feedback"),
        field = el("input"),
        note = el("small", "muted"),
        submit = el("button", "primary", "Fetch prices");
      field.placeholder = "AAPL.US, MC.PA";
      field.required = true;
      field.setAttribute("aria-label", "Daily update symbols");
      form.append(field, submit);
      ops.append(form, note);
      form.onsubmit = async (e) => {
        e.preventDefault();
        if (pending) return;
        setBusy(true);
        submit.disabled = true;
        const symbols = Array.from(
          new Set(field.value.toUpperCase().split(/[ ,]+/).filter(Boolean)),
        );
        note.textContent = "Requesting " + symbols.length + " daily series…";
        try {
          const r = await post("/api/dialog", { op: "daily_prices", symbols, confirmed: true });
          const fresh = await post("/api/dialog", { op: "equities" });
          root.replaceChildren();
          equityPanel(root, fresh, area);
          root.prepend(
            el(
              "p",
              r.missing.length ? "warn" : "up",
              r.updated.length +
                " updated" +
                (r.missing.length ? " · Unavailable " + r.missing.join(", ") : ""),
            ),
          );
        } catch (e) {
          note.textContent = e.message;
        } finally {
          submit.disabled = false;
          setBusy(false);
        }
      };
    } else actions(ops, [["Connect EODHD", () => ask("connect")]]);
    root.append(ops);
  }
  breadth(root, data);
  const researchList = block(root, "Stock research");
  const search = el("input");
  search.type = "search";
  search.placeholder = "Ticker, company or sector";
  search.setAttribute("aria-label", "Search equities");
  const target = el("div");
  const list = el("div", "filterbar");
  let start = 0,
    limit = 20;
  list.append(search);
  function show() {
    const term = search.value.toLowerCase().trim();
    const rows = data.rows.filter(
      (q) =>
        q.symbol.endsWith(market) &&
        [q.symbol, q.name, q.sector].join(" ").toLowerCase().includes(term),
    );
    target.replaceChildren();
    if (!rows.length) {
      target.append(
        el(
          "p",
          "muted",
          data.rows.length
            ? "No matching equities."
            : "No daily prices yet. Open Update daily prices or import a local JSON series.",
        ),
      );
      return;
    }
    table(
      target,
      ["Symbol", "Close", "Day", "21 days", "Setup", "Date", "Analysis"],
      rows
        .slice(start, start + limit)
        .map((q) => [
          btn(q.symbol, () => ask(q.symbol + " chart"), "inline"),
          fmt(q.price) + " " + q.ccy,
          el("span", sign(q.change), pct(q.change)),
          el("span", sign(q.month), pct(q.month)),
          q.trend,
          el(
            "small",
            ["Demo", "Current"].includes(q.status) ? "muted" : "warn",
            q.date + " · " + q.status,
          ),
          btn(
            "Outcomes",
            () => draftQuestion("Research " + q.symbol + " for 5 sessions", true),
            "inline",
          ),
        ]),
    );
    const bar = el("div", "pager");
    const back = btn("Previous", () => {
      start = Math.max(0, start - limit);
      show();
    });
    back.disabled = start === 0;
    const next = btn("Next", () => {
      start += limit;
      show();
    });
    next.disabled = start + limit >= rows.length;
    bar.append(
      back,
      el(
        "small",
        "muted",
        start + 1 + " to " + Math.min(start + limit, rows.length) + " of " + rows.length,
      ),
      next,
    );
    target.append(bar);
    const details = el("details", "method");
    details.append(
      el("summary", "", "Monthly signals"),
      el(
        "p",
        "muted",
        "Uses the last 13 monthly closes before the newest month in each series. Momentum skips the latest completed month. Reversal is the negative of that month’s return. Volatility is the standard deviation of 12 monthly returns. Missing months stay blank.",
      ),
    );
    const output = el("div");
    details.append(output);
    details.ontoggle = async () => {
      if (!details.open || output.childElementCount) return;
      const symbols = rows.slice(start, start + limit).map((q) => q.symbol);
      output.textContent = "Calculating from stored prices…";
      try {
        const { factors } = await post("/api/dialog", { op: "factors", symbols });
        output.replaceChildren();
        table(
          output,
          ["Symbol", "Momentum", "Reversal", "Volatility", "Last close"],
          symbols.map((s) => {
            const v = factors[s];
            return [
              btn(s, () => ask(s + " chart"), "inline"),
              pct(v?.momentum),
              pct(v?.reversal),
              v ? fmt(v.volatility, 1) + "%" : "—",
              v ? v.through + (v.adjusted ? " · adjusted" : " · raw") : "Insufficient history",
            ];
          }),
        );
      } catch (e) {
        output.textContent = e.message;
      }
    };
    target.append(details);
  }
  search.oninput = () => {
    start = 0;
    show();
  };
  researchList.append(list, target);
  show();
  const totals = data.book?.totals;
  if (totals) {
    const b = block(root, "Manual trade journal");
    stats(b, [
      ["Reserved", "€" + fmt(totals.capital)],
      ["Risk at stops", "€" + fmt(totals.risk)],
      ["Realized", "€" + fmt(totals.realized)],
    ]);
    actions(b, [["Open journal", () => ask("book")]]);
  }
}
function feedback(root, ref) {
  const form = el("form", "feedback");
  const input = el("input");
  input.placeholder = "Add your observation…";
  input.maxLength = 1200;
  input.required = true;
  input.setAttribute("aria-label", "Your comment on " + ref);
  const save = el("button", "primary", "Save");
  const out = el("small", "muted");
  form.append(input, save);
  form.onsubmit = async (e) => {
    e.preventDefault();
    save.disabled = true;
    try {
      await post("/api/dialog", { op: "comment", ref, comment: input.value });
      input.value = "";
      out.textContent = "Saved with this observation.";
    } catch (err) {
      out.textContent = err.message;
    } finally {
      save.disabled = false;
    }
  };
  root.append(form, out);
}
function openingPanel(root, data) {
  const a = data.report;
  intro(
    root,
    "Paris · 09:00 to 09:30",
    "Opening review",
    a
      ? (a.demo ? "Invented prices · " : "Recorded review · ") +
          a.day +
          " · " +
          a.total +
          " stocks checked · rules only"
      : "Data must cover the entire first half-hour in Paris.",
  );
  if (data.warning) root.append(el("p", "warn", data.warning));
  if (!a) {
    const b = block(
      root,
      "Waiting for opening data",
      "A daily close cannot establish opening momentum. Stale or incomplete data blocks the screen.",
    );
    actions(b, [
      ["Daily swing research", () => draftQuestion("Find three Paris longs for five days", true)],
      ["FR stocks", () => openArea("equities", null, "fr")],
    ]);
    return;
  }
  if (data.prior)
    root.append(
      el("p", "observation", "Your note on " + data.prior[0].slice(6) + " · " + data.prior[1]),
    );
  const pane = block(root, "", "", "conversation");
  pane.append(
    el(
      "strong",
      "",
      a.accepted.length + " for review · " + (a.rows.length - a.accepted.length) + " passed over",
    ),
  );
  drawNetwork(
    pane,
    a.steps.map(([name, line], i) => ({
      id: String(i),
      name,
      line,
      parents: i ? [String(i - 1)] : [],
    })),
  );
  const grid = el("div", "open-grid");
  root.append(grid);
  for (const q of a.rows) {
    const tile = block(grid, "", "", "open-stock");
    const line = el("div", "dialogtop");
    line.append(
      el("strong", "", q.symbol),
      el("span", q.decision === "Review" ? "up" : "warn", q.decision),
    );
    const chart = spark(q.prices);
    chart.setAttribute("aria-label", "Paris open and six five-minute closes");
    tile.append(line, chart);
    stats(tile, [
      ["Reference", "€" + fmt(q.price)],
      ["Move", pct(q.move, 2), sign(q.move)],
      ["Volume", fmt(q.ratio, 2) + "×"],
      ["Volatility", fmt(q.volatility, 2) + "%"],
    ]);
    tile.append(
      el(
        "small",
        "muted",
        "Earnings growth " + pct(q.growth) + " · spread " + fmt(q.spread, 0) + " bps",
      ),
    );
    if (q.checks.length || q.limits.length)
      tile.append(el("p", "warn", q.checks.concat(q.limits).join(" · ")));
    if (!a.demo)
      actions(tile, [
        ["Research", () => draftQuestion("Research " + q.symbol + " for 5 sessions", true)],
      ]);
  }
  const rule = el("details", "method");
  rule.append(
    el("summary", "", "Method and limitations"),
    el(
      "p",
      "muted",
      "Rank up to five positive moves above the benchmark by excess return times relative volume, capped at 3×. Require at least 1.25× normal opening volume. Volatility uses the square root of the sum of squared log returns. Risk flags include spreads above 20 bps, stock volatility above 2%, market volatility above 1.5%, an index drop of 1% or more, missing evidence, negative Earnings growth or earnings within a week. Research only. No broker connection.",
    ),
  );
  root.append(rule);
  if (a.rows.length) feedback(root, data.ref);
  actions(root, [["See outcomes", () => openArea("outcomes", null, "fr")]]);
}
function resultsPanel(root, data) {
  intro(
    root,
    "Journal · observed prices",
    "Review",
    "Compare the quoted price and its date with the first, third and fifth available closes after publication. Earlier daily quotes can be stale. Raw price changes exclude costs, corporate actions and execution effects.",
  );
  if (!data.rows.length) {
    const b = block(
      root,
      "No recorded candidates yet",
      "A Computer brief or Paris review starts the comparison.",
    );
    actions(b, [["Start a review", () => draftQuestion("Find three longs for five days", true)]]);
    return;
  }
  const groups = new Map();
  for (const r of data.rows) {
    if (!groups.has(r.verdict)) groups.set(r.verdict, []);
    groups.get(r.verdict).push(r);
  }
  const score = block(
    root,
    "First close by decision",
    "Latest 100 briefs and 100 openings. Each observation counts separately. Pending prices are excluded.",
  );
  table(
    score,
    ["Decision", "Scored", "Positive", "Mean return"],
    Array.from(groups, ([label, rows]) => {
      const changes = rows.map((r) => r.marks[0]?.change).filter(valid);
      const n = changes.length;
      return [
        label,
        n + " / " + rows.length,
        n ? fmt((100 * changes.filter((v) => v > 0).length) / n, 0) + "%" : "—",
        n ? pct(changes.reduce((a, b) => a + b, 0) / n, 2) : "—",
      ];
    }),
  );
  const records = new Map();
  for (const r of data.rows) {
    if (!records.has(r.ref)) records.set(r.ref, []);
    records.get(r.ref).push(r);
  }
  for (const [id, rows] of records) {
    const first = rows[0];
    const b = block(
      root,
      (id.startsWith("paris") ? "Paris opening" : "Computer & swing screen") +
        " · " +
        first.at.slice(0, 16).replace("T", " "),
      id + " · " + (id.startsWith("paris") ? "Paris time" : "UTC"),
    );
    b.classList.add("review-result");
    table(
      b,
      ["Ticker", "Reference", "Close 1", "Close 3", "Close 5", "View"],
      rows.map((r) => [
        r.symbol,
        (() => {
          const p = el("span", "", fmt(r.price));
          p.append(el("small", "mark-date", r.asof));
          return p;
        })(),
        ...r.marks.map((m) => {
          const x = el("span", m ? sign(m.change) : "muted", m ? pct(m.change, 2) : "Pending");
          if (m) {
            const mark = el("small", "mark", m.day);
            mark.append(el("span", "close-price", fmt(m.close)));
            x.append(mark);
          }
          return x;
        }),
        r.verdict,
      ]),
    );
    for (const [ref, t, comment] of data.notes)
      if (ref === id) b.append(el("p", "observation", t.slice(0, 10) + " · " + comment));
    if (id.startsWith("brief-"))
      actions(b, [["Reopen brief", () => ask("show " + id.substring(6))]]);
    else actions(b, [["View opening", () => openArea("opening", id.slice(6), "fr")]]);
    feedback(b, id);
  }
}
async function openArea(key, day, area = key) {
  if (pending || !loaded) return;
  if (deskTitles[key]) return loadDesk(key);
  const id = selectPanel(area);
  const root = el("section", "workspace");
  panel.append(root);
  panel.scrollTop = 0;
  root.append(el("p", "muted", "Reading the private archive…"));
  try {
    const data = await post("/api/dialog", { op: key, day });
    if (id !== panelId) return;
    root.replaceChildren();
    root.append(btn("‹ " + deskTitles[area] + " board", () => openArea(area), "chip"));
    if (key === "outcomes")
      data.rows = data.rows.filter((x) => x.symbol.endsWith(area === "fr" ? ".PA" : ".US"));
    ({
      equities: equityPanel,
      opening: openingPanel,
      outcomes: resultsPanel,
    })[key](root, data, area);
  } catch (e) {
    root.replaceChildren(el("p", "warn", e.message));
  }
}
for (const b of $("areas").children) b.onclick = () => openArea(b.dataset.page);
