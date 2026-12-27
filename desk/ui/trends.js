"use strict";

async function openTrends(symbol = null) {
  if (pending || !loaded) return;
  const setupName = (key) =>
    ({
      Breakout: "Breakout",
      Breakdown: "Breakdown",
      Pullback: "Pullback",
      Retest: "SMA 20 retest",
      Continuation: "Continuation",
      Mixed: "Mixed",
    })[key] || key;
  const area = activeDesk;
  if (area === "shipping") return errorNotice(Error("Choose a stock market for trend review."));
  bridge.selected(area, true);
  const version = selectPanel(area);
  const root = el("section", "workspace trends");
  const head = el("div", "trend-head");
  head.append(
    btn("‹ " + deskTitles[area], () => openArea(area), "chip"),
    el("h2", "", "Trends · 2 to 5 sessions"),
    btn("Refresh", () => openTrends(symbol), "chip"),
  );
  const content = el("div", "trend-content", "Reading closing prices…");
  root.append(head, content);
  panel.append(root);
  try {
    const data = await post("/api/dialog", { op: "trends", area, symbol });
    if (version !== panelId) return;
    content.replaceChildren();
    const list = el("div", "trend-list");
    const detail = el("div", "trend-detail");
    const { rows, history } = data;
    const search = el("input");
    search.type = "search";
    search.placeholder = "Ticker";
    search.setAttribute("aria-label", "Find a trend ticker");
    const filter = el("select");
    filter.setAttribute("aria-label", "Filter trends");
    for (const [k, label] of [
      ["all", "All"],
      ["long", "Bullish"],
      ["short", "Bearish"],
      ["plans", "Tracked"],
    ])
      filter.add(new Option(label, k));
    const filters = el("div", "trend-filters");
    filters.append(search, filter);
    const names = el("div", "trend-names");
    const mobile = el("select", "trend-mobile");
    mobile.setAttribute("aria-label", "Trend ticker");
    mobile.onchange = () => select(rows.find((q) => q.symbol === mobile.value));
    const blurb = data.demo
      ? "Synthetic daily charts. Practice basket tickers have separate price histories."
      : "Tracked setups, watchlist, today’s picks and liquid stocks. Check news and earnings.";
    list.append(filters, names, mobile, el("small", "", blurb));
    content.append(list, detail);
    const method = el("details", "method trend-method");
    method.append(
      el("summary", "", "Method"),
      el(
        "p",
        "",
        "Uptrend requires a close above a rising SMA 20, with SMA 20 above SMA 50. Downtrend reverses the test. The slope compares SMA 20 with five sessions ago.",
      ),
      el(
        "p",
        "",
        "A breakout or breakdown closes beyond the prior 20 highs or lows. A retest touches SMA 20 and closes back on the trend side. Otherwise a flat or opposing five-session move is a pullback. Volume compares the latest session with the preceding 20. ATR uses 14 true ranges.",
      ),
      el(
        "p",
        "",
        "The trigger starts at the latest high for a long or low for a short. Invalidation starts at the opposite three-session extreme. The next 2 to 5 daily closes are counted from the reference close, including time spent waiting. A strict close through the trigger confirms. A close at or through invalidation ends the test, even before confirmation.",
      ),
      el(
        "p",
        "",
        "Optional trailing uses the last three lows for longs or highs for shorts after confirmation. A tighter level applies from the following session. Intraday touches and fills are never inferred. Refresh after importing new prices. Recheck corporate actions and event dates separately.",
      ),
    );
    root.append(method);
    if (history.length) {
      const past = el("details", "method trend-method");
      past.append(el("summary", "", "Archived reviews · " + history.length + " most recent"));
      for (const item of history) {
        const log = el("div", "trend-log");
        trendProgress(log, item.plan, item.review);
        if (item.review.note) log.append(el("p", "", item.review.note));
        past.append(log);
      }
      root.append(past);
    }

    function select(q) {
      const previous = rows.find((item) => item.symbol === symbol);
      if (previous && detail.querySelector("textarea")) {
        previous.draft = [...detail.querySelectorAll("input, select, textarea")].map((e) =>
          e.type === "checkbox" ? e.checked : e.value,
        );
      }
      reset();
      detail.replaceChildren();
      symbol = q?.symbol || null;
      for (const item of names.querySelectorAll("[data-symbol]"))
        item.setAttribute("aria-pressed", String(item.dataset.symbol === symbol));
      if (!q) {
        detail.append(el("p", "muted", "No matches. Enter a ticker or add one to your watchlist."));
        return;
      }
      mobile.value = q.symbol;
      if (q.problem) {
        detail.append(
          el("h3", "", q.symbol),
          el(
            "p",
            "warn",
            [
              q.anomaly
                ? "Move of " +
                  pct(q.anomaly.change * 100, 2) +
                  " on " +
                  q.anomaly.date +
                  ". Check prices and corporate actions."
                : q.problem,
              q.date,
              q.source,
            ]
              .filter(Boolean)
              .join(" · "),
          ),
        );
        detail.append(btn("Chart and financials", () => bridge.stock(q.symbol), "chip"));
      } else {
        const f = q.facts;
        const summary = el("div", "trend-summary");
        const direction = f.side === "long" ? "Bullish" : f.side === "short" ? "Bearish" : "Mixed";
        summary.append(
          el(
            "b",
            f.side ? (f.side === "long" ? "up" : "down") : "muted",
            f.side ? direction + " · " + setupName(f.setup) : "Mixed trend",
          ),
        );
        summary.append(
          el("span", "", "20-day channel " + fmt(f.low) + " to " + fmt(f.high)),
          el("span", "", "SMA 20 over 5 days " + (f.slope > 0 ? "+" : "") + fmt(f.slope)),
        );
        if (q.veto) summary.append(el("b", "warn", q.veto));
        if (Math.abs(f.stretch) >= 2) summary.append(el("b", "warn", "Extended ≥ 2 ATR"));
        if (["Breakout", "Breakdown"].includes(f.setup) && f.volume < 1.5)
          summary.append(el("b", "warn", "Volume below 1.5×"));
        summary.append(btn("Chart and financials", () => bridge.stock(q.symbol), "chip"));
        detail.append(summary);
        const draw = plotCard(
          detail,
          {
            quote: { ...q, status: data.demo ? "Demo" : "Current" },
            bars: q.bars,
            interval: "1d",
          },
          null,
          null,
          true,
        );
        stats(detail, [
          ["5 sessions", pct(f.move, 2), sign(f.move)],
          [
            data.demo ? "vs demo index" : "vs " + data.proxy,
            valid(f.relative) ? (f.relative > 0 ? "+" : "") + fmt(f.relative) + " pp" : "No match",
            sign(f.relative),
          ],
          ["Vol / 20D", fmt(f.volume) + "×"],
          ["ATR 14", fmt(f.atr)],
          ["SMA 20 gap", fmt(f.stretch, 1) + " ATR", Math.abs(f.stretch) >= 2 ? "warn" : ""],
        ]);
        if (q.plan) {
          if (!q.review.state.startsWith("Check")) draw(q.plan.trigger, q.review.level);
        } else trendForm(detail, q, draw);
      }
      if (q.plan) {
        const track = el("div", "trend-plan");
        trendProgress(track, q.plan, q.review);
        trendNote(track, "Review note (optional)", "Archive review", {
          op: "archive_trend",
          id: q.plan.id,
          symbol,
        });
        if (["Watching", "Confirmed"].includes(q.review.state))
          track.append(
            btn("Size this setup", () => bridge.plan(q.symbol, { ...q.plan, stop: q.review.level }), "chip"),
          );
        detail.append(track);
      }
      if (q.draft) {
        detail.querySelectorAll("input, select, textarea").forEach((e, i) => {
          if (e.type === "checkbox") e.checked = q.draft[i];
          else e.value = q.draft[i];
        });
        detail.querySelector(".trend-trail input")?.dispatchEvent(new Event("change"));
      }
    }

    function filterRows() {
      const term = search.value.trim().toUpperCase();
      const matches = rows.filter(
        (q) =>
          q.symbol.includes(term) &&
          (filter.value === "all" || (filter.value === "plans" ? q.plan : q.facts?.side === filter.value)),
      );
      names.replaceChildren();
      mobile.replaceChildren();
      for (const q of matches) {
        const name = btn("", () => select(q), "trend-name");
        const f = q.facts;
        const state =
          q.review?.state ||
          (f?.side ? (f.side === "long" ? "↑ " : "↓ ") + setupName(f.setup) : setupName(f?.setup) || "Check");
        name.dataset.symbol = q.symbol;
        const first = el("span");
        const second = el("span");
        first.append(el("b", "", q.symbol), el("b", sign(f?.move), pct(f?.move)));
        second.append(
          el("small", "", q.origin),
          el("small", q.plan ? (state === "Confirmed" ? "up" : "warn") : "", state),
        );
        name.append(first, second);
        names.append(name);
        mobile.add(new Option(q.symbol + " · " + state + " · " + pct(f?.move), q.symbol));
      }
      if (term && !matches.length) {
        const ticker = /\.(US|PA)$/.test(term) ? term : term + (area === "fr" ? ".PA" : ".US");
        if (/^[A-Z0-9._-]{1,28}\.(US|PA)$/.test(ticker) && ticker.endsWith(area === "fr" ? ".PA" : ".US"))
          names.append(btn("Check " + ticker, () => openTrends(ticker), "chip"));
      }
      mobile.hidden = !matches.length;
      names.classList.toggle("no-match", !matches.length);
      select(
        matches.find((q) => q.symbol === symbol) || matches.find((q) => q.plan || !q.problem) || matches[0],
      );
    }
    search.oninput = filter.onchange = filterRows;
    search.onkeydown = (event) => {
      if (event.key === "Enter") names.querySelector("button")?.click();
    };
    filterRows();
  } catch (e) {
    content.replaceChildren(el("p", "warn", e.message));
  }
}

