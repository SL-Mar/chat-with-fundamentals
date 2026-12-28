"use strict";
// CWF SDK v1. The planner can compose known operations. The renderer never
// evaluates strings as code. The same study runs in Chat and in a saved View.
window.cwfSDK = function ({ esc, btn, api, fmt, gain }, block) {
  function compile(q) {
    if (!/\b(ytd|year.to.date|base 100|common (reference|base)|rebased?|relative performance)\b/i.test(q))
      return null;
    const proxy =
      /\b(fr|france|french|cac(?:\s*40)?)\b/i.test(q) &&
      /\b(us|usa|united states|american|s&p(?:\s*500)?|spy)\b/i.test(q);
    const names = [...new Set(q.toUpperCase().match(/\b[A-Z0-9_-]{1,18}\.(?:PA|US|FOREX)\b/g) || [])];
    const symbols = names.length === 2 ? names : proxy ? ["CAC.PA", "SPY.US"] : [];
    if (!symbols.length) return null;
    const match = q.match(/\b(21|63|126|252)\s*(?:d|session)/i);
    const days = /\bytd|year.to.date/i.test(q) ? 0 : match ? Number(match[1]) : 252;
    return {
      name: (proxy ? "France vs US" : symbols.join(" vs ")) + " · " + (days ? days + "D" : "YTD"),
      blocks: [block("comparison", { symbols, days })],
    };
  }
  async function plot(node, b, i, bars, charts) {
    const periods = [0, 21, 63, 126, 252];
    const [a, c] = b.symbols;
    const proxy = b.symbols.some((s) => ["SPY.US", "CAC.PA"].includes(s));
    const top = `<div class="pair-top"><b>Relative performance · Base 100</b><div class="tabs">${periods.map((n) => btn("pairDays", n ? n + "D" : "YTD", i + ":" + n, n === b.days ? "active" : "")).join("")}</div></div>`;
    const foot = `<small>${proxy ? "CAC.PA and SPY.US are ETF proxies where shown. " : ""}Raw closes in listing currencies. No exchange rate or dividend adjustment.</small>`;
    let data;
    try {
      data = await api("compare", {
        days: b.days,
        legs: bars.map((leg) => leg.slice(-800).map((row) => [row[0], row[1]])),
      });
    } catch (error) {
      if (node.isConnected)
        node.innerHTML =
          top +
          `<div class="pad stack"><p>${esc(error.message)}</p><div class="line">${b.symbols.map((t) => btn("buy", "Update " + t + " · 1 credit", "prices:" + t, "link")).join("")}</div>${foot}</div>`;
      return "";
    }
    if (!node.isConnected) return "";
    const { points, base, uneven } = data,
      last = points.at(-1),
      first = points[0];
    const diff = last[1] - last[2];
    node.innerHTML =
      top +
      `<div class="compare-strip"><b>${esc(a)} ${gain(last[1] / 100 - 1)}</b><b>${esc(c)} ${gain(last[2] / 100 - 1)}</b><span>${esc(diff === 0 ? "Even" : (diff > 0 ? a : c) + " leads by " + fmt(Math.abs(diff)) + " pp")}</span></div>
        <div class="pair-chart tv-slot" aria-label="Comparison from a common base of 100"></div>
        <div class="pair-bottom stack"><b class="pair-cursor"></b><small>${first[0]} to ${last[0]} · ${points.length} common closes · Start ${fmt(base[0])} / ${fmt(base[1])}${uneven ? " · Latest dates differ" : ""}</small>${foot}
        <a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noopener noreferrer">TradingView Lightweight Charts™ ↗</a></div>`;
    const tv = window.LightweightCharts;
    const chart = tv.createChart(node.querySelector(".tv-slot"), {
      autoSize: true,
      layout: { background: { type: tv.ColorType.Solid, color: "#151515" }, textColor: "#a5a6a7" },
      grid: { vertLines: { visible: false }, horzLines: { color: "#252525" } },
      rightPriceScale: { borderVisible: false },
      timeScale: { minBarSpacing: 0.1, lockVisibleTimeRangeOnResize: true, borderVisible: false },
      handleScale: { mouseWheel: false },
      handleScroll: { mouseWheel: false, vertTouchDrag: false },
    });
    charts.push(chart);
    for (const [j, color] of [
      [1, "#69d9bb"],
      [2, "#8cb9ff"],
    ]) {
      const line = chart.addSeries(tv.LineSeries, { lineWidth: 2, color, priceLineVisible: false });
      line.setData(points.map((p) => ({ time: p[0], value: p[j] })));
      if (j === 1)
        line.createPriceLine({
          price: 100,
          color: "#858585",
          lineStyle: tv.LineStyle.Dashed,
          axisLabelVisible: false,
        });
    }
    chart.timeScale().fitContent();
    function read(p) {
      node.querySelector(".pair-cursor").textContent =
        p[0] + " · " + a + " " + fmt(p[1]) + " · " + c + " " + fmt(p[2]);
    }
    chart.subscribeCrosshairMove((p) => read(points.find((v) => v[0] === p.time) || last));
    read(last);
    return JSON.stringify({ symbols: b.symbols, first, last });
  }
  return { compile, plot };
};
