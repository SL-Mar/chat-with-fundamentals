"use strict";
let expanded = null,
  deskVersion = 0,
  universeVersion = 0;
function releaseAnswer() {
  reset();
  feed.hidden = true;
  scrollbox.append(feed);
  if (expanded) {
    expanded.button.setAttribute("aria-expanded", "false");
    expanded.body.replaceChildren();
    expanded.body.hidden = true;
  }
  expanded = null;
}
function expandRow(row) {
  releaseAnswer();
  expanded = row;
  row.button.setAttribute("aria-expanded", "true");
  row.body.hidden = false;
}
function tileTrash(row) {
  const button = btn(
    "",
    async () => {
      if (pending) return;
      const ref = row.node.dataset.ref,
        item = row.item;
      const label = ref
        ? "Remove this tile from the desk? The original call stays in scoring."
        : "Delete this question and its saved artifact?";
      if ((ref || item) && !window.confirm(label)) return;
      setBusy(true);
      try {
        if (ref) {
          await post("/api/dialog", { op: "remove_tile", ref, area: activeDesk });
        } else if (item) {
          const result = await post("/api/dialog", {
            op: "delete_answer",
            id: item.id,
            at: item.at,
          });
          update(result.status);
        }
        if (expanded === row) releaseAnswer();
        row.node.remove();
        if (ref || !$("pile").children.length) await loadDesk(activeDesk);
      } catch (e) {
        errorNotice(e);
      } finally {
        setBusy(false);
      }
    },
    "trash-action tile-trash",
  );
  button.title = "Delete tile";
  button.setAttribute(
    "aria-label",
    "Delete tile · " + row.button.querySelector("strong").textContent,
  );
  button.append(el("i", "fa-trash"));
  row.node.insertBefore(button, row.body);
}
function pileRow(title, state, meta, cls = "") {
  const node = el("article", "hypothesis " + cls);
  const button = btn("", null, "artifact-open");
  const words = el("span", "claim");
  if (meta) words.append(el("small", "", meta));
  words.append(el("strong", "", title));
  const badge = el("span", "verdict", state);
  badge.dataset.status = state;
  button.append(words, badge);
  button.setAttribute("aria-expanded", "false");
  const body = el("div", "artifact-body");
  body.hidden = true;
  node.append(button, body);
  const row = { node, button, badge, body };
  tileTrash(row);
  button.onclick = () => {
    if (pending) return;
    if (expanded === row) {
      releaseAnswer();
      return;
    }
    expandRow(row);
    row.open?.();
    button.scrollIntoView({ block: "nearest" });
  };
  return row;
}
function attachFeed(row) {
  row.body.append(feed);
  feed.hidden = false;
}
function prepareAnswer(text, state) {
  if (!$("pile")) {
    selectPanel(activeDesk);
    const pile = el("div", "workspace");
    pile.id = "pile";
    panel.append(pile);
  }
  const row = pileRow(text, state, "Your research", "manual");
  $("pile").prepend(row.node);
  expandRow(row);
  attachFeed(row);
  scrollbox.scrollTop = 0;
  row.open = () => {
    attachFeed(row);
    if (row.item) insertMessage(row.item);
    else if (row.content) feed.append(...row.content);
  };
  return row;
}
function finishAnswer(item, label) {
  if (!expanded || !expanded.node.classList.contains("manual")) return;
  expanded.badge.textContent = label || item?.body?.artifact?.kind || "Report";
  expanded.badge.dataset.status = "Ready";
  expanded.item = item;
  if (item) expanded.node.dataset.id = String(item.id);
  else expanded.content = Array.from(feed.children);
}
function addSaved(item, first = false) {
  if (!$("pile")) return;
  const existing = $("pile").querySelector('[data-id="' + item.id + '"]');
  if (existing) existing.remove();
  const row = pileRow(
    item.question,
    item.body?.artifact?.kind || item.kind || "Report",
    "Your research · " + item.at.slice(0, 10),
    "manual",
  );
  row.node.dataset.id = String(item.id);
  row.item = item;
  row.open = async () => {
    attachFeed(row);
    setBusy(true, "Reading the saved artifact…");
    try {
      const r = item.body
        ? item
        : (await post("/api/dialog", { op: "saved", id: item.id })).message;
      if (expanded === row) insertMessage(r);
    } catch (e) {
      errorNotice(e);
    } finally {
      setBusy(false);
    }
  };
  if (first) $("pile").prepend(row.node);
  else $("pile").append(row.node);
  return row;
}
function showSaved(item) {
  const row = addSaved(item, true);
  if (!row) return;
  expandRow(row);
  attachFeed(row);
  insertMessage(item);
  scrollbox.scrollTop = 0;
}
function drawNetwork(parent, nodes) {
  if (!nodes?.length) return;
  const inspect = el("details", "network");
  const summary = el("summary", "", "Inspect evidence");
  const graph = el("div", "flow-map");
  const ns = "http://www.w3.org/2000/svg";
  const edges = document.createElementNS(ns, "svg");
  edges.setAttribute("aria-hidden", "true");
  graph.append(edges);
  const output = el("div", "desk-console");
  output.setAttribute("aria-live", "polite");
  inspect.append(summary, graph, output);
  parent.append(inspect);
  const byId = new Map(),
    layers = [];
  for (const n of nodes) {
    const parents = n.parents.map((id) => byId.get(id)).filter(Boolean);
    const layer = parents.length ? Math.max(...parents.map((p) => p.layer)) + 1 : 0;
    if (!layers[layer]) layers[layer] = [];
    const b = btn(n.name, () => select(n), "agent");
    const entry = { layer, parents, b, n };
    byId.set(n.id, entry);
    layers[layer].push(entry);
  }
  for (const layer of layers) {
    const col = el("div", "flow-column");
    graph.append(col);
    for (const e of layer) col.append(e.b);
  }
  function select(node) {
    for (const { n, b } of byId.values()) b.setAttribute("aria-pressed", String(n === node));
    output.replaceChildren(el("strong", "", node.name), el("span", "", node.line));
    if (node.detail?.length) output.append(el("small", "muted", node.detail.join(" · ")));
    draw();
  }
  function draw() {
    if (!inspect.open) return;
    edges.replaceChildren();
    const rect = graph.getBoundingClientRect();
    for (const { b, parents } of byId.values()) {
      const end = b.getBoundingClientRect();
      for (const p of parents) {
        const start = p.b.getBoundingClientRect();
        const path = document.createElementNS(ns, "path");
        const x = start.right - rect.left,
          y = start.top + start.height / 2 - rect.top;
        const to = end.left - rect.left,
          z = end.top + end.height / 2 - rect.top,
          mid = (x + to) / 2;
        path.setAttribute(
          "d",
          "M" + x + "," + y + " C" + mid + "," + y + " " + mid + "," + z + " " + to + "," + z,
        );
        path.setAttribute(
          "stroke",
          b.ariaPressed === "true" || p.b.ariaPressed === "true" ? "#51dbac" : "#3e5b70",
        );
        path.setAttribute("fill", "none");
        edges.append(path);
      }
    }
  }
  inspect.ontoggle = draw;
  new ResizeObserver(draw).observe(graph);
  select(nodes.at(-1));
}
function shippingFigure(parent, readings) {
  if (!readings?.length) return;
  const table = el("div", "shipping-facts");
  for (const r of readings) {
    const line = el("div", "reading");
    const title = el("span", "", r.label);
    title.append(el("small", "", r.source + " · " + r.end));
    line.append(title);
    if (r.trace?.length && r.trace.every(valid)) line.append(spark(r.trace));
    const values = el("b", "", fmt(r.value, Number.isInteger(r.value) ? 0 : 2) + " " + r.unit);
    values.append(
      el(
        "small",
        sign(r.change),
        (r.change > 0 ? "+" : "") + fmt(r.change, Number.isInteger(r.change) ? 0 : 2),
      ),
    );
    line.append(values);
    table.append(line);
  }
  parent.append(table);
}
function renderShippingReport(turn, a) {
  turn.append(el("h2", "", a.lead));
  shippingFigure(turn, a.shipping.readings);
  if (a.shipping.test) turn.append(el("p", "muted", a.shipping.test.protocol));
  if (a.answer == null && a.sources) turn.append(el("p", "sources", a.sources));
}
function evidenceLine(p, label, value) {
  if (!value) return;
  const row = el("div", "finding-line");
  row.append(el("span", "", label), el("p", "", value));
  p.append(row);
}
async function recheckRisk(card) {
  if (pending) return;
  if (!statusInfo.hasKey) return ask("connect");
  const symbols = card.picks.map((p) => p.symbol);
  if (
    !confirm(
      "Check market, benchmark and stock headlines plus earnings for " +
        symbols.join(", ") +
        "? This sends " +
        (3 + symbols.length) +
        " EODHD requests. Earnings quota is counted per ticker. The published call stays on record.",
    )
  )
    return;
  setBusy(true, "Checking headlines and earnings…");
  try {
    const r = await request({ op: "risk", ref: card.ref, symbols, confirmed: true });
    await loadDesk(card.area);
    showSaved(r.message);
  } catch (e) {
    errorNotice(e);
  } finally {
    setBusy(false);
  }
}
function showHypothesis(row, card) {
  const body = row.body;
  if (card.warning) body.append(el("p", "warn", card.warning));
  if (card.test) {
    const test = card.test;
    shippingFigure(
      body,
      test.rows.map((r) => ({
        ...r,
        trace: card.readings?.find((v) => v.label === r.label && v.end === r.end)?.trace,
      })),
    );
    evidenceLine(body, "Test", test.protocol);
    evidenceLine(body, "Result", test.result);
    if (test.observed) shippingFigure(body, test.observed);
  } else if (card.area === "shipping") {
    evidenceLine(body, "Observation", card.view);
    evidenceLine(body, "Next check", card.action);
  } else {
    const strip = el("div", "candidates");
    for (const pick of card.picks) {
      const name = pick.symbol;
      const tile = btn("", () => ask(name + " chart"), "candidate");
      tile.append(
        el("b", "", name),
        el("span", "", fmt(pick.price) + " " + (card.area === "fr" ? "EUR" : "USD")),
      );
      if (pick.recent?.length) tile.append(spark(pick.recent));
      if (valid(pick.momentum))
        tile.append(el("small", sign(pick.momentum), "21d " + pct(pick.momentum)));
      if (valid(pick.openingMove))
        tile.append(el("small", sign(pick.openingMove), "Open " + pct(pick.openingMove)));
      if (pick.quote) tile.append(el("small", "muted", fmt(pick.quote.spread, 1) + " bps"));
      if (pick.outcomes?.[2])
        tile.append(
          el(
            "small",
            sign(pick.outcomes[2].change),
            "5th close " + pct(pick.outcomes[2].change, 2),
          ),
        );
      if (card.sample && !statusInfo.examples?.includes(name)) tile.disabled = true;
      strip.append(tile);
    }
    body.append(strip);
    evidenceLine(body, "Momentum", card.view);
    evidenceLine(body, card.side === "short" ? "Upside risk" : "Bear risk", card.catalysts);
    if (valid(card.exposure) && card.picks.length) {
      const floor = Math.min(...card.picks.map((p) => p.liquidity?.turnover || 0)) / 1e6;
      evidenceLine(
        body,
        "Liquidity",
        "≥ " +
          fmt(floor, 1) +
          "M " +
          (card.area === "fr" ? "EUR" : "USD") +
          " median daily value · " +
          fmt(card.exposure, 0) +
          " USD paper exposure",
      );
    }
    if (card.broker) evidenceLine(body, "Broker", card.broker);
    if (card.currentVeto || card.outcome) {
      evidenceLine(body, "Original", card.status + " · " + card.action);
    } else {
      const other = card.action.replace(card.catalysts, "").replace(/^ · | · $/g, "");
      if (other) evidenceLine(body, card.status === "GO" ? "Review" : "Blocked", other);
    }
    evidenceLine(body, "Test", card.protocol);
    if (card.result) evidenceLine(body, "Result", card.result);
  }
  const actions = decisionsBar(body, card, false);
  if (!card.sample && card.area !== "shipping" && card.picks.length > 0 && card.latest) {
    actions.append(
      btn(statusInfo.hasKey ? "Check events" : "Connect EODHD", () => recheckRisk(card), "chip"),
    );
  }
  const assessment = el("details", "desk-insight assessment");
  assessment.append(el("summary", "", "Assessment and sources"));
  ratingPanel(assessment, card);
  body.append(assessment);
  drawNetwork(body, card.network);
  putActions();
}
function addHypothesis(card, first) {
  const label =
    card.area === "shipping"
      ? "Shipping"
      : card.sample
        ? "Practice"
        : card.published
          ? "Daily call"
          : "Market brief";
  const stamp = card.sessionDay
    ? card.sessionDay +
      (card.quoteAt ? " · Cboe " + card.quoteAt.slice(11, 16) + " UTC" : " · Close " + card.asof)
    : card.asof;
  const row = pileRow(
    card.headline || card.view,
    card.currentVeto ? "NO-GO" : card.outcome || card.status || "Pending",
    label + " · " + stamp,
  );
  row.node.dataset.ref = card.ref;
  const meta = row.button.querySelector(".claim small");
  meta.dataset.stamp = meta.textContent;
  if (card.side) row.node.dataset.side = card.side;
  row.open = () => showHypothesis(row, card);
  $("pile").append(row.node);
  if (first) {
    expandRow(row);
    row.open();
  }
}
let displayed = null;
function watchButton(label, action) {
  const button = btn(label === "remove" ? "" : "+", action, "watch-action");
  if (label === "remove") button.append(el("i", "fa-trash"));
  return button;
}
async function loadSidebar(action = null, symbol = null) {
  const area = activeDesk,
    run = ++universeVersion;
  $("market-sidebar").hidden = area === "shipping";
  if (area === "shipping") return;
  try {
    const data = await post("/api/dialog", {
      op: action ? "watch" : "sidebar",
      area,
      action,
      symbol,
    });
    if (area !== activeDesk || run !== universeVersion) return;
    const coverage = $("coverage");
    coverage.replaceChildren();
    for (const entry of data.summary) {
      const line = el("div", "coverage-line");
      const date = el("span", entry.ok ? "ok" : "missing", entry.value);
      line.append(el("b", "", entry.label), date, el("small", "muted", entry.detail));
      coverage.append(line);
    }
    const list = $("watchlist");
    list.replaceChildren();
    for (const row of data.watch) {
      const tile = el("div", "watch-row");
      const open = btn("", () => ask(row.symbol + " chart"), "watch-name");
      open.append(el("b", "", row.symbol), el("span", "", valid(row.price) ? fmt(row.price) : "—"));
      open.title = [row.name, row.date].filter(Boolean).join(" · ");
      open.disabled = !row.price;
      const remove = watchButton("remove", () => loadSidebar("remove", row.symbol));
      remove.setAttribute("aria-label", "Remove " + row.symbol + " from watchlist");
      tile.append(open, remove);
      list.append(tile);
    }
    if (!data.watch.length) list.append(el("small", "muted", "Use + to add a ticker."));
    if (action === "add") closeSearch();
  } catch (e) {
    if (run === universeVersion) $("watchlist").textContent = e.message;
  }
}
let lookupVersion = 0,
  searchTimer;
