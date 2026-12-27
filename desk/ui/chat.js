"use strict";
const $ = (id) => scope.getElementById(id);
const feed = $("feed"),
  scrollbox = $("scroll");
const valid = (x) => typeof x === "number" && Number.isFinite(x);
const fmt = (x, n = 2) =>
  valid(x)
    ? x.toLocaleString("en-US", { minimumFractionDigits: n, maximumFractionDigits: n })
    : "—";
const pct = (x, n = 1) => (valid(x) ? (x > 0 ? "+" : "") + fmt(x, n) + "%" : "—");
const short = (x) =>
  valid(x) ? x.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 2 }) : "—";
const sign = (x) => (x > 0 ? "up" : x < 0 ? "down" : "");
let statusInfo = {},
  pending = false,
  loaded = false;
const views = new Map();
const modes = {
  local: "Ollama",
  flash: "Ollama + Flash fallback",
  auto: "Ollama + fallback",
  tools: "Tools only",
};
function el(tag, cls = "", content = "") {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (content !== "" && content != null) e.textContent = content;
  return e;
}
function btn(label, fn, cls = "") {
  const b = el("button", cls, label);
  b.type = "button";
  b.onclick = fn;
  return b;
}
function icon(label, path, fn) {
  const b = btn("", fn, "icon");
  b.title = label;
  b.setAttribute("aria-label", label);
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  const p = document.createElementNS(s.namespaceURI, "path");
  p.setAttribute("d", path);
  s.append(p);
  b.append(s);
  return b;
}
function link(text, url) {
  if (!/^https:\/\/[a-z0-9.-]+\//i.test(url) && url !== "/assets/charts-license")
    return el("span", "", text);
  const a = el("a", "", text);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}
function block(node, title, desc = "", cls = "") {
  const box = el("section", "block " + cls);
  if (title) box.append(el("h3", "", title));
  if (desc) box.append(el("p", "muted", desc));
  node.append(box);
  return box;
}
function stats(node, pairs) {
  const grid = el("div", "stats");
  for (const [label, value, cls] of pairs) {
    const cell = el("div");
    cell.append(el("small", "", label), el("b", cls || "", value));
    grid.append(cell);
  }
  node.append(grid);
}
function table(node, header, rows) {
  const overflow = el("div", "overflow"),
    t = el("table");
  for (const [i, row] of [header, ...rows].entries()) {
    const tr = el("tr");
    for (const v of row) {
      const td = el(i ? "td" : "th");
      if (v instanceof Node) td.append(v);
      else td.textContent = v ?? "—";
      tr.append(td);
    }
    t.append(tr);
  }
  overflow.append(t);
  node.append(overflow);
}
function choices(node, entries) {
  const row = el("div", "chips");
  for (const [label, query] of entries) row.append(btn(label, () => ask(query), "chip"));
  node.append(row);
}

// A paired desk has one worker. Let a sidebar read finish before sending
// another request, and never retry a dispatched operation.
let queue = Promise.resolve();
function post(route, payload) {
  const next = queue.then(() => sendRequest(route, payload));
  queue = next.catch(() => {});
  return next;
}
async function sendRequest(route, payload) {
  if (route !== "/api/dialog") throw Error("Unknown request.");
  const result = await bridge.api("dialog", payload);
  if (result.error) throw Error(result.error);
  if (["watch","pin_trend","archive_trend"].includes(payload.op)) await bridge.sync();
  return result;
}
async function request(payload) {
  let r = await post("/api/dialog", payload);
  while (r.prompt) {
    const { token, private: hidden, label, preview } = r.prompt;
    const dlg = $("confirm"),
      field = $("value");
    $("prompt-title").textContent = hidden ? "Private connection" : "One more detail";
    $("preview").textContent = preview;
    $("preview").hidden = !preview;
    $("prompt-label").textContent = label;
    field.type = hidden ? "password" : "text";
    field.value = "";
    const reply = await new Promise((resolve) => {
      const done = (cancel) => {
        const value = field.value;
        field.value = "";
        dlg.close();
        resolve({ op: "reply", token, value, cancel });
      };
      $("cancel").onclick = () => done(true);
      dlg.oncancel = (e) => {
        e.preventDefault();
        done(true);
      };
      $("confirm-form").onsubmit = (e) => {
        e.preventDefault();
        done(false);
      };
      dlg.showModal();
      field.focus();
    });
    r = await post("/api/dialog", reply);
  }
  return r;
}
function rail(on) {
  if (innerWidth < 800) {
    $("shell").classList.toggle("drawer", on);
    $("shade").hidden = !on;
  } else $("shell").classList.toggle("fold", !on);
}
function update(s) {
  statusInfo = s;
  updateHint();
  $("sim").hidden = !s.demo;
  $("model").querySelector("span").textContent =
    s.modelDown && s.mode === "local" ? "Qwen offline" : modes[s.mode];
  $("model").classList.toggle("paid", ["flash", "auto"].includes(s.mode));
  $("spend").firstChild.textContent = s.demo ? "Simulated costs " : "Today · UTC ";
  $("cost").textContent = "$" + s.day + (s.pending ? " · pending" : "");
  $("spend").title = "$" + s.month + " this month · UTC";

  $("model").title = s.modelDown ? "Local Qwen unavailable. Type retry." : "Change model";
  $("context").textContent = s.demo
    ? "Synthetic practice data"
    : (s.focus?.length ? s.focus.join(" · ") + "   /   " : "") + "Research only";
}
function setBusy(on, text = "Checking data…") {
  pending = on;
  $("busy").hidden = !on;
  $("busy").textContent = on ? text : "";
  $("send").disabled = on;

  $("model").disabled = on;
  for (const id of ["include-news", "commands", "help"]) $(id).disabled = on;
  $("feed").setAttribute("aria-busy", String(on));
  for (const b of $("areas").children) b.disabled = on;
}
function errorNotice(err) {
  if (feed.hidden) prepareAnswer("Research", "Unavailable");
  const n = el(
    "div",
    "error",
    err.message || "Request interrupted. Check saved answers and costs.",
  );
  deleteButton(n);
  feed.append(n);
  n.scrollIntoView({ block: "nearest" });
}
function reset() {
  for (const dispose of views.values()) dispose();
  views.clear();
  feed.replaceChildren();
}
function moveTo(node) {
  requestAnimationFrame(() => {
    if (node?.isConnected)
      scrollbox.scrollTop +=
        node.getBoundingClientRect().top -
        scrollbox.getBoundingClientRect().top -
        15 -
        (scope.querySelector(".daily-line")?.offsetHeight || 0);
  });
}
function user(q) {
  return el("div", "user", q);
}
function showTimeline(data) {
  releaseAnswer();
  if (!data.items.length) {
    $("question").focus();
    return;
  }
  for (const item of data.items) addSaved(item, true);
  showSaved(data.items.at(-1));
  if (data.more) older(data.items[0].id);
}
function older(before) {
  const more = btn(
    "Earlier messages",
    async () => {
      if (pending) return;
      setBusy(true);
      try {
        const r = await request({ op: "older", before });
        const anchor = more.nextElementSibling,
          y = anchor.getBoundingClientRect().top;
        more.remove();
        for (const item of r.items) addSaved(item, true);
        if (r.more) older(r.items[0].id);
        scrollbox.scrollTop += anchor.getBoundingClientRect().top - y;
      } catch (e) {
        errorNotice(e);
      } finally {
        setBusy(false);
      }
    },
    "older",
  );
  $("pile").prepend(more);
}
async function ask(text, research = false) {
  if (innerWidth < 800) rail(false);
  text = text.trim();
  if (!text || pending) return;
  if (/^\/?(?:help|commands?|\?|\/)$/i.test(text)) {
    helpMenu();
    return;
  }
  if (/^\/?trend review$/i.test(text)) return openTrends();
  if (
    /^(?:daily prices|daily prices and factors|factors|opening review|past outcomes)$/i.test(text)
  ) {
    if (activeDesk === "shipping" || (/^opening/i.test(text) && activeDesk !== "fr"))
      return errorNotice(Error("Open the matching financial desk first."));
    return openArea(
      /^opening/i.test(text) ? "opening" : /^past/i.test(text) ? "outcomes" : "equities",
      null,
      activeDesk,
    );
  }
  if (/^(?:us market|fr market|shipping)$/i.test(text)) {
    const dest = text.toLowerCase().split(" ")[0];
    if (dest !== activeDesk) return openArea(dest);
  }
  if (isSwingReview(text)) research = true;
  if (/^\/?computer(?:\s+|$)/i.test(text)) {
    text = text.replace(/^\/?computer\s*/i, "");
    if (!text) {
      draftQuestion("", true);
      return;
    }
    research = true;
  } else if (/^\/?chat(?:\s+|$)/i.test(text)) {
    text = text.replace(/^\/?chat\s*/i, "");
    selectMode(false);
    research = false;
    if (!text) return;
  }
  if (
    /^\/?(?:(?:new(?: chat)?|artifacts|history|sources|costs?|models?|retry|refresh|book|positions|pulse)|(?:show|resume)\s+#?\d+)$/i.test(
      text,
    )
  )
    research = false;
  if (/^(?:\/)?(?:quit|exit)$/i.test(text)) {
    errorNotice(Error("Close this browser tab to end your session."));
    return;
  }
  if (/^(?:\/)?(deepseek on|model|models|deepseek)$/i.test(text)) {
    chooseModel();
    return;
  }
  if (/sk-or-v1-|(?:api[_ -]?(?:token|key)\s*[=:]|bearer\s+\S+)/i.test(text)) {
    errorNotice(Error("Use the private connection prompt for keys."));
    return;
  }
  if (innerWidth < 800) rail(false);
  if (
    research &&
    !statusInfo.demo &&
    ($("include-news").checked ||
      /\b(news|articles|headlines|sentiment|catalysts?)\b/i.test(text)) &&
    !confirm("Include EODHD news in this review? This uses subscription quota.")
  ) {
    $("question").value = text;
    return;
  }
  if (document.fullscreenElement) await document.exitFullscreen();
  const nav = /^(?:\/)?(?:new(?: chat)?|resume (?:chat )?#?\d+)$/i.test(text);
  const source = { ref: expanded?.node.dataset.ref, replyTo: expanded?.item?.id };
  const temp = el("article", "turn");
  if (!nav) {
    prepareAnswer(text, "Working");
    feed.append(temp);
    moveTo(temp);
  }
  setBusy(
    true,
    /chart|candles|\btv\b/i.test(text)
      ? "Drawing candles…"
      : /pulse|news/i.test(text)
        ? "Checking market coverage…"
        : "Reading the evidence…",
  );
  try {
    const data = research
      ? await runComputer(temp, text, source)
      : await request({ op: "ask", text, area: activeDesk, ...source });
    if (research || nav) selectMode(false);
    update(data.status);
    if (data.states) putActions(data.states);
    if (data.items) {
      showTimeline(data);
    } else if (data.message) {
      temp.remove();
      finishAnswer(data.message);
      insertMessage(data.message);
    } else {
      finishAnswer(null);
      deleteButton(temp);
      if (data.costs) showCosts(temp, data.costs);
      else temp.append(el("pre", "note", data.note || "Done."));
      moveTo(temp);
    }
  } catch (e) {
    temp.remove();
    finishAnswer(null, "Unavailable");
    if (research && !$("question").value) $("question").value = text;
    errorNotice(e);
  } finally {
    setBusy(false);
    if (innerWidth >= 800) $("question").focus({ preventScroll: true });
  }
}

function chooseModel() {
  if (pending) return;
  const dlg = $("settings"),
    options = $("options"),
    enable = $("enable");
  enable.hidden = true;
  options.replaceChildren();
  const change = async (mode) => {
    dlg.close();
    setBusy(true, "Setting model…");
    try {
      const r = await request({ op: "provider", mode, confirm: true });
      update(r.status);
    } catch (e) {
      errorNotice(e);
    } finally {
      setBusy(false);
    }
  };
  for (const [id, desc] of [
    ["local", "Ollama only · no model fee"],
    ["tools", "Calculations and data without an LLM"],
  ]) {
    const paid = ["flash", "auto"].includes(id);
    const b = btn(
      "",
      () => {
        for (const x of options.children) x.classList.remove("selected");
        b.classList.add("selected");
        if (!paid) return change(id);
        enable.hidden = false;
        enable.onclick = () => change(id);
      },
      "option",
    );
    b.disabled = (paid && statusInfo.demo) || (id !== "tools" && statusInfo.lockedAI);
    if (statusInfo.mode === id) b.classList.add("selected");
    b.append(el("strong", "", modes[id]), el("span", "muted", desc));
    options.append(b);
  }
  dlg.showModal();
}

function plotCard(parent, data, id, index, trendMode = false) {
  const { bars, interval, quote: q, zone } = data;
  if (!bars?.length) return;
  const last = bars.at(-1),
    prev = bars.at(-2),
    intraday = last.date.length > 10;
  const digits = last.close < 1 ? 4 : 2;
  const card = el("div", "chart");
  parent.append(card);
  const top = el("div", "charthead"),
    tools = el("div", "tools"),
    ticker = el("div", "ticker");
  ticker.append(el("strong", "", q.symbol), el("span", "muted", q.name || ""));
  top.append(ticker, tools);
  const prices = el("div", "price");
  prices.append(el("strong", "", fmt(last.close, digits)), el("small", "", q.ccy));
  if (prev?.close) {
    const d = last.close - prev.close;
    prices.append(
      el(
        "b",
        sign(d),
        (d > 0 ? "+" : "") + fmt(d, digits) + "  (" + pct((100 * d) / prev.close, 2) + ")",
      ),
    );
  }
  const avg = bars.length >= 20 ? bars.slice(-20).reduce((s, b) => s + b.close, 0) / 20 : 0;
  if (avg > 0) {
    const delta = 100 * (last.close / avg - 1);
    prices.append(
      el(
        "span",
        "muted",
        fmt(Math.abs(delta), 1) +
          "% " +
          (delta < 0 ? "below" : delta > 0 ? "above" : "from") +
          " the 20-bar average",
      ),
    );
  }
  const enlarge = icon("Expand chart", "M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5", async () => {
    if (document.fullscreenElement) {
      await document.exitFullscreen();
      return;
    }
    if (card.requestFullscreen) {
      try {
        await card.requestFullscreen();
        return;
      } catch {}
    }
    card.classList.toggle("expanded");
  });
  const download = icon("Download offline HTML", "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4", async () => {
    if (pending) return;
    setBusy(true, "Preparing offline chart…");
    try {
      const r = await request({ op: "download", id, index });
      const url = URL.createObjectURL(new Blob([r.html], { type: "text/html" }));
      const a = el("a");
      a.href = url;
      a.download = r.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 20000);
    } catch (e) {
      errorNotice(e);
    } finally {
      setBusy(false);
    }
  });
  if (!trendMode) {
    if (interval === "1d" && q.symbol.endsWith({ us: ".US", fr: ".PA" }[activeDesk]))
      tools.append(btn("Trend review", () => openTrends(q.symbol), "inline"));
    tools.append(btn("Analyse CWF", () => bridge.stock(q.symbol), "inline"), download);
  }
  tools.append(enlarge);
  const strip = el("div", "plottools"),
    timeframes = el("div", "range"),
    indicators = el("div", "range");
  const intervals = q.priceOnly ? ["1d", "1w", "1mo"] : ["15m", "1h", "1d", "1w", "1mo"];
  if (!intervals.includes(interval)) intervals.push(interval);
  for (const frame of intervals) {
    const b = btn({ "1d": "1D", "1w": "1W", "1mo": "1M" }[frame] || frame, () => {
      if (frame !== interval) ask(q.symbol + " " + frame + " candles");
    });
    b.setAttribute("aria-pressed", String(interval === frame));
    if (frame.endsWith("h") || frame.endsWith("m")) {
      b.title = "Regular session · may use EODHD quota";
      b.disabled = statusInfo.demo;
    }
    timeframes.append(b);
  }
  if (!trendMode) strip.append(timeframes);
  strip.append(indicators);
  const legend = el("div", "legend"),
    plot = el("div", "plot");
  plot.setAttribute("aria-label", q.symbol + " price and volume");
  const foot = el("div", "chartfoot");
  const ds = [
    statusInfo.demo ? "Synthetic" : q.source || "EODHD",
    q.adjusted ? "Adjusted" : "Unadjusted",
    intraday ? zone : "",
    q.status,
    (interval === "1d" || intraday ? "Last bar " : "Bar starts ") + last.date,
    interval !== "1d" ? "Edge bars may be partial" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const stamp = el("span", "muted", ds);
  if (!["Current", "Demo", "intraday history"].includes(q.status)) stamp.classList.add("warn");
  const source = el("span");
  source.append(
    link("TradingView Lightweight Charts™", "https://www.tradingview.com/"),
    " · ",
    link("© 2025 TradingView, Inc.", "/assets/charts-license"),
  );
  foot.append(stamp, source);
  card.append(top, prices, strip, legend, plot, foot);
  const lib = window.LightweightCharts;
  const mint = "#51dbac",
    red = "#fb817f",
    muted = "#a3b4c6";
  const chart = lib.createChart(plot, {
    autoSize: true,
    layout: {
      background: { type: lib.ColorType.Solid, color: "#111b25" },
      textColor: muted,
      fontSize: 12,
      attributionLogo: true,
    },
    grid: { vertLines: { color: "#1a2934" }, horzLines: { color: "#20303d" } },
    localization: { locale: "en-US", dateFormat: "yyyy-MM-dd" },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.07, bottom: 0.25 } },
    timeScale: {
      borderColor: "#293b49",
      timeVisible: intraday,
      secondsVisible: false,
      minBarSpacing: 0.01,
    },
    crosshair: {
      mode: lib.CrosshairMode.Normal,
      vertLine: { color: "#6e869c" },
      horzLine: { color: "#6e869c" },
    },
    handleScroll: { vertTouchDrag: false },
  });
  const candles = chart.addSeries(lib.CandlestickSeries, {
    upColor: mint,
    wickUpColor: mint,
    downColor: red,
    wickDownColor: red,
    borderVisible: false,
    priceFormat: { type: "price", precision: digits, minMove: 10 ** -digits },
  });
  const volume = chart.addSeries(lib.HistogramSeries, {
    priceScaleId: "vol",
    priceFormat: { type: "volume" },
    lastValueVisible: false,
    priceLineVisible: false,
  });
  volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0.015 } });
  const points = bars.map(({ date, open, high, low, close }) => ({
    time: intraday ? Date.parse(date.replace(" ", "T") + ":00Z") / 1000 : date,
    open,
    high,
    low,
    close,
  }));
  candles.setData(points);
  volume.setData(
    points.map(({ time, open, close }, i) => ({
      time,
      value: bars[i].volume,
      color: close >= open ? "#245c54" : "#703f47",
    })),
  );
  function inspect(b) {
    const text = [el("span", "", b.date)];
    for (const [k, title] of [
      ["open", "O"],
      ["high", "H"],
      ["low", "L"],
      ["close", "C"],
      ["volume", "Vol"],
    ]) {
      const pair = el("span", "", title + " ");
      pair.append(
        el(
          "b",
          k === "close" ? sign(b.close - b.open) : "",
          k === "volume" ? short(b[k]) : fmt(b[k], digits),
        ),
      );
      text.push(pair);
    }
    legend.replaceChildren(...text);
  }
  inspect(last);
  chart.subscribeCrosshairMove((p) => inspect(bars[p.logical] || last));
  for (const [n, color] of [
    [20, "#f3bf6b"],
    [50, "#87aefa"],
  ]) {
    const ma = chart.addSeries(lib.LineSeries, {
      color,
      lineWidth: 2,
      crosshairMarkerVisible: false,
      lastValueVisible: false,
      priceLineVisible: false,
      visible: trendMode || n === 20,
    });
    let sum = 0;
    const series = [];
    points.forEach(({ time, close }, i) => {
      sum += close;
      if (i >= n) sum -= points[i - n].close;
      if (i >= n - 1) series.push({ time, value: sum / n });
    });
    ma.setData(series);
    const b = btn(
      "SMA " + n + (trendMode ? " · " + fmt(series.at(-1)?.value, digits) : ""),
      () => {
        const show = b.getAttribute("aria-pressed") !== "true";
        ma.applyOptions({ visible: show });
        b.setAttribute("aria-pressed", String(show));
      },
      "sma" + n,
    );
    b.disabled = !series.length;
    b.setAttribute("aria-pressed", String((trendMode || n === 20) && !!series.length));
    indicators.append(b);
  }
  function resetChart(all = false) {
    const n = Math.max(15, Math.floor(plot.clientWidth / 13));
    chart.priceScale("right").applyOptions({ autoScale: true });
    if (trendMode) {
      // Reserve space for both price labels beyond the latest wick.
      const count = all ? bars.length : Math.min(n, bars.length);
      const margin = 90 * count / Math.max(100, plot.clientWidth - 150);
      chart.timeScale().setVisibleLogicalRange({
        from: bars.length - count - 0.5,
        to: bars.length - 0.5 + margin,
      });
    } else if (all || n >= bars.length) chart.timeScale().fitContent();
    else
      chart
        .timeScale()
        .setVisibleLogicalRange({ from: bars.length - n - 0.5, to: bars.length + 1.5 });
  }
  indicators.append(
    btn("Fit all", () => resetChart(true)),
    btn("Reset", () => resetChart()),
  );
  resetChart();
  views.set(card, () => chart.remove());
  if (trendMode) {
    let lines = [];
    return (trigger, stop) => {
      for (const line of lines) candles.removePriceLine(line);
      lines = [];
      for (const [price, title, color] of [
        [trigger, "Trigger", "#9ed5ff"],
        [stop, "Invalidation", "#ff9c88"],
      ]) {
        if (valid(price) && price > 0)
          lines.push(
            candles.createPriceLine({
              price, title, color, lineWidth: 1, lineStyle: lib.LineStyle.Dashed,
            }),
          );
      }
    };
  }
}

