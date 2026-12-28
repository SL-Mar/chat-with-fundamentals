"use strict";
window.cwfUniverses = ({ api, esc, popup, modal, safely, say, setup, show, updated }) => {
  const $ = (s) => document.querySelector(s),
    call = (action, data = {}) => api("universes", { action, ...data });
  const titles = { us: "United States", fr: "France", it: "Italy", nl: "Netherlands", be: "Belgium" };
  let list = [],
    pending = null,
    job = null,
    timer;
  const light = (u) =>
    `<i class="u-dot ${u.current ? "ok" : u.total ? "late" : ""}" title="${esc(u.spec.name)} · ${u.daily} / ${u.spec.size} on ${u.expected}"></i>`;
  async function load() {
    pending ??= call("list").finally(() => (pending = null));
    list = await pending;
    const dots = $("#universe-lights");
    if (dots)
      dots.innerHTML = list
        .slice(0, 2)
        .map((u) => `<span>${light(u)}${u.spec.area.toUpperCase()}</span>`)
        .join("");
    return list;
  }
  // Bind the question to one real list before asking a planner about filters.
  function resolve(question) {
    const markets = {
      us: "us|usa|american|united states",
      fr: "fr|paris|france|french",
      it: "ita|italy|italian|milan",
      nl: "nld|nl|netherlands|dutch|amsterdam",
      be: "bel|belgium|belgian|brussels",
    };
    let q = question
        .trim()
        .replace(
          /\b([Gg]ive|[Ss]how|[Tt]ell|[Ll]et)\s+us\s+(?=\d+\s+(?:longs?|shorts?|companies|stocks?|names)\b)/g,
          "$1 ",
        ),
      found = null,
      explicit = false;
    for (const [area, words] of Object.entries(markets)) {
      const pattern = new RegExp(
        "(?<![.\\w])(?:" + words + ")(?:[ -]?(\\d{1,4})(?!\\d)(?:[ -]+(\\d{1,2})\\s*(?:y|years?))?)?\\b",
        "gi",
      );
      let offset = 0;
      const before = q;
      for (const match of before.matchAll(pattern)) {
        if (match[0] === "us" && /\b(?:give|tell|show|let)\s+$/i.test(before.slice(0, match.index))) continue;
        const size = Number(match[1]),
          years = Number(match[2]);
        const candidates = list.filter(
          ({ spec: s }) => s.area === area && (!size || s.size === size) && (!years || s.years === years),
        );
        const preferred = !years && candidates.find((x) => x.spec.id === area);
        if (!preferred && candidates.length > 1)
          throw Error(
            "Several Universes match. Specify the name and history, for example " +
              candidates[0].spec.name +
              " " +
              candidates[0].spec.years +
              "Y.",
          );
        const hit = preferred || candidates[0];
        if (!hit)
          throw Error("No saved Universe matches " + match[0] + ". Check its name and size in Universes.");
        if (found && found.spec.id !== hit.spec.id)
          throw Error("Choose one Universe per screen. Cross-market rankings are unavailable.");
        found = hit;
        explicit ||= !!size || !!years || !["fr", "us"].includes(area) || /\buniverse\b/i.test(q);
        const at = match.index + offset;
        q = q.slice(0, at) + " @scope " + q.slice(at + match[0].length);
        offset += " @scope ".length - match[0].length;
      }
    }
    const clean = q
      .replace(
        /\b(?:in|of|for|from|on|within|using|across)\s+(?:the\s+)?(?:universe\s+)?@scope(?:\s+(?:market|universe))?/gi,
        " ",
      )
      .replace(/@scope(?:\s+(?:market|universe))?/gi, " ")
      .replace(/^\s*(?:scan(?:ner)?|universe)\s*[:,-]?\s*/i, "")
      .replace(/^[\s,:-]+|[\s,:-]+$/g, "")
      .replace(/\s+/g, " ")
      .trim();
    return { item: found, explicit, clean };
  }
  // Check saved daily coverage before creating a View or invoking a planner.
  async function check(id, inspect) {
    const u = (await load()).find((x) => x.spec.id === id);
    if (!u) throw Error("The requested Universe is unavailable.");
    if (u.daily > 0) return true;
    const stale = !!u.latest;
    const available = stale
      ? `${u.histories} members have daily history. The latest saved close is ${esc(u.latest)}.`
      : u.total
        ? "Membership is saved. No daily bars are available."
        : "This Universe has no constituents or daily bars yet.";
    const desktop = setup.state().canConfigure;
    popup(
      u.spec.name + (stale ? " · Stale prices" : " · No daily prices"),
      `<p id="u-check">0 of ${u.spec.size} listings have the ${esc(u.expected)} close. ${available}</p>
       <p>There is no current shortlist. ${desktop ? "Review the estimated credits before downloading. No credits used." : "Review the update on your desktop."}</p>
       <div class="actions">${desktop ? '<button id="u-estimate" class="primary">Review update</button>' : ""}${stale ? `<button id="u-history">Inspect ${esc(u.latest)} screen</button>` : ""}<button id="u-cancel">Cancel</button></div>`,
    );
    $("#u-cancel").onclick = () => modal.close();
    if ($("#u-history"))
      $("#u-history").onclick = () => {
        modal.close();
        safely(inspect);
      };
    if ($("#u-estimate"))
      $("#u-estimate").onclick = () =>
        safely(async () => {
          modal.close();
          show();
          await review(id, false);
        });
    return false;
  }
  function ui() {
    return `<section id="universes"><div class="spread"><h1>Universes</h1>${setup.state().canConfigure ? '<div class="actions"><button id="u-all">Update all</button><button class="primary" id="create-universe">＋ Universe</button></div>' : ""}</div>
    <p>Green means every listing has the latest completed daily close. Updates are manual.</p>
    <div id="u-progress" role="status"></div><div id="u-lists">Reading local coverage…</div>
    <small>Hourly coverage counts listings with bars through the target date. History depends on listing dates and provider coverage.</small></section>`;
  }
  function status(u) {
    if (u.current) return "Current";
    if (!u.total) return "Not loaded";
    if (!u.latest) return "No daily bars";
    if (!u.daily) return "Stale";
    const missing = u.total - u.daily;
    if (missing) return missing === 1 ? "1 close missing" : missing + " closes missing";
    return "Incomplete membership";
  }
  const format = (n) => n.toLocaleString("en-US");
  function coverage(u) {
    const s = u.spec;
    const stats = [
      ["Daily closes", u.daily],
      ["Hourly bars", u.hourly],
      ["Fundamentals", u.fundamentals],
      ["News checked", u.news],
    ];
    return `<article class="u-item" data-id="${esc(s.id)}">
        <div class="spread"><h2>${light(u)}${esc(s.name)}</h2><small>${titles[s.area]} · ${s.years} years</small></div>
        <div class="u-target">${u.total} / ${s.size} listings · ${s.order === "liquidity" ? "20-day traded value" : "Market capitalization"}</div>
        <div class="u-date"><strong class="${u.current ? "pos" : "warn"}">${status(u)}</strong><small>Target close ${esc(u.expected)}</small></div>
        <div class="u-stats">${stats.map(([n, v]) => `<div>${n}<b>${format(v)} <small>/ ${format(s.size)}</small></b><progress value="${v}" max="${s.size}" aria-label="${n}"></progress></div>`).join("")}</div>
        <div class="spread u-foot">
        ${u.total ? `<button data-universe="coverage" class="link">${u.dailyGaps.length || u.hourlyGaps.length ? "Inspect gaps" : "Coverage details"}</button>` : "<small>Membership pending</small>"}
        ${
          setup.state().canConfigure
            ? `<div class="actions">
        ${s.order !== "liquidity" ? '<button data-universe="delete" class="ghost" title="Remove Universe" aria-label="Remove Universe">×</button>' : ""}
        <button data-universe="update" class="primary">Update</button></div>`
            : ""
        }</div></article>`;
  }
  function detail(u) {
    const table = (title, gaps) =>
      !gaps.length
        ? ""
        : `<h3>${title} · ${gaps.length}</h3>
      <div class="u-gaps" tabindex="0"><table><thead><tr><th>Symbol</th><th>Last saved date</th></tr></thead><tbody>
      ${gaps.map((g) => `<tr><td>${esc(g.symbol)}</td><td>${esc(g.date || "No bars saved")}</td></tr>`).join("")}</tbody></table></div>`;
    popup(
      u.spec.name + " · Coverage",
      `<p>${u.daily} of ${u.spec.size} closes saved for ${esc(u.expected)}. ${u.total < u.spec.size ? u.spec.size - u.total + " membership slots unfilled." : ""} Membership as of ${esc(u.spec.formed || "—")}.</p>
      ${table("Missing daily closes", u.dailyGaps)}
      ${table("Hourly history behind target", u.hourlyGaps)}
      <small>History reaching back ${u.spec.years} years · ${u.deepDaily} daily · ${u.deepHourly} hourly<br>Checked today (UTC) · ${u.fundamentalsToday} fundamentals · ${u.newsToday} news</small>
      ${u.dailyGaps.length && setup.state().canConfigure ? '<div class="actions"><button id="u-gaps-only" class="primary">Review daily gaps only</button></div>' : ""}`,
    );
    if ($("#u-gaps-only")) $("#u-gaps-only").onclick = () => safely(() => review(u.spec.id, false, true));
  }
  let previous;
  function cards() {
    const host = $("#u-lists");
    if (!host) return;
    const html = list.map(coverage).join("");
    if (previous === html && host.querySelector(".u-item")) return;
    previous = html;
    const focused = host.contains(document.activeElement) ? document.activeElement : null;
    const focusId = focused?.closest(".u-item").dataset.id;
    host.innerHTML = html;
    if (focusId)
      host
        .querySelector(`[data-id="${CSS.escape(focusId)}"] [data-universe="${focused.dataset.universe}"]`)
        ?.focus({ preventScroll: true });
    host.onclick = (e) => {
      const b = e.target.closest("[data-universe]");
      if (!b) return;
      const id = b.closest(".u-item").dataset.id;
      safely(async () => {
        if (b.dataset.universe === "coverage") return detail(list.find((x) => x.spec.id === id));
        if (b.dataset.universe === "delete") {
          if (!confirm("Remove this Universe? Downloaded data and saved scans will stay on this device."))
            return;
          await call("delete", { id, confirmed: true });
          await mount();
          return;
        }
        await review(id, false);
      });
    };
  }
  function create() {
    popup(
      "Create a Universe",
      `<div class="stack"><label>Market<select id="u-area">${Object.entries(titles)
        .map(([v, n]) => `<option value="${v}" ${v === "it" ? "selected" : ""}>${n}</option>`)
        .join("")}</select></label>
    <div class="formgrid"><label>Largest by market cap<input id="u-count" type="number" min="1" max="1000" required value="100"></label>
    <label>Years of bars<input id="u-years" type="number" min="1" max="20" required value="10"></label></div>
    <small>Up to 1,000 listings with reported capitalization. Creating a list uses no API credits. Choose Update to review the download.</small>
    <button class="primary" id="u-save">Create Universe</button></div>`,
    );
    $("#u-save").onclick = () =>
      safely(async () => {
        if (!$("#u-count").reportValidity() || !$("#u-years").reportValidity()) return;
        await call("create", {
          area: $("#u-area").value,
          size: Number($("#u-count").value),
          years: Number($("#u-years").value),
        });
        modal.close();
        await mount();
      });
  }
  async function review(id, rebalance, dailyOnly = false) {
    const find = (key) => list.find((x) => x.spec.id === key);
    const u = find(id),
      all = id === "all";
    const plan = await call("preview", { id, rebalance, dailyOnly });
    const describe = (
      p,
    ) => `<div class="u-cost">${all ? `<b>${esc(find(p.id)?.spec.name || p.id)} · ${format(p.units)} credits</b><br>` : ""}
        History from ${p.from} · Target ${p.end}<br>
        ${p.rebalance ? `Refresh membership · up to ${format(p.listingUnits)} credits<br>` : ""}
        ${p.dailyOnly ? `Daily gaps only · ${p.counts.D} ${p.counts.D === 1 ? "listing" : "listings"}` : `${p.counts.D} daily · ${p.counts.H} hourly · ${p.counts.accounts} fundamentals · ${p.counts.news} news checks`}</div>`;
    popup(
      all ? "Update all Universes" : "Update " + u.spec.name,
      `<div class="u-quote">${(plan.lists || [plan]).map(describe).join("")}
    <strong>Up to ${format(plan.units)} estimated API ${plan.units === 1 ? "credit" : "credits"}</strong></div>
    <small>${all ? "Lists run in order and reuse shared data. " : ""}EODHD receives the market, symbols and dates. Keep CWF running. You can stop further requests during the update.</small>
    <div class="actions">${!all && !dailyOnly && !plan.rebalance ? '<button id="u-reselect">Include membership refresh</button>' : ""}${!all && u.dailyGaps.length && !rebalance ? `<button id="u-scope">${dailyOnly ? "Full update" : "Daily gaps only"}</button>` : ""}${!plan.units ? '<b class="pos">Up to date</b>' : !setup.state().eodhd ? '<button id="u-connect">Connect EODHD</button>' : '<button id="u-run" class="primary">Confirm download</button>'}</div>`,
    );
    if ($("#u-scope")) $("#u-scope").onclick = () => safely(() => review(id, false, !dailyOnly));
    if ($("#u-connect")) $("#u-connect").onclick = () => setup.open("eodhd");
    if ($("#u-reselect")) $("#u-reselect").onclick = () => safely(() => review(id, true));
    if ($("#u-run"))
      $("#u-run").onclick = () =>
        safely(async () => {
          $("#u-run").disabled = true;
          try {
            job = await call("start", { id, plan, confirmed: true, rebalance, dailyOnly });
          } finally {
            if ($("#u-run")) $("#u-run").disabled = false;
          }
          modal.close();
          await poll();
        });
  }
  async function poll() {
    clearTimeout(timer);
    const was = job?.running;
    job = await call("progress");
    const el = $("#u-progress");
    if (el && job?.id) {
      const name =
        (job.lists > 1 ? `${job.index}/${job.lists} · ` : "") +
        (list.find((x) => x.spec.id === (job.active || job.id))?.spec.name || "Universes");
      el.innerHTML = `<div class="u-status"><div>${esc(name)} · ${esc(job.phase)} · ${job.done} / ${job.total}<br><small>${job.calls} estimated credits requested · ${job.gaps || 0} request errors</small></div>${job.running ? '<button id="u-stop">Stop</button>' : ""}</div>`;
      if ($("#u-stop")) $("#u-stop").onclick = () => safely(() => call("cancel", { id: job.id }));
    }
    if (job?.running) timer = setTimeout(() => safely(poll), 1700);
    else if (was) {
      updated();
      say(job.phase);
      await load();
      cards();
    }
  }
  async function mount() {
    if ($("#create-universe")) $("#create-universe").onclick = create;
    if ($("#u-all")) $("#u-all").onclick = () => safely(() => review("all", false));
    await load();
    cards();
    await poll();
  }
  // Background checks read local counts only, including imports from other windows.
  function recheck() {
    if (!document.hidden && $("#u-lists") && !pending)
      load()
        .then(cards)
        .catch(() => {
          const el = $("#u-progress");
          if (el) el.textContent = "Coverage check failed. Retrying…";
        });
  }
  setInterval(recheck, 8000);
  window.addEventListener("focus", recheck);
  document.addEventListener("visibilitychange", recheck);
  return { load, ui, mount, resolve, detail, check, status, items: () => list };
};
