"use strict";
const $ = (q) => document.querySelector(q);
const icons = {
  refresh: "M20 6v5h-5 M20 11a8 8 0 1 0-2 6",
  station: "M3 19V5m0 14h18M6 15l4-6 4 3 6-8",
  home: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  scan: "M3 9V4h5 M16 4h5v5 M3 15v5h5 M21 15v5h-5 M3 12h18",
  study: "M4 20V4h12l4 4v12z M15 4v5h5 M8 12h8 M8 16h6",
  lab: "M9 3h6 M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3 M7 14h10",
  settings: "M3 7h3m4 0h11 M3 17h11m4 0h3 M6 5h4v4H6z M14 15h4v4h-4z",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  talk: "M4 4h16v13H9l-5 4z M8 9h8 M8 13h5",
  plus: "M12 5v14 M5 12h14",
  X: "M6 6l12 12M18 6L6 18",
  expand: "M4 9V4h5 M15 4h5v5 M4 15v5h5 M20 15v5h-5",
  pause: "M9 5v14 M15 5v14",
  play: "M7 5l11 7-11 7z",
  chev: "M6 9l6 6 6-6",
  layers: "M12 3L2 8l10 5 10-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  bars: "M5 6v12 M12 2v20 M19 6v13 M3 9h4v5H3z M10 6h4v8h-4z M17 10h4v6h-4z",
};
const icon = (n, s = 16) =>
  '<svg aria-hidden="true" width="' +
  s +
  '" height="' +
  s +
  '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="' +
  icons[n] +
  '"/></svg>';
const btn = (action, text, cls = "", title = "") =>
  '<button type="button" class="' +
  cls +
  '" data-go="' +
  action +
  '" ' +
  (title ? 'aria-label="' + title + '" title="' + title + '"' : "") +
  ">" +
  text +
  "</button>";
const fmt = (n, d = 2) =>
  !Number.isFinite(n)
    ? "N/A"
    : n.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const dateFmt = (sec) => new Date(sec * 1000).toISOString().slice(11, 19);
// Preserve at least two significant digits for sub-unit prices.
const priceDigits = (n) => (n > 0 && n < 1 ? Math.min(8, Math.max(4, 1 - Math.floor(Math.log10(n)))) : 2);
const priceText = (n) => (n > 0 && n < 1e-8 ? n.toExponential(2) : fmt(n, priceDigits(n)));
const pct = (x) => (!Number.isFinite(x) ? "N/A" : (x >= 0 ? "+" : "") + x.toFixed(2) + "%");
const color = (x) => (x >= 0 ? "up" : "down");
const tint = (x) => (x >= 0 ? "#54e2b3" : "#ff7f8a");
const tabs = (prefix, choices, selected, cls = "seg") =>
  '<div class="' +
  cls +
  '">' +
  choices
    .map((t) => btn(prefix + t, t, (t === selected ? "on " : "") + (t === "1H" ? "split" : "")))
    .join("") +
  "</div>";