function financials(parent, f) {
  const v = f.quote.fund || {},
    annual = f.annual || [];
  const area = block(parent, f.quote.symbol + " · Fundamentals");
  area.append(el("p", "insight", f.readout));
  stats(area, [
    ["P/E", fmt(v.pe, 1)],
    ["Forward P/E", fmt(v.pe_forward, 1)],
    ["Op. margin", valid(v.operating_margin) ? pct(100 * v.operating_margin) : "—"],
    ["ROE", valid(v.roe) ? pct(100 * v.roe) : "—"],
  ]);
  if (annual.length) {
    const rows = annual.slice(-4);
    const top = Math.max(...rows.map((y) => Math.abs(y.revenue || 0)), 1);
    const series = el("div", "hist");
    for (const y of rows) {
      const r = el("div", "histrow"),
        bar = el("div", "track");
      const fill = el("div", "fill");
      fill.style.width = (100 * Math.abs(y.revenue || 0)) / top + "%";
      bar.append(fill);
      r.append(
        el("small", "", y.date.slice(0, 4)),
        bar,
        el("b", "", short(y.revenue) + " " + y.currency),
      );
      series.append(r);
    }
    area.append(el("h4", "", "Annual revenue"), series);
    table(
      area,
      ["Year", "Earnings", "Free cash", "Debt", "Cash"],
      rows.map((y) => [
        y.date.slice(0, 4) + " · " + y.currency,
        short(y.earnings),
        short(y.free_cash),
        short(y.debt),
        short(y.cash),
      ]),
    );
  }
  area.append(el("p", "muted", (f.quote.fundDate || "Date unavailable") + " · " + f.source));
}

