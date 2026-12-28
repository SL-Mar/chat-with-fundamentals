"use strict";
window.cwfPulse = ({ api, esc, fmt, info }) => {
  const regions = ["fr", "us"];
  const sectors = {
    XLK: "Technology",
    XLF: "Financials",
    XLE: "Energy",
    XLI: "Industrials",
    XLB: "Materials",
    XLV: "Health care",
    XLP: "Staples",
    XLY: "Discretionary",
    XLC: "Communication",
    XLRE: "Real estate",
    XLU: "Utilities",
  };
  const fx = { "EURUSD=X": "EUR/USD", "GBPUSD=X": "GBP/USD", "JPY=X": "USD/JPY", "EURCHF=X": "EUR/CHF" };
  const goods = { "BZ=F": "Brent", "GC=F": "Gold", "HG=F": "Copper" };
  const price = (x, n = 2) => (Number.isFinite(x) ? fmt(x, n) : "—");
  const delta = (v) =>
    Number.isFinite(v)
      ? `<b class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${v > 0 ? "+" : ""}${fmt(v, 2)}%</b>`
      : "—";
  const date = (at, opts) => new Date(at * 1000).toLocaleString("en-GB", opts);
  const hhmm = (at) => date(at, { hour: "2-digit", minute: "2-digit" });
  const stamp = (at) => date(at, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const day = (at) => date(at, { day: "numeric", month: "short" });
  function plot(q) {
    const v = q?.series || [];
    if (v.length < 2) return "";
    const a = Math.min(...v),
      b = Math.max(...v);
    const points = v
      .map(
        (n, i) =>
          `${((108 * i) / (v.length - 1)).toFixed(1)},${(b === a ? 16 : 30 - (28 * (n - a)) / (b - a)).toFixed(1)}`,
      )
      .join(" ");
    return `<svg class="pulse-line ${q.pct < 0 ? "neg" : "pos"}" viewBox="0 0 108 32" aria-hidden="true"><polyline points="${points}" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linejoin="round"/></svg>`;
  }
  function card(d, r, full) {
    const s = d[r],
      q = d.quotes[s?.symbol],
      name = r === "fr" ? "CAC 40" : "S&P 500",
      market = r === "fr" ? "Paris" : "New York";
    const tag = full ? "article" : "button";
    const delay = q
      ? `${q.lag} · ${day(q.at) === day(d.now) ? hhmm(q.at) : stamp(q.at)}`
      : d.offline
        ? "Offline"
        : "Quote unavailable";
    const title = q
      ? `${q.source} · ${q.contract || s.symbol} · ${stamp(q.at)} · Change against previous close or settlement`
      : "";
    return `<${tag} class="pulse-card" ${full ? "" : 'data-act="brief"'} title="${esc(title)}">
      <span class="pulse-head"><strong>${name}${s && !s.open ? " futures" : ""}</strong><small class="cash-state ${s?.open ? "open" : ""}">${market} ${s ? (s.open ? "open" : "closed") : "hours unavailable"}</small></span>
      <span class="pulse-value"><strong>${price(q?.price)}</strong>${delta(q?.pct)}${plot(q)}</span>
      <span class="pulse-time"><small class="${!q || q.lag.startsWith("Last") ? "warn" : ""}">${esc(delay)}</small>${s?.next ? `<small title="Next cash open · ${stamp(s.next)}" data-opens="${s.next}"></small>` : ""}</span>
      ${full ? `<p data-region="${r}"></p>` : ""}
    </${tag}>`;
  }
  function mini(d, sym, label) {
    const q = d.quotes[sym],
      digits = sym.endsWith("=X") && sym !== "JPY=X" ? 4 : 2;
    const when = q ? (day(q.at) === day(d.now) ? hhmm(q.at) : day(q.at)) : "Unavailable";
    return `<div class="pulse-row" title="${q ? esc((q.contract || sym) + " · " + stamp(q.at) + " · " + q.source) : "No quote"}"><span>${label}<small>${when}</small></span>${plot(q)}<span>${price(q?.price, digits)}</span>${delta(q?.pct)}</div>`;
  }
  function column(d, name, rows) {
    return `<section class="pulse-box"><h2>${name}</h2>${Object.entries(rows)
      .map(([k, l]) => mini(d, k, l))
      .join("")}</section>`;
  }
  function breadth(d) {
    const symbols = Object.keys(sectors).sort(
      (a, b) => (d.quotes[b]?.pct ?? -Infinity) - (d.quotes[a]?.pct ?? -Infinity),
    );
    const q = symbols.map((s) => d.quotes[s]).filter(Boolean);
    return `<section class="pulse-box pulse-sectors"><h2>US sector ETFs <small>${q.filter((x) => x.pct > 0).length} / ${q.length} up · ${q.length ? stamp(Math.min(...q.map((x) => x.at))) : "Unavailable"}</small></h2>
      ${symbols
        .map((s) => {
          const x = d.quotes[s],
            v = x?.pct;
          const level = !v ? 0 : Math.min(4, Math.ceil(Math.abs(v) * 2));
          return `<div class="sector-item" title="${x ? stamp(x.at) + " · " + price(x.price) + " USD" : ""}"><small>${s}</small><span>${sectors[s]}</span><span class="sector-bar ${v < 0 ? "down" : "up"}">${[1, 2, 3, 4].map((n) => `<i class="${n <= level ? "filled" : ""}"></i>`).join("")}</span>${delta(v)}</div>`;
        })
        .join("")}</section>`;
  }
  function feed(d) {
    return `<section class="pulse-box risk-feed"><h2>Today’s headlines <small>Paris day</small></h2>
      <div>${d.news.map((n) => `<a href="${esc(n.url)}" rel="noopener noreferrer" target="_blank" class="${n.flag ? "flagged" : ""}"><small>${n.flag ? `<b>${esc(n.flag)}</b> · ` : ""}${hhmm(n.at)} · ${esc(n.source)}</small>${esc(n.title)} ↗</a>`).join("") || "<p>No headlines received for today.</p>"}</div>
      <small title="Headlines mentioning volatility, policy or uncertainty appear first.">Flags reflect headline keywords.</small></section>`;
  }
  function dashboard() {
    return `<div class="pulse-board"><header><h1>Market briefing</h1><small data-checked>Checking markets…</small><button class="ghost" id="pulse-refresh" title="Refresh markets" aria-label="Refresh markets">↻</button></header>
    <div data-pulse><p>Reading quotes and headlines…</p></div>
    <footer><span data-ai></span><span>Local times · Quotes may be delayed · Yahoo Finance &amp; Euronext</span></footer></div>`;
  }
  let timer = 0,
    controller = null;
  function mount(page) {
    clearInterval(timer);
    controller?.abort();
    controller = null;
    const root = document.querySelector("[data-pulse]");
    if (!root || !["home", "brief"].includes(page)) return;
    const full = page === "brief",
      checked = document.querySelector("[data-checked]"),
      label = document.querySelector("[data-ai]");
    if (document.body.classList.contains("practice")) {
      root.innerHTML = "<p>Market quotes are off in the offline demo.</p>";
      if (checked) checked.textContent = "Practice";
      return;
    }
    const life = new AbortController();
    controller = life;
    const valid = () => root.isConnected && !life.signal.aborted;
    let last = 0,
      until = 0,
      pending = false,
      latest = null,
      writing = false,
      aiTime = 0;
    function tick() {
      const now = Date.now() / 1000;
      root.querySelectorAll("[data-opens]").forEach((n) => {
        const mins = Math.max(0, Math.ceil((Number(n.dataset.opens) - now) / 60));
        const days = Math.floor(mins / 1440),
          hrs = Math.floor((mins % 1440) / 60);
        const left = (days ? days + "d " : "") + (hrs ? hrs + "h " : "") + (mins % 60) + "m";
        n.textContent =
          (n.closest(".pulse-card").querySelector(".open") ? "Next open" : "Opens") + " in " + left;
      });
      if (!document.hidden && (now >= until || now - last >= 60)) void refresh();
    }
    async function summary(data) {
      if (
        !full ||
        writing ||
        !info().automatic ||
        !info().model ||
        data.offline ||
        Date.now() - aiTime < 300000
      )
        return;
      if (!regions.some((r) => ["Delayed", "As of"].includes(data.quotes[data[r]?.symbol]?.lag))) return;
      writing = true;
      label.textContent = "Summarizing locally…";
      try {
        const a = await api("pulse_summary", { model: info().model, now: data.now }, life.signal);
        if (!valid() || latest !== data) return;
        let shown = false;
        for (const r of regions)
          if (a[r]) {
            root.querySelector(`[data-region="${r}"]`).textContent = a[r];
            shown = true;
          }
        label.textContent = shown ? "Local AI · " + a.model + " · " + hhmm(data.now) : "Measured changes";
        if (shown) aiTime = Date.now();
      } catch {
        if (valid()) label.textContent = "Local AI unavailable · Measured changes";
      } finally {
        writing = false;
      }
    }
    async function refresh(forced = false) {
      if (!valid() || pending || document.hidden) return;
      pending = true;
      if (checked) checked.textContent = "Checking…";
      try {
        const data = await api("pulse", { full }, life.signal);
        if (!valid()) return;
        const before = root.querySelector(".risk-feed > div")?.scrollTop || 0;
        const keep =
          full &&
          !forced &&
          Date.now() - aiTime < 300000 &&
          regions.every((r) => {
            const sym = data[r]?.symbol,
              q = data.quotes[sym];
            return (
              sym === latest?.[r]?.symbol &&
              q &&
              !q.lag.startsWith("Last") &&
              Math.sign(q.pct) === Math.sign(latest.quotes[sym]?.pct)
            );
          });
        const old = keep ? regions.map((r) => root.querySelector(`[data-region="${r}"]`)?.textContent) : [];
        if (!keep) aiTime = 0;
        latest = data;
        const now = Date.now() / 1000;
        last = now;
        until = Math.min(
          ...regions.map((r) => (data[r]?.open ? data[r].close : data[r]?.next)).filter((v) => v > now),
        );
        if (checked) checked.textContent = data.offline ? "Offline" : `Checked ${hhmm(data.now)}`;
        root.innerHTML =
          `<div class="pulse-cards">${regions.map((r) => card(data, r, full)).join("")}</div>` +
          (full
            ? `<div class="pulse-grid">${breadth(data)}<div class="pulse-stack">
           ${column(data, "US indicators", { [data.us?.open ? "^NDX" : "NQ=F"]: data.us?.open ? "Nasdaq 100" : "Nasdaq futures", "^VIX": "VIX" })}
           ${column(data, "Commodities · futures", goods)}${column(data, "Currencies", fx)}
           </div>${feed(data)}</div>`
            : "");
        if (full) {
          root.querySelector(".risk-feed > div").scrollTop = before;
          if (!keep) label.textContent = "Measured changes";
          for (const [i, r] of regions.entries()) {
            const q = data.quotes[data[r]?.symbol];
            const desc = q
              ? `${q.contract || "Cash index"} · ${q.lag.startsWith("Last") ? "Last available trade" : q.pct > 0 ? "Above" : q.pct < 0 ? "Below" : "At"}${q.lag.startsWith("Last") ? "" : " the previous close"}`
              : "Waiting for a timestamped quote.";
            root.querySelector(`[data-region="${r}"]`).textContent = old[i] || desc;
          }
          void summary(data);
        }
        tick();
      } catch {
        if (valid()) {
          if (checked) checked.textContent = "Refresh failed";
          if (!latest)
            root.innerHTML = '<small class="warn">Market quotes unavailable. Please try again.</small>';
          else
            root.querySelectorAll(".pulse-time > small:first-child").forEach((s) => {
              s.textContent = s.textContent.replace(/^.*? · /, "Last quote · ");
              s.classList.add("warn");
            });
          last = Date.now() / 1000;
          until = Infinity;
        }
      } finally {
        pending = false;
      }
    }
    const resume = () => {
      if (!document.hidden) void refresh();
    };
    document.addEventListener("visibilitychange", resume, { signal: life.signal });
    window.addEventListener("focus", resume, { signal: life.signal });
    const button = document.querySelector("#pulse-refresh");
    if (button) button.onclick = () => refresh(true);
    timer = setInterval(tick, 1000);
    void refresh();
  }
  return { mount, dashboard };
};