function equityPlot(a, b) {
  const hi = Math.max(...a, ...b, 101),
    lo = Math.min(...a, ...b, 99),
    y = (x) => 135 - (122 * (x - lo)) / (hi - lo),
    points = (v) =>
      v
        .map((q, j) => (8 + (324 * j) / Math.max(1, v.length - 1)).toFixed(2) + "," + y(q).toFixed(2))
        .join(" ");
  return (
    '<svg class="equity" aria-label="Strategy and buy and hold equity curves" viewBox="0 0 340 145" preserveAspectRatio="none">' +
    [lo, (lo + hi) / 2, hi].map((q) => '<path stroke="#283342" d="M8 ' + y(q) + 'h324"/>').join("") +
    '<path stroke="#697a92" stroke-dasharray="3,4" d="M8 ' +
    y(100) +
    'h324"/><polyline fill="none" stroke="#859bbc" stroke-width="1.6" points="' +
    points(b) +
    '"/><polyline fill="none" stroke="#54e2b3" stroke-width="2.1" points="' +
    points(a) +
    '"/></svg>'
  );
}
function paperBody(ticker, frame, rows) {
  const results = StationMath.compare(rows, frame);
  const line = (n, value) =>
    '<div class="statline"><span>' + n + "</span><b>" + safeText(value) + "</b></div>";
  const card = ({ kind, r }, idx) => {
    const [name, rule] = StationMath.definitions[kind];
    let out =
      '<article><div class="between"><h3>' +
      name +
      "</h3>" +
      (idx === 0 && r?.last ? '<span class="paperflag">Newest</span>' : "") +
      "</div><p>" +
      rule +
      "</p>";
    if (!r)
      return (
        out +
        '<p class="amber">' +
        (kind !== "vw"
          ? "More completed bars needed."
          : "No complete VWAP history. Load hourly bars for this stock.") +
        "</p></article>"
      );
    const signal = r.last ? (r.last.enter ? "Buy · " : "Exit · ") + r.last.at : "No change yet";
    return (
      out +
      '<div class="curvekey"><span class="up">Strategy <b class="num">' +
      fmt(r.nav.at(-1)) +
      '</b></span><span class="blue">Buy &amp; hold <b class="num">' +
      fmt(r.hold.at(-1)) +
      "</b></span></div>" +
      equityPlot(r.nav, r.hold) +
      '<div class="curvekey sub"><span>' +
      safeText(r.from) +
      "</span><span>" +
      safeText(r.to) +
      "</span></div>" +
      line("Last signal", signal) +
      line(
        "At last close",
        r.missing
          ? "Data gap"
          : r.pending === true
            ? "Buy next open"
            : r.pending === false
              ? "Exit next open"
              : r.position
                ? "Holding"
                : "Cash",
      ) +
      line("Entries / exits", r.entries + " / " + r.exits) +
      line("Max drawdown", fmt(r.drawdown, 1) + "%") +
      (r.gaps ? "<p>" + r.gaps + " bars lack VWAP. Exposure carried forward without a new signal.</p>" : "") +
      "</article>"
    );
  };
  return (
    '<div class="paperwrap"><div class="between"><h2>' +
    safeText(ticker) +
    " · Strategy test</h2>" +
    tabs("lab:", ["1D", "1H"], frame) +
    '</div><p class="paperintro">What would 100 invested in this stock have become? Six rules run automatically. The newest signal appears first. Blue tracks buy and hold.</p><div class="papergrid">' +
    results.map(card).join("") +
    '</div><p class="smallprint">' +
    "Saved EODHD prices" +
    " · Signals at close, simulated fills at the next open. Long or cash. Gross price returns before fees, slippage, dividends and taxes. Session VWAP is estimated from hourly bars. Historical illustration only. No orders sent.</p></div>"
  );
}
const safeText = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
function miniLine(vals, ch) {
  if (!vals || vals.length < 2) return "<span></span>";
  const lo = Math.min(...vals),
    scale = 19 / (Math.max(...vals) - lo || 1),
    pts = vals
      .map((v, i) => ((76 * i) / (vals.length - 1) + 1).toFixed(1) + "," + (23 - scale * (v - lo)).toFixed(1))
      .join(" ");
  const col = ch == null ? "#8092aa" : tint(ch);
  return (
    '<svg aria-hidden="true" viewBox="0 0 78 28" preserveAspectRatio="none"><path fill="' +
    col +
    '15" d="M1 27 L' +
    pts +
    ' L77 27Z"/><polyline fill="none" stroke="' +
    col +
    '" stroke-width="1.45" points="' +
    pts +
    '"/></svg>'
  );
}
function dashboardView(model) {
  const { groups, headlines, calendar, overall, breadth, coverage, ai, asof } = model;
  const head = (title, tag) =>
    '<div class="head"><h2>' + safeText(title) + '</h2><span class="sub">' + safeText(tag) + "</span></div>";
  const digest = (s, generated = false) =>
    '<div class="briefline"><b>' +
    (generated ? "✦ AI" : "BRIEF") +
    "</b><span>" +
    safeText(s) +
    "</span></div>";
  const cl = (ch) => (ch == null || ch === 0 ? "sub" : color(ch));
  const change = (x, k) => (x == null ? "—" : k === 3 ? (x > 0 ? "+" : "") + x.toFixed(1) + " bp" : pct(x));
  function group(g, k) {
    const cells = g.rows
      .map(([name, value, ch, line], i) => {
        const right = '<span class="num change ' + cl(ch) + '">' + change(ch, k) + "</span>";
        return btn(
          "detail:" + k + "-" + i,
          "<span>" +
            safeText(name) +
            "</span>" +
            (k === 4 ? "" : miniLine(line, ch) + '<span class="num">' + safeText(value) + "</span>") +
            right,
          k === 4 ? "sectorCell" : "mktRow",
        );
      })
      .join("");
    return (
      "<section>" +
      head(g.title, g.tag) +
      '<div class="' +
      (k === 4 ? "heat" : "dashboardRows") +
      '">' +
      cells +
      "</div>" +
      digest(g.digest, g.ai) +
      "</section>"
    );
  }
  $("#dash").innerHTML =
    '<div class="between dash-intro"><div class="row"><h1>Market overview</h1><span class="chip">' +
    safeText(breadth) +
    '</span></div><div class="end"><span class="scope sub">' +
    safeText(asof) +
    "</span>" +
    btn("refreshBoard", icon("refresh", 14) + "Refresh", "stroke", "Refresh overview") +
    '</div></div><div class="summary"><b>' +
    (ai ? "✦ AI digest" : "Market digest") +
    "</b><span>" +
    safeText(overall) +
    '</span><span class="sub">' +
    safeText(coverage) +
    '</span></div><div class="markets">' +
    groups.slice(0, 4).map(group).join("") +
    '</div><div class="context">' +
    group(groups[4], 4) +
    "<section>" +
    head("Top news", headlines.tag) +
    '<div class="snippet">' +
    (headlines.rows
      .map(([stamp, title, by, tone], i) =>
        btn(
          "story:" + i,
          "<time>" +
            safeText(stamp) +
            "</time><span>" +
            toneLabel(title, tone) +
            "<small>" +
            safeText(by) +
            "</small></span>",
        ),
      )
      .join("") || '<p class="note">No recent headlines available.</p>') +
    "</div>" +
    digest(headlines.digest, headlines.ai) +
    "</section><section>" +
    head("Calendar", calendar.tag) +
    '<div class="schedule">' +
    (calendar.rows
      .map(([time, area, event, kind], i) =>
        btn(
          "event:" + i,
          "<time>" +
            safeText(time) +
            "</time><b>" +
            safeText(area) +
            "</b><span>" +
            safeText(event) +
            '</span><span class="sub">' +
            safeText(kind) +
            "</span>",
        ),
      )
      .join("") || '<p class="note">No scheduled events in this window.</p>') +
    "</div>" +
    digest(calendar.digest, calendar.ai) +
    "</section></div>";
  $("#dash")
    .querySelectorAll(".sectorCell")
    .forEach((el, i) => {
      const change = groups[4].rows[i][2];
      if (change == null) return;
      el.style.backgroundColor =
        "rgba(" +
        (change < 0 ? "228,77,104" : "42,189,145") +
        "," +
        Math.min(0.5, 0.1 + Math.abs(change) * 0.15) +
        ")";
      el.querySelector(".change").style.backgroundColor = "transparent";
    });
  const sector = groups[4].rows.filter((r) => Number.isFinite(r[2])),
    positive = sector.filter((r) => r[2] > 0).length;
  $("#sideMarkets").innerHTML =
    '<div class="sentinel"><button data-go="Dashboard"><h2>Market overview</h2><span class="blue">Open ↗</span></button><div class="between scope"><span>' +
    safeText(breadth) +
    "</span><span>" +
    (sector.length ? positive + " of " + sector.length + " sectors up" : "No sector data") +
    '</span></div><div class="dist">' +
    sector.map((r) => '<i class="' + (r[2] === 0 ? "neutral" : color(r[2])) + '"></i>').join("") +
    "</div><p>" +
    (ai ? '<b class="blue">✦ AI </b>' : "") +
    safeText(overall) +
    "</p>" +
    groups
      .slice(0, 3)
      .map((g, k) => {
        if (!g.rows.length) return "";
        const j = Math.max(
            0,
            g.rows.findIndex((r) => r[2] != null),
          ),
          r = g.rows[j];
        return btn(
          "detail:" + k + "-" + j,
          "<span>" +
            safeText(r[0]) +
            '</span><span class="num ' +
            cl(r[2]) +
            '">' +
            change(r[2], k) +
            "</span>",
        );
      })
      .join("") +
    "</div>";
}
const overlays = {
  "BB 20": "#7f9dc9",
  "SMA 20": "#76b1ff",
  "SMA 50": "#efbd76",
  "SMA 200": "#cc9bef",
  VWAP: "#48d7cd",
  Levels: "#b3c9df",
  Events: "#abcaff",
};
const enabled = new Set(Object.keys(overlays));
let chartRange = 88,
  chartEnd = 0;
