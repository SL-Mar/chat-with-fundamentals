"use strict";
// The event strip uses the same time scale as the candles. A story may be
// published on a non-trading date, or after the last daily close.
window.cwfDaily = function (
  { api, esc, fmt, gain, popup, btn },
  node,
  chart,
  series,
  symbol,
  bars,
  interval = "1D",
) {
  node.classList.add("alert-host");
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
  let minimum = 0,
    dense = false;
  const grade = ["Minor", "Intermediate", "Major"];
  const colors = { support: "#46dcb0", resistance: "#ff808a" };
  const words = { support: "Support", resistance: "Resistance" };
  const active = (l) => enabled && l.rank >= minimum;
  function paint() {
    if (!source || destroyed) return;
    const h = node.clientHeight - scale.height();
    const seen = [],
      shown = { support: 0, resistance: 0 };
    const limit = h > 650 ? 5 : h > 340 ? 4 : 3;
    const floor = node.classList.contains("time-volume") ? 0.8 * h : h;
    const nearest = new Set(
      ["support", "resistance"].map((k) => levels.find((l) => active(l) && l.kind === k)),
    );
    // Keep the closest level on each side before prioritizing stronger lines.
    const candidates = levels
      .filter(active)
      .sort((a, b) => Number(nearest.has(b)) - Number(nearest.has(a)) || b.rank - a.rank);
    const visible = new Set();
    for (const l of candidates) {
      const y = series.priceToCoordinate(l.price);
      if (y == null || y < 0 || y > h) continue;
      if (
        !dense &&
        !nearest.has(l) &&
        (y > floor || seen.some((z) => Math.abs(y - z) < Math.max(21, h / 22)) || shown[l.kind] >= limit)
      )
        continue;
      seen.push(y);
      shown[l.kind]++;
      visible.add(l);
    }
    for (const l of levels) {
      const show = visible.has(l);
      if (show === l.visible) continue;
      l.visible = show;
      if (!show) {
        if (l.line) series.removePriceLine(l.line);
        l.line = null;
        continue;
      }
      const color = colors[l.kind];
      l.line = series.createPriceLine({
        price: l.price,
        title: l.tag,
        color: color + ["8a", "ad", "bf"][l.rank],
        lineWidth: l.rank === 2 ? 2 : 1,
        lineStyle: [1, 2, 0][l.rank],
        axisLabelVisible: true,
        axisLabelColor: l.rank === 2 ? (l.kind === "support" ? "#184838" : "#592e35") : "#222729",
        axisLabelTextColor: color,
      });
    }
    if (!button) return;
    button.dataset.shown = String(visible.size);
    button.dataset.count = String(levels.length);
    button.setAttribute("aria-pressed", String(enabled));
    const text = enabled
      ? ["support", "resistance"]
          .map((k) => {
            const l = levels.find((x) => active(x) && x.kind === k);
            return `<span class="sr-${k}">${k === "support" ? "S" : "R"} ${l ? fmt(l.price, digits) : "–"}</span>`;
          })
          .join("")
      : "";
    const label = !enabled
      ? "S/R off"
      : source.problem
        ? "S/R unavailable"
        : !levels.length
          ? "No pivots"
          : '<span class="sr-label">S/R</span>' + text;
    if (button.innerHTML !== label) button.innerHTML = label;
    button.title =
      source.problem ||
      `${interval} · ${visible.size} shown · ${levels.length} detected · Open support and resistance`;
    button.setAttribute("aria-label", "Support and resistance · " + button.textContent);
  }
  // Match by screen distance so adjacent levels, zoom and alert snapping agree.
  function hit(y, limit = 6) {
    let best = null,
      nearest = limit;
    for (const l of levels) {
      if (!l.visible) continue;
      const p = series.priceToCoordinate(l.price);
      if (p != null && Math.abs(p - y) <= nearest) {
        best = l;
        nearest = Math.abs(p - y);
      }
    }
    return best;
  }
  const probe = document.createElement("div");
  probe.className = "sr-probe";
  node.appendChild(probe);
  let hover = null;
  function showEvidence(point) {
    if (destroyed) return;
    const l = point && enabled && !node.querySelector(".placing") ? hit(point.y) : null;
    if (l === hover) return;
    hover = l;
    probe.replaceChildren();
    if (!l) return;
    const relative = (l.price / bars.at(-1)[1] - 1) * 100;
    const caption = document.createElement("span");
    caption.className = "sr-pop sr-" + l.kind;
    caption.textContent = `${l.tag} · ${fmt(l.price, digits)} · ${l.strength} · ${l.dates.length} ${l.dates.length === 1 ? "test" : "tests"} · ${relative > 0 ? "+" : ""}${fmt(relative)}%`;
    probe.append(caption);
    const y = series.priceToCoordinate(l.price);
    caption.style.top = Math.max(2, y < 42 ? y + 8 : y - 38) + "px";
    caption.style.left = Math.max(3, Math.min(point.x + 14, scale.width() - caption.offsetWidth - 2)) + "px";
    for (const d of l.dates) {
      const time = d.length === 10 ? d : Date.parse(d) / 1000;
      const x = scale.timeToCoordinate(time);
      if (x == null || x < 4 || x > scale.width() - 5) continue;
      const dot = document.createElement("i");
      dot.className = "sr-" + l.kind;
      dot.style.top = y + "px";
      dot.style.left = x + "px";
      probe.append(dot);
    }
  }
  const inspect = (p) => showEvidence(node.classList.contains("anchoring") ? null : p.point);
  const selectLevel = (p) => {
    if (node.classList.contains("anchoring")) return;
    const l = p.point && hit(p.point.y, 4);
    if (!l || node.querySelector(".placing")) return;
    describe();
    const row = document.querySelector('[data-zone-tag="' + l.tag + '"]');
    if (row) {
      row.open = true;
      row.scrollIntoView({ block: "nearest" });
    }
  };
  chart.subscribeCrosshairMove(inspect);
  chart.subscribeClick(selectLevel);
  function describe() {
    const { problem, tolerance, n, trimmed, closeOnly } = source;
    const rows = levels
      .map(
        (l) => `<details class="sr-row" data-zone-tag="${l.tag}" data-strength="${l.strength}"><summary>
      <b class="sr-${l.kind}">${l.tag} · ${fmt(l.price, digits)}</b><span>${l.strength}</span><span>${l.dates.length} ${l.dates.length === 1 ? "test" : "tests"}</span>
      <small>${l.visible ? "On chart" : !active(l) ? "Hidden" : "More levels"}</small></summary>
      <p>${words[l.kind]} · ${l.radius} bars on each side of the largest pivot · ${l.span} bars between first and last tests. ${l.flipped ? "Former " + (l.kind === "support" ? "resistance" : "support") + " across the current close." : ""}</p>
      <small>${l.dates.map(esc).join(" · ")}</small></details>`,
      )
      .join("");
    popup(
      "Support and resistance",
      `<div class="stack sr-detail">
      <b>${esc(symbol)} · ${interval} · ${esc(String(bars.at(-1)[0]))}</b>
      ${
        problem
          ? `<p>${esc(problem)}</p>`
          : `
      <div class="sr-key"><span>Major</span><span>Intermediate</span><span>Minor</span></div>
      <div class="line"><select id="srGrade" aria-label="Minimum strength">${["All strengths", "Intermediate and major", "Major only"].map((s, i) => `<option value="${i}" ${minimum === i ? "selected" : ""}>${s}</option>`).join("")}</select>
      <label class="check"><input type="checkbox" id="srDense" ${dense ? "checked" : ""}>Show every line</label></div>
      <small>${levels.filter((l) => l.visible).length} shown of ${levels.length} detected. Zoom changes spacing. The number after S or R ranks levels by distance from the latest close.</small>
      <div class="sr-levels">${rows || "No confirmed swings in this history."}</div>
      <details class="sr-guide"><summary>How CWF grades levels</summary>
      <p>${n} ${interval} bars · ${closeOnly ? "Closes only" : "Highs and lows"} · Last close ${fmt(bars.at(-1)[1], digits)}. ${trimmed ? "The study starts after a price jump above 40%." : ""}</p>
      <p>A swing needs 2, 5 or 10 bars on each side. Equal highs or lows count once. Each group uses a radius of ${fmt(tolerance, digits)} around its strongest pivot, the larger of 30% of mean true range over up to 14 bars or 0.2% of the close. Tests must be five bars apart. We average their prices.</p>
      <p>Major requires a span of 20 bars and four tests, three with a 5-bar pivot or two with a 10-bar pivot. Intermediate requires two tests or one pivot with at least five bars on each side. Other confirmed pivots are minor.</p>
      <p>Levels below the latest close are support. Levels above are resistance. Strength grades describe historical evidence only. Track snaps to displayed lines.</p></details>
      <div>${btn("toggleZones", enabled ? "Hide levels" : "Show levels", "", "ghost")}</div>`
      }</div>`,
    );
    const toggle = document.querySelector('[data-act="toggleZones"]');
    if (!toggle) return;
    toggle.onclick = (e) => {
      e.stopPropagation();
      showEvidence(null);
      enabled = !enabled;
      paint();
      e.target.closest("dialog").close();
    };
    document.querySelector("#srGrade").onchange = (e) => {
      minimum = Number(e.target.value);
      enabled = true;
      paint();
      describe();
    };
    document.querySelector("#srDense").onchange = (e) => {
      dense = e.target.checked;
      enabled = true;
      paint();
      describe();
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
    paint();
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
    if (!frame && !destroyed) frame = requestAnimationFrame(position);
  }
  scale.subscribeVisibleLogicalRangeChange(schedule);
  chart.subscribeCrosshairMove(schedule);
  node.addEventListener("wheel", schedule);
  const ro = new ResizeObserver(schedule);
  ro.observe(node);
  const tail = bars.slice(-252).map((row) => {
    const v = row.slice(0, 7);
    if (typeof v[0] === "number") v[0] = new Date(v[0] * 1000).toISOString().slice(0, 19) + "Z";
    return v;
  });
  const result =
    interval === "1D"
      ? api("context", { symbol, bars: tail })
      : api("levels", tail).then((s) => ({ levels: s, events: [] }));
  result
    .then(({ levels: s, events }) => {
      if (destroyed || !node.isConnected) return;
      source = s;
      const counters = { support: 0, resistance: 0 };
      const unique = new Set();
      for (const row of s.levels || []) {
        const price = Number(row.price.toFixed(digits)),
          kind = row.kind;
        if (unique.has(price) || price === Number(bars.at(-1)[1].toFixed(digits))) continue;
        unique.add(price);
        const number = ++counters[kind];
        levels.push({
          ...row,
          price,
          number,
          tag: (kind === "support" ? "S" : "R") + number,
          rank: grade.indexOf(row.strength),
          visible: false,
        });
      }
      if (button) {
        button.disabled = false;
        button.onclick = describe;
      }
      paint();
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
      if (button && !destroyed) {
        source = { problem: "Chart context unavailable. Refresh local data and try again." };
        button.disabled = false;
        button.onclick = describe;
        paint();
      }
    });
  return {
    snap(y) {
      const nearest = enabled && hit(y);
      if (nearest) return nearest.price;
      return series.coordinateToPrice(y);
    },
    remove() {
      destroyed = true;
      cancelAnimationFrame(frame);
      ro.disconnect();
      scale.unsubscribeVisibleLogicalRangeChange(schedule);
      chart.unsubscribeCrosshairMove(schedule);
      chart.unsubscribeCrosshairMove(inspect);
      chart.unsubscribeClick(selectLevel);
      probe.remove();
      node.removeEventListener("wheel", schedule);
      timeline.remove();
    },
  };
};