function simulation(parent, v) {
  const band = v.band.at(-1);
  const area = block(parent, v.symbol + " · " + v.days + " sessions");
  const lead = el("p", "insight");
  lead.append(
    el("b", "warn", fmt(v.loss, 1) + "%"),
    " of the simulated paths finished below " + fmt(v.spot) + " " + v.ccy + ".",
  );
  area.append(lead);
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", "0 0 760 234");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Simulated price intervals, 5th to 95th percentiles and median");
  svg.classList.add("fan");
  const rows =
    v.band.length === v.days ? [[v.spot, v.spot, v.spot, v.spot, v.spot], ...v.band] : v.band;
  const min = Math.min(...rows.flat(), v.spot),
    span = Math.max(...rows.flat(), v.spot) - min || 1;
  const x = (i) => 14 + (644 * i) / Math.max(1, rows.length - 1),
    y = (p) => 202 - (177 * (p - min)) / span;
  function shape(tag, attrs, t = "") {
    const s = document.createElementNS(svgNS, tag);
    for (const [k, val] of Object.entries(attrs)) s.setAttribute(k, val);
    if (t) s.textContent = t;
    svg.append(s);
  }
  const coords = (k) => rows.map((r, i) => x(i) + "," + y(r[k]));
  for (const [a, b, color] of [
    [0, 4, "#193943"],
    [1, 3, "#255958"],
  ])
    shape("polygon", { points: coords(a).concat(coords(b).reverse()).join(" "), fill: color });
  shape("line", {
    x1: 14,
    x2: 661,
    y1: y(v.spot),
    y2: y(v.spot),
    "stroke-dasharray": "5 5",
    stroke: "#9baaba",
  });
  shape("polyline", {
    points: coords(2).join(" "),
    fill: "none",
    stroke: "#54dfb4",
    "stroke-width": 3,
  });
  let lastY = 0;
  for (const i of [4, 2, 0]) {
    const yy = Math.max(lastY + 17, y(band[i]) + 5);
    lastY = yy;
    shape(
      "text",
      { x: 670, y: yy, fill: i === 2 ? "#54dfb4" : "#c5d3dd", "font-size": "15" },
      fmt(band[i]),
    );
  }
  shape("text", { x: 12, y: 229, fill: "#96a9b9", "font-size": "14" }, "Start");
  shape("text", { x: 600, y: 229, fill: "#96a9b9", "font-size": "14" }, "Day " + v.days);
  area.append(svg);
  stats(area, [
    ["5th percentile", fmt(band[0])],
    ["Median", fmt(band[2])],
    ["95th percentile", fmt(band[4])],
    ["Paths", fmt(v.paths, 0)],
  ]);
  area.append(
    el(
      "p",
      "muted",
      "Historical scenarios through " +
        v.date +
        ". Shading shows the middle 50% and 90% of paths. Excludes fees, FX and unseen shocks.",
    ),
  );
}

