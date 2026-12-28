"use strict";
window.cwfPair = async function (node, b, i, bars, { api, btn, esc, fmt, popup }, charts) {
  const [a, c] = b.symbols;
  const days = b.days;
  const study = await api("pair", {
    days,
    legs: bars.map((leg) => leg.slice(-800).map((row) => [row[0], row[1], row[3] ?? null])),
  });
  if (!node.isConnected) return "";
  const periods = [20, 60, 120, 252];
  const buttons = `<div class="tabs">${periods.map((n) => btn("pairDays", n + "D", i + ":" + n, n === days ? "active" : "")).join("")}</div>`;
  const top = `<div class="pair-top"><div class="line"><button class="pair-name" data-act="configure" data-id="${i}">${esc(a)} / ${esc(c)}</button><button class="link" data-act="reverse" data-id="${i}" title="Swap symbols and refit" aria-label="Swap symbols">⇄</button></div>${buttons}</div>`;
  if (!study.dates) {
    const need = bars
      .map((r, j) =>
        r.length <= days
          ? btn("buy", "Load " + b.symbols[j] + " · 1 credit", "prices:" + b.symbols[j], "link")
          : "",
      )
      .join("");
    node.innerHTML =
      top +
      `<div class="pad stack"><p>Found ${study.available} matching closes. Need ${days + 1} for this lookback.</p><div class="line">${need}${btn("configure", "Edit pair", i)}</div></div>`;
    return "";
  }
  const { dates, spread, ratio, beta, correlation, uneven, adjusted } = study;
  const different = a.split(".").at(-1) !== c.split(".").at(-1);
  node.innerHTML =
    top +
    `<div class="pair-reading"></div><div class="pair-chart tv-slot" aria-label="Historical pair spread"></div>
  <div class="pair-bottom">
  <div class="pair-stats"></div>
  ${uneven || different || !(beta > 0) ? `<small class="warn">${uneven ? "Latest dates differ. Using the last common close. " : ""}${different ? "Check currencies and closing times. " : ""}${beta == null ? "Flat second leg. Showing the ratio." : beta <= 0 ? "Nonpositive hedge. This is not a long / short offset." : ""}</small>` : ""}
  <div class="spread pair-foot"><button type="button" class="link pair-method">How it’s calculated</button><a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ ↗</a></div>
  </div>`;
  const tv = window.LightweightCharts;
  const chart = tv.createChart(node.querySelector(".pair-chart"), {
    autoSize: true,
    layout: { background: { type: tv.ColorType.Solid, color: "#151515" }, textColor: "#a2a3a2" },
    grid: { vertLines: { visible: false }, horzLines: { color: "#242424" } },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.11, bottom: 0.13 } },
    timeScale: {
      borderVisible: false,
      minBarSpacing: 0.1,
      rightOffset: 1,
      lockVisibleTimeRangeOnResize: true,
    },
    handleScroll: { vertTouchDrag: false, mouseWheel: false },
    handleScale: { pinch: true, mouseWheel: false },
    crosshair: { mode: tv.CrosshairMode.Normal },
  });
  charts.push(chart);
  const reading = node.querySelector(".pair-reading"),
    stats = node.querySelector(".pair-stats");
  const signed = (x) => (Number.isFinite(x) ? (x > 0 ? "+" : "") + fmt(x) + "σ" : "N/A");
  const stat = (l, v) => `<div><small>${l}</small><b>${v}</b></div>`;
  let line,
    mode = spread ? "spread" : "ratio",
    current;
  function read(j) {
    const k = j >= 0 ? j : days;
    const value = current.values[k];
    const z = current.sd ? (value - current.mean) / current.sd : null;
    reading.querySelector(".pair-cursor").textContent =
      dates[k] + "  ·  " + fmt(value, mode === "ratio" ? 4 : 2) + "  ·  " + signed(z);
  }
  function draw() {
    const isRatio = mode === "ratio";
    current = isRatio ? ratio : spread;
    const { mean, sd, z, values, crossings } = current;
    const precision = isRatio ? 4 : Math.abs(values.at(-1)) < 1 ? 4 : 2;
    const toggle = spread
      ? `<div class="tabs">${["spread", "ratio"].map((k) => `<button class="${mode === k ? "active" : ""}" data-plot="${k}">${k === "spread" ? "Spread" : "Ratio"}</button>`).join("")}</div>`
      : "<b>Ratio</b>";
    reading.innerHTML = toggle + '<span class="pair-cursor"></span>';
    reading.querySelectorAll("[data-plot]").forEach(
      (el) =>
        (el.onclick = () => {
          mode = el.dataset.plot;
          draw();
        }),
    );
    const last = values.at(-1),
      delta = last - values.at(-6);
    stats.innerHTML =
      stat(isRatio ? "Ratio" : "Spread", fmt(last, precision)) +
      stat("Z-score", signed(z)) +
      stat("5D change", (delta > 0 ? "+" : "") + fmt(delta, precision)) +
      stat("Mean crosses", crossings) +
      stat("Return corr.", fmt(correlation, 2)) +
      stat("Hedge β", fmt(beta, 3));
    if (line) chart.removeSeries(line);
    line = chart.addSeries(tv.BaselineSeries, {
      baseValue: { type: "price", price: mean },
      topLineColor: "#65dcbd",
      bottomLineColor: "#f18e88",
      topFillColor1: "rgba(83,211,172,.24)",
      topFillColor2: "rgba(83,211,172,.025)",
      bottomFillColor1: "rgba(241,142,136,.02)",
      bottomFillColor2: "rgba(241,142,136,.23)",
      lineWidth: 2,
      priceLineVisible: false,
      baseLineVisible: false,
      priceFormat: { type: "price", precision, minMove: 10 ** -precision },
      autoscaleInfoProvider: (base) => {
        const info = base();
        if (info?.priceRange && sd) {
          info.priceRange.minValue = Math.min(info.priceRange.minValue, mean - 2 * sd);
          info.priceRange.maxValue = Math.max(info.priceRange.maxValue, mean + 2 * sd);
        }
        return info;
      },
    });
    line.setData(dates.map((time, j) => ({ time, value: values[j] })));
    for (const n of sd ? [-2, 0, 2] : [0])
      line.createPriceLine({
        price: mean + n * (sd || 0),
        title: n ? (n > 0 ? "+2σ" : "−2σ") : "Mean",
        axisLabelVisible: true,
        color: n ? "#756746" : "#687993",
        lineStyle: n ? tv.LineStyle.Dashed : tv.LineStyle.Dotted,
        lineWidth: 1,
      });
    chart.timeScale().fitContent();
    read(days);
  }
  chart.subscribeCrosshairMove((p) => read(dates.indexOf(p.time)));
  draw();
  node.querySelector(".pair-method").onclick = () => envPopup();
  function envPopup() {
    const msg = `<div class="stack"><b>${esc(a)} − ${fmt(beta, 4)} × ${esc(c)}</b>
    <p>Fit the first close on the second, with an intercept, across ${days} shared dates from ${dates[0]} to ${dates.at(-2)}. The slope is β. Spread is the first price minus β times the second. Ratio divides the first price by the second.</p>
    <p>${adjusted ? "Both legs use adjusted closes." : "Both legs use raw closes. Splits and dividends can distort this chart."} The latest close on ${dates.at(-1)} is held out of the fit and the bands.</p>
    <p>Mean ${fmt(current.mean, 4)} · Population deviation ${fmt(current.sd, 4)}. Z measures distance from the mean in standard deviations. Bands mark ±2 deviations. Crosses count changes of side around this fixed mean. Return correlation uses the ${days} shared changes.</p>
    <p>The historical curve uses a single fitted hedge. It cannot establish cointegration or future reversion.</p></div>`;
    popup("Pair calculation", msg);
  }
  return JSON.stringify({
    symbols: b.symbols,
    days,
    close: dates.at(-1),
    hedge: beta,
    spreadZ: spread?.z,
    crossings: spread?.crossings,
    correlation,
    uneven,
    different,
    adjusted,
  });
};
