"use strict";
// This tab shares CWF's loopback session and archives with the classic workspace.
let session = location.hash.slice(1);
if (session) history.replaceState(null, "", "/station");
try {
  if (session) sessionStorage.setItem("cwf.session", session);
  else session = sessionStorage.getItem("cwf.session") || "";
} catch {}
async function api(name, body = {}) {
  const response = await fetch("/api/" + name, {
    method: "POST",
    headers: { "X-CWF-Session": session, "Content-Type": "application/json" },
    body: JSON.stringify(body),
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "Request interrupted.");
  return result;
}
const universe = (action, params = {}) => api("universes", { action, ...params });
const terminal = (action, opts = {}) => api("terminal", { action, ...opts });
const esc = safeText;
const stat = (key, value) => `<div class="statline"><span>${esc(key)}</span><b>${esc(value)}</b></div>`;
const head = (title, value) => `<div class="head"><h2>${esc(title)}</h2><small>${esc(value)}</small></div>`;
const empty = (title, text, action, label) =>
  `<div class="empty"><b>${esc(title)}</b><p>${esc(text)}</p>${action ? btn(action, esc(label), "stroke") : ""}</div>`;
const dayClock = (t) =>
  t
    ? new Date(t * 1000).toLocaleString("en-GB", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "UTC",
      })
    : "N/A";
const change = (val, base) => (Number.isFinite(val) && base > 0 ? 100 * (val / base - 1) : null);
const sign = (x) => (!Number.isFinite(x) || x === 0 ? "sub" : color(x));
const tickFormat = (n, fx = false) => (fx ? fmt(n, 5) : priceText(n));
let dialogEpoch = 0,
  errorTimer;