function spark(prices) {
  if (!prices?.length) return null;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg"),
    path = document.createElementNS(ns, "polyline");
  svg.setAttribute("viewBox", "0 0 94 28");
  svg.setAttribute("aria-label", "Last " + prices.length + " closes");
  svg.classList.add("spark");
  const min = Math.min(...prices),
    range = Math.max(...prices) - min;
  path.setAttribute(
    "points",
    prices
      .map(
        (p, i) =>
          1 +
          (i * 92) / Math.max(1, prices.length - 1) +
          "," +
          (range ? 25 - ((p - min) * 22) / range : 14),
      )
      .join(" "),
  );
  path.setAttribute("stroke", prices.at(-1) >= prices[0] ? "#51dbac" : "#fb817f");
  path.setAttribute("fill", "none");
  path.setAttribute("stroke-width", "1.75");
  svg.append(path);
  return svg;
}
function quoteList(parent, a) {
  const rows = a.quotes;
  if (a.compare || a.scan) {
    const card = block(parent, a.scan ? "Candidate comparison" : "Comparison");
    if (a.metrics) stats(card, a.metrics);
    const headers = ["Ticker", "Price", "21 days", "63 days", "RSI", "ATR %"];
    if (a.scan) headers.splice(2, 0, "Recent closes");
    table(
      card,
      headers,
      rows.map((q) => {
        const result = [
          btn(q.symbol, () => ask(q.symbol + " chart"), "inline"),
          fmt(q.price) + " " + q.ccy,
          el("span", sign(q.month), pct(q.month)),
          el("span", sign(q.strength), pct(q.strength)),
          fmt(q.rsi, 1),
          q.atr ? fmt((q.atr / q.price) * 100, 1) + "%" : "—",
        ];
        if (a.scan) result.splice(2, 0, spark(q.recent));
        return result;
      }),
    );
    if (a.scan)
      card.append(
        el(
          "small",
          "",
          a.scan.scanned +
            " stocks checked · Ranked by 21-session return relative to ATR as a percentage of price.",
        ),
      );
  }
  for (const [i, q] of rows.entries()) {
    const info = el("details", "quote");
    const title = el("summary", "row");
    title.append(
      el("small", "", "[" + (i + 1) + "]"),
      el("strong", "", q.symbol),
      el("span", "", q.name || q.trend),
      el("small", "", q.date + " · " + q.status),
    );
    if (q.challenge) title.append(el("span", "risk", q.challenge));
    info.append(
      title,
      el(
        "small",
        "",
        fmt(q.price) + " " + q.ccy + "  ·  " + q.trend + (q.sector ? "  ·  " + q.sector : ""),
      ),
    );
    if (q.case) info.append(el("p", "", q.case));
    if (q.earnings) info.append(el("p", "warn", "Earnings on file · " + q.earnings));
    parent.append(info);
  }
}
function breadth(parent, a) {
  if (!a.regions?.length) {
    if (a.breadth) parent.append(el("p", "breadth", a.breadth));
    return;
  }
  const summary = el("div", "regions");
  for (const r of a.regions) {
    const b = block(summary, r.name + " · " + r.total + " stocks", r.date);
    for (const [label, value] of [
      ["Above 50-day average", r.above],
      ["Advanced", r.advanced],
    ]) {
      const row = el("div", "row"),
        bar = el("div", "track");
      const fill = el("div", "fill");
      fill.style.width = value + "%";
      if (value < 50) fill.style.background = "#f49b83";
      row.append(el("span", "", label), el("b", "", fmt(value, 0) + "%"));
      bar.append(fill);
      b.append(row, bar);
    }
  }
  parent.append(summary);
}
function showCosts(parent, c) {
  const card = block(parent, "Usage", c.summary);
  if (c.calls.length)
    table(
      card,
      ["Tool", "Model", "Receipt", "USD"],
      c.calls.map((x) => [x.task, x.model, "#" + x.id, x.usd || "pending"]),
    );
  if (c.requests.length) table(card, ["Source", "Successful requests today (UTC)"], c.requests);
  card.append(
    el("small", "", "EODHD request counts exclude cache hits and can differ from quota units."),
  );
}
function news(parent, n) {
  const card = block(
    parent,
    n.symbol + " · " + (n.source || "EODHD"),
    n.retrieved.slice(0, 16).replace("T", " ") + " UTC" + (n.cached ? " · Cached" : ""),
  );
  const facts = [];
  if (valid(n.polarity))
    facts.push(["Headline tone", fmt(n.polarity, 3), sign(n.polarity)], ["Scored articles", n.n]);
  if (n.score)
    facts.push(
      ["Sentiment · " + n.score.date, fmt(n.score.value, 3), sign(n.score.value)],
      ["Mentions", n.score.count],
    );
  if (facts.length) stats(card, facts);
  if (n.related)
    card.append(el("small", "", "Related coverage. These titles do not name the company."));
  for (const x of n.news) {
    const line = el("div", "story");
    line.append(el("small", "", "[" + x.ref + "] " + x.date), link(x.title, x.url));
    card.append(line);
  }
  if (!n.news.length) card.append(el("p", "warn", "No recent headlines returned."));
}
function insertMessage(item, before = null) {
  const { id, question, body: a } = item;
  const turn = el("article", "turn");
  if (a.artifact?.network?.length) drawNetwork(turn, a.artifact.network);
  deleteButton(turn, item);
  feed.insertBefore(turn, before);
  if (a.insights) {
    turn.append(el("h2", "", a.lead));

    for (const x of a.insights) renderInsight(turn, x);
    return turn;
  }
  if (a.deskView) {
    renderInsight(turn, a.deskView);
    modelComment(turn, a);
    costTrail(turn, item);
    return turn;
  }
  if (a.shipping) {
    renderShippingReport(turn, a);
    modelComment(turn, a);
    costTrail(turn, item);
    return turn;
  }
  if (a.computer) {
    renderBrief(turn, item);
    if (a.next) turn.append(el("p", "muted", a.next));
    costTrail(turn, item);
    return turn;
  }
  if (a.kind === "chat" && !a.answer && !a.model_error)
    turn.append(
      el(
        "p",
        "warn",
        statusInfo.mode === "tools"
          ? "Select a model for open-ended questions. You can still ask for a chart, fundamentals or a simulation."
          : "Local model unavailable. Try retry or ask for a data tool.",
      ),
    );
  if (a.lead) turn.append(el("h2", "", a.lead));
  if (a.warning) turn.append(el("p", "warn", a.warning));
  breadth(turn, a);
  for (const [i, c] of (a.charts || []).entries()) plotCard(turn, c, id, i);
  if (a.quotes?.length && (!a.charts || a.compare || a.scan)) quoteList(turn, a);
  for (const v of a.simulations || []) simulation(turn, v);
  for (const f of a.funds || []) financials(turn, f);
  for (const n of a.news || []) news(turn, n);
  for (const [i, p] of (a.papers || []).entries()) {
    const box = el("div", "story");
    box.append(
      link("[" + (i + 1) + "] " + p.title, p.url),
      el(
        "small",
        "",
        [p.year, p.author, p.venue, p.cited + " citations", p.oa ? "Open access" : ""]
          .filter(Boolean)
          .join(" · "),
      ),
    );
    if (p.abstract) {
      const d = el("details");
      d.append(el("summary", "", "Abstract"), el("p", "", p.abstract));
      box.append(d);
    }
    turn.append(box);
  }
  if (a.literature)
    turn.append(
      el(
        "small",
        "",
        a.literature.cached
          ? "Cached OpenAlex results"
          : "OpenAlex allowance usage · " +
              (a.literature.cost != null ? "$" + a.literature.cost : "unknown"),
      ),
    );
  if (a.drafts) {
    const d = a.drafts,
      box = el("details", "block");
    box.open = !a.scan;
    box.append(
      el("summary", "", "Draft levels" + (valid(d.risk) ? " · €" + fmt(d.risk) + " at stops" : "")),
    );
    table(
      box,
      ["Symbol", "Entry", "Stop", "Target", "Shares", "Risk €"],
      d.plans.map((x) => [
        x.symbol + " · " + x.ccy,
        fmt(x.entry),
        fmt(x.stop),
        fmt(x.target),
        x.block ? "Skip" : x.qty,
        fmt(x.risk),
      ]),
    );
    for (const x of d.plans) if (x.block) box.append(el("p", "warn", x.symbol + " · " + x.block));
    if (valid(d.capital))
      box.append(
        el("p", "", "€" + fmt(d.capital) + " committed · €" + fmt(d.prefs.equity) + " budget"),
      );
    box.append(el("small", "", d.notice));
    turn.append(box);
  }
  if (a.book) {
    const b = a.book;
    const box = block(turn, "Trade journal");
    stats(box, [
      ["Reserved", "€" + fmt(b.totals.capital)],
      ["Risk at stops", "€" + fmt(b.totals.risk)],
      ["Realized", "€" + fmt(b.totals.realized)],
    ]);
    if (b.trades.length)
      table(
        box,
        ["Plan", "Status", "Qty", "Entry", "Stop", "Target"],
        b.trades.map((t) => [
          "#" + t.id + " " + t.symbol,
          t.status,
          t.qty,
          fmt(t.entry),
          fmt(t.stop),
          fmt(t.target),
        ]),
      );
    else box.append(el("small", "", "No recorded trades."));
  }
  for (const v of a.tests || []) testCard(turn, v);
  modelComment(turn, a);
  if (a.sources && (!a.charts || a.scan || a.funds || a.simulations))
    turn.append(el("p", a.kind === "help" ? "note" : "sources", a.sources));
  if (a.next) turn.append(el("p", "muted", a.next));
  costTrail(turn, item);
  const sym =
    a.charts?.[0]?.quote.symbol || a.funds?.[0]?.quote.symbol || a.simulations?.[0]?.symbol;
  if (sym && !a.scan && !a.charts?.[0]?.quote.priceOnly)
    choices(
      turn,
      [
        [a.charts ? "Fundamentals" : "Chart", sym + (a.charts ? " fundamentals" : " chart")],
        ["News", sym + " news"],
        ["5-day simulation", sym + " simulate 5 days"],
      ].filter(
        (x) =>
          !(statusInfo.demo && x[0] === "News") && !(a.simulations && x[0] === "5-day simulation"),
      ),
    );
  return turn;
}

