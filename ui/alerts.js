"use strict";
// Price alerts belong to symbols, not to chart instances or View layouts.
window.cwfAlerts = function ({ api, esc, fmt, say, safely, btn, popup, gain }) {
  let items = [],
    seriesId = 0;
  const mounted = new Set();
  const money = (price, t) => fmt(price, t.endsWith(".FOREX") ? 5 : price < 1 ? 4 : 2);
  const label = (a) => (a.level > a.reference ? "≥ " : "≤ ") + money(a.level, a.symbol);
  function panel() {
    const rows = [...items].sort((a, b) => Number(!!b.hit) - Number(!!a.hit));
    return `<div class="alert-list">${
      rows
        .map(
          (a) => `<div class="alert-row">
      ${btn("ticker", a.symbol, a.symbol, "ticker")}<b>${label(a)}</b>
      <small class="${a.hit ? "warn" : ""}">${a.hit ? esc(a.hit) + " · Closed at " + money(a.close, a.symbol) : "Armed · After " + esc(a.date)}</small>
      ${btn("removeAlert", a.hit ? "Dismiss" : "Remove", a.id, "link")}</div>`,
        )
        .join("") || "<p>Use Track on a price chart, then select a level.</p>"
    }</div>
      <small>Checked against new daily closes saved on this computer. Live trades do not trigger these alerts.</small>`;
  }
  async function sync(request = { action: "list" }) {
    const id = ++seriesId;
    const out = await api("alerts", request);
    if (id !== seriesId) return;
    const previous = items;
    items = out.items;
    const fired = items.filter((a) => a.hit);
    const nav = document.querySelector("#alertList");
    nav.hidden = !items.length;
    nav.classList.toggle("fired", !!fired.length);
    nav.querySelector("span").textContent = fired.length ? fired.length + " hit" : String(items.length);
    const hit = fired.find((a) => !previous.some((old) => old.id === a.id && old.hit));
    if (hit)
      say(
        hit.symbol +
          " closed at " +
          money(hit.close, hit.symbol) +
          " on " +
          hit.hit +
          " · Alert " +
          label(hit),
      );
    if (JSON.stringify(previous) !== JSON.stringify(items)) {
      for (const chart of mounted) chart.refresh();
      const list = document.querySelector("#currentAlerts");
      if (list) list.innerHTML = panel();
    }
  }
  function show() {
    popup("Price alerts", `<div id="currentAlerts">${panel()}</div>`);
  }
  async function remove(id) {
    await sync({ action: "remove", id });
    say("Price alert removed.");
  }
  const button = () =>
    `<button type="button" class="track-price" aria-pressed="false" title="Place an alert on a future daily close"><svg aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" width="15" height="15"><path d="M4 13c1-1 1-3 1-5a5 5 0 0 1 10 0c0 2 0 4 1 5l1 1H3zM8 16q2 3 4 0"/></svg> Track</button>`;
  function bind(node, chart, series, symbol, tape, track, bars, interval = "1D") {
    const tv = window.LightweightCharts;
    const daily = bars?.length
      ? window.cwfDaily({ api, esc, fmt, popup, btn, gain }, node, chart, series, symbol, bars, interval)
      : null;
    if (!track || !tape?.date || !(tape.close > 0)) return () => daily?.remove();
    const digits = symbol.endsWith(".FOREX") ? 5 : tape.close < 1 ? 4 : 2;
    const layer = document.createElement("div");
    node.classList.add("alert-host");
    layer.className = "alert-layer";
    node.append(layer);
    const lines = [];
    let active = false,
      held = null,
      pending = false,
      level = null,
      guide = null,
      tip = null,
      quick = null,
      raf = 0;
    const stop = new AbortController(),
      options = { signal: stop.signal };
    const original = track.innerHTML;
    const close = tape.close;
    function position() {
      if (!node.isConnected) return;
      const used = [];
      for (const { a, tag } of lines) {
        const y = series.priceToCoordinate(a.level);
        tag.hidden = y == null || y < 0 || y > node.offsetHeight - chart.timeScale().height();
        if (tag.hidden) continue;
        let x = 6;
        for (const [prior, right] of used) if (Math.abs(y - prior) < 28) x = Math.max(x, right);
        if (x + tag.offsetWidth > node.clientWidth - 48) x = 6;
        tag.style.left = x + "px";
        tag.style.top = Math.max(14, y) + "px";
        used.push([y, x + tag.offsetWidth + 3]);
      }
    }
    function layout() {
      if (!raf)
        raf = requestAnimationFrame(() => {
          raf = 0;
          position();
        });
    }
    const observer = new ResizeObserver(layout);
    observer.observe(node);
    chart.timeScale().subscribeVisibleLogicalRangeChange(layout);
    node.addEventListener("pointermove", layout, options);
    node.addEventListener("wheel", layout, options);
    window.addEventListener("pointerup", layout, options);
    function cancel() {
      active = false;
      held = null;
      level = null;
      guide?.remove();
      tip?.remove();
      quick?.remove();
      guide = null;
      tip = null;
      quick = null;
      track.innerHTML = original;
      track.setAttribute("aria-pressed", "false");
      layer.classList.remove("placing");
    }
    function preview(price) {
      if (!Number.isFinite(price) || price <= 0) {
        level = null;
        guide.hidden = true;
        return;
      }
      level = Number(price.toFixed(digits));
      guide.hidden = false;
      guide.style.top = series.priceToCoordinate(level) + "px";
      guide.querySelector("span").textContent =
        "Close " + (level >= close ? "≥ " : "≤ ") + fmt(level, digits);
    }
    function start(a = null) {
      if (pending) return;
      for (const item of mounted) item.cancel();
      active = true;
      track.textContent = "Cancel";
      track.setAttribute("aria-pressed", "true");
      layer.classList.add("placing");
      guide = document.createElement("div");
      guide.className = "alert-guide";
      guide.innerHTML = "<span></span>";
      tip = document.createElement("small");
      tip.className = "alert-help";
      tip.textContent = "Choose a level · Daily close";
      layer.append(guide, tip);
      preview(a?.level || close);
    }
    function setPoint(e) {
      const y = e.clientY - node.getBoundingClientRect().top;
      if (y < 0 || y >= node.clientHeight - chart.timeScale().height()) return preview(null);
      preview(daily ? daily.snap(y) : series.coordinateToPrice(y));
    }
    function commit(existing = null) {
      const next = level;
      cancel();
      if (!next || existing?.level === next) return;
      if (next === close) {
        say("Select a level above or below the last close.");
        return;
      }
      pending = true;
      track.disabled = true;
      safely(async () => {
        try {
          await sync({
            action: "set",
            symbol,
            level: next,
            close,
            date: tape.date,
            replace: existing?.id || null,
          });
          say(
            `${symbol} · Alert armed for a new daily close ${next > close ? "≥" : "≤"} ${fmt(next, digits)}`,
          );
        } finally {
          pending = false;
          track.disabled = false;
        }
      });
    }
    track.addEventListener("click", () => (active ? cancel() : start()), options);
    node.addEventListener(
      "contextmenu",
      (e) => {
        if (pending || held || e.target.closest("button,a")) return;
        const rect = node.getBoundingClientRect();
        if (e.clientX - rect.left >= chart.timeScale().width()) return;
        e.preventDefault();
        e.stopPropagation();
        if (active) {
          cancel();
          return;
        }
        start();
        setPoint(e);
        if (!level || level === close) {
          cancel();
          return;
        }
        tip.remove();
        quick = document.createElement("button");
        quick.type = "button";
        quick.className = "alert-at";
        quick.textContent = "Alert on close " + (level > close ? "≥ " : "≤ ") + fmt(level, digits);
        quick.onclick = () => commit();
        layer.append(quick);
        quick.style.left =
          Math.max(2, Math.min(e.clientX - rect.left - 16, node.clientWidth - quick.offsetWidth - 4)) + "px";
        quick.style.top =
          Math.min(node.clientHeight - quick.offsetHeight - 2, e.clientY - rect.top + 4) + "px";
        quick.focus({ preventScroll: true });
      },
      options,
    );
    document.addEventListener(
      "pointerdown",
      (e) => {
        if (quick && !quick.contains(e.target)) cancel();
      },
      { ...options, capture: true },
    );
    layer.addEventListener(
      "pointerdown",
      (e) => {
        if (!active || quick || held || e.button !== 0 || !e.isPrimary) return;
        e.preventDefault();
        held = { pointer: e.pointerId };
        layer.setPointerCapture(e.pointerId);
        setPoint(e);
      },
      options,
    );
    layer.addEventListener(
      "pointermove",
      (e) => {
        if (active && !quick && (!held || held.pointer === e.pointerId)) setPoint(e);
      },
      options,
    );
    layer.addEventListener(
      "pointerup",
      (e) => {
        if (held?.pointer !== e.pointerId) return;
        if (held.existing && Math.abs(e.clientY - held.y) < 3) {
          cancel();
          return;
        }
        setPoint(e);
        commit(held.existing);
      },
      options,
    );
    layer.addEventListener("pointercancel", cancel, options);
    window.addEventListener("blur", cancel, options);
    document.addEventListener(
      "keydown",
      (e) => {
        if (!active) return;
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopImmediatePropagation();
          cancel();
        } else if (e.key === "Enter" && !held) {
          e.preventDefault();
          commit();
        } else if (!quick && ["ArrowDown", "ArrowUp"].includes(e.key)) {
          e.preventDefault();
          const px =
            series.priceToCoordinate(level ?? close) + (e.key === "ArrowUp" ? -1 : 1) * (e.shiftKey ? 10 : 2);
          preview(series.coordinateToPrice(px));
        }
      },
      { ...options, capture: true },
    );
    function refresh() {
      cancel();
      for (const { line, tag } of lines) {
        series.removePriceLine(line);
        tag.remove();
      }
      lines.length = 0;
      for (const a of items.filter((x) => x.symbol === symbol && !x.hit)) {
        const line = series.createPriceLine({
          price: a.level,
          color: "#efbc6a",
          lineWidth: 1,
          lineStyle: tv.LineStyle.Dashed,
          axisLabelVisible: true,
          axisLabelColor: "#efbc6a",
          axisLabelTextColor: "#161616",
          title: "",
        });
        const tag = document.createElement("div");
        tag.className = "alert-tag";
        tag.innerHTML = `<button type="button" class="drag-alert" title="Drag to change this daily close alert" aria-label="Move ${esc(symbol)} price alert ${label(a)}">⠿ ${label(a)}</button><button type="button" title="Remove alert" aria-label="Remove ${esc(symbol)} price alert" data-act="removeAlert" data-id="${a.id}">×</button>`;
        tag.querySelector(".drag-alert").onpointerdown = (e) => {
          if (pending || e.button !== 0 || !e.isPrimary) return;
          e.preventDefault();
          e.stopPropagation();
          start(a);
          held = { pointer: e.pointerId, existing: a, y: e.clientY };
          layer.setPointerCapture(e.pointerId);
        };
        layer.append(tag);
        lines.push({ line, tag, a });
      }
      layout();
    }
    const instance = { refresh, cancel };
    mounted.add(instance);
    refresh();
    return () => {
      daily?.remove();
      mounted.delete(instance);
      stop.abort();
      observer.disconnect();
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(layout);
      cancelAnimationFrame(raf);
      layer.remove();
    };
  }
  const zones = () =>
    '<button class="zones" data-zones type="button" disabled aria-pressed="true" aria-label="Support and resistance" title="Calculating support and resistance">S/R</button>';
  return { button, sync, bind, show, remove, zones };
};