function closeSearch() {
  lookupVersion++;
  $("ticker-picker").hidden = true;
  $("watch-add").setAttribute("aria-expanded", "false");
  $("search").value = "";
  $("listings").replaceChildren();
}
async function findTicker() {
  const area = activeDesk,
    run = ++lookupVersion,
    search = $("search").value.trim();
  const list = $("listings");
  list.replaceChildren();
  if (!search || area === "shipping") return;
  try {
    const data = await post("/api/dialog", { op: "universe", area, search });
    if (run !== lookupVersion || area !== activeDesk) return;
    for (const row of data.rows.slice(0, 8)) {
      const line = btn("", () => loadSidebar("add", row.symbol), "ticker-option");
      line.append(el("b", "", row.symbol), el("small", "muted", row.name), el("span", "", "+"));
      line.setAttribute("aria-label", "Add " + row.symbol);
      list.append(line);
    }
    if (!data.rows.length) list.append(el("small", "muted", "No matching ticker"));
  } catch (e) {
    if (run === lookupVersion) list.textContent = e.message;
  }
}
$("watch-add").onclick = () => {
  if (!$("ticker-picker").hidden) {
    closeSearch();
    return;
  }
  $("ticker-picker").hidden = false;
  $("watch-add").setAttribute("aria-expanded", "true");
  $("search").focus();
};
$("search").oninput = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(findTicker, 140);
};
$("search").onkeydown = (e) => {
  if (e.key === "Escape") closeSearch();
  if (e.key === "Enter") $("listings").querySelector("button")?.click();
};
function deskStamp(data) {
  return JSON.stringify(
    data.cards
      .slice(0, 2)
      .map((x) => [
        x.ref,
        x.published,
        x.status,
        x.outcome,
        x.currentVeto,
        x.checked,
        x.test?.state,
        x.action,
        x.quoteAt,
      ]),
  );
}
async function loadDesk(area, packet = null) {
  bridge.selected(area, false);
  if (!deskTitles[area]) return;
  clearTimeout(searchTimer);
  closeSearch();
  universeVersion++;
  $("coverage").replaceChildren();
  $("watchlist").replaceChildren();
  $("market-sidebar").hidden = area === "shipping";
  const version = ++deskVersion;
  selectPanel(area);
  const pile = el("div", "workspace");
  pile.id = "pile";
  panel.append(pile);
  const progress = el("p", "muted", "Opening the desk…");
  pile.append(progress);
  try {
    const data = packet || (await post("/api/dialog", { op: "stack", area }));
    if (version !== deskVersion) return;
    displayed = deskStamp(data);
    update(data.status);
    putActions(data.states);
    selectMode(false);
    progress.remove();
    const first = data.cards[0];
    if (first?.paper) {
      const p = first.paper;
      const fund = el("div", "fund");
      fund.append(
        el("small", "", "Paper fund"),
        el("b", "", fmt(p.usd, 0) + " USD"),
        el("span", sign(p.performance), pct(p.performance, 2)),
      );
      fund.title =
        "Start · USD 100,000" +
        (p.day ? " on " + p.day : "") +
        " · " +
        first.capital +
        (valid(p.gap) ? " · " + fmt(p.gap, 2) + " pp vs " + p.proxy : "");
      $("fund-value").replaceChildren(fund);
    } else $("fund-value").replaceChildren();
    if (area !== "shipping") {
      const tools = el("div", "trend-entry");
      tools.append(
        btn("Trend review", () => openTrends(), "chip"),
        el("small", "", "Daily charts · 2 to 5 sessions"),
      );
      pile.append(tools);
    }
    data.cards.forEach((card, i) => addHypothesis(card, i === 0));
    putActions();
    if (!first)
      pile.append(el("p", "muted blank", "No observation yet. Ask the desk a question below."));
    for (const item of data.manual) addSaved(item);
    if (data.score.total) {
      const s = data.score;
      pile.append(
        el(
          "small",
          "muted",
          s.total +
            " automatic insights · " +
            s.follow +
            " followed · " +
            s.discard +
            " discarded" +
            (s.tested ? " · " + s.validated + "/" + s.tested + " GO baskets positive" : ""),
        ),
      );
    }
    loadSidebar();
  } catch (e) {
    progress.textContent = e.message;
    throw e;
  }
}
async function refreshDigest() {
  if (host.hidden || !loaded || pending || document.hidden || !$("pile") || scope.querySelector("dialog[open]"))
    return;
  const area = activeDesk,
    version = deskVersion;
  try {
    const data = await post("/api/dialog", { op: "stack", area });
    if (area === activeDesk && version === deskVersion && $("ticker-picker").hidden) loadSidebar();
    if (version !== deskVersion || pending || !$("pile") || deskStamp(data) === displayed) return;
    if (
      expanded?.node.classList.contains("manual") ||
      $("question").value ||
      panel.querySelector("details[open]")
    ) {
      if (!$("new-observation")) {
        const notice = btn("New desk observation", () => loadDesk(area), "chip");
        notice.id = "new-observation";
        $("pile").prepend(notice);
      }
    } else await loadDesk(area, data);
  } catch {}
}

setInterval(refreshDigest, 60000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refreshDigest();
});