$("menu").onclick = () =>
  rail(
    innerWidth < 800
      ? !$("shell").classList.contains("drawer")
      : $("shell").classList.contains("fold"),
  );
$("shade").onclick = () => rail(false);

$("spend").onclick = () => ask("costs");

$("model").onclick = chooseModel;
$("close-settings").onclick = () => $("settings").close();
$("composer").onsubmit = (e) => {
  e.preventDefault();
  if (pending) return;
  const t = $("question");
  const text = t.value;
  t.value = "";
  t.style.height = "";
  ask(text, computerMode);
};
$("question").oninput = (e) => {
  const t = e.target;
  updateHint();
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 124) + "px";
};
$("question").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
};
scope.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    scope.querySelector(".expanded")?.classList.remove("expanded");
    if (innerWidth < 800) rail(false);
  }
});
window.addEventListener("resize", () => {
  if (innerWidth >= 800) $("shade").hidden = true;
});
function modelComment(turn, a) {
  if (a.fallback) turn.append(el("small", "warn", a.fallback));
  if (a.answer) {
    const note = el("div", "take");
    note.append(
      el("small", "", a.model?.id?.split("/").pop() || "Commentary"),
      el("p", "", a.answer),
    );
    turn.append(note);
  }
  if (a.model_error || a.commentary_omitted)
    turn.append(
      el("p", "warn", a.model_error || "Model ranking omitted. See the calculated figures."),
    );
}
function costTrail(turn, item) {
  const { id, body: a } = item;
  const trail = ["#" + id, item.at.slice(0, 16).replace("T", " ") + " UTC"];
  if (a.model?.receipt)
    trail.push(
      "OpenRouter #" +
        a.model.receipt +
        " · " +
        (a.model.usd == null ? "pending" : "$" + a.model.usd),
    );
  else if (a.model) trail.push("Local · $0");
  if (a.eodhd_requests) trail.push("EODHD × " + a.eodhd_requests);
  turn.append(el("div", "trail", trail.join("   ·   ")));
}
let computerMode = false;

