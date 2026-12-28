"use strict";
// Status of local archives and per-instrument imports. Market quotes live in pulse.js.
window.cwfBriefing = function ({ api, esc, btn, views, info, popup, universes }) {
  const $ = (q) => document.querySelector(q),
    names = { fr: "France", us: "United States" };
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
    el.innerHTML = `<b>Archive · ${esc(label)}</b><small>${esc(detail)}</small>`;
    small.textContent = `Archive · ${label}${warn ? " · Check" : ""}`;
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
    const [res, current, hours, lists] = await Promise.all([
      status(),
      archive ? api("brief", {}) : brief,
      api("intraday").catch(() => null),
      universes.load().catch(() => null),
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
    const coverage =
      lists
        ?.map((u) =>
          row(u.spec.name, `${u.daily} / ${u.spec.size} closes · Target ${u.expected}`, universes.status(u)),
        )
        .join("") || "Could not check Universes.";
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
            names[a] + " · daily archive",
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
    <div class="flow-list"><h3>Universes</h3>${coverage}<h3>Separate archives and feeds</h3>${highlighted}${sets}
    ${row("SPY.US · 5 min", lastHour ? lastHour.slice(0, 16).replace("T", " ") + " UTC" : "No saved bars", !hours ? "Unavailable" : priceState(lastHour?.slice(0, 10), res.us.expected), paid("spy_hour", "SPY.US", 5))}
    ${row("Bond yields", yields, rates.length ? "Archive" : "Empty", recheck)}
    ${row("ECB FX", res.fxDate ? "Latest fixing " + res.fxDate : "No saved rates", res.fxDate ? (res.fxDate < res.fr.expected ? "Check date" : "Cached") : "Empty", btn("ecb", "Update ECB", "", "link"))}
    ${["prices", "accounts"].map((id, i) => row(["Saved prices", "Fundamentals"][i], hint(res[id]), res[id] ? "Cached" : "Empty", btn("data", "Import", id, "link"))).join("")}
    ${row("Local AI", model || "Choose a model in Settings", model ? "Selected" : "Off", btn("settings", "Settings", "", "link"))}
    ${row("EODHD", connected ? "Local key present · subscription untested" : "No local key", connected ? "Configured" : "Off", btn("data", "Import", "", "link"))}</div>
    <small>Reload checks existing files. Use Universes to update Scanner prices and coverage. Individual imports and the market quotes in Chat have separate timestamps. News checks cover seven dates. EODHD credits are estimates. One-click updates reset on page reload.</small>`,
    );
    setRefreshMode();
  }
  return { flows, status };
};