function overlayButtons() {
  return (
    Object.entries(overlays)
      .map(([k, c]) => btn("overlay:" + k, "<i></i>" + k, enabled.has(k) ? "on" : "", "Toggle " + k))
      .join("") +
    btn("zoomIn", "+", "", "Zoom in") +
    btn("zoomOut", "−", "", "Zoom out") +
    btn("recent", "Latest", "", "Show latest bars")
  );
}
function paintChart(area, a, frame, events, caption, precision = 2) {
  if (!a.length) return;
  const isDay = frame === "1D",
    isWeek = frame === "1W",
    barTime = (b) => (isDay || isWeek ? b.day.slice(5) : b.t.slice(-5));
  const indicators = StationMath.indicators(a),
    markColors = Object.values(overlays);
  const wrapper = area.parentElement.querySelector(".overlaybar");
  if (wrapper) wrapper.remove();
  area.insertAdjacentHTML("beforebegin", '<div class="overlaybar">' + overlayButtons() + "</div>");
  area.parentElement
    .querySelectorAll(".overlaybar i")
    .forEach((el, i) => (el.style.background = markColors[i]));
  area.innerHTML =
    '<div class="chart_info"></div><div class="legend row"></div><div class="plot"><canvas aria-label="Candlesticks, moving averages and volume. Drag to pan."></canvas></div><div class="between caption"><span>' +
    safeText(caption) +
    '</span><span class="chartstamp"></span></div>';
  const cv = area.querySelector("canvas"),
    ctx = cv.getContext("2d"),
    scale = devicePixelRatio || 1;
  const up = "#48d7aa",
    down = "#ff7c89",
    grid = "#232a35",
    ink = "#96a5b9",
    w = cv.clientWidth,
    h = cv.clientHeight,
    r = w - (precision > 2 ? 79 : 65),
    top = 12,
    bottom = h * 0.7;
  if (w < 150 || h < 80) return;
  cv.width = w * scale;
  cv.height = h * scale;
  ctx.scale(scale, scale);
  const count = Math.max(16, Math.min(chartRange, Math.floor(w / 3)));
  chartEnd = Math.min(Math.max(0, chartEnd), Math.max(0, a.length - count));
  const stop = a.length - chartEnd,
    start = Math.max(0, stop - count),
    rows = a.slice(start, stop),
    n = rows.length,
    step = (r - 18) / Math.max(n, 12);
  const levels = enabled.has("Levels") ? StationMath.levels(rows) : [];
  const lines = [
    ["BB 20", "upper"],
    ["BB 20", "lower"],
    ["SMA 20", 20],
    ["SMA 50", 50],
    ["SMA 200", 200],
    ["VWAP", "vwap"],
  ].filter((x) => enabled.has(x[0]));
  const vals = lines.flatMap(([, k]) => indicators[k].slice(start, stop)).filter(Number.isFinite);
  const hi = Math.max(...rows.map((b) => b.h), ...vals),
    lo = Math.min(...rows.map((b) => b.l), ...vals),
    dy = Math.max((hi - lo) * 0.085, hi * 0.00005, 0.00001);
  const x = (i) => 10 + step * (i + 0.5),
    y = (p) => top + ((hi + dy - p) * (bottom - top)) / (hi - lo + 2 * dy),
    maxV = Math.max(1, ...rows.map((b) => b.v || 0));
  const cash = (v) => fmt(v, precision);
  function line(x1, y1, x2, y2, c, l = 1) {
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.strokeStyle = c;
    ctx.lineWidth = l;
    ctx.stroke();
  }
  function label(s, x, y, c = ink, align = "left") {
    ctx.font = "10.5px DejaVu Sans Mono,monospace";
    ctx.fillStyle = c;
    ctx.textAlign = align;
    ctx.fillText(s, x, y);
  }
  const levelText = levels
    .map((l) => (l.price < rows[n - 1].c ? "S " : "R ") + cash(l.price) + " · " + l.count + "×")
    .join("    ");
  area.querySelector(".chartstamp").textContent = levelText || "Through " + rows[n - 1].t;
  function paint(pos) {
    ctx.clearRect(0, 0, w, h);
    const index = pos ? Math.max(0, Math.min(n - 1, Math.floor((pos.x - 10) / step))) : n - 1,
      b = rows[index];
    area.querySelector(".chart_info").innerHTML =
      "<b>" +
      safeText(b.t) +
      "</b> &nbsp; " +
      [
        ["O", b.open],
        ["H", b.h],
        ["L", b.l],
        ["C", b.c],
      ]
        .map(([k, v]) => k + ' <span class="' + color(b.c - b.open) + '">' + cash(v) + "</span>")
        .join(" &nbsp; ") +
      " &nbsp; V <b>" +
      (b.v == null ? "—" : fmt(b.v, 0)) +
      "</b>";
    const legend = area.querySelector(".legend");
    legend.innerHTML = lines
      .filter((x) => x[1] !== "lower")
      .map(([name, k]) => {
        const val = indicators[k][index + start];
        return (
          "<span>" +
          name +
          " " +
          (val != null
            ? cash(val) + (k === "upper" ? " / " + cash(indicators.lower[index + start]) : "")
            : k === "vwap"
              ? "n/a"
              : "warming up") +
          "</span>"
        );
      })
      .join("");
    legend
      .querySelectorAll("span")
      .forEach((el, i) => (el.style.color = overlays[lines.filter((x) => x[1] !== "lower")[i][0]]));
    const lastY = y(rows[n - 1].c);
    for (let i = 0; i < 6; i++) {
      const p = lo + ((hi - lo) * i) / 5,
        yy = y(p);
      line(0, yy, r, yy, grid, 0.8);
      if (Math.abs(yy - lastY) > 16) label(cash(p), r + 7, yy + 4);
    }
    for (let i = 2; i < n; i += Math.max(1, Math.ceil(n / (w < 460 ? 4 : 6)))) {
      const xx = x(i);
      line(xx, 4, xx, h - 24, grid, 0.8);
      label(barTime(rows[i]), xx, h - 7, ink, "center");
    }
    line(r, 0, r, h - 22, grid);
    line(0, h - 23, r, h - 23, grid);
    rows.forEach((v, i) => {
      const xx = x(i),
        col = v.c >= v.open ? up : down,
        bw = Math.max(1.3, Math.min(14, step * 0.68));
      line(xx, y(v.h), xx, y(v.l), col);
      ctx.fillStyle = col;
      ctx.fillRect(xx - bw / 2, y(Math.max(v.open, v.c)), bw, Math.max(1, Math.abs(y(v.c) - y(v.open))));
      ctx.fillStyle = col + "66";
      const vh = ((h - bottom - 33) * (v.v || 0)) / maxV;
      ctx.fillRect(xx - bw / 2, h - 24 - vh, bw, vh);
    });
    for (const [name, k] of lines) {
      ctx.beginPath();
      let connect = false;
      for (let i = 0; i < n; i++) {
        const v = indicators[k][start + i];
        if (v == null) {
          connect = false;
          continue;
        }
        if (k === "vwap" && !isDay && i && rows[i].day !== rows[i - 1].day) connect = false;
        if (connect) ctx.lineTo(x(i), y(v));
        else ctx.moveTo(x(i), y(v));
        connect = true;
      }
      ctx.lineWidth = name === "BB 20" ? 1 : 1.55;
      ctx.strokeStyle = overlays[name] + (name === "BB 20" ? "9e" : "");
      ctx.stroke();
    }
    for (const level of levels) {
      const support = level.price < rows[n - 1].c,
        cc = support ? up : down,
        yy = y(level.price);
      ctx.fillStyle = cc + "12";
      ctx.fillRect(0, yy - 3, r, 6);
      ctx.setLineDash([6, 4]);
      line(0, yy, r, yy, cc + "ca");
      ctx.setLineDash([]);
      const tag = (support ? "S " : "R ") + cash(level.price);
      ctx.fillStyle = "#101821";
      ctx.fillRect(1, yy - 7, tag.length * 7 + 6, 15);
      label(tag, 4, yy + 4, cc);
    }
    const mark = tint(rows[n - 1].c - rows[n - 1].open);
    ctx.setLineDash([3, 3]);
    line(0, lastY, r, lastY, mark + "bb");
    ctx.setLineDash([]);
    ctx.fillStyle = mark;
    ctx.beginPath();
    ctx.roundRect(r, lastY - 10, w - r - 5, 20, 3);
    ctx.fill();
    label(cash(rows[n - 1].c), r + (w - r - 5) / 2, lastY + 4, "#091314", "center");
    label("VOL", r + 9, h - 31);
    if (pos) {
      ctx.setLineDash([4, 3]);
      line(x(index), 0, x(index), h - 24, "#8495ac");
      line(0, pos.y, r, pos.y, "#8495ac");
      ctx.setLineDash([]);
    }
  }
  if (isDay && enabled.has("Events")) {
    const pins = new Map();
    events.forEach((ev, i) => {
      const j = rows.findIndex((b) => b.day === ev.day);
      if (j < 0) return;
      if (!pins.has(j)) pins.set(j, []);
      pins.get(j).push(i);
    });
    let prevX = -30,
      row = 0;
    for (const [j, ids] of [...pins].sort((a, b) => a[0] - b[0])) {
      const el = document.createElement("button"),
        earn = ids.some((i) => events[i].kind === "E");
      row = x(j) - prevX < 19 ? (row + 1) % 3 : 0;
      prevX = x(j);
      el.className = "pin" + (earn ? " earn" : "");
      el.dataset.go = "pin:" + j;
      el.textContent = ids.length > 1 ? String(ids.length) : events[ids[0]].kind;
      el.title = rows[j].day + " · " + ids.map((i) => events[i].title).join(" · ");
      el.setAttribute("aria-label", el.title);
      el.style.left = x(j) + "px";
      el.style.bottom = 26 + row * 20 + "px";
      el.dataset.index = String(start + j);
      area.querySelector(".plot").append(el);
    }
  }
  paint();
  let anchor = null;
  cv.onpointermove = (e) => {
    if (anchor == null) paint({ x: e.offsetX, y: e.offsetY });
  };
  cv.onpointerleave = () => paint();
  cv.onpointerdown = (e) => {
    anchor = e.clientX;
    cv.setPointerCapture(e.pointerId);
  };
  cv.onpointerup = (e) => {
    if (anchor == null) return;
    const shift = Math.round((e.clientX - anchor) / step);
    anchor = null;
    if (shift) {
      chartEnd += shift;
      drawChart();
    }
  };
  cv.onpointercancel = () => {
    anchor = null;
  };
}
function toggleChart(a, v) {
  if (a === "overlay") {
    if (enabled.has(v)) enabled.delete(v);
    else enabled.add(v);
  } else if (a === "zoomIn") chartRange = Math.max(24, Math.round(chartRange * 0.72));
  else if (a === "zoomOut") chartRange = Math.min(420, Math.round(chartRange * 1.35));
  else if (a === "recent") chartEnd = 0;
  else return false;
  drawChart();
  return true;
}
function toneLabel(title, tone) {
  if (!showTone) return safeText(title);
  const code = { Bullish: "positive", Bearish: "negative", Neutral: "neutral" }[tone] || "unrated";
  return (
    '<span class="tone ' +
    code +
    '">' +
    safeText(title) +
    " <b>" +
    (code === "unrated" ? "Unrated" : tone) +
    "</b></span>"
  );
}
function editableRow(stock, ticker, active) {
  const key = safeText(ticker);
  return (
    '<div class="stockrow' +
    (active ? " active" : "") +
    '" data-key="' +
    key +
    '">' +
    '<button type="button" class="grip" aria-label="Move ' +
    key +
    '" title="Drag to reorder or use Alt and arrow keys" draggable="true"><svg width="12" height="17" viewBox="0 0 12 17" fill="currentColor">' +
    [3, 8, 13]
      .map((y) => '<circle r="1.25" cx="3" cy="' + y + '"/><circle r="1.25" cx="8" cy="' + y + '"/>')
      .join("") +
    "</svg></button>" +
    stock +
    btn("item:" + key, "⋯", "rowmenu", "Actions for " + key) +
    "</div>"
  );
}
function watchEditing(host, list, onUpdate) {
  let source = null,
    undo = null,
    timer;
  const index = (key) => list().indexOf(key);
  const mark = (key) => [...host.querySelectorAll(".stockrow")].find((r) => r.dataset.key === key);
  function clear() {
    source = null;
    host.querySelectorAll(".stockrow").forEach((el) => el.classList.remove("drag", "insert", "after"));
  }
  function change(key, target) {
    const order = [...list()],
      i = order.indexOf(key);
    if (i < 0 || target < 0 || target >= order.length || i === target) return;
    order.splice(i, 1);
    order.splice(target, 0, key);
    onUpdate(order);
    mark(key)?.querySelector(".grip").focus({ preventScroll: true });
    mark(key)?.scrollIntoView({ block: "nearest" });
  }
  host.addEventListener("dragstart", (e) => {
    const handle = e.target.closest(".grip");
    if (!handle) return;
    const row = handle.closest(".stockrow");
    source = row.dataset.key;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", "CWF item");
    row.classList.add("drag");
  });
  function destination(e) {
    const row = e.target.closest(".stockrow");
    if (!source || !row) return;
    e.preventDefault();
    const rect = row.getBoundingClientRect(),
      after = e.clientY > rect.top + rect.height / 2;
    const j = index(row.dataset.key) + (after ? 1 : 0);
    host.querySelectorAll(".stockrow").forEach((el) => el.classList.remove("insert", "after"));
    row.classList.add(after ? "after" : "insert");
    return j - (j > index(source) ? 1 : 0);
  }
  host.addEventListener("dragover", destination);
  host.addEventListener("dragend", clear);
  host.addEventListener("drop", (e) => {
    const dest = destination(e),
      key = source;
    clear();
    if (key != null && dest != null) change(key, dest);
  });
  host.addEventListener("keydown", (e) => {
    if (!e.altKey || !["ArrowDown", "ArrowUp"].includes(e.key)) return;
    const row = e.target.closest(".stockrow");
    if (!row) return;
    e.preventDefault();
    e.stopPropagation();
    const key = row.dataset.key;
    change(key, index(key) + (e.key === "ArrowUp" ? -1 : 1));
  });
  return function action(a, v) {
    if (a === "undo") {
      if (undo) {
        const order = [...list()];
        if (!order.includes(undo.key) && order.length < 16) {
          order.splice(Math.min(undo.i, order.length), 0, undo.key);
          onUpdate(order);
        }
      }
      undo = null;
      $("#watchToast")?.remove();
      return;
    }
    const i = index(v);
    if (i < 0) return;
    if (a === "item") {
      const control = (name, label, disabled = false) =>
        '<button type="button" data-go="' +
        name +
        ":" +
        safeText(v) +
        '" class="stroke ' +
        (name === "remove" ? "down" : "") +
        '" ' +
        (disabled ? "disabled" : "") +
        ">" +
        label +
        "</button>";
      dialog(
        safeText(v) + " · Watchlist",
        '<div class="item-actions">' +
          control("moveup", "Move up", i === 0) +
          control("movedown", "Move down", i === list().length - 1) +
          control("remove", "Remove from watchlist") +
          "</div>",
      );
      return;
    }
    $("#dialog").close();
    if (a === "remove") {
      undo = { key: v, i };
      onUpdate(list().filter((k) => k !== v));
      $("#watchToast")?.remove();
      host.insertAdjacentHTML(
        "afterend",
        '<div id="watchToast" class="toast" role="status">' +
          safeText(v) +
          " removed" +
          btn("undo", "Undo", "stroke blue") +
          "</div>",
      );
      clearTimeout(timer);
      timer = setTimeout(() => {
        $("#watchToast")?.remove();
        undo = null;
      }, 9000);
    } else change(v, i + (a === "moveup" ? -1 : 1));
  };
}
function scannerView(frame, matches, scope, coverage) {
  return (
    '<div class="paperwrap"><div class="between"><h2>Breakout scanner</h2>' +
    tabs("scantime:", ["1D", "1H"], frame) +
    '</div><p class="paperintro">' +
    safeText(scope) +
    " · " +
    safeText(coverage) +
    '</p><div class="papergrid">' +
    Object.entries(StationMath.scans)
      .map(([k, [name, rule]]) => {
        const hits = matches[k] || [];
        return (
          '<article><div class="between"><h3>' +
          name +
          '</h3><span class="chip">' +
          hits.length +
          " matches</span></div><p>" +
          rule +
          '</p><div class="scanline sub"><span>Stock</span><span>Level</span><span>Close</span><span>Above</span></div>' +
          (hits.length
            ? hits
                .slice(0, 5)
                .map((r) =>
                  btn(
                    "scanpick:" + safeText(r.ticker),
                    '<span class="blue">' +
                      safeText(r.ticker) +
                      "</span><span>" +
                      priceText(r.price) +
                      "</span><span>" +
                      priceText(r.close) +
                      (r.pct >= 100 ? '</span><span class="amber">' : '</span><span class="up">') +
                      pct(r.pct) +
                      "</span>",
                    "scanline",
                    safeText(r.ticker + " · " + r.at),
                  ),
                )
                .join("")
            : '<p class="sub">No matches in the covered bars.</p>') +
          "</article>"
        );
      })
      .join("") +
    '</div><p class="smallprint"><button class="stroke blue" data-go="custom">Build custom rules ↗</button> Select a match to inspect its chart. Check extreme moves (100% or more in amber) for corporate actions or price errors.</p></div>'
  );
}
let horizon = 21;
let mcResize = null;
function fanPlot(el, r, n) {
  const width = el.clientWidth,
    height = el.clientHeight;
  if (!width || !height) return;
  const small = width < 420,
    frame = small ? 10 : Math.max(11, Math.min(16, width * 0.014));
  const left = frame * 4.8,
    top = frame * 1.35,
    right = width - frame * 1.25,
    bottom = height - frame * 2.15;
  const rows = [Array(5).fill(r.spot), ...r.band.slice(0, n)];
  const low = Math.min(...rows.map((p) => p[0])),
    high = Math.max(...rows.map((p) => p[4]));
  const margin = Math.max((high - low) * 0.055, 0.005 * r.spot);
  const lo = low - margin,
    hi = high + margin;
  const x = (i) => left + ((right - left) * i) / n,
    y = (v) => top + ((bottom - top) * (hi - v)) / (hi - lo);
  const pair = (i, k) => x(i).toFixed(2) + "," + y(rows[i][k]).toFixed(2);
  const path = (k) => rows.map((row, i) => pair(i, k)).join(" ");
  const area = (a, b) => path(a) + " " + rows.map((row, i) => pair(n - i, b)).join(" ");
  const text = (x, y, v, anchor = "middle") =>
    '<text x="' +
    x +
    '" y="' +
    y +
    '" text-anchor="' +
    anchor +
    '" fill="#97abc4" font-size="' +
    frame +
    '">' +
    v +
    "</text>";
  let plot = '<svg aria-hidden="true" viewBox="0 0 ' + width + " " + height + '">';
  for (let k = 0; k < 5; k++) {
    const v = lo + ((hi - lo) * k) / 4;
    plot +=
      '<path stroke="#26364a" stroke-width="1" d="M' +
      left +
      " " +
      y(v) +
      "H" +
      right +
      '"/>' +
      text(left - 8, y(v) + frame * 0.34, fmt(v), "end");
  }
  const markers = n === 5 ? [0, 1, 2, 3, 4, 5] : n === 21 ? [0, 5, 10, 15, 21] : [0, 15, 30, 45, 63];
  for (const d of markers) {
    plot += text(x(d), height - frame * 0.44, d ? "+" + d : "Close");
    if (d && d !== n) plot += '<path stroke="#1b2b3d" d="M' + x(d) + " " + top + "V" + bottom + '"/>';
  }
  plot +=
    '<polygon points="' +
    area(0, 4) +
    '" fill="#203d60"/><polygon points="' +
    area(1, 3) +
    '" fill="#386694"/>';
  for (const k of [0, 4])
    plot += '<polyline fill="none" stroke="#699bd5" stroke-width="1.15" points="' + path(k) + '"/>';
  plot += '<path stroke="#c3ccdd" stroke-dasharray="5 5" d="M' + left + " " + y(r.spot) + "H" + right + '"/>';
  plot +=
    '<polyline fill="none" stroke="#62e6bf" stroke-linejoin="round" stroke-width="2.4" points="' +
    path(2) +
    '"/>';
  for (const i of [0, n])
    plot +=
      '<circle cx="' +
      x(i) +
      '" cy="' +
      y(rows[i][2]) +
      '" r="3.7" fill="#62e6bf" stroke="#0d141e" stroke-width="1.5"/>';
  el.innerHTML =
    plot +
    '<g visibility="hidden" class="mcProbe"><path stroke="#e6effc" stroke-dasharray="3 3" d="M0 ' +
    top +
    "V" +
    bottom +
    '"/><circle fill="#62e6bf" r="4" stroke="#0b1019"/></g></svg><div class="mcTip" hidden></div>';
  const tip = el.querySelector(".mcTip"),
    probe = el.querySelector(".mcProbe");
  let at = n;
  const highlight = (i) => {
    at = Math.max(0, Math.min(n, i));
    const price = rows[at];
    const stamp = at ? "Session +" + at : "Last saved close";
    tip.innerHTML =
      "<b>" +
      stamp +
      "</b>" +
      [
        ["95th", 4],
        ["Median", 2],
        ["5th", 0],
      ]
        .map(
          ([label, k]) => '<div class="between"><span>' + label + "</span><b>" + fmt(price[k]) + "</b></div>",
        )
        .join("");
    tip.hidden = false;
    tip.style.left =
      Math.max(
        0,
        Math.min(width - tip.offsetWidth, x(at) < width * 0.58 ? x(at) + 10 : x(at) - tip.offsetWidth - 10),
      ) + "px";
    probe.setAttribute("visibility", "visible");
    probe.setAttribute("transform", "translate(" + x(at) + " 0)");
    probe.querySelector("circle").setAttribute("cy", y(price[2]));
    el.setAttribute("aria-valuenow", String(at));
    el.setAttribute(
      "aria-valuetext",
      stamp +
        ", median " +
        fmt(price[2]) +
        ", 5th percentile " +
        fmt(price[0]) +
        ", 95th percentile " +
        fmt(price[4]),
    );
  };
  const clear = () => {
    probe.setAttribute("visibility", "hidden");
    tip.hidden = true;
  };
  el.onpointermove = (e) =>
    highlight(Math.round(((e.clientX - el.getBoundingClientRect().left - left) * n) / (right - left)));
  el.onpointerdown = el.onpointermove;
  el.onpointerleave = el.onblur = clear;
  el.onfocus = () => highlight(at);
  el.onkeydown = (e) => {
    if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      e.stopPropagation();
      highlight(e.key === "Home" ? 0 : e.key === "End" ? n : at + (e.key === "ArrowLeft" ? -1 : 1));
    }
  };
}
function monteView(r, currency) {
  const root = $("#monte");
  if (!root) return;
  if (mcResize) mcResize.disconnect();
  if (!r || r.symbol !== active.ticker) {
    root.innerHTML =
      '<h3>Monte Carlo</h3><p class="amber">No usable daily series for this share. At least 64 completed closes are needed.</p>';
    return;
  }
  const n = horizon,
    win = r.horizons.find((h) => h.days === n),
    q = r.band[n - 1];
  const delta = (v) => 100 * (v / r.spot - 1),
    tag = (v) => '<span class="' + color(delta(v)) + '">' + pct(delta(v)) + "</span>";
  const share = (k) => (100 * win[k]) / r.paths;
  const edge = (label, k) =>
    "<div><small>" + label + "</small><b>" + fmt(q[k]) + "</b>" + tag(q[k]) + "</div>";
  const labels = { 5: "1W", 21: "1M", 63: "3M" };
  const buttons = [5, 21, 63]
    .map(
      (d) =>
        '<button data-go="mctime:' +
        d +
        '" title="' +
        d +
        ' trading sessions" aria-label="' +
        labels[d] +
        ", " +
        d +
        ' trading sessions" aria-pressed="' +
        (d === n) +
        '" class="' +
        (d === n ? "on" : "") +
        '">' +
        labels[d] +
        "</button>",
    )
    .join("");
  const source = r.adjusted ? "Adjusted EODHD closes" : "Raw EODHD closes";
  root.setAttribute("data-symbol", r.symbol);
  root.setAttribute("data-horizon", String(n));
  root.innerHTML =
    '<div class="mcToolbar"><div class="mcTop"><h3>Monte Carlo</h3><span class="mcMark">' +
    fmt(r.paths, 0) +
    ' paths</span><span class="sub">' +
    safeText(currency) +
    " · Close " +
    fmt(r.spot) +
    " · " +
    safeText(r.date) +
    '</span></div><div class="mcAction"><small>Trading horizon</small><div class="seg" role="group" aria-label="Simulation horizon">' +
    buttons +
    "</div></div></div>" +
    '<div class="mcMain"><div><div class="mcKey"><span><i class="mid"></i>Median</span><span><i class="inside"></i>Middle 50%</span><span><i></i>Middle 90%</span><span><i class="base"></i>Last close</span></div><div tabindex="0" role="slider" aria-label="Explore simulated prices by session" aria-valuemin="0" aria-valuemax="' +
    n +
    '" aria-valuenow="' +
    n +
    '" class="mcPlot"></div></div>' +
    '<div class="mcStats" aria-live="polite"><div><div class="mcHdr"><span>Median close</span><span>After ' +
    n +
    ' sessions</span></div><div class="mcLabel"><strong>' +
    fmt(q[2]) +
    "</strong>" +
    tag(q[2]) +
    "</div></div>" +
    '<div class="mcRange">' +
    edge("5th percentile", 0) +
    edge("95th percentile", 4) +
    "</div>" +
    '<div><div class="mcEnds"><span class="down">' +
    fmt(share("below"), 1) +
    "% below</span>" +
    (win.unchanged ? "<span>" + fmt(share("unchanged"), 1) + "% flat</span>" : "") +
    '<span class="up">' +
    fmt(share("above"), 1) +
    '% above</span></div><div class="mcTrack"><i></i><i></i></div><small class="belowNote">Share of paths ending below or above the last close</small></div></div></div>' +
    '<div class="mcNote"><span>' +
    source +
    " · " +
    r.periods +
    " daily returns · Simulated outcomes can miss extreme moves.</span><details><summary>How it works</summary><p>CWF draws blocks of " +
    r.block +
    " consecutive daily returns from " +
    safeText(r.first) +
    " through " +
    safeText(r.date) +
    ", wrapping at the end of the sample. Each path starts at the last saved close. All three horizons use the same paths. Shaded bands show the middle 50% and 90% at each session. Values can fall outside both bands. The model assumes past moves can repeat and cannot anticipate earnings surprises, new market conditions or execution costs.</p></details>" +
    (r.current === false
      ? '<span class="amber">Older close · Latest completed session ' + safeText(r.target) + "</span>"
      : "") +
    (r.shock ? '<span class="amber">Large historical move · Check corporate actions.</span>' : "") +
    "</div>";
  const parts = root.querySelectorAll(".mcTrack i");
  parts[0].style.width = share("below") + "%";
  parts[1].style.width = share("above") + "%";
  const el = root.querySelector(".mcPlot");
  const update = () => fanPlot(el, r, n);
  mcResize = new ResizeObserver(update);
  mcResize.observe(el);
  update();
}