function examples() {
  const s = statusInfo;
  const available = Array.from(
    new Set(
      [...(s.focus || []), ...(s.shortlist || []), ...(s.examples || []), s.sample].filter(Boolean),
    ),
  );
  if (activeDesk === "fr") return [available[0] || "MC.PA", available[1] || "AIR.PA"];
  return [available[0] || "AAPL.US", available[1] || "MSFT.US"];
}

function isSwingReview(text) {
  return (
    activeDesk !== "shipping" &&
    /^(?:please\s+)?(?:research|review|analyse|analyze|assess|compare|run|prepare|generate)\b/i.test(
      text.trim(),
    ) &&
    /\b(?:swing|full report|full review|in depth|multi.step)\b/i.test(text) &&
    !/\bshorts?\b/i.test(text)
  );
}
function selectMode(computer) {
  computerMode = computer;
  $("news-option").hidden = !computer || statusInfo.demo;
  if (!computer) $("include-news").checked = false;
  $("question").placeholder = computer
    ? "Describe a swing review…"
    : "Ask the " + deskTitles[activeDesk] + " desk…";
  updateHint();
}
function updateHint() {
  const s = statusInfo;
  const news =
    computerMode &&
    !s.demo &&
    ($("include-news").checked ||
      /\b(news|articles|headlines|sentiment|catalysts?)\b/i.test($("question").value));
  const paid = ["auto", "flash"].includes(s.mode);
  $("safety").textContent = computerMode
    ? (news ? "EODHD quota · " : "") + (paid ? "Up to 1 paid review" : "$0 model fees")
    : "Check dates and model commentary";
  $("safety").classList.toggle("warn", computerMode && (news || paid));
}
function draftQuestion(q, computer = false) {
  if (pending) return;
  if ($("guide").open) $("guide").close();
  if (innerWidth < 800) rail(false);
  selectMode(computer);
  const input = $("question");
  input.value = q;
  input.dispatchEvent(new Event("input"));
  input.focus();
  input.setSelectionRange(q.length, q.length);
}

