"use strict";
window.cwfUniverses = ({ api, esc, popup, modal, safely, say, setup, open, show, updated }) => {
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
    if (dots) dots.innerHTML = list.slice(0, 2).map(light).join("");
    return list;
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
    return `<section id="universes"><div class="spread"><h1>Universes</h1>${setup.state().canConfigure ? '<button class="primary" id="create-universe">＋ Universe</button>' : ""}</div>
    <p>A green dot means every target listing has its latest completed daily bar. Other coverage is shown separately.</p>
    <div id="u-progress" role="status"></div><div id="u-lists">Reading local archives…</div>
    <small>Manual updates only · Stocks and ETFs share the same ranking. History depends on listing dates and provider coverage.</small></section>`;
  }
  function cards() {
    const host = $("#u-lists");
    if (!host) return;
    host.innerHTML = list
      .map((u) => {
        const s = u.spec;
        const stats = [
          ["Daily due", u.daily],
          ["Hourly", u.hourly],
          ["Fundamentals", u.fundamentals],
          ["News checked", u.news],
        ];
        return `<article class="u-item" data-id="${esc(s.id)}">
        <div class="spread"><h2>${light(u)}${esc(s.name)}</h2><small>${titles[s.area]} · ${s.years} years</small></div>
        <div class="u-target">${s.order === "liquidity" ? "20-session average traded value" : "Market cap · highest first"} · ${u.total} / ${s.size} constituents</div>
        <div class="u-date ${u.current ? "pos" : "warn"}">${u.current ? "Current" : !u.total ? "Not loaded" : !u.latest ? "No daily bars" : !u.daily ? "Stale" : "Incomplete"} · Close due ${u.expected}</div>
        <div class="u-stats">${stats.map(([n, v]) => `<div>${n}<b>${v.toLocaleString("en-US")} <small>/ ${s.size}</small></b></div>`).join("")}</div>
        <small>${s.years}-year span · ${u.deepDaily} daily · ${u.deepHourly} hourly<br>Membership ${s.formed || "pending"}${u.latest ? " · " + u.histories + " with daily history · Latest " + esc(u.latest) : ""}</small>
        <div class="actions">${u.total ? '<button data-universe="open">Scan ↗</button>' : ""}
        ${
          setup.state().canConfigure
            ? `<button data-universe="update" class="primary">Update</button>
        ${s.order !== "liquidity" ? '<button data-universe="delete" class="ghost" title="Remove Universe" aria-label="Remove Universe">×</button>' : ""}`
            : ""
        }</div></article>`;
      })
      .join("");
    host.onclick = (e) => {
      const b = e.target.closest("[data-universe]");
      if (!b) return;
      const id = b.closest(".u-item").dataset.id;
      safely(async () => {
        if (b.dataset.universe === "open") return open(id);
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
  async function review(id, rebalance) {
    const u = list.find((x) => x.spec.id === id);
    const plan = await call("preview", { id, rebalance });
    const n = plan.counts;
    popup(
      "Update " + u.spec.name,
      `<p>Daily and hourly history from ${plan.from}. Latest completed close ${plan.end}.</p>
    <div class="u-quote">${plan.rebalance ? `<p>Refresh membership · up to ${plan.listingUnits.toLocaleString("en-US")} credits</p>` : ""}<p>${n.D} daily · ${n.H} hourly · ${n.accounts} fundamentals · ${n.news} news checks</p>
    <strong>Up to ${plan.units.toLocaleString("en-US")} estimated API credits</strong></div>
    <small>EODHD receives the market, symbols and dates. Provider limits apply. Keep CWF running. You can stop further requests during the update.</small>
    <div class="actions">${!plan.rebalance ? '<button id="u-reselect">Include membership refresh</button>' : ""}${!setup.state().eodhd ? '<button id="u-connect">Connect EODHD</button>' : plan.units ? '<button id="u-run" class="primary">Confirm download</button>' : '<b class="pos">Up to date</b>'}</div>`,
    );
    if ($("#u-connect")) $("#u-connect").onclick = () => setup.open("eodhd");
    if ($("#u-reselect")) $("#u-reselect").onclick = () => safely(() => review(id, true));
    if ($("#u-run"))
      $("#u-run").onclick = () =>
        safely(async () => {
          $("#u-run").disabled = true;
          job = await call("start", { id, plan, confirmed: true, rebalance: plan.rebalance });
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
      const name = list.find((x) => x.spec.id === job.id)?.spec.name;
      el.innerHTML = `<div class="u-status"><div>${esc(name)} · ${esc(job.phase)} · ${job.done} / ${job.total}<br><small>${job.calls} estimated credits requested · ${job.gaps || 0} gaps</small></div>${job.running ? '<button id="u-stop">Stop</button>' : ""}</div>`;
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
    await load();
    cards();
    await poll();
  }
  return { load, ui, mount, check, items: () => list };
};
