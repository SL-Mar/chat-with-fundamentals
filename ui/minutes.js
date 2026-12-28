"use strict";
// A separate price scale for trades or indicative quotes. The parent chart stays mounted
// and keeps its zoom, studies and saved data while minutes are in focus.
window.cwfMinutes = function (node, start, strip, symbol, interval, request, signal, midpoint = false) {
  const tv = window.LightweightCharts;
  const host = node.closest(".price-panel,.view-block");
  const ticks = (b) => (midpoint ? b?.updates : b?.trades);
  const midLabel = document.createElement("strong");
  if (midpoint) {
    host.classList.add("midpoint-mode");
    midLabel.className = "midpoint-label";
    midLabel.textContent = "Midpoint";
    host.querySelector(".price-head .quote")?.before(midLabel);
  }
  const controls = document.createElement("span");
  controls.className = "minute-switch";
  const oldLabel =
    {
      "1D": "Daily",
      "1W": "Weekly",
      "1M": "Monthly",
      "5m": "5 min",
      "15m": "15 min",
      "30m": "30 min",
      "1h": "1 hour",
    }[interval] || "Chart";
  controls.innerHTML =
    '<button type="button" data-scale="minute" title="Watch one-minute candles on their own price scale">1m</button><button type="button" data-scale="base"></button>';
  const [minute, base] = controls.children;
  base.textContent = oldLabel;
  base.title = "Return to the " + oldLabel.toLowerCase() + " chart without disconnecting";
  const periods = host.querySelector(".periods");
  if (periods) periods.prepend(controls);
  else start.before(controls);
  const info = document.createElement("div");
  info.className = "minute-info";
  info.innerHTML =
    '<b class="minute-at"></b><span class="minute-values"></span><span class="minute-clock"></span>';
  const [at, values, clock] = info.children;
  strip.before(info);
  const source = document.createElement("span");
  source.className = "minute-source";
  source.textContent =
    symbol +
    (midpoint ? " · 1m midpoint · Local time · " : " · 1m · Local time · ") +
    (symbol.endsWith(".PA") ? "Cboe Europe" : "Cboe EDGX");
  host.querySelector(".chart-meta")?.prepend(source);
  const layer = document.createElement("div");
  layer.className = "minute-layer";
  layer.innerHTML = '<div class="minute-plot"></div><span class="minute-caption"></span>';
  const [plot, caption] = layer.children;
  const recent = document.createElement("button");
  recent.type = "button";
  recent.className = "minute-recent";
  recent.hidden = true;
  recent.textContent = "Load recent bars · 1 EODHD request";
  recent.title = "Load up to 120 closed one-minute candles without reconnecting. Your plan’s limits apply.";
  const context = document.createElement("div");
  context.className = "minute-context";
  context.append(recent, caption);
  layer.append(context);
  let connectedAt = Date.now();
  const idle = document.createElement("div");
  idle.className = "minute-idle";
  idle.hidden = true;
  const idleTitle = document.createElement("strong");
  idleTitle.textContent = midpoint ? "Waiting for a fresh quote" : "Waiting for a new trade";
  const idleText = document.createElement("span");
  idle.append(idleTitle, idleText);
  layer.append(idle);
  let referenceText = "";
  const pulse = document.createElement("span");
  pulse.className = "minute-pulse";
  layer.append(pulse);
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  let lastPulse = -Infinity;
  function highlight() {
    if (signal.aborted || !ticks(latest) || reduced.matches || !host.classList.contains("show-minutes"))
      return;
    if (performance.now() - lastPulse < 1000 || Math.floor(Date.now() / 60000) * 60 !== latest.time) return;
    const x = chart.timeScale().timeToCoordinate(latest.time);
    const y = candles.priceToCoordinate(latest.close);
    if (x == null || y == null || x < 0 || x > chart.timeScale().width()) return;
    lastPulse = performance.now();
    pulse.style.left = x + "px";
    pulse.style.top = y + "px";
    pulse.animate(
      [
        { opacity: 0.85, transform: "scale(1)" },
        { opacity: 0, transform: "scale(2.4)" },
      ],
      { duration: 500, easing: "ease-out" },
    );
  }
  node.append(layer);
  // A right click inside the minute scale must never arm a daily alert.
  layer.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    e.stopPropagation();
  });
  const oldAria = node.getAttribute("aria-label");
  function mode(on) {
    host.classList.toggle("show-minutes", on);
    minute.setAttribute("aria-pressed", String(on));
    base.setAttribute("aria-pressed", String(!on));
    if (on)
      node.setAttribute(
        "aria-label",
        symbol +
          (midpoint
            ? " indicative one-minute midpoint candles, local time"
            : " one-minute candles and volume, local time"),
      );
    else if (oldAria) node.setAttribute("aria-label", oldAria);
    else node.removeAttribute("aria-label");
  }
  minute.onclick = () => mode(true);
  base.onclick = () => mode(false);
  mode(true);
  const fmtTime = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
  const fmtDate = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short" });
  const stamp = (t) => fmtTime.format(t * 1000);
  const date = (t) => fmtDate.format(t * 1000);
  const money = (n) =>
    n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: n < 1 ? 6 : 5 });
  const qty = (n) => n.toLocaleString("en-US");
  const up = "#3cdbad",
    down = "#ff7385";
  let book = null,
    bidLine = null,
    askLine = null;
  const chart = tv.createChart(plot, {
    autoSize: true,
    layout: {
      background: { type: tv.ColorType.Solid, color: "#121517" },
      textColor: "#a5b1bc",
      fontFamily: "Inter,system-ui,sans-serif",
      fontSize: 11,
    },
    grid: { vertLines: { color: "#1e2428" }, horzLines: { color: "#252b2f" } },
    rightPriceScale: {
      borderVisible: false,
      scaleMargins: { top: 0.14, bottom: midpoint ? 0.11 : 0.26 },
      minimumWidth: 68,
    },
    timeScale: {
      timeVisible: true,
      secondsVisible: false,
      rightOffset: 3,
      borderColor: "#2a3338",
      lockVisibleTimeRangeOnResize: true,
      tickMarkFormatter: (t) => stamp(t),
    },
    localization: { locale: "en-US", timeFormatter: (t) => date(t) + " " + stamp(t) },
    handleScroll: { vertTouchDrag: false, mouseWheel: false },
    crosshair: { mode: tv.CrosshairMode.Normal },
  });
  const candles = chart.addSeries(tv.CandlestickSeries, {
    upColor: up,
    downColor: down,
    wickUpColor: up,
    wickDownColor: down,
    borderVisible: false,
    priceLineColor: "#65cce7",
    priceLineStyle: tv.LineStyle.Dotted,
    autoscaleInfoProvider: (original) => {
      const s = original();
      if (s?.priceRange) {
        let { minValue, maxValue } = s.priceRange;
        if (book) {
          minValue = Math.min(minValue, book.bid);
          maxValue = Math.max(maxValue, book.ask);
        }
        const pad = Math.max(maxValue < 1 ? 0.00005 : 0.005, maxValue * (midpoint ? 0.000015 : 0.00006));
        s.priceRange = { minValue: minValue - pad, maxValue: maxValue + pad };
      }
      return s;
    },
  });
  function showBook(snapshot) {
    book = snapshot;
    if (!book) {
      if (bidLine) candles.removePriceLine(bidLine);
      if (askLine) candles.removePriceLine(askLine);
      bidLine = askLine = null;
      return;
    }
    const side = (line, title, price, color, bg) => {
      if (line) {
        line.applyOptions({ price });
        return line;
      }
      return candles.createPriceLine({
        price,
        title,
        color,
        axisLabelColor: bg,
        axisLabelTextColor: "#f6fbfb",
        axisLabelVisible: true,
        lineStyle: tv.LineStyle.Dashed,
        lineWidth: 1,
      });
    };
    bidLine = side(bidLine, "Bid", book.bid, "#3ea98a", "#13584e");
    askLine = side(askLine, "Ask", book.ask, "#c96a76", "#813d49");
  }
  const vol = midpoint
    ? null
    : chart.addSeries(tv.HistogramSeries, {
        priceScaleId: "minute-volume",
        priceFormat: { type: "volume" },
        priceLineVisible: false,
        lastValueVisible: false,
      });
  vol?.priceScale().applyOptions({ scaleMargins: { top: 0.8, bottom: 0.02 } });
  let history = [],
    observed = [],
    bars = new Map(),
    latest = null,
    hover = null,
    previousCount = 0;
  let historyStatus = "",
    loaded = false,
    precision = 2;
  const marker = {
    draw(target) {
      if (!ticks(latest)) return;
      const x = chart.timeScale().timeToCoordinate(latest.time);
      const y = candles.priceToCoordinate(latest.close);
      if (x == null || y == null) return;
      target.useMediaCoordinateSpace(({ context: ctx }) => {
        ctx.save();
        ctx.beginPath();
        ctx.arc(x, y, 5, 0, Math.PI * 2);
        ctx.strokeStyle = "#83defb";
        ctx.lineWidth = 1.6;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(x, y, 1.7, 0, Math.PI * 2);
        ctx.fillStyle = "#b6f1ff";
        ctx.fill();
        ctx.restore();
      });
    },
  };
  const panes = [{ zOrder: () => "top", renderer: () => marker }];
  candles.attachPrimitive({ paneViews: () => panes });
  function read() {
    const b = bars.get(hover) || latest;
    at.textContent = b ? date(b.time) + " · " + stamp(b.time) : "1 minute";
    at.title = "Your local time · " + fmtTime.resolvedOptions().timeZone;
    values.textContent = b
      ? "O " +
        money(b.open) +
        "    H " +
        money(b.high) +
        "    L " +
        money(b.low) +
        "    C " +
        money(b.close) +
        (midpoint ? "    Quotes " + qty(b.updates) : "    Vol " + qty(b.volume))
      : midpoint
        ? "Waiting for bid and ask"
        : "Waiting for an execution";
    values.dataset.time = b ? String(b.time) : "";
    values.title = midpoint
      ? "Indicative midpoint · Number of bid and ask updates in this minute"
      : b?.trades
        ? qty(b.trades) + " observed " + (b.trades === 1 ? "trade" : "trades") + " in this minute"
        : "Closed minute from EODHD";
    updateClock();
  }
  function updateClock() {
    const b = bars.get(hover) || latest;
    const remaining = b ? b.time + 60 - Math.floor(Date.now() / 1000) : 0;
    const forming = ticks(b) && remaining > 0 && remaining <= 60;
    clock.textContent = forming
      ? "Forming · " + remaining + "s"
      : !b
        ? "Local time"
        : !ticks(b)
          ? "History"
          : b === latest
            ? midpoint
              ? "No quote this minute"
              : "No trade this minute"
            : "Closed";
    clock.classList.toggle("forming", !!forming);
  }
  chart.subscribeCrosshairMove((p) => {
    hover = p.time;
    read();
  });
  const timer = setInterval(updateClock, 1000);
  function reference(message) {
    if (referenceText === message) return;
    referenceText = message;
    idleText.textContent = message;
    repaint();
  }
  function repaint(fit = false) {
    // A subscription can open with a single older trade. Keep the entire
    // closed candle for that minute if available. Never sum overlapping bars.
    const all = new Map(history.map((b) => [b.time, b]));
    for (const b of observed) {
      if (all.has(b.time) && (b.time + 60) * 1000 <= connectedAt) continue;
      all.set(b.time, b);
    }
    const sorted = Array.from(all.values()).sort((a, b) => a.time - b.time);
    const old = bars;
    bars = new Map(sorted.map((b) => [b.time, b]));
    latest = sorted.at(-1);
    idle.hidden = !!latest || !referenceText;
    if (!idle.hidden && recent.parentNode !== idle) idle.append(recent);
    else if (idle.hidden && recent.parentNode === idle) context.prepend(recent);
    host.classList.toggle("awaiting-price", !!referenceText);
    const closedCount = sorted.filter((b) => !ticks(b)).length;
    const seen = sorted.length - closedCount;
    const priorOnly = ticks(latest) && (latest.time + 60) * 1000 <= connectedAt;
    caption.textContent =
      [
        midpoint ? "Indicative midpoint" : "",
        closedCount ? closedCount + (closedCount === 1 ? " recent bar" : " recent bars") : "",
        historyStatus,
        priorOnly
          ? midpoint
            ? "Last quote predates connection"
            : "Last trade predates connection"
          : seen
            ? seen + " observed " + (seen === 1 ? "minute" : "minutes")
            : "",
      ]
        .filter(Boolean)
        .join(" · ") || (referenceText ? "" : "Waiting for first trade");
    caption.title = midpoint
      ? "Each candle shows the midpoint of the bid and ask. Blank minutes have no two-sided quotes."
      : "Local time. Blank minutes have no reported trades. Long gaps are compressed. The first minute includes only trades received after connection.";
    if (!latest) {
      candles.setData([]);
      vol?.setData([]);
      read();
      return;
    }
    const prices = sorted.flatMap((b) => [b.open, b.high, b.low, b.close]);
    if (book) prices.push(book.bid, book.ask);
    const digits = prices.some((p) => p < 1)
      ? 6
      : prices.some((p) => Math.abs(p * 10000 - Math.round(p * 10000)) > 1e-6)
        ? 5
        : prices.some((p) => Math.abs(p * 100 - Math.round(p * 100)) > 1e-6)
          ? 4
          : 2;
    if (precision !== digits) {
      precision = digits;
      candles.applyOptions({ priceFormat: { type: "price", precision, minMove: 10 ** -precision } });
    }
    const priceBar = (b) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close });
    const volBar = (b) => ({
      time: b.time,
      value: b.volume,
      color: b.close >= b.open ? "#256154" : "#813f50",
    });
    if (
      !fit &&
      bars.size === old.size &&
      old.has(latest.time) &&
      sorted.slice(0, -1).every((b) => ticks(old.get(b.time)) === ticks(b))
    ) {
      candles.update(priceBar(latest));
      vol?.update(volBar(latest));
    } else {
      const data = [],
        hist = [];
      let prev;
      for (const b of sorted) {
        if (prev && b.time > prev + 60) {
          const end = b.time - prev > 1800 ? prev + 120 : b.time;
          for (let t = prev + 60; t < end; t += 60) {
            data.push({ time: t });
            hist.push({ time: t });
          }
        }
        data.push(priceBar(b));
        if (vol) hist.push(volBar(b));
        prev = b.time;
      }
      const scale = chart.timeScale();
      const lastIndex = data.length - 1;
      const follow = scale.scrollPosition() >= -0.5;
      candles.setData(data);
      vol?.setData(hist);
      if (fit || !old.size) {
        const width = Math.max(160, node.clientWidth - 70);
        const length = Math.min(Math.max(10, Math.floor(width / 17)), Math.max(14, data.length));
        scale.setVisibleLogicalRange({
          from: lastIndex - length + 0.5,
          to: lastIndex + Math.max(2, length * 0.1),
        });
      } else if (follow) scale.scrollToPosition(3, false);
    }
    read();
  }
  function ready(demo, withHistory) {
    if (midpoint || loaded) return;
    if (withHistory) void load(demo);
    else recent.hidden = false;
  }
  recent.onclick = () => {
    if (midpoint || recent.hidden || signal.aborted) return;
    void load(false);
  };
  async function load(demo) {
    loaded = true;
    recent.hidden = true;
    historyStatus = "Loading recent bars…";
    repaint();
    try {
      const res = await request("minute_history", { symbol, demo, confirmed: true, interval: "1m" }, signal);
      const data = await res.json();
      if (signal.aborted) return;
      if (!res.ok || !Array.isArray(data)) throw Error();
      history = data;
      historyStatus = data.length ? "" : "No recent bars returned";
    } catch {
      if (signal.aborted) return;
      historyStatus = "Recent bars unavailable";
      if (!demo) {
        recent.textContent = "Retry · 1 EODHD request";
        recent.hidden = false;
      }
    }
    repaint(true);
  }
  function update(d, late = false) {
    if (!d.minutes?.length) return;
    referenceText = "";
    const count = midpoint ? d.updates : d.volume;
    const same = previousCount === count && observed.at(-1)?.time === d.minutes.at(-1).time;
    if (midpoint) {
      const wasLate = book === null;
      if (same && wasLate === late) return;
      midLabel.textContent = (late ? "Last mid " : "Mid ") + money(d.mid);
      showBook(late ? null : d);
    } else if (same) return;
    const moved = !midpoint || latest?.close !== d.mid || latest?.time !== d.minutes.at(-1).time;
    previousCount = count;
    observed = d.minutes;
    repaint();
    if (moved && !late) requestAnimationFrame(highlight);
  }
  function reset() {
    connectedAt = Date.now();
    referenceText = "";
    recent.hidden = true;
    previousCount = 0;
    if (midpoint) {
      showBook(null);
      midLabel.textContent = "Midpoint";
    }
    observed = [];
    hover = null;
    repaint(true);
  }
  function remove() {
    clearInterval(timer);
    host.classList.remove("midpoint-mode", "awaiting-price");
    midLabel.remove();
    mode(false);
    chart.remove();
    layer.remove();
    source.remove();
    info.remove();
    controls.remove();
  }
  repaint();
  return { update, reference, ready, reset, remove };
};
