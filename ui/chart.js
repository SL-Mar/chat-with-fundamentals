"use strict";

// Daily candles and volume share a timeline. All plotted levels are supplied
// by the Rust review. Zooming and hiding a study never recompute a level.
window.cwfChart = function mount(node, data, plan, days, setRange, alerts, ticker) {
  const tv = window.LightweightCharts;
  const box = node.closest(".price-panel");
  const rows = data.bars;
  const digits = data.tape.close < 1 ? 4 : 2;
  const money = new Intl.NumberFormat("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const volumeFormat = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
  const up = "#32d2ac",
    down = "#fb7181",
    gold = "#f4be60",
    blue = "#83aaff";
  const priceFormat = { type: "price", precision: digits, minMove: 10 ** -digits };
  const last = rows.length - 1;
  const lastClose = rows[last][1];
  const chart = tv.createChart(node, {
    autoSize: true,
    layout: {
      background: { type: tv.ColorType.Solid, color: "#141414" },
      textColor: "#94a9be",
      fontFamily: "Inter, system-ui, sans-serif",
      fontSize: node.clientWidth < 480 ? 10 : 12,
      attributionLogo: true,
    },
    grid: { vertLines: { color: "#1d1d1d" }, horzLines: { color: "#262626" } },
    localization: { locale: "en-US", dateFormat: "dd MMM yyyy" },
    rightPriceScale: {
      borderVisible: false,
      scaleMargins: { top: 0.11, bottom: 0.26 },
      minimumWidth: digits === 4 ? 72 : 61,
      alignLabels: true,
    },
    timeScale: {
      borderColor: "#20344a",
      minBarSpacing: 0.4,
      lockVisibleTimeRangeOnResize: true,
      fixLeftEdge: true,
      rightOffset: 4,
    },
    crosshair: {
      mode: tv.CrosshairMode.Normal,
      vertLine: { color: "#88a6bf", labelBackgroundColor: "#344c62" },
      horzLine: { color: "#88a6bf", labelBackgroundColor: "#344c62" },
    },
    handleScroll: { vertTouchDrag: false, mouseWheel: false },
    handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true },
  });
  // API instruments sometimes have only closes. Never invent highs or lows.
  const complete = rows.every(
    (r) => r[4] > 0 && r[6] > 0 && r[5] >= Math.max(r[4], r[1]) && r[6] <= Math.min(r[4], r[1]),
  );
  const base = {
    priceFormat,
    priceLineVisible: false,
    lastValueVisible: true,
    autoscaleInfoProvider: (base) => {
      const v = base();
      if (v?.priceRange && showLevels && plan) {
        v.priceRange.minValue = Math.min(v.priceRange.minValue, plan.trigger, plan.stop);
        v.priceRange.maxValue = Math.max(v.priceRange.maxValue, plan.trigger, plan.stop);
      }
      return v;
    },
  };
  let showLevels = !!plan;
  const candles = complete
    ? chart.addSeries(tv.CandlestickSeries, {
        ...base,
        upColor: up,
        wickUpColor: up,
        downColor: down,
        wickDownColor: down,
        borderVisible: false,
      })
    : chart.addSeries(tv.AreaSeries, {
        ...base,
        lineColor: up,
        lineWidth: 2,
        topColor: "#32d2ac30",
        bottomColor: "#32d2ac00",
      });
  candles.setData(
    rows.map((r) =>
      complete ? { time: r[0], open: r[4], high: r[5], low: r[6], close: r[1] } : { time: r[0], value: r[1] },
    ),
  );
  const volume = window.cwfVolume.mount(node, chart, candles, rows, priceFormat, ticker);
  const toggle = (id, change) => {
    const b = box.querySelector('[data-study="' + id + '"]');
    if (!b) return;
    b.onclick = () => {
      const visible = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", String(visible));
      change(visible);
    };
  };
  for (const [period, color] of [
    [20, gold],
    [50, blue],
  ]) {
    const ma = chart.addSeries(tv.LineSeries, {
      lineWidth: 2,
      color,
      lastValueVisible: false,
      priceLineVisible: false,
      crosshairMarkerVisible: false,
      priceFormat,
    });
    let total = 0;
    const points = [];
    for (let i = 0; i < rows.length; i++) {
      total += rows[i][1];
      if (i >= period) total -= rows[i - period][1];
      if (i >= period - 1) points.push({ time: rows[i][0], value: total / period });
    }
    ma.setData(points);
    toggle(period, (v) => ma.applyOptions({ visible: v }));
  }
  if (plan) {
    const lines = [
      [plan.trigger, "Trigger", "#67e6ce"],
      [plan.stop, "Stop", "#ff8992"],
    ].map(([price, title, color]) =>
      candles.createPriceLine({
        price,
        title,
        color,
        axisLabelColor: color,
        axisLabelTextColor: "#08151f",
        lineWidth: 1,
        lineStyle: tv.LineStyle.Dashed,
        axisLabelVisible: true,
      }),
    );
    toggle("levels", (v) => {
      showLevels = v;
      for (const line of lines) line.applyOptions({ lineVisible: v, axisLabelVisible: v });
      candles.priceScale().applyOptions({ autoScale: true });
    });
  }
  const reading = box.querySelector("#reading");
  const indices = new Map(rows.map((r, i) => [r[0], i]));
  let cursorTime, liveBar;
  const inspected = () => {
    const partial = liveBar && (cursorTime == null || liveBar.time === cursorTime);
    const row = partial
      ? [liveBar.time, liveBar.close, liveBar.volume, null, liveBar.open, liveBar.high, liveBar.low]
      : rows[indices.get(cursorTime) ?? last];
    const fields = [
      ["", (partial ? "Partial · " : "") + row[0]],
      ...(complete
        ? [
            ["O", money.format(row[4])],
            ["H", money.format(row[5])],
            ["L", money.format(row[6])],
          ]
        : []),
      ["C", money.format(row[1])],
      ["Vol", Number.isFinite(row[2]) ? volumeFormat.format(row[2]) : "N/A"],
    ];
    reading.replaceChildren(
      ...fields.map(([name, value]) => {
        const el = document.createElement("span");
        if (name) el.append(name + " ");
        const num = document.createElement("b");
        num.textContent = value;
        if (name === "C") num.className = row[1] >= (row[4] ?? lastClose) ? "pos" : "neg";
        el.append(num);
        return el;
      }),
    );
  };
  inspected();
  chart.subscribeCrosshairMove((p) => {
    cursorTime = p.time;
    inspected();
  });
  const unlive = window.cwfLive.bind(node, candles, ticker, {
    chart,
    rows,
    complete,
    volume,
    interval: "1D",
    through: rows[last][0],
    onBar(bar) {
      liveBar = bar;
      inspected();
    },
  });
  const select = (n) => {
    days = n;
    setRange(n);
    const length = Math.min(n, rows.length);
    // Keep the newest candles clear of the two price labels on narrow displays.
    const inset = plan ? 72 : 54;
    const plot = Math.max(100, node.clientWidth - (digits === 4 ? 72 : 61) - inset);
    chart.timeScale().setVisibleLogicalRange({
      from: Math.max(-0.5, last - length + 0.5),
      to: last + 1 + Math.max(2, (length * inset) / plot),
    });
    candles.priceScale().applyOptions({ autoScale: true });
    for (const button of box.querySelectorAll("[data-period]")) {
      button.setAttribute("aria-pressed", String(Number(button.dataset.period) === n));
    }
  };
  for (const button of box.querySelectorAll("[data-period]")) {
    button.onclick = () => select(Number(button.dataset.period));
  }
  const expand = box.querySelector("[data-expand]");
  function enlarge(on) {
    box.classList.toggle("enlarged", on);
    document.body.classList.toggle("zooming", on);
    expand.setAttribute("aria-pressed", String(on));
    expand.title = on ? "Collapse chart" : "Expand chart";
    expand.setAttribute("aria-label", expand.title);
  }
  expand.onclick = () => enlarge(!box.classList.contains("enlarged"));
  const escape = (e) => {
    if (!e.defaultPrevented && e.key === "Escape" && box.classList.contains("enlarged")) enlarge(false);
  };
  document.addEventListener("keydown", escape);
  select(days);
  const unbind = alerts?.bind(
    node,
    chart,
    candles,
    ticker,
    data.tape,
    box.querySelector(".track-price"),
    rows,
  );
  return () => {
    unbind?.();
    unlive();
    volume.remove();
    document.removeEventListener("keydown", escape);
    enlarge(false);
    chart.remove();
  };
};
