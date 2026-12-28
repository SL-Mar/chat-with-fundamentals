"use strict";
// The event strip uses the same time scale as the candles. A story may be
// published on a non-trading date, or after the last daily close.
window.cwfDaily = function ({ api, esc, fmt, gain, popup, btn }, node, chart, series, symbol, bars) {
  const host = node.closest(".price-panel,.view-block");
  const button = host.querySelector("[data-zones]");
  const digits = symbol.endsWith(".FOREX") ? 5 : bars.at(-1)[1] < 1 ? 4 : 2;
  const scale = chart.timeScale();
  const timeline = document.createElement("div");
  timeline.className = "event-strip";
  node.appendChild(timeline);
  const levels = [],
    clusters = [];
  let destroyed = false,
    frame = 0,
    enabled = true,
    markers = [],
    source;
  function describe() {
    const { support, resistance, problem, tolerance, n } = source;
    popup(
      "Support and resistance",
      `<div class="stack">
      <b>${esc(symbol)} · ${esc(bars.at(-1)[0])}</b>
      ${
        problem
          ? `<p>${esc(problem)}</p>`
          : `${[
              ["Support", support],
              ["Resistance", resistance],
            ]
              .map(
                ([k, v]) =>
                  `<div><b>${k} · ${v ? fmt(v.price, digits) : "No repeated level"}</b>${v ? `<p>${v.dates.length} tests · ${v.dates.join(" · ")}</p>` : ""}</div>`,
              )
              .join("")}
      <p>Across ${n} daily bars, a pivot must be strictly higher or lower than the two bars on each side. We group like pivots within ${fmt(tolerance, digits)} of each seed, keeping touches at least five sessions apart.</p>
      <p>The tolerance is the larger of 0.35 × ATR(14) and 0.2% of the last close. We average groups with at least two touches, then show the nearest low group below price and high group above. Levels update as new daily bars arrive.</p>`
      }
      <small>Track snaps to a nearby level. Alerts use the rounded price you see and stay fixed when the study changes.</small>
      <div>${btn("toggleZones", enabled ? "Hide levels" : "Show levels", "", "ghost")}</div></div>`,
    );
    document.querySelector('[data-act="toggleZones"]').onclick = (e) => {
      e.stopPropagation();
      enabled = !enabled;
      for (const { line } of levels) line.applyOptions({ lineVisible: enabled, axisLabelVisible: enabled });
      button?.setAttribute("aria-pressed", String(enabled));
      e.target.closest("dialog").close();
    };
  }
  function showEvents(group) {
    popup(
      symbol + " · News",
      `<div class="stack catalyst-list">${group
        .map(({ index, articles }) => {
          const close = bars[index]?.[1],
            prior = bars[index - 1]?.[1],
            later = bars[index + 5]?.[1];
          return `<section><div class="spread"><b>${index < 0 ? "After latest close" : esc(bars[index][0])}</b>${close ? `<span>Day ${gain(prior ? close / prior - 1 : null)} · Next 5 ${gain(later ? later / close - 1 : null)}</span>` : ""}</div>
      ${articles.map((n) => `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer"><small>${esc(n.date)} · ${esc(n.host)}</small>${esc(n.title)} ↗</a>`).join("")}</section>`;
        })
        .join("")}
    <small>Stories align with their publication date or the next available trading session. After-hours releases may affect the following day. Raw close changes provide context only. A matching date does not establish cause.</small></div>`,
    );
  }
  function position() {
    frame = 0;
    if (destroyed || !node.isConnected) return;
    const edge = scale.width() - 10;
    timeline.style.bottom = scale.height() + 4 + "px";
    const groups = [];
    for (const entry of markers) {
      const x = entry.index < 0 ? edge : scale.timeToCoordinate(bars[entry.index][0]);
      if (x == null || x < 0 || x > edge + 10) continue;
      const prev = groups.at(-1);
      const left = Math.max(11, Math.min(edge, x));
      if (prev && left - prev.x < 20) prev.entries.push(entry);
      else groups.push({ x: left, entries: [entry] });
    }
    while (clusters.length > groups.length) clusters.pop().remove();
    groups.forEach(({ x, entries }, index) => {
      let dot = clusters[index];
      if (!dot) {
        dot = document.createElement("button");
        dot.className = "event-dot";
        dot.type = "button";
        timeline.append(dot);
        clusters.push(dot);
      }
      const stories = entries.flatMap((o) => o.articles);
      dot.title = stories.map((a) => a.date + " · " + a.title).join("\n");
      dot.setAttribute("aria-label", "News · " + dot.title);
      dot.classList.toggle(
        "after-close",
        entries.some((o) => o.index < 0),
      );
      dot.textContent = stories.length === 1 ? "N" : String(stories.length);
      dot.style.left = x + "px";
      dot.onclick = () => showEvents(entries);
    });
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(position);
  }
  scale.subscribeVisibleLogicalRangeChange(schedule);
  const ro = new ResizeObserver(schedule);
  ro.observe(node);
  api("context", { symbol, bars: bars.slice(-252).map((row) => row.slice(0, 7)) })
    .then(({ levels: s, events }) => {
      if (destroyed || !node.isConnected) return;
      source = s;
      for (const [kind, name, color] of [
        ["support", "S", "#4bc7a3"],
        ["resistance", "R", "#e88291"],
      ]) {
        const pivot = s[kind];
        if (!pivot) continue;
        const price = Number(pivot.price.toFixed(digits));
        const line = series.createPriceLine({
          price,
          title: name,
          color,
          lineWidth: 1,
          lineStyle: window.LightweightCharts.LineStyle.Dotted,
          axisLabelVisible: true,
          axisLabelColor: "#232625",
          axisLabelTextColor: color,
        });
        levels.push({ line, price, name });
      }
      if (button) {
        button.disabled = false;
        button.title =
          levels.map((l) => l.name + " " + fmt(l.price, digits)).join(" · ") ||
          "See how support and resistance are calculated";
        button.onclick = describe;
        button.dataset.count = String(levels.length);
      }
      const grouped = new Map();
      for (const item of events) {
        if (item.date < bars[0][0]) continue;
        const i = bars.findIndex((row) => row[0] >= item.date);
        if (!grouped.has(i)) grouped.set(i, []);
        grouped.get(i).push(item);
      }
      markers = [...grouped]
        .map(([index, articles]) => ({ index, articles }))
        .sort((a, b) => (a.index < 0 ? Infinity : a.index) - (b.index < 0 ? Infinity : b.index));
      schedule();
    })
    .catch(() => {
      if (button && !destroyed) button.title = "No chart context available.";
    });
  return {
    snap(y) {
      if (enabled)
        for (const l of levels) {
          const p = series.priceToCoordinate(l.price);
          if (p != null && Math.abs(p - y) <= 6) return l.price;
        }
      return series.coordinateToPrice(y);
    },
    remove() {
      destroyed = true;
      cancelAnimationFrame(frame);
      ro.disconnect();
      scale.unsubscribeVisibleLogicalRangeChange(schedule);
      timeline.remove();
    },
  };
};
