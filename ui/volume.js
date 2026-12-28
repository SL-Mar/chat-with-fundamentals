"use strict";
// Chart-only volume studies. The signed direction of a candle never assigns
// volume to buyers or sellers. All chart studies use the loaded bars only.
window.cwfVolume = (() => {
  const valid = (b) => Number.isFinite(b[2]) && b[2] >= 0;
  const ranged = (b) => Number.isFinite(b[5]) && b[5] >= b[1] && b[1] >= b[6] && b[6] > 0;
  const label = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
  const controls = (intraday = false) => `<span class="vol-tools">
    <button type="button" data-study="vol" aria-pressed="true" aria-label="Volume by time" title="Volume by time · Total per candle"><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M2 13V8m5 5V2m5 11V5"/></svg>Vol</button>
    <button type="button" data-study="profile" aria-pressed="true" aria-label="Estimated volume by price"><svg viewBox="0 0 14 14" aria-hidden="true"><path d="M1 2h7M1 7h12M1 12h5"/></svg>≈ Profile</button>
    <button type="button" data-study="vwap" aria-pressed="true">${intraday ? "VWAP" : "AVWAP"}</button>
    ${intraday ? "" : '<button type="button" class="pick-anchor" aria-label="Set VWAP anchor on a candle" aria-pressed="false" title="Pick the first candle for anchored VWAP"><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="4.5"/><path d="M8 0v5m0 6v5M0 8h5m6 0h5"/></svg></button>'}
  </span>`;
  // Spread each total by overlap with equal price bands. A zero-range bar
  // contributes its entire volume to one band. Missing ranges are never made up.
  function profile(bars, tick) {
    if (!bars.length || !bars.every((b) => valid(b) && ranged(b))) return null;
    let low = Infinity,
      high = 0,
      total = 0;
    for (const b of bars) {
      low = Math.min(low, b[6]);
      high = Math.max(high, b[5]);
      total += b[2];
    }
    if (!total) return null;
    const step = Math.max(1, Math.ceil((high - low) / tick / 40)) * tick;
    const count = Math.max(1, Math.ceil((high - low) / step - 1e-9));
    const bins = Array(count).fill(0);
    for (const b of bars) {
      const h = b[5],
        l = b[6],
        v = b[2];
      if (h === l) bins[Math.min(count - 1, Math.floor((l - low) / step))] += v;
      else
        for (let j = 0; j < count; j++) {
          const overlap = Math.min(h, low + (j + 1) * step) - Math.max(l, low + j * step);
          if (overlap > 0) bins[j] += (v * overlap) / (h - l);
        }
    }
    const peak = bins.indexOf(Math.max(...bins));
    return { low, step, bins, peak, total };
  }
  // HLC3 is an estimate from bars. Session mode is limited to the US
  // intraday series and resets at the exchange's local date boundary.
  const day = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" });
  function weighted(bars, start, intraday) {
    const points = [];
    let sum = 0,
      volume = 0,
      date,
      missing = false;
    for (let i = start; i < bars.length; i++) {
      const b = bars[i],
        time = b[0],
        session = intraday ? day.format(time * 1000) : "anchor";
      if (date !== session) {
        if (points.length) points.at(-1).color = "transparent";
        date = session;
        sum = 0;
        volume = 0;
        missing = false;
      }
      if (!valid(b) || !ranged(b)) missing = true;
      if (missing) continue;
      sum += ((b[5] + b[6] + b[1]) / 3) * b[2];
      volume += b[2];
      if (volume) points.push({ time, value: sum / volume });
    }
    return points;
  }
  const anchors = new Map();
  function mount(node, chart, series, bars, priceFormat, symbol, interval = "1D") {
    const host = node.closest(".price-panel,.view-block");
    const tv = window.LightweightCharts;
    const get = (s) => host.querySelector(s);
    const vol = get('[data-study="vol"]'),
      vp = get('[data-study="profile"]'),
      vw = get('[data-study="vwap"]'),
      pick = get(".pick-anchor");
    const fmt = (v) => v.toFixed(priceFormat.precision);
    const enabled = (b) => b.getAttribute("aria-pressed") === "true";
    const press = (b, on) => b.setAttribute("aria-pressed", String(on));
    const toggle = (b, fn) =>
      (b.onclick = () => {
        press(b, !enabled(b));
        fn(enabled(b));
      });
    const available = bars.some((b) => valid(b) && b[2] > 0);
    if (!available) {
      for (const b of [vol, vp, vw, pick].filter(Boolean)) {
        b.disabled = true;
        press(b, false);
        b.title = "No reported volume in this history.";
      }
      return { remove() {}, live() {} };
    }
    const hist = chart.addSeries(tv.HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      priceLineVisible: false,
      lastValueVisible: false,
    });
    hist.priceScale().applyOptions({ scaleMargins: { top: 0.83, bottom: 0.02 } });
    const baseline = bars.map((r, i) =>
      valid(r)
        ? {
            time: r[0],
            value: r[2],
            color: r[1] >= (r[4] ?? bars[Math.max(i - 1, 0)][1]) ? "#28675a" : "#783f4f",
          }
        : { time: r[0] },
    );
    hist.setData(baseline);
    function live(bar) {
      if (!bar) hist.setData(baseline);
      else
        hist.update({
          time: bar.time,
          value: bar.volume,
          color: bar.close >= bar.open ? "#3bb3c9" : "#c15e6a",
        });
    }
    const showTime = (on) => {
      node.classList.toggle("time-volume", on);
      hist.applyOptions({ visible: on });
      series.priceScale().applyOptions({ scaleMargins: { top: 0.11, bottom: on ? 0.26 : 0.11 } });
    };
    showTime(true);
    toggle(vol, showTime);
    const timed = typeof bars[0][0] === "number";
    const key = symbol + "/" + interval;
    const remembered = anchors.get(key);
    let anchor = timed ? 0 : bars.findIndex((b) => b[0] === remembered);
    if (anchor < 0) anchor = Math.max(0, bars.length - 21);
    const line = chart.addSeries(tv.LineSeries, {
      priceFormat,
      color: "#ce9fff",
      lineWidth: 2,
      lastValueVisible: false,
      priceLineVisible: false,
      crosshairMarkerVisible: false,
      autoscaleInfoProvider: () => null,
    });
    let first = null;
    function updateVWAP() {
      const points = weighted(bars, anchor, timed);
      first = points[0];
      line.setData(points);
      const current = points.at(-1);
      const usable = current?.time === bars.at(-1)[0];
      vw.disabled = !usable;
      const name = timed ? "VWAP" : "AVWAP";
      const since = timed
        ? "the first loaded bar of each New York date, including any extended hours"
        : "the " + bars[anchor][0] + " candle (" + (bars.length - anchor) + " bars)";
      vw.title = usable
        ? "Estimated volume-weighted average price " +
          fmt(current.value) +
          " from " +
          since +
          ". Uses (high + low + close) / 3 weighted by volume."
        : "VWAP requires highs, lows and volume.";
      vw.innerHTML = name + (usable ? " <span>≈ " + fmt(current.value) + "</span>" : "");
      if (usable) vw.dataset.start = String(bars[anchor][0]);
      else delete vw.dataset.start;
      press(vw, usable);
      line.applyOptions({ visible: usable });
    }
    updateVWAP();
    toggle(vw, (on) => line.applyOptions({ visible: on }));
    const tip = document.createElement("span");
    tip.className = "volume-tip";
    tip.hidden = true;
    node.appendChild(tip);
    const help = document.createElement("span");
    help.className = "anchor-help";
    help.hidden = true;
    help.textContent = "Pick the first VWAP candle · Esc to cancel";
    node.appendChild(help);
    function choosing(on) {
      if (!pick) return;
      press(pick, on);
      node.classList.toggle("anchoring", on);
      help.hidden = !on;
      tip.hidden = true;
    }
    if (pick) {
      pick.disabled = !bars.some(ranged);
      pick.onclick = () => {
        if (!node.querySelector(".placing")) choosing(!enabled(pick));
      };
    }
    const cancel = (e) => {
      if (!pick || !enabled(pick)) return;
      if (e.key === "Escape") e.preventDefault();
      if (e.key === "Escape" || e.type === "contextmenu" || e.target?.closest?.(".track-price"))
        choosing(false);
    };
    const choose = (p) => {
      if (!pick || !enabled(pick) || p.time == null) return;
      const i = bars.findIndex((b) => b[0] === p.time);
      if (i < 0) return;
      anchor = i;
      if (anchors.size >= 128) anchors.delete(anchors.keys().next().value);
      anchors.set(key, bars[i][0]);
      updateVWAP();
      // All chart click listeners must see the selection before it clears.
      queueMicrotask(() => choosing(false));
    };
    document.addEventListener("keydown", cancel);
    host.addEventListener("pointerdown", cancel);
    node.addEventListener("contextmenu", cancel, true);
    chart.subscribeClick(choose);

    let rangeKey = "",
      model = null,
      span = 0,
      refresh = () => {};
    const band = (m, i) => fmt(m.low + i * m.step) + " to " + fmt(m.low + (i + 1) * m.step);
    const explanation =
      "Estimated volume by price across visible bars. Volume is spread evenly from each low to high. Gold marks the busiest band, the point of control (POC).";
    vp.title = explanation;
    const renderer = {
      draw(target) {
        if (!enabled(vp)) return;
        const r = chart.timeScale().getVisibleLogicalRange();
        if (!r) return;
        const a = Math.max(0, Math.ceil(r.from)),
          b = Math.min(bars.length - 1, Math.floor(r.to));
        if (rangeKey !== a + "/" + b) {
          rangeKey = a + "/" + b;
          model = b < a ? null : profile(bars.slice(a, b + 1), priceFormat.minMove);
          tip.hidden = true;
          vp.dataset.bars = String(Math.max(0, b - a + 1));
          vp.classList.toggle("unavailable", !model);
          if (model) {
            vp.dataset.peak = band(model, model.peak);
            vp.title =
              explanation +
              " POC " +
              vp.dataset.peak +
              " · " +
              label.format(model.bins[model.peak]) +
              " of " +
              label.format(model.total);
          } else {
            delete vp.dataset.peak;
            vp.title = "No usable high, low and volume data in the visible range.";
          }
        }
        if (!model) return;
        const { low, step, bins, peak } = model;
        target.useMediaCoordinateSpace(({ context: ctx, mediaSize: size }) => {
          span = Math.min(172, Math.floor(size.width * 0.19));
          ctx.save();
          for (let i = 0; i < bins.length; i++) {
            if (!bins[i]) continue;
            const top = series.priceToCoordinate(low + (i + 1) * step),
              bottom = series.priceToCoordinate(low + i * step);
            if (top == null || bottom == null) continue;
            const y = Math.min(top, bottom),
              height = Math.abs(top - bottom);
            if (y > size.height || y + height < 0) continue;
            const width = Math.max(1, (span * bins[i]) / bins[peak]);
            ctx.fillStyle = i === peak ? "#dfa44c99" : "#6296d35c";
            ctx.fillRect(0, y, width, Math.max(1, height - (height > 2 ? 1 : 0)));
            ctx.fillStyle = i === peak ? "#ffc566" : "#7db4edb8";
            ctx.fillRect(width - 1, y, 1, Math.max(1, height - 1));
            if (i === peak && size.width > 380 && size.height >= 205) {
              ctx.font = "600 10px system-ui";
              ctx.fillStyle = "#ffcc7c";
              ctx.fillText("POC", width + 5, y + height / 2 + 3);
            }
          }
          ctx.restore();
        });
      },
    };
    const panes = [{ zOrder: () => "bottom", renderer: () => renderer }];
    // A one-bar anchor has no line segment yet. Mark the start explicitly.
    if (!timed) {
      const mark = {
        draw(target) {
          if (!first || !enabled(vw)) return;
          const x = chart.timeScale().timeToCoordinate(first.time);
          const y = series.priceToCoordinate(first.value);
          if (x == null || y == null) return;
          target.useMediaCoordinateSpace(({ context: ctx }) => {
            ctx.save();
            ctx.beginPath();
            ctx.arc(x, y, 3.8, 0, Math.PI * 2);
            ctx.fillStyle = "#211a29";
            ctx.fill();
            ctx.lineWidth = 2;
            ctx.strokeStyle = "#ce9fff";
            ctx.stroke();
            ctx.restore();
          });
        },
      };
      panes.push({ zOrder: () => "top", renderer: () => mark });
    }
    const primitive = {
      attached({ requestUpdate }) {
        refresh = requestUpdate;
      },
      paneViews: () => panes,
    };
    series.attachPrimitive(primitive);
    toggle(vp, () => {
      tip.hidden = true;
      refresh();
    });
    function inspect(p) {
      tip.hidden = true;
      if (
        !p.point ||
        !model ||
        !enabled(vp) ||
        p.point.x > span ||
        node.classList.contains("anchoring") ||
        node.querySelector(".placing")
      )
        return;
      const price = series.coordinateToPrice(p.point.y);
      if (price == null) return;
      const { low, step, bins, total, peak } = model;
      const i = Math.floor((price - low) / step);
      if (!bins[i]) return;
      tip.textContent =
        (i === peak ? "POC · " : "") +
        band(model, i) +
        " · Est. " +
        label.format(bins[i]) +
        " · " +
        ((bins[i] * 100) / total).toFixed(1) +
        "%";
      tip.hidden = false;
      tip.style.top = Math.max(1, p.point.y < 38 ? p.point.y + 9 : p.point.y - 35) + "px";
    }
    chart.subscribeCrosshairMove(inspect);
    function remove() {
      chart.unsubscribeClick(choose);
      chart.unsubscribeCrosshairMove(inspect);
      document.removeEventListener("keydown", cancel);
      host.removeEventListener("pointerdown", cancel);
      node.removeEventListener("contextmenu", cancel, true);
      series.detachPrimitive(primitive);
      tip.remove();
      help.remove();
      node.classList.remove("time-volume", "anchoring");
    }
    return { remove, live };
  }
  return { mount, controls, profile, weighted };
})();