function notify(msg) {
  const target = $("#dialog[open] .flow");
  if (target) {
    target.querySelector(".problem")?.remove();
    const paragraph = document.createElement("p");
    paragraph.className = "problem note amber";
    paragraph.setAttribute("role", "alert");
    paragraph.textContent = msg;
    target.prepend(paragraph);
    paragraph.scrollIntoView({ block: "nearest" });
    return;
  }
  const bar = $("#error");
  bar.hidden = false;
  bar.textContent = msg;
  clearTimeout(errorTimer);
  errorTimer = setTimeout(() => (bar.hidden = true), 7200);
}
const guard = async (fn) => {
  try {
    await fn();
  } catch (e) {
    notify(e.message);
  }
};
const valid = (t) =>
  typeof t === "string" &&
  /^(?:[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*\.(?:US|PA)|[A-Z]{6}\.FOREX)$/.test(t) &&
  t.split(".")[0].length <= 12;
const defaults = {
  watch: ["AAPL.US", "MSFT.US", "NVDA.US", "SPY.US", "AIR.PA", "MC.PA", "TTE.PA", "EURUSD.FOREX"],
  selected: "AAPL.US",
  frame: "1D",
  feed: "archive",
  labels: true,
  events: true,
  port: 7497,
};
let prefs = { ...defaults },
  shown = [],
  active,
  interval = "1D",
  archiveFrame = "1D",
  ibFrame = "1m",
  filter = "All",
  expanded = false,
  tab = "Fundamentals",
  onDashboard = false,
  showTone = true;
let runtime = {},
  models = [],
  model = "",
  automatic = true,
  checkLlm;
let quotePlan,
  saveChain = Promise.resolve(),
  revision = 0;
const symbols = new Map();
const replay = () => interval.endsWith("m");
const instrument = (ticker) => {
  if (!symbols.has(ticker)) {
    const [sym, mkt] = ticker.split("."),
      fx = mkt === "FOREX";
    symbols.set(ticker, {
      ticker,
      sym: fx ? sym.slice(0, 3) + "/" + sym.slice(3) : sym,
      mkt,
      fx,
      unit: fx ? sym.slice(3) : mkt === "PA" ? "EUR" : "USD",
      area: mkt === "PA" ? "fr" : "us",
      daily: [],
      hourly: [],
      news: [],
      events: [],
      record: {},
      loading: !fx,
    });
  }
  return symbols.get(ticker);
};
function saveStation() {
  const settings = { ...prefs, watch: shown.map((x) => x.ticker), selected: active.ticker };
  saveChain = saveChain
    .then(() => api("station_settings", { action: "save", settings }))
    .catch((e) => notify(e.message));
  return saveChain;
}
function series(o, frame) {
  if (frame === "1D") return o.daily;
  if (frame === "1W") return StationMath.aggregate(o.daily, "week");
  if (frame === "1H") return o.hourly;
  if (!connected() || o.fx || feed.watch?.selected !== o.ticker || !feed.watch?.trades || feed.tape?.error)
    return [];
  return StationMath.tradeBars(feed.tape?.bars || [], parseInt(frame), o.area === "fr");
}
async function loadStock(o) {
  if (o.fx) return;
  if (o.pending) return o.pending;
  o.loading = true;
  o.pending = (async () => {
    const [bars, records] = await Promise.allSettled([
      universe("stationBars", { id: o.area, symbol: o.ticker }),
      api("records", { symbols: [o.ticker] }),
    ]);
    o.record = records.value?.[o.ticker] || {};
    const snap = o.record.profile;
    o.name = snap?.name || o.record.company?.name || "";
    o.sector = snap?.sector || o.record.company?.sector || "";
    o.news = (o.record.news || []).filter((n) => n.title && n.date).slice(0, 12);
    const filings = [...(snap?.quarterly || []), ...(snap?.yearly || [])].filter((x) => x.filed);
    const events = [...o.news, ...(bars.value?.history || [])].filter((n) => n.title && n.date);
    o.events = [
      ...new Map(
        events.map((n) => [
          n.date + n.title,
          { day: n.date.slice(0, 10), kind: "N", title: n.title, link: n.link },
        ]),
      ).values(),
      ...filings.map((p) => ({ day: p.filed, kind: "E", title: "Filed accounts · period ending " + p.date })),
    ];
    o.info = bars.value || {};
    o.problem = bars.reason?.message;
    o.hourProblem = "";
    try {
      const daily = StationMath.normalise(o.info.daily || [], [], o.area === "fr").daily;
      o.daily = daily;
      try {
        const rows = StationMath.normalise([], o.info.hourly || [], o.area === "fr");
        o.hourly = StationMath.attachVwap(rows.hourly, daily, o.area === "fr").hourly;
      } catch (e) {
        o.hourly = [];
        o.hourProblem = e.message;
      }
    } catch (e) {
      o.daily = [];
      o.hourly = [];
      o.problem = e.message;
    }
    o.loading = false;
    if (o === active) {
      draw();
      void stockTone(o);
    } else drawList();
  })().finally(() => {
    o.pending = null;
    o.loading = false;
  });
  return o.pending;
}
async function loadWatch() {
  const list = [...new Set([active, ...shown])];
  for (let i = 0; i < list.length; i += 3) await Promise.all(list.slice(i, i + 3).map(loadStock));
}
function selectFrame(frame) {
  if (!["1D", "1H", "1W", "1m", "5m", "15m"].includes(frame)) return;
  if (frame.endsWith("m")) ibFrame = frame;
  else archiveFrame = frame;
  interval = frame;
  chartEnd = 0;
  draw();
}
function choose(ticker, frame) {
  if (!valid(ticker)) return;
  active = instrument(ticker);
  revision++;
  chartEnd = 0;
  if (frame) archiveFrame = frame;
  interval = active.fx ? ibFrame : frame || (replay() ? ibFrame : archiveFrame);
  $("#dialog").close();
  $("#answer").textContent = "Ask about " + active.sym + " or compare a saved setup.";
  if (!active.fx && active.loading) void loadStock(active);
  else void stockTone(active);
  display(false);
  saveStation();
  void syncWatch();
}
function display(dashboard) {
  onDashboard = dashboard;
  $("#dash").hidden = !dashboard;
  $("main").hidden = dashboard;
  $("#nav").innerHTML = [
    ["home", "Dashboard"],
    ["station", "Station"],
    ["scan", "Scanner"],
    ["study", "Research"],
    ["lab", "Paper lab"],
    ["layers", "TWS"],
  ]
    .map(([n, name]) =>
      btn(name, icon(n) + name, (dashboard ? name === "Dashboard" : name === "Station") ? "on" : ""),
    )
    .join("");
  window.scrollTo(0, 0);
  draw();
}
function drawSources() {
  $("#sourcebar").hidden = onDashboard;
  $("#dashUpdate").hidden = !onDashboard;
  document.querySelectorAll(".switch button").forEach((el) => {
    const ib = el.dataset.go === "feed:ib";
    el.setAttribute("aria-pressed", String(ib === replay()));
    el.classList.toggle("warn", ib && mode() !== "Live");
  });
  const label = connected() ? feed.port : feed.phase === "connecting" ? "Connecting" : "Offline";
  $("#conn").innerHTML =
    `<i class="dot ${connected() ? "up" : "amber"}"></i><span>TWS · ${esc(label)}</span>${icon("chev", 14)}`;
  const hourly = interval === "1H",
    o = active,
    last = (hourly ? o.hourly : o.daily).at(-1)?.t;
  const current = hourly ? o.info?.hourlyCurrent : o.info?.dailyCurrent;
  const status = $("#feedStatus");
  const time = quote(o).updated;
  status.textContent = replay()
    ? "IBKR · " + mode() + (time ? " · " + dateFmt(time / 1000) + " UTC" : "")
    : o.loading
      ? "Reading prices…"
      : last
        ? "Saved · " + last + (current ? "" : " · Stale")
        : "No saved prices";
  status.className = (replay() ? mode() === "Live" : current) ? "up" : "amber";
  status.title =
    (replay() ? issue(o) : o.problem || o.hourProblem || "Expected through " + (o.info?.through || "N/A")) ||
    status.textContent;
  $("#archiveStatus").innerHTML = (quotePlan?.markets || [])
    .map(
      (m) =>
        `<div><b>${m.market.toUpperCase()} ${m.members}</b><small>1D ${m.coverage.D.complete} · 1H ${m.coverage.H.complete} <b class="${m.complete ? "up" : "amber"}">${m.complete ? "✓" : "Gaps"}</b></small></div>`,
    )
    .join("");
}
function drawList() {
  const host = $("#watches");
  if (host.querySelector(".drag")) return;
  const listed = shown.filter((o) => filter === "All" || o.mkt === (filter === "Paris" ? "PA" : filter));
  const rows = listed
    .map((o) => {
      const q = quote(o),
        b = o.daily.at(-1),
        v = replay() ? (q.last ?? (q.bid && q.ask ? (q.bid + q.ask) / 2 : null)) : b?.c;
      const delta = change(v, replay() ? q.close : o.daily.at(-2)?.c);
      const stamp = replay()
        ? [q.mode || "No quote", q.updated && dayClock(q.updated / 1000) + " UTC", q.error]
            .filter(Boolean)
            .join(" · ")
        : b?.day || "No history";
      const secondary =
        replay() && q.mode !== "Live"
          ? esc(q.mode || (q.error ? "Unavailable" : "Idle"))
          : Number.isFinite(delta)
            ? pct(delta)
            : "N/A";
      const graph = replay()
        ? "<span></span>"
        : miniLine(
            o.daily.slice(-32).map((x) => x.c),
            delta,
          );
      return editableRow(
        btn(
          "pick:" + o.ticker,
          `<span><strong>${esc(o.sym)}</strong><small>${o.mkt} · ${o.unit}</small></span>${graph}<span><span class="num">${tickFormat(v, o.fx)}</span><small class="${replay() && q.mode !== "Live" ? "amber" : sign(delta)}">${secondary}</small></span>`,
          "stock watchgrid " + (active === o ? "selected" : ""),
          esc(o.ticker + " · " + stamp),
        ),
        o.ticker,
        active === o,
      );
    })
    .join("");
  const focus = host.querySelector(":focus")?.dataset.go;
  host.innerHTML = `<div class="head"><h2>Watchlist <small> · ${listed.length}</small></h2>${btn("manage", icon("plus"), "ic stroke", "Edit watchlist")}</div><div class="filters">${tabs("fl:", ["All", "US", "Paris"], filter)}<small>${replay() ? "IBKR · L1" : "EODHD · 1D"}</small></div><div class="watchgrid labelrow"><span>Symbol</span><span></span><span>Last / Day</span></div>${rows || empty("No shares here", "Use + to add a ticker.")}<div class="watchfoot"><small>${shown.length} of 16 lines</small>${btn("Scanner", "Open scanner ↗")}</div>`;
  if (focus) host.querySelector('[data-go="' + focus + '"]')?.focus({ preventScroll: true });
}
const watchAction = watchEditing(
  $("#watches"),
  () => shown.map((x) => x.ticker),
  (order) => {
    shown = order.map(instrument);
    if (shown.length && !shown.includes(active)) choose(shown[0].ticker);
    else {
      saveStation();
      void syncWatch();
      drawList();
    }
  },
);
function manage() {
  dialog(
    "Watchlist",
    `<p>Use a US or Paris ticker or a spot currency pair.</p><form id="watchAdd"><input id="ticker" autocomplete="off" maxlength="16" required placeholder="AAPL.US · AIR.PA · EURUSD.FOREX"><button type="submit" class="primary">Add</button></form>
 <p class="note">Drag the handle to reorder. Use the menu on a row to remove it. You can also use Alt and the arrow keys.</p>${!shown.includes(active) ? btn("addCurrent", "Add " + esc(active.ticker), "stroke") : ""}`,
  );
  $("#watchAdd").onsubmit = (e) => {
    e.preventDefault();
    addTicker($("#ticker").value);
  };
  $("#ticker").focus();
}
function addTicker(input) {
  let t = input.toUpperCase().trim();
  if (!t.includes(".")) t += ".US";
  if (!valid(t)) return notify("Choose a ticker such as AAPL.US, AIR.PA or EURUSD.FOREX.");
  const o = instrument(t);
  if (!shown.includes(o)) {
    if (shown.length >= 16) return notify("Remove a ticker before adding another.");
    shown.push(o);
  }
  filter = "All";
  choose(t);
}

// Connect only from a user action. A healthy socket does not establish a quote entitlement.
let feed = { phase: "offline" },
  depth = false,
  trades = true,
  polling = false,
  command = 0,
  pinned = false;
const connected = () => feed.phase === "connected";
const quote = (o) => (connected() ? feed.quotes?.[o.ticker] || {} : {});
const mode = () =>
  feed.phase === "connecting"
    ? "Connecting"
    : !connected()
      ? "Offline"
      : quote(active).mode || (quote(active).error ? "Unavailable" : "Awaiting price");
const issue = (o) =>
  quote(o).error ||
  feed.error ||
  (!connected()
    ? "Sign in directly in TWS or Gateway. Then connect the local read-only feed."
    : "Check permissions and trading hours. Historical prices remain available in EODHD.");
function subscription() {
  return {
    selected: active.ticker,
    symbols: [...new Set([active, ...shown])].slice(0, 16).map((o) => o.ticker),
    depth: !active.fx && depth,
    trades: !active.fx && trades,
  };
}
async function brokerRequest(action, args = {}) {
  if (!runtime.terminal) return notify("This session has broker access disabled.");
  const id = ++command;
  try {
    const result = await terminal(action, args);
    if (id !== command) return;
    feed = result;
    if (feed.watch) {
      depth = feed.watch.depth;
      trades = feed.watch.trades;
    }
    if (action === "connect" || action === "disconnect") $("#dialog").close();
    if (action === "connect") selectFrame(ibFrame);
    if (action === "disconnect" && !active.fx) selectFrame(archiveFrame);
    draw();
  } catch (e) {
    if (id === command) {
      feed = { phase: "offline", error: e.message };
      draw();
      notify(e.message);
    }
  }
}
async function syncWatch() {
  if (connected() || feed.phase === "connecting") await brokerRequest("watch", { watch: subscription() });
}
async function poll() {
  if (!runtime.terminal || polling || document.hidden || feed.phase === "offline") return;
  polling = true;
  const id = command;
  try {
    const next = await terminal("status");
    if (id !== command) return;
    feed = next;
    if (replay() && !onDashboard) {
      drawPrice();
      drawBook();
      drawChart();
      drawList();
    }
    drawSources();
  } catch (e) {
    if (id === command) {
      feed = { phase: "offline", error: "Lost contact with the desktop session." };
      draw();
    }
  } finally {
    polling = false;
  }
}
function connectDialog() {
  const ports = [7497, 7496, 4002, 4001];
  if (feed.custom && !ports.includes(feed.custom)) ports.push(feed.custom);
  const socket = feed.port || prefs.port;
  const busy = connected() || feed.phase === "connecting";
  dialog(
    "IBKR feed",
    `<p class="note">Sign in and complete authentication inside TWS or IB Gateway. Enable the read-only local socket. CWF requests market data only.</p>
 ${stat("Socket", feed.phase)}${stat(active.ticker, mode())}
 ${feed.error || quote(active).error ? `<p class="amber">${esc(issue(active))}</p>` : ""}
 <label>Local socket<select id="port" ${busy ? "disabled" : ""}>${ports.map((p) => `<option value="${p}" ${socket === p ? "selected" : ""}>${[7497, 7496].includes(p) ? "TWS" : [4002, 4001].includes(p) ? "Gateway" : "Custom"} · ${p}</option>`).join("")}</select></label>
 <label>API client ID<input type="number" min="1" max="32767" id="client" value="${feed.client || 3171}" ${busy ? "disabled" : ""}></label>
 <small>Loopback only · Up to 16 lines including the selected ticker. Depth and individual trades require separate permissions. No snapshots or orders.</small>
 <div class="actions">${btn("TWS", "TWS window", "stroke")}${runtime.terminal ? btn(busy ? "disconnect" : "connect", busy ? "Disconnect" : "Connect", "primary") : "Market data disabled"}</div>`,
  );
}
async function twsView() {
  dialog("TWS workspace", "<p>Checking for local Trader Workstation windows…</p>");
  const id = dialogEpoch;
  const layout = await api("tws_layout", { action: "list" }).catch(() => null);
  if (!still(id)) return;
  pinned = !!layout?.pinned;
  const choices = layout?.choices
    .map((w, i) =>
      btn("dock:" + w.id, `TWS ${i + 1} · ${w.width} × ${w.height} · Place beside CWF`, "stroke"),
    )
    .join("");
  dialog(
    "TWS workspace",
    `<p>Keep a native TWS window beside this station. Sign in, review permissions and manage orders inside TWS.</p>
 ${
   pinned
     ? btn("release", "Restore both windows", "primary")
     : choices
       ? `<p class="note">Choose the window by its current size. CWF takes the left side of this monitor. Restore the original layout here before leaving.</p><div class="pinChoices">${choices}</div>`
       : '<p class="note">No supported TWS window found. Open TWS on a Linux X11 desktop with Wnck, or tile the two windows using your desktop controls.</p>'
 }
 <small>Window positioning only. CWF does not capture TWS contents or logins.</small>${btn("settings", "IBKR feed settings", "stroke")}`,
  );
}
async function tile(windowId) {
  const layout = await api(
    "tws_layout",
    windowId ? { action: "pin", window: +windowId } : { action: "restore" },
  );
  pinned = layout.pinned;
  $("#dialog").close();
  notify(pinned ? "TWS placed beside CWF. Use TWS to restore." : "Original window layout requested.");
}
function drawBook() {
  const d = $("#depth"),
    s = $("#sales"),
    o = active;
  if (!replay()) {
    const a = o.daily,
      b = a.at(-1),
      i = StationMath.indicators(a);
    d.innerHTML =
      head("Daily levels", b?.day || "EODHD") +
      `<div class="arcRows">${[20, 50, 200].map((n) => stat("SMA " + n, fmt(i[n].at(-1)))).join("")}${stat("Session VWAP", fmt(b?.vwap))}${stat("20-day high", fmt(a.length >= 20 ? Math.max(...a.slice(-20).map((x) => x.h)) : null))}${stat("20-day low", fmt(a.length >= 20 ? Math.min(...a.slice(-20).map((x) => x.l)) : null))}<p>VWAP uses complete hourly sessions. Switch to IB Live for market depth and individual trades.</p></div>`;
    s.innerHTML =
      head("Recent sessions", o.unit) +
      `<div class="arcRows"><div class="fresh"><small>Date</small><small>Close</small><small>Change</small></div>${a
        .slice(-8)
        .reverse()
        .map((x, j) => {
          const pctDay = change(x.c, a.at(-j - 2)?.c);
          return `<div class="fresh"><em>${x.day}</em><b>${fmt(x.c)}</b><span class="${sign(pctDay)}">${pct(pctDay)}</span></div>`;
        })
        .join("")}</div>`;
    return;
  }
  const current = connected() && feed.watch?.selected === o.ticker,
    book = current ? feed.book : null,
    tape = current ? feed.tape : null;
  const heading = (title, code, on) =>
    `<div class="head"><h2>${title}</h2>${current && !o.fx ? btn(code, on ? "Turn off" : "Enable", "stroke") : ""}</div>`;
  d.innerHTML = heading("Market depth", "depth", depth);
  s.innerHTML = heading("Time & sales", "trades", trades);
  if (!current || o.fx) {
    const info = o.fx ? "Spot FX supports bid and ask quotes only." : issue(o);
    d.innerHTML += empty("Book unavailable", info, "settings", "Connection");
    s.innerHTML += empty("No current prints", info);
    return;
  }
  const bids = book?.bids || [],
    asks = book?.asks || [];
  if (!depth || book?.error || !(bids.length || asks.length))
    d.innerHTML += empty(
      depth ? "Waiting for depth" : "Depth off",
      book?.error || quote(o).error || "SMART depth requires exchange permissions.",
    );
  else {
    const total = (xs) => xs.reduce((a, b) => a + b.size, 0),
      buy = total(bids),
      sum = buy + total(asks);
    d.innerHTML += `<div class="bookgrid"><div class="between labelrow"><span>Size</span><span>Bid</span></div><div class="between labelrow"><span>Ask</span><span>Size</span></div>${Array.from({ length: 5 }, (_, i) => `<div class="depthrow num"><span>${fmt(bids[i]?.size, 0)}</span><span class="up">${fmt(bids[i]?.price)}</span></div><div class="depthrow ask num"><span class="down">${fmt(asks[i]?.price)}</span><span>${fmt(asks[i]?.size, 0)}</span></div>`).join("")}</div><div class="imb">${stat("Bid share of depth", sum ? fmt((100 * buy) / sum, 1) + "%" : "N/A")}</div>`;
  }
  const prints = tape?.trades || [];
  if (!trades || tape?.error || !prints.length)
    s.innerHTML += empty(
      trades ? "Waiting for trades" : "Trade stream off",
      tape?.error || quote(o).error || "Session prints only. IBKR can pace repeated subscriptions.",
    );
  else
    s.innerHTML +=
      '<div class="trade labelrow"><span>UTC</span><span>Price</span><span>Size</span><span>Venue</span></div>' +
      prints
        .slice(0, 12)
        .map(
          (t) =>
            `<div class="trade num"><span>${dateFmt(t.time)}</span><span>${fmt(t.price)}</span><span>${fmt(t.size, 0)}</span><span>${esc(t.venue)}</span></div>`,
        )
        .join("");
}
function drawPrice() {
  const o = active,
    a = series(o, interval),
    b = a.at(-1),
    q = quote(o);
  const live = replay(),
    mid = q.ask && q.bid ? (q.ask + q.bid) / 2 : null,
    value = live ? (q.last ?? mid) : b?.c;
  const previous = live ? q.close : a.at(-2)?.c,
    delta = change(value, previous);
  const quoteCells = live
    ? [
        ["Bid", tickFormat(q.bid, o.fx)],
        ["Ask", tickFormat(q.ask, o.fx)],
        ["Spread", tickFormat(q.bid && q.ask ? q.ask - q.bid : null, o.fx)],
        ["Bid size", fmt(q.bid_size, 0)],
        ["Ask size", fmt(q.ask_size, 0)],
        ["Last", tickFormat(q.last, o.fx)],
      ]
    : [
        ["Open", priceText(b?.open)],
        ["High", priceText(b?.h)],
        ["Low", priceText(b?.l)],
        ["Close", priceText(b?.c)],
        ["Volume", fmt(b?.v, 0)],
        ["VWAP", priceText(b?.vwap)],
      ];
  const label = [
    o.mkt === "PA" ? "Paris · SBF" : o.fx ? "IDEALPRO" : "US · SMART",
    o.unit,
    o.sector,
    live ? mode() : b?.t,
    live && !q.last && mid ? "Midpoint" : null,
  ]
    .filter(Boolean)
    .join(" · ");
  $("#instrument").innerHTML =
    `<div class="identity"><div class="logo">${o.sym[0]}</div><div><h1>${esc(o.sym)} <span class="subtle">${esc(o.name)}</span></h1><div class="market">${esc(label)}</div></div><div class="end"><div class="last">${tickFormat(value, o.fx)}</div><span class="move ${sign(delta)}">${pct(delta)}</span></div></div><div class="quotebar">${quoteCells.map(([k, v]) => `<div><span>${k}</span><strong>${v}</strong></div>`).join("")}</div>`;
}
function drawChart() {
  if (onDashboard || !active) return;
  const o = active,
    area = $("#chartArea"),
    a = series(o, interval),
    live = replay();
  $("#tools").innerHTML =
    tabs("time:", live ? ["1m", "5m", "15m"] : ["1H", "1D", "1W"], interval) +
    `<div class="end"><span class="sub ${live ? "up" : "blue"}">${live ? "IBKR · Session trades" : "EODHD · Saved"}</span>${btn("expand", icon("expand", 15), "ic", expanded ? "Restore workspace" : "Expand chart")}</div>`;
  if (!a.length) {
    area.parentElement.querySelector(".overlaybar")?.remove();
    let message = live
      ? o.fx
        ? "Spot currency pairs have bid and ask quotes only."
        : feed.tape?.error || issue(o)
      : o.fx
        ? "Select a US or Paris stock for historical research."
        : o.problem ||
          (interval === "1H" && o.hourProblem) ||
          "No usable bars for this interval. Check your archive coverage.";
    area.innerHTML = `<div class="plot">${live ? empty(mode(), message, "settings", "TWS connection") : o.loading ? empty("Reading history…", "") : empty("No saved history", message, "universe", "Check coverage")}</div>`;
    return;
  }
  paintChart(
    area,
    a,
    interval,
    interval === "1D" ? o.events : [],
    live
      ? "IBKR · Last print " + a.at(-1).t + " · Session only"
      : "EODHD · " + (o.area === "fr" ? "Paris" : "New York") + " · Saved",
    priceDigits(a.at(-1).c),
  );
}
function draw() {
  if (!active) return;
  drawSources();
  if (onDashboard) return;
  drawList();
  drawPrice();
  drawBook();
  drawChart();
  drawResearch();
}

// Research always uses saved bars. Neither IB ticks nor simulated paths enter the archive.
const still = (id) => id === dialogEpoch && $("#dialog").open;
const ratio = (x) => (Number.isFinite(x) ? fmt(100 * x, 1) + "%" : "N/A");
const money = (x) =>
  Number.isFinite(x)
    ? new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 }).format(x)
    : "N/A";