function trendNote(form, label, action, payload) {
  const note = el("textarea");
  note.setAttribute("aria-label", label);
  note.placeholder = label;
  note.maxLength = 400;
  note.rows = 2;
  const msg = el("small", "muted", "Private research only · No orders");
  msg.setAttribute("role", "status");
  const button = btn(
    action,
    async () => {
      if (pending) return;
      if (payload.op === "pin_trend" && !note.value.trim()) {
        note.focus();
        msg.textContent = "Enter your thesis.";
        return;
      }
      setBusy(true, "Saving the private review…");
      try {
        await post("/api/dialog", { ...payload, area: activeDesk, note: note.value });
      } catch (e) {
        msg.className = "warn";
        msg.textContent = e.message;
        return;
      } finally {
        setBusy(false);
      }
      openTrends(payload.symbol);
    },
    "primary",
  );
  const footer = el("div", "trend-save");
  footer.append(msg, button);
  form.append(note, footer);
  return button;
}

function trendForm(detail, q, draw) {
  const f = q.facts;
  const payload = { op: "pin_trend", stamp: q.stamp, symbol: q.symbol };
  const form = el("div", "trend-plan");
  detail.append(form);
  form.append(el("h3", "", "My setup"));
  const grid = el("div", "trend-inputs");
  form.append(grid);
  function field(text, tag) {
    const label = el("label", "", text);
    const control = el(tag);
    if (tag === "input") {
      control.type = "number";
      control.step = "any";
      control.min = "0";
    }
    label.append(control);
    grid.append(label);
    return control;
  }
  const side = field("Direction", "select");
  side.add(new Option("Long", "long"));
  side.add(new Option("Short", "short"));
  side.value = f.side || "long";
  const days = field("Sessions", "select");
  for (const n of [2, 3, 4, 5]) days.add(new Option(n, n));
  days.value = 5;
  const trigger = field("Trigger", "input");
  const stop = field("Invalidation", "input");
  const trail = el("input");
  trail.type = "checkbox";
  const trailLabel = el("label", "trend-trail");
  trailLabel.append(trail, "Tighten the stop using the last three sessions’ extremes after confirmation");
  const check = el("p", "muted");
  check.setAttribute("aria-live", "polite");
  form.append(trailLabel, check);
  const pin = trendNote(form, "Thesis and exit condition", "Track this trend", payload);
  function updatePlan() {
    const long = side.value === "long";
    const a = trigger.valueAsNumber,
      b = stop.valueAsNumber;
    const ok = a > 0 && b > 0 && (long ? a >= q.price && b < q.price : a <= q.price && b > q.price);
    prepare.disabled = pin.disabled = !ok;
    draw(ok ? a : null, ok ? b : null);
    Object.assign(payload, {
      side: side.value,
      days: Number(days.value),
      trigger: a,
      stop: b,
      trail: trail.checked,
    });
    check.className = ok && f.side === side.value ? "muted" : "warn";
    check.textContent = !ok
      ? long
        ? "Trigger ≥ close, invalidation below close."
        : "Trigger ≤ close, invalidation above close."
      : [
          f.side !== side.value ? "Trend does not confirm this direction" : "",
          "Close " + (long ? "above " : "below ") + trigger.value + " to confirm",
          "Level gap " + fmt(Math.abs(a - b) / f.atr, 1) + " ATR",
          long ? "" : "Verify borrow and fees",
        ]
          .filter(Boolean)
          .join(" · ");
  }
  const prepare = btn(
    "Size this setup",
    () => {
      if (!pin.disabled) bridge.plan(q.symbol, { ...payload, note: form.querySelector("textarea").value });
    },
    "chip",
  );
  form.append(prepare);
  function defaults() {
    const levels = q.levels[side.value];
    trigger.value = levels.trigger;
    stop.value = levels.stop;
    updatePlan();
  }
  side.onchange = defaults;
  trigger.oninput = stop.oninput = days.onchange = trail.onchange = updatePlan;
  defaults();
}

