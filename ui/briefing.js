"use strict";
window.cwfBriefing = function ({
  api,
  esc,
  opt,
  btn,
  fmt,
  gain,
  spark,
  graph,
  planFor,
  alerts,
  views,
  info,
  popup,
  safely,
  render,
}) {
  const $ = (q) => document.querySelector(q),
    names = { fr: "France", us: "United States" },
    store = new Map();
  let side = "long",
    mode = "auto",
    chosen = "",
    removeChart = null,
    pending = false;
  const key = (a) =>
    [
      info().model,
      a,
      info().brief.report?.[a]?.date,
      info().brief.report?.[a]?.eligible,
      info().brief.basis,
    ].join(":");
  const live = () => !info().archive && info().automatic && !!info().model;
  const ai = () => (live() ? store.get(key(info().area)) : null);
  const modelled = () => mode !== "rules" && !!ai()?.[side]?.length;
  function clear() {
    removeChart?.();
    removeChart = null;
  }
  async function prepare() {
    if (!live() || pending) return;
    const { brief, model, area } = info();
    pending = true;
    try {
      for (const a of [area, area === "fr" ? "us" : "fr"]) {
        const x = brief.report?.[a],
          k = key(a);
        if (!x?.audit || store.has(k) || !live() || model !== info().model) continue;
        try {
          if (x.date !== x.expected) throw Error("Stale");
          const answer = await api("daily", { model, area: a, date: x.date });
          if (key(a) !== k) continue;
          store.set(k, answer);
        } catch (e) {
          store.set(k, { error: e.message });
        }
        if (info().page === "brief" && a === info().area && $("#brief-reader")) {
          if (chosen || mode === "rules" || $("dialog[open],.placing,.enlarged")) {
            // The currently visible chart still belongs to the rules table.
            // Wait for an explicit switch before showing AI evidence.
            mode = "rules";
            $("#brief-mode").innerHTML = badges();
          } else render();
        }
      }
    } finally {
      pending = false;
    }
  }
  function card(a) {
    const b = info().brief.report?.[a],
      active = a === info().area;
    if (!b?.date)
      return `<div class="market no-archive"><b>${names[a]}</b><span>No market archive</span>${btn("newList", "Use my stocks", a, "link")}</div>`;
    const breadth = b.coverage ? Math.round((100 * b.up) / b.coverage) : null;
    const metric = (title, val) => `<span><small>${title}</small><b>${val}</b></span>`;
    return `<button type="button" class="market ${active ? "active" : ""}" aria-pressed="${active}" data-act="area" data-id="${a}">
    <span class="market-name"><strong>${a === "us" ? '<span class="market-us">United States</span><span class="market-short">US</span>' : names[a]}</strong> <small>${esc(b.benchmark)}${b.benchmark ? " ETF" : ""}</small>
    <span title="${esc(b.tone || "No score")} ${b.score ?? ""}" class="pill ${b.score >= 50 ? "pos" : b.score <= -50 ? "neg" : ""}">${esc(b.tone || "No score")} ${b.score == null ? "" : (b.score > 0 ? "+" : "") + b.score}</span></span>
    <span class="market-strip">${metric("1 day", gain(b.trend?.[0]))}${metric("5 days", gain(b.trend?.[1]))}${metric("Advancing", breadth == null ? "N/A" : breadth + "%")}${metric("Above 20D", b.coverage ? fmt((100 * b.above) / b.coverage, 0) + "%" : "N/A")}</span>
    <span class="market-scale"><i data-breadth="${breadth ?? 0}"></i></span>
    <small class="market-date ${b.date !== b.expected || b.total > b.coverage ? "warn" : ""}">${esc(b.date)} · ${b.date !== b.expected ? "Stale" : b.total > b.coverage ? "Partial" : "Current"}${b.coverage ? " · " + b.coverage + " / " + b.total + " usable" : ""}</small></button>`;
  }
  function header() {
    const { brief, archive } = info();
    return `<div class="brief-header"><h1>Market briefing</h1>
   <div class="actions"><select id="archive" aria-label="Briefing">${opt("", "Latest close", archive)}${(brief.saved || []).map((s) => opt(s, s.slice(0, 10) + " · " + s.slice(11, 13) + ":30", archive)).join("")}</select><button class="ghost" data-act="refresh" title="Reread local data" aria-label="Refresh briefing">↻</button></div></div>
   <div class="brief-overview"><div class="brief-summary">${views.summary(true) || "<p>Add local market histories to read the daily summary.</p>"}</div>${card("fr")}${card("us")}</div>`;
  }
  function badges() {
    const b = info().brief.report[info().area],
      label = b.original ? "Paper shortlist" : "Momentum rules";
    if (!info().archive && b.date !== b.expected)
      return `<span class="warn">Stale prices · ${label}</span>${btn("refreshLocal", "↻ Reload", "", "link")}`;
    if (!live()) return `<span>${label}</span>`;
    if (!ai() || ai().error) return `<span>${label} · ${ai() ? "AI unavailable" : "Preparing AI…"}</span>`;
    return `<button data-mode="ai" aria-pressed="${modelled()}">AI ${modelled() ? "· " + esc(info().model) : "picks"}</button><button data-mode="rules" aria-pressed="${!modelled()}">${label}</button>`;
  }
  function content(b) {
    const isAI = modelled(),
      picks = isAI ? ai()[side] : b.baskets.find((g) => g.side === side)?.picks || [];
    const selected = picks.some((p) => p.symbol === chosen) ? chosen : picks[0]?.symbol;
    const list = picks
      .map((p, j) => {
        const r = b.audit?.rows?.[p.symbol] || p;
        return `<div class="brief-row ${p.symbol === selected ? "current" : ""}" data-brief-stock="${esc(p.symbol)}">
       <button class="rank-no" data-brief-why="${esc(p.symbol)}" title="Inspect this rank">${j + 1}</button>${btn("ticker", p.symbol, p.symbol, "ticker")}
       <button class="row-read" title="Show chart and evidence for ${esc(p.symbol)}" aria-label="Show ${esc(p.symbol)} chart">
       <span class="sector">${esc(r.sector || "No sector")}</span><span class="row-line">${spark(b.paths?.[p.symbol] || (isAI ? ai().paths?.[p.symbol] : undefined))}</span>
       <span>${gain(r.week)}</span><b>${gain(r.momentum)}</b></button></div>`;
      })
      .join("");
    return `<section id="brief-reader" class="baskets">
    <div class="panel brief-list"><div class="brief-list-title"><b>${names[b.area]}</b>${btn("scanner", "Scan market ↗", "", "link")}</div>
    <div id="brief-mode">${badges()}</div>
    <div class="brief-rules">${b.total ? b.total + " stocks · " + b.eligible + " eligible · " : ""}${isAI ? ai().pool.filter((r) => r.side === side).length + " reviewed" : b.original ? "Source order" : "21D return"}</div>
    <div class="brief-labels"><span>Stock</span><span>5D</span><span>21D</span></div>
    <div class="scroll">${list || '<p class="pad">No candidates on this side.</p>'}</div>
    <button type="button" id="brief-why" class="link">${isAI ? "How AI chose these stocks" : "Why these picks?"}</button></div>
    <div id="brief-plot"></div></section>`;
  }
  function screen(view, heatmap, macro, welcome) {
    const { brief, area } = info(),
      b = brief.report[area],
      selected = view === "picks" ? side : view;
    const nav = [
      ["long", "Longs"],
      ["short", "Shorts"],
      ["heatmap", "Heatmap"],
      ["macro", "Macro"],
      ["news", "News"],
    ];
    const n = [...(b?.headlines || []), ...(b?.related || [])].sort((a, b) =>
      b.date.localeCompare(a.date),
    )[0];
    const tools = `<div class="spread brief-tabs"><div class="tabs">${nav.map(([k, label]) => `<button data-act="briefView" data-id="${k === "long" ? "picks" : k}" aria-pressed="${selected === k}" class="${selected === k ? "active" : ""}">${label}</button>`).join("")}</div>
    ${n ? `<button class="news-flash" data-act="briefView" data-id="news" title="${esc(n.title)}">${esc(n.host)} · ${esc(n.title)}</button>` : ""}${btn("flows", "Data status", "", "link")}</div>`;
    return (
      header() +
      tools +
      (view === "news"
        ? views.briefingNews()
        : view === "macro"
          ? macro(b)
          : !b?.baskets
            ? welcome()
            : view === "heatmap"
              ? heatmap(b)
              : content(b))
    );
  }
  function inspect(t) {
    const b = info().brief.report[info().area];
    if (!modelled()) return views.method(b, t);
    const v = ai(),
      selected = v[side];
    popup(
      "AI candidates · " + names[b.area],
      `<p>${esc(v.model)} reviewed up to nine eligible stocks per side from the full market on ${esc(v.date)}. It compared 21-day momentum, five-day confirmation, volume, turnover and distance from 20-day extremes. The pool starts in 21-day momentum order and keeps the first two names per known sector on each side. Only distinct, validated choices appear.</p>
    <div class="scroll"><table><thead><tr><th>AI</th><th>Ticker</th><th>21D</th><th>5D</th><th>Vol / med</th><th>Turnover</th><th>1D</th><th>To high</th><th>From low</th><th>Close</th></tr></thead><tbody>
    ${v.pool
      .filter((x) => x.side === side)
      .map((x) => {
        const j = selected.findIndex((r) => r.symbol === x.symbol);
        const cell = (key, val) =>
          `<td class="${selected[j]?.evidence.includes(key) ? "pos" : ""}">${val}</td>`;
        return `<tr><td>${j < 0 ? "·" : j + 1}</td><td>${esc(x.symbol)}</td>${cell("momentumPct", fmt(x.momentumPct) + "%")}${cell("weekPct", fmt(x.weekPct) + "%")}${cell("volumeRatio", fmt(x.volumeRatio) + "×")}${cell("turnoverM", fmt(x.turnoverM) + "M")}${cell("dayPct", fmt(x.dayPct) + "%")}${cell("belowHighPct", fmt(x.belowHighPct) + "%")}${cell("aboveLowPct", fmt(x.aboveLowPct) + "%")}${cell("close", fmt(x.close))}</tr>`;
      })
      .join(
        "",
      )}</tbody></table></div><small>Highlighted fields were cited by the model. Rows follow the original momentum sort.</small><button class="link" id="brief-trace">Inspect market rules</button>`,
    );
    $("#brief-trace").onclick = () =>
      safely(async () => {
        const r = await api("rank", {
          area: b.area,
          days: 21,
          count: 5,
          kind: "longs",
          width: "full",
          interval: "1D",
          symbols: [],
        });
        if (r.date !== b.date) throw Error("Market close changed. Reload the briefing.");
        views.method(r, t);
      });
  }
  function mount() {
    document.querySelectorAll("[data-breadth]").forEach((el) => (el.style.width = el.dataset.breadth + "%"));
    const root = $("#brief-reader");
    if (!root) return;
    const b = info().brief.report[info().area];
    const t = root.querySelector(".current")?.dataset.briefStock;
    $("#brief-mode").onclick = (e) => {
      if (!e.target.dataset.mode) return;
      chosen = "";
      mode = e.target.dataset.mode;
      render();
    };
    root.querySelector(".scroll").onclick = (e) => {
      const row = e.target.closest("[data-brief-stock]");
      if (!row || e.target.closest("[data-act]")) return;
      if (e.target.closest("[data-brief-why]")) return inspect(row.dataset.briefStock);
      chosen = row.dataset.briefStock;
      mode = modelled() ? "ai" : "rules";
      render();
    };
    $("#brief-why").onclick = () => inspect(t);
    if (!t) return;
    const node = $("#brief-plot"),
      isAI = modelled();
    if (info().archive) {
      node.innerHTML =
        '<section class="panel pad"><h2>' +
        esc(t) +
        "</h2><p>Saved briefing · " +
        esc(b.date) +
        "</p><p>Open the ticker to see its latest chart.</p>" +
        btn("ticker", "Open current chart", t, "link") +
        "</section>";
      return;
    }
    safely(async () => {
      // Keep the chart under the pointer if the background shortlist arrives.
      const pin = () => {
        chosen = t;
        mode = isAI ? "ai" : "rules";
      };
      node.addEventListener("pointerdown", pin, { once: true });
      node.addEventListener("wheel", pin, { once: true, passive: true });
      await views.load([t]);
      if (!node.isConnected) return;
      const rec = views.row(t),
        s = rec.prices,
        r = b.audit?.rows[t];
      if (!s?.tape) {
        node.innerHTML = btn("buy", "Load " + t + " prices · 1 credit", "prices:" + t);
        return;
      }
      const n = rec.news?.[0],
        rank = isAI ? ai()[side].findIndex((x) => x.symbol === t) + 1 : r?.rank;
      node.innerHTML = `<div class="brief-stock spread"><div class="line"><strong>${esc(t)}</strong>${btn("watch", info().state.watch.includes(t) ? "★" : "☆", t, "watch")}<small>${esc(r?.sector)} · ${isAI ? "AI" : "Rank"} #${rank || "?"}</small></div>
       ${btn("ticker", "Details ↗", t, "link")}</div>${graph(s, t, s.review)}
       <div class="brief-story">${s.tape.date !== b.date ? '<span class="warn">Chart date differs from selection</span>' : n ? `<a href="${esc(n.link)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} ↗</a>` : `<small>${esc(t)} · No recent saved headlines</small>`}${btn("buy", "News · 5 credits", "news:" + t, "link")}</div>`;
      removeChart = window.cwfChart(
        node.querySelector("#chart"),
        s,
        planFor(s.review),
        63,
        () => {},
        alerts,
        t,
      );
    });
  }
  document.addEventListener("keydown", (e) => {
    if (
      !$("#brief-reader") ||
      e.defaultPrevented ||
      e.metaKey ||
      e.altKey ||
      e.ctrlKey ||
      e.target.closest("input,textarea,select,dialog,form") ||
      $("dialog[open],.placing,.enlarged")
    )
      return;
    if (e.key === "Enter" && !e.target.closest("button")) {
      $("#brief-reader .current .ticker")?.click();
      return;
    }
    if (!["ArrowUp", "ArrowDown"].includes(e.key)) return;
    const current = $("#brief-reader .current");
    const next = e.key === "ArrowUp" ? current?.previousElementSibling : current?.nextElementSibling;
    if (!next) return;
    e.preventDefault();
    next.querySelector(".row-read").click();
    $("#brief-reader .current")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
  const markets = ["fr", "us"];
  const compact = (d) =>
    d
      ? new Date(d + "T12:00Z").toLocaleDateString("en-GB", {
          day: "numeric",
          month: "short",
          timeZone: "UTC",
        })
      : "missing";
  const priceState = (d, target) =>
    !d ? "Empty" : d < target ? "Stale" : d === target ? "Current" : "Newer";
  function newsState(b, today) {
    if (b.check?.date === today) return b.check.count ? "Checked" : "No results";
    if (b.latest === today) return "Today";
    if (!b.check && !b.stories) return "Empty";
    return "Stale";
  }
  function paintStatus(res) {
    const el = $("#flowStatus"),
      small = $("#dbMobile button"),
      snapshot = info().archive ? null : info().brief.report;
    const states = markets.map((id) => ({
      id,
      code: id.toUpperCase(),
      feed: res?.[id],
      shown: snapshot?.[id],
    }));
    const affected = (predicate) =>
      states
        .filter(predicate)
        .map((s) => s.code)
        .join(" + ");
    let label = "Unavailable",
      detail = "Retry check",
      warn = true;
    if (res) {
      const missing = affected((s) => !s.feed.date);
      const old = affected((s) => s.feed.date && s.feed.date < s.feed.expected);
      const reload = snapshot && affected((s) => s.shown?.date !== s.feed.date);
      const etf = affected((s) => !s.feed.close || s.feed.close < s.feed.expected);
      const news = states.filter((s) => !["Today", "Checked"].includes(newsState(s.feed, res.today)));
      const partial = affected((s) => s.shown?.coverage < s.shown?.total);
      label =
        res.fr.date === res.us.date
          ? compact(res.fr.date)
          : states.map((s) => s.code + " " + compact(s.feed.date)).join(" · ");
      if (missing === "FR + US") {
        label = res.prices?.count ? "My prices" : "Empty";
        detail = res.prices?.count ? res.prices.count + " price imports" : "Add a ticker to start";
        warn = false;
      } else if (missing) {
        label = missing + " missing";
        detail = res.prices ? res.prices.count + " price imports" : "Check local data";
      } else if (old) {
        label = old + " stale";
        detail = "Check archives";
      } else if (reload) {
        label = "Reload ready";
        detail = reload + " · New local data";
      } else if (etf) detail = etf + " ETF stale";
      else if (news.length === 1) {
        const s = news[0].feed,
          status = newsState(s, res.today);
        detail =
          s.ticker +
          " news " +
          (status === "Stale" ? "stale" : status === "No results" ? "· 0 returned" : "empty");
      } else if (news.length) detail = "Check both news feeds";
      else if (partial) detail = partial + " partial coverage";
      else {
        detail = "Closes current";
        warn = false;
      }
    }
    el.innerHTML = `<b>Database · ${esc(label)}</b><small>${esc(detail)}</small>`;
    small.textContent = `Database · ${label}${warn ? " · Check" : ""}`;
    for (const button of [el, small]) {
      button.title = "Data status · " + detail;
      button.parentElement.classList.toggle("check-data", !!warn);
    }
  }
  let fetching,
    oneClick = false;
  function setRefreshMode() {
    const toggle = $("#oneClick");
    if (!toggle) return;
    const sync = () => {
      oneClick = toggle.checked;
      document.querySelectorAll(".flow-list [data-act=buy]").forEach((b) => {
        b.classList.toggle("spend", oneClick);
        const cost = b.textContent.split(" · ").at(-1);
        b.textContent = (oneClick ? "Load now · " : "Review · ") + cost;
      });
    };
    toggle.checked = oneClick;
    toggle.addEventListener("change", sync);
    sync();
  }
  function status() {
    if (!fetching)
      fetching = api("flows")
        .then((res) => {
          paintStatus(res);
          return res;
        })
        .catch(() => {
          paintStatus(null);
          return null;
        })
        .finally(() => {
          fetching = null;
        });
    return fetching;
  }
  async function flows(notice = "") {
    const { model, connected, brief, archive, focus, page, state } = info();
    const [res, current, hours] = await Promise.all([
      status(),
      archive ? api("brief", {}) : brief,
      api("intraday").catch(() => null),
    ]);
    if (!res) {
      popup(
        "Database unavailable",
        `<p>Could not read the local database.</p>${btn("refreshLocal", "↻ Retry")}`,
      );
      return;
    }
    const row = (name, detail, state, action = "") => {
      const style = ["Checked", "Current", "Today", "Newer"].includes(state)
        ? "pos"
        : ["Empty", "Stale", "Partial", "No results", "Reload", "Unavailable", "Check date"].includes(state)
          ? "warn"
          : "muted";
      return `<div class="flow-row"><div><b>${esc(name)}</b><small>${esc(detail)}</small></div><span class="${style}">${esc(state)}</span>${action}</div>`;
    };
    const recheck = btn("refreshLocal", "↻ Reload", "", "link");
    const paid = (kind, t, credits) =>
      btn("buy", `Update · ${credits} credit${credits === 1 ? "" : "s"}`, kind + ":" + t, "link");
    const sets = markets
      .map((a) => {
        const b = current.report[a],
          s = res[a],
          t = s.ticker;
        const same = s.date && s.date === b?.date;
        const cover = same ? ` · ${b.coverage} / ${b.total} usable` : "";
        const news = s.check ? `Checked ${s.check.date} · ${s.check.count} returned` : "No saved check";
        const stories = s.stories ? ` · ${s.stories} saved · latest ${s.latest}` : " · No recent stories";
        return (
          row(
            names[a] + " · daily",
            s.date ? `${s.date} · expected ${s.expected}${cover}` : "No archive · expected " + s.expected,
            s.date && !same
              ? b?.date
                ? "Reload"
                : "Unavailable"
              : same && s.date === s.expected && b.coverage < b.total
                ? "Partial"
                : priceState(s.date, s.expected),
            recheck,
          ) +
          row(
            t + " · ETF close",
            s.close
              ? `${s.close} · ${s.source === "api" ? "EODHD import" : "Market archive"}`
              : "No saved close",
            priceState(s.close, s.expected),
            paid("prices", t, 1),
          ) +
          row(t + " · news", news + stories, newsState(s, res.today), paid("news", t, 5))
        );
      })
      .join("");
    const hour = hours?.[0]?.[0],
      lastHour = hour ? new Date(hour * 1000).toISOString() : null;
    const rates = markets.flatMap((a) => current.report[a]?.rates || []);
    const yields = rates.length
      ? rates.map((r) => r.name + " · " + r.date).join(" / ")
      : "No series in archive";
    const hint = (x) => (x ? x.count + " saved · last import " + x.asof : "No saved import");
    const selected =
      page === "company"
        ? focus
        : page === "brief" && !archive
          ? $("#brief-reader .current")?.dataset.briefStock
          : page === "scanner"
            ? $("[data-scan][aria-pressed=true]")?.dataset.scan
            : null;
    const valid = selected && /\.(US|PA)$/.test(selected) && !["SPY.US", "CAC.PA"].includes(selected);
    let highlighted = "";
    if (valid) {
      await views.load([selected]);
      const rec = views.row(selected),
        date = rec?.prices?.tape?.date || state.stocks[selected]?.tape?.date;
      const b = res[selected.endsWith(".PA") ? "fr" : "us"];
      const latest = rec?.news?.[0]?.date;
      const check = rec?.newsCheck;
      highlighted =
        row(
          selected + " · close",
          date || "No daily prices",
          priceState(date, b.expected),
          paid("prices", selected, 1),
        ) +
        row(
          selected + " · news",
          check
            ? `Checked ${check.date} · ${check.count} returned`
            : latest
              ? "Latest story " + latest
              : "No recent stories",
          newsState({ check, latest, stories: rec?.news?.length }, res.today),
          paid("news", selected, 5),
        );
    }
    if (page === "view") {
      const stale = (await views.visiblePrices()).filter(
        ([t, d]) =>
          !["SPY.US", "CAC.PA"].includes(t) && (!d || d < res[t.endsWith(".PA") ? "fr" : "us"].expected),
      );
      if (stale.length) {
        highlighted = `<div class="flow-view"><b>${stale.length} View price ${stale.length === 1 ? "history needs" : "histories need"} attention</b>${stale.map(([t, d]) => row(t + " · close", d || "No daily prices", d ? "Stale" : "Empty", paid("prices", t, 1))).join("")}</div>`;
      }
    }
    popup(
      "Database status",
      `<div class="flow-head"><span>Local check · ${new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</span>${btn("refreshLocal", "↻ Refresh local data", "", "ghost")}</div>
    ${connected ? '<label class="check flow-switch"><input id="oneClick" type="checkbox">Allow one-click EODHD updates in this window. Each Load now button spends the credits shown for that symbol.</label>' : ""}
    ${notice ? '<small role="status" class="pos">' + esc(notice) + "</small>" : ""}
    <div class="flow-list">${highlighted}${sets}
    ${row("SPY.US · 5 min", lastHour ? lastHour.slice(0, 16).replace("T", " ") + " UTC" : "No saved bars", !hours ? "Unavailable" : priceState(lastHour?.slice(0, 10), res.us.expected), paid("spy_hour", "SPY.US", 5))}
    ${row("Bond yields", yields, rates.length ? "Archive" : "Empty", recheck)}
    ${row("ECB FX", res.fxDate ? "Latest fixing " + res.fxDate : "No saved rates", res.fxDate ? (res.fxDate < res.fr.expected ? "Check date" : "Cached") : "Empty", btn("ecb", "Update ECB", "", "link"))}
    ${["prices", "accounts"].map((id, i) => row(["Saved prices", "Fundamentals"][i], hint(res[id]), res[id] ? "Cached" : "Empty", btn("data", "Import", id, "link"))).join("")}
    ${row("Local AI", model || "Choose a model in Settings", model ? "Selected" : "Off", btn("settings", "Settings", "", "link"))}
    ${row("EODHD", connected ? "Local key present · subscription untested" : "No local key", connected ? "Configured" : "Off", btn("data", "Import", "", "link"))}</div>
    <small>Daily prices use the previous trading session. Reload rereads the local archives. Their separate importer supplies new market sessions. Individual ETF updates leave the scanner universe unchanged. News checks cover seven dates. EODHD credits are estimates. One-click updates reset on page reload.</small>`,
    );
    setRefreshMode();
  }
  return {
    screen,
    mount,
    prepare,
    clear,
    flows,
    status,
    reset() {
      chosen = "";
      mode = "auto";
    },
    retry() {
      store.clear();
    },
    tab(v) {
      chosen = "";
      if (v === "picks" || v === "short") {
        side = v === "picks" ? "long" : "short";
        return "picks";
      }
      return v;
    },
  };
};