const pe = (o) => o.record.profile?.snapshot?.TrailingPE ?? o.record.profile?.snapshot?.PERatio;
const periods = (p) => (p?.quarterly?.length ? p.quarterly : p?.yearly || []);
const safeLink = (url) => {
  try {
    const u = new URL(url);
    return ["https:", "http:"].includes(u.protocol) && !u.username && !u.password ? esc(u.href) : "";
  } catch {
    return "";
  }
};
function headline(n, tone) {
  const href = safeLink(n.link || n.url),
    label = toneLabel(n.title, tone);
  return `<div class="newsitem"><small>${esc(n.date || dayClock(n.at))}</small>${href ? `<a href="${href}" rel="noreferrer noopener" target="_blank">${label} ↗</a>` : label}</div>`;
}
function newsList(o) {
  return (
    o.news.map((n, i) => headline(n, o.labels?.[i])).join("") ||
    '<p class="sub">No recent headlines saved for this listing.</p>'
  );
}
async function classify(items, subject) {
  if (!model || !showTone || !items.length) return [];
  const values = items
    .slice(0, 12)
    .map((n) => ({ title: n.title.replace(/\s+/g, " ").slice(0, 250), subject }));
  return (await api("headline_sentiment", { model, items: values }).catch(() => null))?.labels || [];
}
async function stockTone(o) {
  if (!showTone || !model || !o.news.length || o.fx) return;
  const key = JSON.stringify([model, o.news.map((row) => row.title)]);
  if (o.labelKey === key) return;
  o.labelKey = key;
  o.labels = [];
  const labels = await classify(o.news, o.ticker);
  if (o.labelKey !== key) return;
  o.labels = labels;
  if (o === active) {
    drawResearch();
    if ($("#reportNews")) $("#reportNews").innerHTML = newsList(o);
  }
}
function financials(o) {
  const p = o.record.profile;
  if (!p)
    return empty(
      o.loading ? "Loading accounts…" : "No saved accounts",
      o.fx
        ? "Select a listed company for fundamental research."
        : "Import company accounts from the research workspace.",
      "workspace",
      "Open workspace",
    );
  const rows = periods(p).slice(0, 8),
    s = p.snapshot || {},
    last = rows[0]?.fields || {};
  function bars(field) {
    const values = rows
      .slice()
      .reverse()
      .map((x) => x.fields?.[field]);
    const max = Math.max(...values.filter(Number.isFinite).map(Math.abs), 1e-10);
    return `<svg viewBox="0 0 136 42" preserveAspectRatio="none">${values
      .map((v, k) => {
        if (!Number.isFinite(v)) return "";
        const h = (32 * Math.abs(v)) / max;
        return `<rect x="${17 * k}" y="${39 - h}" width="12" height="${h}" rx="1.5" fill="${v < 0 ? "#d56878" : k === values.length - 1 ? "#60ddb6" : "#285556"}"/>`;
      })
      .join("")}</svg>`;
  }
  const metrics = [
    ["Revenue", money(last.totalRevenue), "totalRevenue", p.currency],
    ["Net margin", ratio(last.netMargin), "netMargin", "Net income / sales"],
    ["Net income", money(last.netIncome), "netIncome", p.currency],
    ["Operating margin", ratio(last.operatingMargin), "operatingMargin", "Operating / sales"],
  ];
  return `<div class="between"><span class="sub">${p.quarterly?.length ? "Quarterly" : "Annual"} results · ${esc(rows[0]?.date || p.updated)}</span><span class="sub">P/E ${fmt(pe(o))} · ROE ${ratio(s.ReturnOnEquityTTM)}</span></div><div class="numbers">${metrics.map(([n, v, k, label]) => `<div><small>${n}</small><strong>${esc(v)}</strong>${bars(k)}<small>${esc(label)}</small></div>`).join("")}</div>`;
}
function drawResearch() {
  $("#research").innerHTML =
    `<div class="head">${tabs("rs:", ["Fundamentals", "Headlines"], tab, "tabs")}<small>EODHD · Saved</small></div><div class="dataset">${tab === "Fundamentals" ? financials(active) : newsList(active)}</div>`;
}
function eventView(index) {
  const b = active.daily[index];
  if (!b) return;
  const events = active.events.filter((e) => e.day === b.day);
  dialog(
    active.ticker + " · " + b.day,
    events
      .map((e) => {
        const j = active.news.findIndex((n) => n.title === e.title);
        return e.kind === "E"
          ? stat("Filing", e.title)
          : headline(j >= 0 ? active.news[j] : { ...e, date: e.day }, active.labels?.[j]);
      })
      .join(""),
  );
}
async function research() {
  const o = active;
  dialog(o.ticker + " · Research", "<p>Reading saved company data…</p>");
  const id = dialogEpoch;
  if (o.loading) await loadStock(o);
  if (!still(id)) return;
  const p = o.record.profile,
    s = p?.snapshot || {};
  const status = o.daily.at(-1)?.day || "No daily prices";
  const title = [o.name || o.ticker, o.sector, o.unit].filter(Boolean).join(" · ");
  dialog(
    o.ticker + " · Research",
    `<div class="paperwrap report">
 <div class="between"><h2>${esc(title)}</h2>${btn("Paper lab", "Paper lab", "stroke")}</div>
 <p class="paperintro">EODHD daily · ${esc(status)} · Accounts ${esc(p?.updated || "unavailable")}</p>
 <section id="monte" aria-label="Monte Carlo scenarios"><p>Computing historical scenarios…</p></section>
 <div class="papergrid"><article><h3>Financial trends</h3>${financials(o)}</article>
 <article><h3>Valuation</h3>${stat("Market capitalization", money(s.MarketCapitalization))}${stat("Trailing P/E", fmt(pe(o)))}${stat("Forward P/E", fmt(s.ForwardPE))}${stat("Price / book", fmt(s.PriceBookMRQ))}${stat("Dividend yield", ratio(s.DividendYield))}${stat("Return on equity", ratio(s.ReturnOnEquityTTM))}</article>
 <article><h3>Headlines</h3><div id="reportNews">${newsList(o)}</div></article></div></div>`,
  );
  const run = dialogEpoch;
  try {
    if (o.fx) throw Error("Select an equity for saved daily research.");
    const results = await universe("researchScenarios", { id: o.area, symbol: o.ticker });
    if (still(run)) {
      o.simulation = results;
      monteView(results, o.unit, false);
    }
  } catch (e) {
    if (still(run)) $("#monte").innerHTML = empty("Monte Carlo unavailable", e.message);
  }
}
async function lab(frame = interval === "1H" ? "1H" : "1D") {
  const o = active;
  if (o.loading) {
    dialog("Paper lab", "<p>Reading saved bars…</p>");
    const id = dialogEpoch;
    await loadStock(o);
    if (!still(id)) return;
  }
  const a = series(o, frame);
  const warn =
    a.length && !(frame === "1H" ? o.info?.hourlyCurrent : o.info?.dailyCurrent)
      ? " · Older close " + a.at(-1).day
      : "";
  dialog(
    "Paper lab",
    paperBody(o.ticker, frame, a).replace("Saved EODHD prices", "Saved EODHD prices" + esc(warn)),
  );
}
let scannerFrame = "1D";
async function scanMarket(id, frame, epoch, results) {
  let offset = 0,
    day,
    summary,
    covered = 0,
    total = 0;
  do {
    if (!still(epoch)) return "";
    const page = await universe("stationBars", { id, interval: frame, offset, day, latestSaved: true });
    if (!still(epoch)) return "";
    if (day && day !== page.date) throw Error("Archive changed. Rerun this scan.");
    day = page.date;
    total = page.members;
    for (const [ticker, raw] of Object.entries(page.rows)) {
      if (!valid(ticker)) continue;
      try {
        const rows = StationMath.normalise(frame === "1D" ? raw : [], frame === "1H" ? raw : [], id === "fr");
        const hits = StationMath.scan(frame === "1H" ? rows.hourly : rows.daily);
        covered++;
        for (const [name, hit] of Object.entries(hits)) results[name].push({ ticker, ...hit });
      } catch {
        /* Invalid OHLC rows count as omitted. */
      }
    }
    offset = page.next;
    summary =
      id.toUpperCase() +
      " · " +
      day +
      (day !== page.target ? " (stale)" : "") +
      " · " +
      covered +
      "/" +
      total +
      " covered";
    $("#dialog .paperintro").textContent = summary + " · Scanning…";
  } while (offset != null);
  return summary;
}
async function showScan(frame) {
  scannerFrame = frame;
  const results = Object.fromEntries(Object.keys(StationMath.scans).map((k) => [k, []]));
  dialog(
    "Scanner",
    scannerView(frame, results, "EODHD", "Reading US and French universes…").replaceAll(
      "No matches in the covered bars.",
      "Scanning…",
    ),
  );
  const epoch = dialogEpoch;
  try {
    const progress = await universe("progress");
    if (progress?.running) throw Error("An archive update is in progress. Retry when it ends.");
    const labels = [];
    for (const id of ["us", "fr"]) {
      if (!still(epoch)) return;
      labels.push(await scanMarket(id, frame, epoch, results));
    }
    if (!still(epoch)) return;
    const check = await universe("progress");
    if (!still(epoch)) return;
    if (check?.running || JSON.stringify(progress) !== JSON.stringify(check))
      throw Error("Coverage changed. Run the scan again.");
    Object.values(results).forEach((list) =>
      list.sort((a, b) => b.pct - a.pct || a.ticker.localeCompare(b.ticker)),
    );
    dialog("Scanner", scannerView(frame, results, "EODHD · Top five in each group", labels.join(" · ")));
  } catch (e) {
    if (still(epoch))
      dialog(
        "Scanner",
        empty("Cannot complete scan", e.message, "universe", "Check coverage") +
          btn("custom", "Build custom rules", "stroke"),
      );
  }
}
async function ask(question) {
  const o = active,
    text = question.trim(),
    id = revision;
  if (!text) return;
  const answer = (msg) => {
    if (id === revision) $("#answer").textContent = msg;
  };
  if (/^(spread|bid|ask)\??$/i.test(text)) {
    const q = quote(o);
    return answer(
      q.bid && q.ask
        ? `${mode()} · Bid ${tickFormat(q.bid, o.fx)} · Ask ${tickFormat(q.ask, o.fx)} · Spread ${tickFormat(q.ask - q.bid, o.fx)}`
        : "No current bid and ask. Check the TWS connection.",
    );
  }
  if (/^p\/e\??$/i.test(text))
    return answer(
      pe(o) != null
        ? `${o.sym} trailing P/E · ${fmt(pe(o))} · ${o.record.profile.updated}`
        : "No saved P/E for this listing.",
    );
  if (!model) return answer("Select a local model in Settings to ask about this stock.");
  if (!o.record.profile) return answer("Open the workspace to import this company's accounts first.");
  answer("Checking saved figures…");
  const tape = o.record.prices?.tape;
  try {
    const result = await api("chat", {
      model,
      question: text,
      profiles: [o.record.profile],
      frequency: o.record.profile.quarterly.length ? "quarterly" : "yearly",
      history: [],
      confirmed: true,
      tapes: tape ? { [o.ticker]: tape } : {},
    });
    answer(result.text);
  } catch (e) {
    answer(e.message);
  }
}

let board,
  boardId = 0,
  rateData = { rates: [] },
  boardBusy = false;
const basicGroup = (key, title, tag, rows) => {
  const available = rows.filter((r) => Number.isFinite(r[2])),
    winner = available.slice().sort((a, b) => Math.abs(b[2]) - Math.abs(a[2]))[0];
  const digest = winner
    ? winner[0] +
      " has the largest move at " +
      (key === "rates" ? fmt(winner[2], 1) + " bp" : pct(winner[2])) +
      "."
    : "No comparable observations available.";
  return { key, title, tag, rows, digest };
};
function buildBoard(data, rates) {
  const q = data.quotes || {};
  const rows = (names) =>
    names.map(([key, title]) => {
      const row = q[key];
      return [
        title,
        Number.isFinite(row?.price) ? fmt(row.price, key?.endsWith("=X") ? 4 : 2) : "N/A",
        row?.pct ?? null,
        row?.series || [],
        row,
        key,
      ];
    });
  const index = rows([
    [data.us?.symbol, data.us?.open ? "S&P 500" : "S&P futures"],
    [data.us?.open ? "^NDX" : "NQ=F", data.us?.open ? "Nasdaq 100" : "Nasdaq futures"],
    [data.fr?.symbol, data.fr?.open ? "CAC 40" : "CAC futures"],
    ["^VIX", "VIX"],
  ]);
  const commodities = rows([
    ["BZ=F", "Brent"],
    ["GC=F", "Gold"],
    ["HG=F", "Copper"],
  ]);
  const currencies = rows([
    ["EURUSD=X", "EUR/USD"],
    ["GBPUSD=X", "GBP/USD"],
    ["JPY=X", "USD/JPY"],
    ["EURCHF=X", "EUR/CHF"],
  ]);
  const sectors = rows(
    [
      ["XLK", "Technology"],
      ["XLV", "Health care"],
      ["XLY", "Discretionary"],
      ["XLC", "Communication"],
      ["XLP", "Staples"],
      ["XLF", "Financials"],
      ["XLE", "Energy"],
      ["XLI", "Industrials"],
      ["XLU", "Utilities"],
      ["XLRE", "Real estate"],
      ["XLB", "Materials"],
    ].map(([s, name]) => [s, s + " · " + name]),
  );
  const curve = ["US 3M", "US 2Y", "US 5Y", "US 10Y", "US 30Y"].map((n) => {
    const r = rates.rates.find((x) => x.name === n);
    return [n, r ? fmt(r.value) + "%" : "N/A", r?.delta ?? null, r?.history || [], r];
  });
  const breadth = sectors.filter((x) => x[2] != null),
    positive = breadth.filter((x) => x[2] > 0).length;
  const summary = breadth.length ? `${positive} of ${breadth.length} sector ETFs up` : "Breadth unavailable";
  const groups = [
    basicGroup("indices", "Indices", "Cash / futures", index),
    basicGroup("commodities", "Commodities", "Futures", commodities),
    basicGroup("currencies", "Currencies", "Spot", currencies),
    basicGroup("rates", "Interest rates", "5 sessions · bp", curve),
    basicGroup("sectors", "Sector ETFs", summary, sectors),
  ];
  const news = (data.news || []).slice(0, 8);
  const headlines = {
    rows: news.map((n) => [dateFmt(n.at).slice(0, 5), n.title, n.source, "Unrated", n]),
    tag: "UTC · Today",
    digest: news.length
      ? "Headlines from " + [...new Set(news.map((n) => n.source))].join(" and ") + "."
      : "No news available.",
  };
  const events = [];
  for (const [name, e] of [
    ["US", data.us],
    ["FR", data.fr],
  ]) {
    if (e?.open && e.close) events.push([e.close, name, "Cash market closes", "Session"]);
    if (e?.next) events.push([e.next, name, "Cash market opens", "Session"]);
  }
  const calendar = {
    rows: events.sort((a, b) => a[0] - b[0]).map(([t, ...rest]) => [dayClock(t), ...rest]),
    tag: "Exchange hours · UTC",
    digest: "US and Paris cash sessions. Economic releases are not covered.",
  };
  const total = [...index, ...commodities, ...currencies, ...sectors];
  const coverage = total.filter((r) => r[4]).length;
  const stale = total.filter((r) => r[4] && !["Delayed", "As of"].includes(r[4].lag)).length;
  const tags = [
    data.offline ? "Public quotes disabled" : "Yahoo Finance · Euronext · Delayed",
    stale ? stale + " older quotes" : "",
    data.now ? dayClock(data.now) + " UTC" : "",
  ].filter(Boolean);
  const overall = coverage
    ? groups
        .slice(0, 3)
        .filter((g) => g.rows.some((x) => x[2] != null))
        .map((g) => g.digest)
        .join(" ") || summary
    : "Market overview unavailable. Saved stock research remains available.";
  return {
    groups,
    headlines,
    calendar,
    overall,
    breadth: summary,
    coverage: coverage + "/" + total.length + " quotes",
    ai: false,
    asof: tags.join(" · "),
  };
}
function drawCurve() {
  const metrics = StationMath.curve(rateData.rates, rateData.target);
  const r = metrics.versus2Y || metrics.versus3M;
  $("#curve small").textContent = metrics.versus2Y
    ? "US curve · 10Y−2Y"
    : metrics.versus3M
      ? "US curve · 10Y−3M"
      : "US yield curve";
  $("#curve b").textContent = r
    ? (r.bp > 0 ? "+" : "") + fmt(r.bp, 1) + " bp · " + (r.current ? r.slope : "Stale")
    : "Unavailable";
  $("#curve").title = r ? `${r.date} · ${r.slope} · EODHD` : "No matched Treasury yields saved";
  const svg = $("#curve svg"),
    p = svg.querySelector("path");
  const points = rateData.rates.filter((r) => Number.isFinite(r.value));
  if (points.length >= 2) {
    const vals = points.map((r) => r.value),
      min = Math.min(...vals),
      span = Math.max(...vals) - min || 1;
    p.setAttribute(
      "d",
      vals
        .map(
          (v, i) =>
            (i ? "L" : "M") + (2 + (38 * i) / (vals.length - 1)) + " " + (22 - (18 * (v - min)) / span),
        )
        .join(""),
    );
  } else p.setAttribute("d", "");
}
function curveDialog() {
  const c = StationMath.curve(rateData.rates, rateData.target);
  const spread = (x) =>
    x ? `${fmt(x.bp, 1)} bp · ${x.slope} · ${x.date}${x.current ? "" : " · Stale"}` : "No same-day pair";
  dialog(
    "US yield curve",
    `<p class="note">Treasury yields from saved EODHD observations. Spreads require matching dates.</p>
 ${rateData.rates.map((r) => stat(r.name + " · " + r.date, fmt(r.value, 3) + "%")).join("")}
 ${stat("10Y minus 2Y", spread(c.versus2Y))}${stat("10Y minus 3M", spread(c.versus3M))}
 <h3>Stocks vs bonds</h3><p class="sub">A comparison requires a forward S&amp;P 500 earnings yield and real 10-year rate for the same date. That pair is unavailable here.</p>`,
  );
}
function boardDetail(key) {
  const [group, row] = key.split("-").map(Number),
    g = board.groups[group];
  const [title, price, move, series, r, symbol] = g.rows[row];
  const source = group === 3 ? "EODHD saved" : r?.source || "Public quote";
  dialog(
    title,
    stat("Price / yield", price) +
      stat(
        group === 3 ? "Five sessions" : "Change",
        move == null ? "N/A" : group === 3 ? fmt(move, 1) + " bp" : pct(move),
      ) +
      stat("Source", source) +
      stat("As of", r?.date || (r?.at ? dayClock(r.at) + " UTC · " + r.lag : "Unavailable")) +
      (series.length ? `<div class="detailCurve">${miniLine(series, move)}</div>` : "") +
      `<p>${esc(g.digest)}</p>` +
      (group === 4
        ? btn("pick:" + symbol + ".US", "Research " + symbol, "primary")
        : group === 3
          ? btn("curve", "Yield curve", "stroke")
          : ""),
  );
}
async function refreshBoard() {
  if (boardBusy) return;
  boardBusy = true;
  const id = ++boardId;
  try {
    const [data, r] = await Promise.all([
      api("pulse", { full: true }).catch(() => ({ offline: true })),
      api("station_rates").catch(() => ({ rates: [] })),
    ]);
    rateData = r;
    drawCurve();
    const snapshot = (board = buildBoard(data, r));
    dashboardView(board);
    if (!model || data.offline) return;
    const news = snapshot.headlines;
    if (showTone && news.rows.length)
      void classify(
        news.rows.map((x) => x[4]),
        "Stock market",
      ).then((labels) => {
        if (id !== boardId) return;
        news.rows.forEach((v, i) => {
          v[3] = labels[i] || "Unrated";
        });
        dashboardView(board);
      });
    if (!automatic || !Object.keys(data.quotes).length) return;
    const digest = await api("station_digest", { model, now: data.now }).catch(() => null);
    if (!digest || id !== boardId || !automatic) return;
    for (const g of [...snapshot.groups, { key: "news" }, { key: "calendar" }]) {
      const target = g.key === "news" ? news : g.key === "calendar" ? snapshot.calendar : g;
      if (digest[g.key]) {
        target.digest = digest[g.key];
        target.ai = true;
      }
    }
    if (digest.indices) {
      snapshot.overall = [digest.indices, digest.commodities, digest.currencies].filter(Boolean).join(" ");
      snapshot.ai = true;
    }
    dashboardView(board);
  } finally {
    boardBusy = false;
  }
}
function story(index) {
  const n = board.headlines.rows[index];
  dialog(
    "Headline",
    headline(n[4], n[3]) + stat("Source", n[2]) + stat("Headline sentiment", showTone ? n[3] : "Disabled"),
  );
}
function calendarEntry(index) {
  const [stamp, market, event, kind] = board.calendar.rows[index];
  dialog(
    event,
    stat("Market", market) +
      stat(kind, stamp + " UTC") +
      "<p>Exchange session times from the CWF cash calendar.</p>",
  );
}

let updateScope = "both",
  estimate,
  updateTimer;
async function coverage() {
  quotePlan = await universe("pricePreview", { id: "both" }).catch(() => null);
  drawSources();
}
async function updateUniverse(scope = updateScope) {
  clearTimeout(updateTimer);
  estimate = null;
  updateScope = scope;
  dialog("Update universe", "<p>Checking the local US and French archives…</p>");
  const epoch = dialogEpoch;
  const progress = await universe("progress");
  if (!still(epoch)) return;
  if (progress?.running) return showProgress(progress);
  const plan = await universe("pricePreview", { id: scope });
  if (!still(epoch)) return;
  estimate = plan;
  const area = `<div class="seg">${[
    ["both", "US + France"],
    ["us", "US"],
    ["fr", "France"],
  ]
    .map(([id, title]) => btn("scope:" + id, title, id === scope ? "on" : ""))
    .join("")}</div>`;
  const markets = plan.markets
    .map((m) => {
      const stats = (kind) =>
        `${m.coverage[kind].complete}/${m.members} current · ${m.coverage[kind].absent} missing`;
      return `<article>${stat(m.market === "us" ? "US 1000" : "FR 600", m.target)}${stat("Daily", stats("D"))}${stat("Hourly", stats("H"))}${!m.membershipComplete ? '<p class="amber">Membership incomplete. Import the universe in the workspace first.</p>' : ""}</article>`;
    })
    .join("");
  const allowed =
    runtime.providers.eodhd && plan.units > 0 && plan.markets.every((m) => m.membershipComplete);
  dialog(
    "Update universe",
    `<div id="universeReview">${area}${markets}</div>
 <p class="note">Daily and hourly prices for existing members only. This updates the shared local EODHD archive. No broker requests.</p>
 ${stat("Requests", fmt(plan.requests, 0))}${stat("Estimated EODHD credits", fmt(plan.units, 0))}
 ${allowed ? btn("confirmReview", "Review purchase", "stroke") : !runtime.providers.eodhd ? "<p>Configure EODHD in the workspace before updating.</p>" : "<p>Check membership and coverage. No update started.</p>"}
 ${btn("workspace", "Manage universes and providers ↗", "stroke")}`,
  );
}
function confirmReview() {
  if (!estimate) return;
  const plan = estimate;
  dialog(
    "Confirm EODHD update",
    `<p>Update ${esc(plan.markets.map((m) => m.market.toUpperCase()).join(" and "))} with ${fmt(plan.requests, 0)} provider requests. Estimated cost is ${fmt(plan.units, 0)} EODHD credits.</p>
 <p class="amber">This will use your provider allowance. Cancelling later cannot reverse completed requests.</p><div class="actions">${btn("close", "Cancel", "stroke")}${btn("confirmUpdate", "Use " + fmt(plan.units, 0) + " credits", "primary")}</div>`,
  );
}
async function confirmUpdate() {
  const plan = estimate;
  if (!$("#dialog[open] [data-go=confirmUpdate]") || !plan) return;
  estimate = null;
  const p = await universe("priceStart", { id: plan.id, plan, confirmed: true });
  showProgress(p);
}
function showProgress(p) {
  clearTimeout(updateTimer);
  dialog(
    "EODHD update",
    stat("Progress", `${p.done || 0} / ${p.total || 0}`) +
      `<p>${esc(p.phase)}</p>` +
      (p.running
        ? btn("stopUpdate", "Stop after current request", "stroke")
        : btn("universe", "Check coverage", "stroke")),
  );
  const id = dialogEpoch;
  if (p.running)
    updateTimer = setTimeout(
      () =>
        guard(async () => {
          const next = await universe("progress");
          if (still(id)) showProgress(next);
          else if (!next.running) void reloadArchive();
        }),
      1800,
    );
  else void reloadArchive();
}
async function reloadArchive() {
  await coverage();
  await loadWatch();
  draw();
}
async function preferences() {
  models = await api("models").catch(() => []);
  const options = ["Rules only", ...models];
  const check = (id, title, checked) =>
    `<label><input id="${id}" type="checkbox" ${checked ? "checked" : ""}>${title}</label>`;
  dialog(
    "Station settings",
    select(
      "defaultFeed",
      "Start with",
      ["EODHD archives", "IB Live"],
      prefs.feed === "ib" ? "IB Live" : "EODHD archives",
    ) +
      select("defaultSaved", "Archive chart", ["1D", "1H", "1W"], archiveFrame) +
      select("localModel", "Local model", options, model || "Rules only") +
      check("auto", "Automatic local market summaries", automatic) +
      check("labels", "Local headline sentiment", showTone) +
      check("events", "Dated chart events", enabled.has("Events")) +
      '<p class="sub">Use TWS to connect the read-only market feed. The market dashboard uses public quotes and news, which can be delayed. Research uses stored EODHD data.</p>' +
      btn("workspace", "Chat, Views, API keys and data ↗", "stroke") +
      btn("savePrefs", "Apply preferences", "primary"),
  );
}
async function savePreferences() {
  const m = models[$("#localModel").selectedIndex - 1] || "",
    auto = $("#auto").checked;
  const next = {
    feed: $("#defaultFeed").selectedIndex ? "ib" : "archive",
    frame: $("#defaultSaved").value,
    events: $("#events").checked,
    labels: $("#labels").checked,
  };
  await api("preferences", { action: "save", model: m, automatic: auto });
  Object.assign(prefs, next);
  model = m;
  automatic = auto;
  showTone = next.labels;
  archiveFrame = next.frame;
  if (next.events) enabled.add("Events");
  else enabled.delete("Events");
  $("#dialog").close();
  checkLlm?.();
  for (const x of symbols.values()) {
    x.labels = [];
    x.labelKey = null;
  }
  await saveStation();
  selectFrame(next.feed === "ib" ? ibFrame : archiveFrame);
  void stockTone(active);
  void refreshBoard();
}
async function workspace(custom) {
  if (pinned) await tile();
  await saveChain;
  if (custom) sessionStorage.setItem("cwf.destination", "scanner");
  location.assign("/");
}
function expandChart() {
  expanded = !expanded;
  $("#price").style.flex = expanded ? "1" : "";
  $("#research").hidden = expanded;
  $(".left").hidden = $(".right").hidden = expanded;
  $("main").style.gridTemplateColumns = expanded ? "minmax(0,1fr)" : "";
  drawChart();
}
async function action(go, node) {
  const [a, v] = go.split(":");
  if (toggleChart(a, v)) return;
  switch (a) {
    case "Dashboard":
    case "Station":
      if (expanded) expandChart();
      return display(a === "Dashboard");
    case "close":
      return $("#dialog").close();
    case "workspace":
    case "custom":
      return workspace(a === "custom");
    case "time":
      return selectFrame(v);
    case "feed":
      selectFrame(v === "ib" ? ibFrame : archiveFrame);
      if (v === "ib" && !connected() && feed.phase !== "connecting") connectDialog();
      return;
    case "expand":
      return expandChart();
    case "settings":
      return connectDialog();
    case "connect": {
      const port = Number($("#port").value),
        client = Number($("#client").value);
      prefs.port = port;
      saveStation();
      node.disabled = true;
      await brokerRequest("connect", { port, client, watch: subscription() });
      node.disabled = false;
      return;
    }
    case "disconnect":
      return brokerRequest("disconnect");
    case "depth":
      depth = !depth;
      return syncWatch();
    case "trades":
      trades = !trades;
      return syncWatch();
    case "TWS":
      return twsView();
    case "dock":
      return tile(v);
    case "release":
      return tile();
    case "curve":
      return curveDialog();
    case "detail":
      return boardDetail(v);
    case "event":
      return calendarEntry(+v);
    case "story":
      return story(+v);
    case "refreshBoard":
      return refreshBoard();
    case "Research":
      return research();
    case "rs":
      tab = v;
      drawResearch();
      if (v === "Headlines") void stockTone(active);
      return;
    case "mctime": {
      if (!active.simulation || ![5, 21, 63].includes(+v)) return;
      horizon = +v;
      const open = $("#monte details")?.open;
      monteView(active.simulation, active.unit);
      if (open) $("#monte details").open = true;
      $('[data-go="mctime:' + v + '"]')?.focus({ preventScroll: true });
      return;
    }
    case "pin":
      return eventView(+node.dataset.index);
    case "Scanner":
      return showScan(interval === "1H" ? "1H" : "1D");
    case "scantime":
      return showScan(v);
    case "scanpick":
      return choose(v, scannerFrame);
    case "studySize":
      fullStudy = !fullStudy;
      return sizeStudy();
    case "Paper lab":
    case "lab":
      return lab(v);
    case "askSpread":
      return ask("Spread");
    case "askPe":
      return ask("P/E");
    case "universe":
      return updateUniverse();
    case "scope":
      return updateUniverse(v);
    case "confirmReview":
      return confirmReview();
    case "confirmUpdate":
      return confirmUpdate();
    case "stopUpdate": {
      const p = await universe("progress");
      await universe("cancel", { id: p.id });
      return;
    }
    case "fl":
      filter = v;
      return drawList();
    case "pick":
      return choose(v);
    case "manage":
      return manage();
    case "addCurrent":
      return addTicker(active.ticker);
    case "moveup":
    case "movedown":
    case "remove":
    case "item":
    case "undo":
      return watchAction(a, v);
    case "preferences":
      return preferences();
    case "savePrefs":
      return savePreferences();
    case "exit":
      return dialog(
        "Quit CWF",
        "<p>End this desktop session and close its broker subscriptions?</p>" +
          btn("quit", "Quit station", "primary"),
      );
    case "quit":
      if (pinned) await tile();
      await saveChain;
      await api("quit", { confirmed: true });
      sessionStorage.removeItem("cwf.session");
      document.body.innerText = "CWF session ended. You can close this tab.";
      return;
  }
}
function clock() {
  const zone = (tz) => new Date().toLocaleTimeString("en-GB", { timeZone: tz });
  $("#clock").textContent = "New York " + zone("America/New_York") + " · Paris " + zone("Europe/Paris");
}
async function init() {
  runtime = await api("init");
  if (!runtime.desktop || runtime.example) throw Error("Open a CWF station session from the desktop.");
  const [stored, choice, installed, current] = await Promise.all([
    api("station_settings", { action: "read" }),
    api("preferences", { action: "get" }).catch(() => null),
    api("models").catch(() => []),
    runtime.terminal ? terminal("status") : Promise.resolve(feed),
  ]);
  Object.assign(prefs, stored || {});
  showTone = prefs.labels;
  if (!prefs.events) enabled.delete("Events");
  models = installed;
  model = choice?.model ?? installed[0] ?? "";
  automatic = choice?.automatic !== false;
  checkLlm = window.cwfLlmStatus({
    button: $("#llmStatus"),
    async read() {
      const selected = model || (choice?.model == null && !models.length ? null : "");
      return { ...(await api("llm_status", { model: selected })), model: selected };
    },
  });
  feed = current;
  depth = current.watch?.depth ?? false;
  trades = current.watch?.trades ?? true;
  active = instrument(valid(prefs.selected) ? prefs.selected : defaults.selected);
  shown = prefs.watch.filter(valid).slice(0, 16).map(instrument);
  archiveFrame = prefs.frame;
  interval = active.fx || prefs.feed === "ib" ? ibFrame : archiveFrame;
  $("#settings").innerHTML = icon("settings", 18);
  $("#chatTitle").innerHTML = icon("talk", 17) + "Ask CWF";
  $("#send").innerHTML = icon("arrow");
  $("#answer").textContent = "Ask about " + active.sym + " or compare a saved setup.";
  for (const b of document.querySelectorAll('[data-go="universe"]'))
    b.innerHTML = icon("refresh", 16) + "Update universe";
  board = buildBoard({ offline: true }, rateData);
  dashboardView(board);
  drawCurve();
  display(false);
  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-go]");
    if (el && !el.disabled) void guard(() => action(el.dataset.go, el));
  });
  $("#dialog").addEventListener("close", () => {
    mcResize?.disconnect();
    dialogEpoch++;
  });
  $(".composer").onsubmit = (e) => {
    e.preventDefault();
    const box = $("#chat input");
    void guard(() => ask(box.value));
    box.value = "";
  };
  document.addEventListener("keydown", (e) => {
    if (
      document.querySelector("dialog[open]") ||
      e.target.matches("input,select,textarea") ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey
    )
      return;
    if (e.key === "Escape" && expanded) return expandChart();
    if (shown.length && ["ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault();
      const step = e.key === "ArrowUp" ? -1 : 1;
      choose(shown[(shown.indexOf(active) + shown.length + step) % shown.length].ticker);
    }
  });
  clock();
  setInterval(clock, 1000);
  setInterval(poll, 1200);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      void poll();
      void coverage();
    }
  });
  let lastSize = "";
  new ResizeObserver(() => {
    const a = $("#chartArea"),
      s = a.clientWidth + "x" + a.clientHeight;
    if (s !== lastSize) {
      lastSize = s;
      drawChart();
    }
  }).observe($("#chartArea"));
  void guard(refreshBoard);
  setInterval(() => {
    if (!document.hidden) void guard(refreshBoard);
  }, 300000);
  void syncWatch();
  await universe("list").catch(() => null);
  void coverage();
  await loadWatch();
}
init().catch((e) => {
  document.body.innerHTML = empty("Unable to start CWF", e.message, "", "");
});