function trendProgress(parent, plan, review) {
  const header = el("div", "trend-save");
  header.append(
    el("h3", "", plan.symbol + " · " + (plan.side === "long" ? "Long" : "Short")),
    el("b", review.state === "Confirmed" ? "up" : "warn", review.state),
  );
  const marks = el("div", "trend-marks");
  for (let i = 0; i < plan.days; i++) {
    const mark = review.path[i];
    const box = el("div", "trend-mark");
    box.append(
      el("small", "", "D+" + (i + 1) + " · " + plan.dates[i].slice(5)),
      el("b", "", mark ? fmt(mark.close) : "·"),
    );
    if (mark) {
      box.append(
        el(
          "small",
          mark.state === "Confirmed" ? "up" : mark.state === "Invalidated" ? "down" : "",
          mark.state,
        ),
        el("small", "", "Level " + fmt(mark.level)),
      );
    }
    marks.append(box);
  }
  parent.append(
    header,
    el(
      "small",
      "",
      plan.date +
        " · Reference " +
        fmt(plan.price) +
        " · Trigger " +
        fmt(plan.trigger) +
        " · Initial invalidation " +
        fmt(plan.stop) +
        (plan.trail ? " · Trailing" : " · Fixed"),
    ),
    el("p", "trend-thesis", plan.note),
    marks,
  );
  if (
    parent.classList.contains("trend-plan") &&
    (review.state === "Watching" || review.state === "Confirmed")
  )
    parent.append(el("small", "", "Next close · Invalidation " + fmt(review.level)));
}