function catalogue() {
  const s = statusInfo,
    [x, y] = examples();
  const liveSymbol = !s.demo && !s.hasKey && s.examples?.includes("AAPL.US") ? "AAPL.US" : x;
  const net = s.demo
    ? "Unavailable in demo"
    : s.hasKey
      ? "EODHD quota"
      : liveSymbol === "AAPL.US"
        ? "Demo access"
        : "Needs key";
  const rows = [];
  entry("Desk insights", "Morning digest", "digest");
  if (activeDesk === "shipping") {
    entry("Desk insights", "Validation protocol", "What would invalidate this hypothesis?");
  } else {
    entry("Desk insights", "Long proposals", "Why these longs?");
    entry("Desk insights", "Short proposals", "Why these shorts?");
    entry("Desk insights", "Daily prices and factors", "daily prices");
    entry("Desk insights", "Technical levels and pinned theses", "trend review");
    if (activeDesk === "fr") entry("Desk insights", "Opening review", "opening review");
    entry("Desk insights", "Past outcomes", "past outcomes");
  }
  entry("Desk insights", "Followed insights", "followed");
  function entry(group, label, prompt, badge = "Local data", computer = false, requires = false) {
    rows.push({ group, label, prompt, badge, computer, requires });
  }
  const multi = "Swing review · one report";
  entry(
    multi,
    "Screen, chart, simulate and backtest",
    "Find three longs for five days",
    "Report",
    true,
  );
  entry(multi, "Research one stock", "Review " + x + " for a 5-session swing", "Report", true);
  entry(
    multi,
    "Compare two stocks and their risks",
    "Compare " + x + " and " + y + " over 5 days",
    "Report",
    true,
  );
  entry(
    multi,
    "Add headlines and sentiment",
    "Research " + liveSymbol + " with news and sentiment",
    net,
    true,
    s.demo,
  );
  const charts = "Prices & analysis";
  entry(charts, "Interactive candlesticks", x + " daily candles");
  entry(charts, "Intraday chart", liveSymbol + " 15m candles", net, false, s.demo);
  entry(charts, "TradingView chart · download HTML", "tv " + x + " weekly");
  entry(charts, "Financial statements and ratios", x + " fundamentals");
  entry(
    charts,
    "Update valuation multiples",
    liveSymbol + " latest fundamentals",
    net,
    false,
    s.demo,
  );
  entry(charts, "Monte Carlo simulation", x + " simulate 5 days 10000 paths");
  entry(charts, "Backtest a breakout", x + " breakout backtest 5 days");
  entry(charts, "Backtest a pullback", x + " pullback backtest 5 days");
  const lists = "Swing setups";
  entry(lists, "Long shortlist", "Find three longs for five days");
  entry(lists, "Screen this market", "Find three breakout setups for 5 days");
  entry(
    lists,
    "Compare stocks",
    s.shortlist?.length > 1 ? "Compare the first two" : "Compare " + x + " and " + y,
  );
  if (s.shortlist?.length > 1)
    entry(lists, "Follow up on the shortlist", "Chart the second one", "In context");
  entry(lists, "Draft position sizes", "Size " + x + " for €10000", "Hypothetical");
  const read = "Markets & sources";
  entry(
    read,
    "Market breadth, news and sentiment",
    "pulse",
    s.demo ? "Breadth only" : s.hasKey ? "EODHD quota" : "Public coverage",
  );
  entry(read, "Company news only", "pulse " + liveSymbol + " only", net, false, s.demo);
  entry(read, "Search academic papers", "OpenAlex short term reversal", "Public query");
  entry(
    read,
    "Review citations",
    "sources",
    s.latest ? "In context" : "After research",
    false,
    !s.latest,
  );
  const journal = "Manual journal · no broker access";
  entry(journal, "View positions", "book", "Read only");
  entry(journal, "Check or change limits", "risk limits", "Interactive");
  entry(journal, "Record draft entries", "save plans", "Review first");
  for (const [name, query] of [
    ["Record a fill", "fill"],
    ["Adjust a stop", "trail"],
    ["Record an exit", "exit"],
    ["Cancel a plan", "cancel"],
  ]) {
    entry(journal, name, query + " 1", "Edit plan ID");
  }
  const history = "Saved research";
  entry(history, "Saved artifacts", "artifacts", "Archive");
  if (s.latest) entry(history, "Last answer", "show " + s.latest, "Archive");
  entry(history, "Start fresh", "new", "Local");
  const settings = "Setup & usage";
  entry(settings, "Model costs and EODHD requests", "costs", "Ledger");
  entry(settings, "Choose a model", "models", modes[s.mode]);
  entry(settings, "Reload local daily snapshot", "refresh", "Local files");
  entry(
    settings,
    "Connect to EODHD",
    "connect",
    s.demo ? "Unavailable in demo" : "Private input",
    false,
    s.demo,
  );
  if (!s.lockedAI) entry(settings, "Retry local Qwen", "retry", "Local");
  return rows;
}
function showCommands() {
  const box = $("catalogue"),
    search = $("lookup").value.toLowerCase().trim().replace(/^\//, "").split(/\s+/);
  box.replaceChildren();
  let group;
  for (const row of catalogue()) {
    const { label, prompt, badge, computer, requires } = row;
    const content = [row.group, label, prompt, badge].join(" ").toLowerCase();
    if (!search.every((word) => content.includes(word))) continue;
    if (group !== row.group) {
      group = row.group;
      box.append(el("h4", "", group));
    }
    const action = btn("", () => draftQuestion(prompt, computer), "example");
    action.disabled = requires;
    const left = el("span");
    left.append(el("strong", "", label), el("small", "muted", prompt));
    action.append(left, el("span", "badge" + (computer ? " ai" : ""), badge));
    box.append(action);
  }
  if (!box.children.length)
    box.append(el("p", "muted", "No matching command. Try chart, news, risk or costs."));
  box.scrollTop = 0;
}
function helpMenu() {
  if (pending || !loaded || scope.querySelector("dialog[open]")) return;
  const s = statusInfo;
  if (innerWidth < 800) rail(false);
  $("guide-status").textContent = [
    s.modelDown && s.mode === "local" ? "Qwen offline" : modes[s.mode],
    s.demo ? "Synthetic data" : s.hasKey ? "EODHD key set" : "Limited data access",
    "$" + s.day + " today (UTC)" + (s.pending ? " + pending" : ""),
  ].join(" · ");
  $("lookup").value = "";
  showCommands();
  $("guide").showModal();
  $("lookup").focus();
}
$("lookup").oninput = showCommands;
$("lookup").onkeydown = (e) => {
  if (e.key === "Enter" && !e.isComposing) {
    e.preventDefault();
    $("catalogue").querySelector("button:enabled")?.click();
  }
};
$("close-guide").onclick = () => $("guide").close();
$("commands").onclick = $("help").onclick = helpMenu;

$("include-news").onchange = updateHint;
scope.addEventListener("keydown", (e) => {
  if (e.isComposing || scope.querySelector("dialog[open]") || pending || !loaded) return;
  const empty = !/INPUT|TEXTAREA/.test(e.target.tagName) || !e.target.value;
  if (
    ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") ||
    (empty && ["/", "?"].includes(e.key) && !e.altKey && !e.ctrlKey && !e.metaKey)
  ) {
    e.preventDefault();
    helpMenu();
  }
});

function stepList(plan, done) {
  const list = el("ol", "steps");
  for (const [i, name] of plan.entries()) {
    const row = el("li", done[i] ? "checked" : i === done.length ? "working" : "");
    row.append(el("span", "step-no", done[i] ? "✓" : i + 1), el("span", "", name));
    if (done[i]) row.append(el("small", "muted", done[i].result));
    list.append(row);
  }
  return list;
}
async function runComputer(turn, text, source) {
  let r = await post("/api/dialog", {
    op: "research",
    ...source,
    area: activeDesk,
    text,
    news: $("include-news").checked,
  });
  const panel = block(turn, "", "", "running");
  let cancelled = false;
  const stop = btn(
    "Stop after this step",
    () => {
      cancelled = true;
      stop.disabled = true;
      stop.textContent = "Stopping…";
    },
    "chip",
  );
  const status = el("strong");
  const header = el("div", "dialogtop");
  header.append(status, stop);
  panel.append(header);
  try {
    while (r.progress) {
      const { plan, done, token, calls } = r.progress;
      status.textContent =
        "Review · " +
        (done.length + 1) +
        " of " +
        plan.length +
        (calls ? " · EODHD × " + calls : "");
      if (done.length + 1 === plan.length) stop.hidden = true;
      panel.replaceChildren(header, el("p", "muted", plan[done.length] || "Saving…"));
      $("busy").textContent = plan[done.length] + "…";
      await new Promise((resolve) => setTimeout(resolve, 0));
      r = await post("/api/dialog", { op: "advance", token, cancel: cancelled });
    }
  } finally {
    panel.remove();
  }
  if (r.stopped)
    r.note = "Stopped. No brief was saved. Completed requests still count toward usage.";
  return r;
}

function testCard(parent, v) {
  const n = v.trades.length;
  const box = block(
    parent,
    v.symbol + " · " + v.rule + " backtest",
    v.first + " → " + v.last + " · " + n + " closed trades · " + v.days + " sessions maximum",
  );
  stats(box, [
    ["Compounded", n ? pct(v.net) : "—"],
    ["Buy and hold", pct(v.hold)],
    ["Drawdown", n ? pct(v.dd) : "—"],
    ["Profitable", n ? v.wins + " of " + n : "—"],
  ]);
  box.append(
    el(
      "small",
      "",
      "Historical next-open entries · " +
        v.bps +
        " bps per side · excludes ongoing trades, FX and taxes. Selection bias applies.",
    ),
  );
  if (n)
    table(
      box,
      ["Last entries", "Exit", "Reason", "Return"],
      v.trades
        .slice(-5)
        .reverse()
        .map((t) => [t.entryDay, t.exitDay, t.reason, pct(t.pct)]),
    );
  else
    box.append(
      el("p", "warn", "No closed trades for this rule. There is no performance estimate."),
    );
}

function renderBrief(parent, item) {
  const a = item.body,
    report = a.computer,
    quotes = a.quotes;
  const label = el("div", "brief-label");
  label.append(
    el("strong", "", "Swing review"),
    el(
      "span",
      "muted",
      (report.demo ? "Simulation · " : "") +
        report.steps.length +
        " steps · " +
        (a.model?.receipt
          ? a.model.usd == null
            ? "Cost pending"
            : "$" + a.model.usd + " review"
          : a.model_error
            ? "Check costs"
            : "$0 model fees"),
    ),
  );
  if (a.eodhd_requests) label.append(el("span", "muted", "EODHD × " + a.eodhd_requests));
  parent.append(label, el("h2", "", a.lead));
  const log = el("details", "run-log");
  log.append(
    el("summary", "", "Research steps and sources"),
    stepList(
      report.steps.map((x) => x.name),
      report.steps,
    ),
  );
  log.append(el("p", "muted", a.sources));
  if (a.scan) {
    log.append(
      el(
        "p",
        "muted",
        a.scan.scanned +
          " stocks checked · " +
          a.scan.matched +
          " matched · " +
          quotes.length +
          " shown",
      ),
    );
    const rejected = Object.entries(a.scan.rejected || {});
    if (rejected.length) table(log, ["Screen exclusions", "Stocks"], rejected);
  }
  if (quotes.length) {
    table(
      log,
      ["Observation", "Daily close", "Coverage", "Financials"],
      quotes.map((q, i) => [
        "[" + (i + 1) + "] " + q.symbol,
        q.date,
        q.status,
        q.fundDate || "Date unavailable",
      ]),
    );
    breadth(log, a);
  }
  const rows = quotes.map((q, i) => {
    const sym = q.symbol,
      v = a.simulations.find((x) => x.symbol === sym),
      test = a.tests.find((x) => x.symbol === sym),
      f = a.funds.find((x) => x.quote.symbol === sym);
    const change = v && v.spot > 0 ? 100 * (v.band.at(-1)[2] / v.spot - 1) : null;
    return { q, i, v, test, f, change };
  });
  if (!quotes.length) {
    log.open = true;
    parent.append(log);
    return;
  }
  const summary = block(parent, "", "", "brief");
  const dates = [...new Set(quotes.map((q) => q.date))].sort();
  const meta = [
    a.scan
      ? a.scan.matched + " matches in " + fmt(a.scan.scanned, 0) + " stocks"
      : quotes.length + (quotes.length > 1 ? " stocks" : " stock"),
    "Daily close " + dates.join(" / "),
    fmt(report.paths, 0) + " paths per simulation",
  ];
  summary.append(el("small", "muted", meta.join(" · ")));
  if (a.scan && quotes.length < a.scan.count)
    summary.append(
      el(
        "p",
        "warn",
        quotes.length + " of " + a.scan.count + " requested names passed all filters.",
      ),
    );
  if (a.metrics?.length) stats(summary, a.metrics);
  else {
    const q = quotes[0];
    stats(summary, [
      ["Close", fmt(q.price) + " " + q.ccy],
      ["21 sessions", pct(q.month), sign(q.month)],
      ["63 sessions", pct(q.strength), sign(q.strength)],
      ["ATR / price", q.atr ? fmt((q.atr / q.price) * 100, 1) + "%" : "—"],
    ]);
  }
  const downside = rows
    .filter((r) => r.v && r.v.spot > 0)
    .map((r) => ({ name: r.q.symbol, change: 100 * (r.v.band.at(-1)[0] / r.v.spot - 1) }));
  if (downside.length === rows.length) {
    const worst = Math.min(...downside.map((x) => x.change));
    const which = downside
      .filter((x) => fmt(x.change, 1) === fmt(worst, 1))
      .map((x) => x.name)
      .join(" and ");
    const note = el("p", "finding");
    note.append(
      el("strong", "", "Downside scenario  "),
      (downside.length === 1 ? "The" : "The lowest") +
        " simulated 5th-percentile return was " +
        pct(worst) +
        " for " +
        which +
        ". About 1 in 20 paths for " +
        (downside.length === 1 ? "this stock" : "each stock") +
        " ended below its own 5th percentile.",
    );
    summary.append(note);
  }
  const detail = el("div", "brief-detail");
  function inspect(row, scroll = false) {
    for (const node of detail.querySelectorAll(".chart")) {
      views.get(node)?.();
      views.delete(node);
    }
    detail.replaceChildren();
    for (const [i, b] of summary.querySelectorAll(".inspect").entries())
      b.setAttribute("aria-pressed", String(i === row.i));
    const { q, i, v, test, f } = row;
    const head = el("div", "conclusion");
    head.append(
      el("strong", "", "[" + (i + 1) + "] " + q.symbol + " · " + (q.name || q.trend)),
      el("span", "muted", [q.sector, q.date, q.status].filter(Boolean).join(" · ")),
    );
    detail.append(head);
    if (q.case) detail.append(el("p", "", q.case));
    if (q.challenge) detail.append(el("p", "counter", q.challenge));
    if (q.earnings) detail.append(el("p", "warn", "Earnings on file · " + q.earnings));
    const content = el("div", "evidence");
    detail.append(content);
    const idx = a.charts.findIndex((c) => c.quote.symbol === q.symbol);
    if (idx >= 0) plotCard(content, a.charts[idx], item.id, idx);
    if (v) simulation(content, v);
    if (f) financials(content, f);
    if (test) testCard(content, test);
    if (scroll) detail.scrollIntoView({ block: "nearest" });
  }
  table(
    summary,
    ["Ticker", "Setup", "21 days", "Median*", "Below start*", "Rule · wins"],
    rows.map((row) => {
      const { q, i, v, test, change } = row;
      const move = el("div", "move");
      move.append(el("span", sign(q.month), pct(q.month)));
      if (q.recent?.length) move.append(spark(q.recent));
      return [
        btn("[" + (i + 1) + "] " + q.symbol, () => inspect(row, true), "inspect"),
        q.trend,
        move,
        pct(change),
        v ? fmt(v.loss, 1) + "%" : "—",
        test
          ? test.rule +
            " · " +
            (test.trades.length ? test.wins + "/" + test.trades.length : "no trades")
          : "—",
      ];
    }),
  );
  summary.append(
    el(
      "small",
      "muted",
      "* " +
        report.days +
        "-session simulated returns. Below start is the share of paths ending lower. Historical scenarios do not predict future returns.",
    ),
  );
  if (!report.news && !report.demo)
    summary.append(
      el("small", "muted", "News excluded. Verify earnings dates and overnight events separately."),
    );
  if (report.gaps.length) {
    const gaps = el("details", "gaps");
    gaps.open = !report.demo;
    gaps.append(el("summary", "", report.gaps.length + " missing or incomplete checks"));
    for (const g of report.gaps) gaps.append(el("p", "warn", g));
    summary.append(gaps);
  }
  if (a.answer || a.model_error || a.commentary_omitted) modelComment(summary, a);
  parent.append(log);
  if (a.news?.length) {
    const coverage = el("details", "coverage");
    coverage.open = true;
    coverage.append(
      el(
        "summary",
        "",
        "Headlines & sentiment · " + a.news.reduce((s, n) => s + n.news.length, 0) + " stories",
      ),
    );
    for (const n of a.news) news(coverage, n);
    parent.append(coverage);
  }
  parent.append(detail);
  inspect(rows[0]);
  const follow = el("div", "chips");
  if (rows.length > 1)
    follow.append(btn("Chart the second", () => ask(quotes[1].symbol + " chart"), "chip"));
  if (!report.demo && !report.news)
    follow.append(
      btn(
        "Check news",
        () => draftQuestion("pulse " + quotes.map((q) => q.symbol).join(" ")),
        "chip",
      ),
    );
  follow.append(
    btn(
      "Refine research",
      () => {
        draftQuestion(item.question, true);
        $("include-news").checked = report.news;
        updateHint();
      },
      "chip",
    ),
  );
  parent.append(follow);
}