let fullStudy = false;
function sizeStudy() {
  const dlg = $("#dialog"),
    b = dlg.querySelector('[data-go="studySize"]');
  if (!b) return;
  dlg.classList.toggle("maxed", fullStudy);
  b.innerHTML = fullStudy
    ? '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 9h6V3M21 9h-6V3M3 15h6v6M21 15h-6v6"/></svg>'
    : icon("expand", 18);
  b.title = fullStudy ? "Restore window" : "Fill window";
  b.setAttribute("aria-label", b.title);
  b.setAttribute("aria-pressed", String(fullStudy));
}
function dialog(title, body) {
  dialogEpoch++;
  const dlg = $("#dialog");
  mcResize?.disconnect();
  dlg.classList.remove("study", "maxed");
  dlg.innerHTML =
    '<div class="head"><h2 id="modalHeading">' +
    safeText(title) +
    "</h2>" +
    btn("close", icon("X", 20), "ic", "Close") +
    '</div><div class="pad flow">' +
    body +
    "</div>";
  dlg.setAttribute("aria-labelledby", "modalHeading");
  const study = dlg.querySelector(".paperwrap:not(.report)");
  if (study) {
    const scanner = study.querySelector('[data-go^="scantime:"]') !== null;
    dlg.classList.add("study");
    const controls = study.querySelector(".between"),
      times = controls.querySelector(".seg"),
      head = dlg.querySelector(".head");
    head.querySelector("h2").innerHTML = scanner
      ? "Scanner <small>Six breakout setups</small>"
      : "Paper lab <small>" + safeText(active.ticker) + " · Six setups</small>";
    const bar = document.createElement("div");
    bar.className = "end";
    const close = head.querySelector('[data-go="close"]');
    bar.innerHTML = btn("studySize", icon("expand", 18), "ic", "Fill window");
    bar.prepend(times);
    bar.append(close);
    head.append(bar);
    controls.remove();
    sizeStudy();
  }
  if (!dlg.open) dlg.showModal();
  dlg.scrollTop = 0;
}
const select = (id, label, options, choice) =>
  "<label>" +
  label +
  '<select id="' +
  id +
  '">' +
  options.map((t) => "<option " + (choice === t ? "selected" : "") + ">" + t + "</option>").join("") +
  "</select></label>";
