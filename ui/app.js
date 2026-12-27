"use strict";
(async () => {
  const $ = (q) => document.querySelector(q),
    $$ = (q) => [...document.querySelectorAll(q)];
  const esc = (v) =>
    String(v ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  const fmt = (x, n = 2) =>
    Number.isFinite(x)
      ? x.toLocaleString("fr-FR", { minimumFractionDigits: n, maximumFractionDigits: n })
      : "ND";
  const short = (x) =>
    !Number.isFinite(x)
      ? "ND"
      : Math.abs(x) >= 1e9
        ? fmt(x / 1e9, 2) + " Md"
        : Math.abs(x) >= 1e6
          ? fmt(x / 1e6, 1) + " M"
          : Math.abs(x) >= 1e3
            ? fmt(x / 1000, 1) + " k"
            : fmt(x);
  const sign = (x) => (x > 0 ? "pos" : x < 0 ? "neg" : "muted"),
    pct = (x) => (Number.isFinite(x) ? (x > 0 ? "+" : "") + fmt(x * 100) + " %" : "ND"),
    gain = (x) => `<span class="${sign(x)}">${pct(x)}</span>`;
  const btn = (a, t, v = "", cl = "") =>
    `<button type="button" class="${cl}" data-act="${a}" data-id="${esc(v)}">${esc(t)}</button>`;
  const opt = (k, l, v) => `<option value="${esc(k)}" ${v === k ? "selected" : ""}>${esc(l)}</option>`;
  const ticker = (t) => btn("ticker", t, t, "ticker"),
    currency = (t) => (t?.endsWith(".PA") ? "EUR" : t?.endsWith(".US") ? "USD" : "devise locale");
  const metric = (k, v) => `<div><small>${esc(k)}</small><b>${v}</b></div>`;
  const panel = (title, body, action = "") =>
    `<section class="panel"><div class="spread paneltop"><h2>${esc(title)}</h2>${action}</div>${body}</section>`;
  const title = (name, sub, buttons = "") =>
    `<div class="heading"><div><h1>${esc(name)}</h1><p>${esc(sub)}</p></div><div class="actions">${buttons}</div></div>`;
  const table = (heads, rows) =>
    `<div class="scroll"><table><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  const watchButton = (t) =>
    btn("watch", state.watch.includes(t) ? "★" : "☆", t, "watch " + (state.watch.includes(t) ? "on" : ""));
  const main = $("#main"),
    modal = $("#modal");
  let token = location.hash.slice(1);
  if (token) {
    history.replaceState(null, "", "/");
    try {
      sessionStorage.setItem("cwf.session", token);
    } catch {}
  } else {
    try {
      token = sessionStorage.getItem("cwf.session") || "";
    } catch {}
  }
  let db,
    keep = false,
    version = 0,
    models = [],
    model = "",
    page = "brief",
    brief = {},
    area = "fr",
    archive = "",
    focus = "",
    period = "yearly",
    range = 120,
    compare = [],
    thread = [],
    sending = false,
    busy = false,
    screenResult = null,
    screenDay = "",
    pending = false,
    market = "US",
    timer;
  let state = { watch: [], plans: [], stocks: {}, books: [], rules: null };
  function say(message) {
    $("#notice").textContent = message;
    $("#notice").hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => ($("#notice").hidden = true), 4500);
  }
  function warn(message) {
    const el = modal.open ? $("#problem") : $("#alert");
    el.textContent = message;
    el.hidden = !message;
    if (message && modal.open) el.scrollIntoView({ block: "nearest" });
  }
  function popup(name, html) {
    modal.innerHTML = `<div class="spread"><h2 id="modalHeading">${esc(name)}</h2>${btn("close", "Fermer", "", "ghost")}</div><div class="stack"><div id="problem" class="error" hidden></div>${html}</div>`;
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
  }
  modal.oncancel = (e) => {
    if (busy) e.preventDefault();
  };
  modal.onclose = () => {
    if (!modal.open) modal.replaceChildren();
  };
  async function api(name, body = {}) {
    const res = await fetch("/api/" + name, {
      method: "POST",
      headers: { "X-CWF-Session": token, "Content-Type": "application/json" },
      body: JSON.stringify(body),
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
    });
    const data = await res.json();
    if (!res.ok) throw Error(data.error || "Requête interrompue.");
    return data;
  }
  async function storage() {
    try {
      db = await new Promise((ok, no) => {
        const r = indexedDB.open("cwf-private-v3", 1);
        r.onupgradeneeded = () => r.result.createObjectStore("v3");
        r.onsuccess = () => ok(r.result);
        r.onerror = no;
      });
      const saved = await new Promise((ok, no) => {
        const r = db.transaction("v3").objectStore("v3").get("local");
        r.onsuccess = () => ok(r.result);
        r.onerror = no;
      });
      if (saved) {
        state = saved.state;
        version = saved.version;
        keep = true;
        model = saved.model || "";
      }
    } catch {
      db = null;
      warn("Stockage indisponible. Session temporaire.");
    }
  }
  async function persist(clear = false) {
    if (!db || (!keep && !clear)) return;
    const rec = { state: structuredClone(state), version: version + 1, model };
    await new Promise((ok, no) => {
      const tx = db.transaction("v3", "readwrite"),
        st = tx.objectStore("v3"),
        r = st.get("local");
      r.onsuccess = () => {
        if ((r.result?.version || 0) !== version) {
          tx.abort();
          return;
        }
        if (clear) st.delete("local");
        else st.put(rec, "local");
      };
      tx.oncomplete = () => {
        version = clear ? 0 : rec.version;
        ok();
      };
      tx.onabort = () => {
        keep = false;
        no(Error("Sauvegarde bloquée. Un autre onglet a changé ou l’espace manque."));
      };
    });
  }
  async function getModels() {
    try {
      models = await api("models");
    } catch {
      models = [];
    }
    if (!models.includes(model)) model = models[0] || "";
    $("#status").textContent = model ? "● Ollama local" : "○ Ollama";
    $("#status").classList.toggle("online", !!model);
  }
  function settings() {
    popup(
      "Réglages et confidentialité",
      `
 <label>Modèle installé sur cet ordinateur<select id="model">${models.length ? models.map((m) => opt(m, m, model)).join("") : opt("", "Ollama indisponible", "")}</select></label>
 <div class="actions">${btn("models", "Actualiser les modèles")}<span class="muted">127.0.0.1 · port 11434</span></div>
 <p>Aucun modèle distant. Seuls les comptes et indicateurs affichés dans le contexte, votre question et les deux derniers échanges vont à Ollama local. Les scénarios privés restent hors du dialogue.</p>
 <label class="check"><input id="keep" type="checkbox" ${keep ? "checked" : ""} ${db ? "" : "disabled"}>Retenir mes données dans ce profil de navigateur</label>
 <p>Cette option conserve cours, comptes, liste, plans et notes dans IndexedDB, sans chiffrement. Clés et conversations sont exclues. Désactivée, elle laisse la session en mémoire uniquement. Un changement de port ouvre un espace distinct.</p>
 <p>Les briefings automatiques restent dans le dossier privé CWF. Ils sont indépendants du navigateur. Les deux heures sont celles de Paris. Une clôture ne représente jamais une cotation d’ouverture.</p>
 <div class="actions">${btn("applySettings", "Enregistrer", "", "primary")}</div>
 `,
    );
  }
  function spark(a = []) {
    if (a.length < 2) return "";
    const lo = Math.min(...a),
      h = Math.max(...a) - lo || 1;
    return `<svg class="spark ${sign(a.at(-1) - a[0])}" viewBox="0 0 84 30" aria-hidden="true"><polyline fill="none" stroke="currentColor" stroke-width="1.8" points="${a.map((v, i) => `${1 + (82 * i) / (a.length - 1)},${28 - (26 * (v - lo)) / h}`).join(" ")}"/></svg>`;
  }
  function marketCard(m) {
    const b = brief.report?.[m],
      fr = m === "fr",
      label = fr ? "France" : "États-Unis";
    if (!b || b.error)
      return `<div class="market"><strong>${label}</strong><p>Archive locale indisponible. Ajoutez vos données EODHD dans le screener.</p></div>`;
    const d = b.trend || [],
      score = b.score;
    return `<button data-act="area" data-id="${m}" class="market ${area === m ? "active" : ""}">
 <div class="spread"><strong>${label} <span class="muted">· ${esc(b.benchmark)}</span></strong><span class="pill ${sign(score)}">${esc(b.tone)} ${score == null ? "" : (score > 0 ? "+" : "") + score}</span></div>
 <div class="metricrow">${metric("Indice 1 j", gain(d[0]))}${metric("Indice 5 j", gain(d[1]))}${metric("En hausse", b.coverage ? fmt((100 * b.up) / b.coverage, 0) + " %" : "ND")}${metric("Sur MM20", b.coverage ? fmt((100 * b.above) / b.coverage, 0) + " %" : "ND")}</div>
 <div class="scale">${Array.from({ length: 20 }, (_, i) => `<i class="${i < Math.round((b.up / Math.max(1, b.coverage)) * 20) ? "pos" : ""}"></i>`).join("")}</div>
 <div class="spread"><small>Clôture du ${esc(b.date)} · ${b.coverage}/${b.total} titres</small><small class="${!b.open || b.expected !== b.date ? "warn" : ""}">${!b.open ? "Marché fermé" : b.expected !== b.date ? "Cours anciens" : fr ? "09 h 30 Paris" : "15 h 30 Paris"}</small></div></button>`;
  }
  function baskets(b, paper = false) {
    return `<div class="grid baskets">${b.baskets
      .map((s) => {
        const long = s.side === "long",
          dir = long ? "Longs" : "Shorts",
          color = long ? "pos" : "neg";
        const body = s.picks.length
          ? `<div class="scroll"><table><thead><tr><th>Titre</th><th class="minichart">Cours</th><th>Clôture</th><th>5 j</th><th>${paper ? state.rules.days : 21} j</th></tr></thead><tbody>
 ${s.picks
   .map(
     (
       p,
       i,
     ) => `<tr><td><div class="line"><span class="muted">${i + 1}</span>${ticker(p.symbol)}${watchButton(p.symbol)}</div><small>${esc(p.sector || "Secteur inconnu")}</small></td>
 <td class="minichart">${spark(
   b.paths?.[p.symbol] ||
     state.stocks[p.symbol]?.bars
       ?.filter((r) => r[0] <= b.at)
       .slice(-22)
       .map((r) => r[1]),
 )}</td>
 <td>${fmt(p.price)}</td><td>${gain(p.week)}</td><td><b>${gain(p.momentum)}</b></td></tr>`,
   )
   .join("")}</tbody></table></div>`
          : '<p class="pad">Aucun titre ne remplit tous les critères.</p>';
        return panel(
          (long ? "↗ " : "↘ ") + dir + " · " + s.picks.length,
          body +
            `<div class="panelbottom"><details><summary>${esc(s.flags[0] || "Examiner les contrôles")}</summary><ul>${s.flags
              .slice(1)
              .map((f) => `<li>${esc(f)}</li>`)
              .join(
                "",
              )}</ul><p>Les cours sont ceux de la clôture. Aucun contrôle de l’ouverture en direct.</p></details>
 ${s.sized && paper ? btn("follow", "Suivre sur papier", s.side, "link") : ""}</div>`,
          `<span class="pill warn">À examiner</span>`,
        );
      })
      .join("")}</div>`;
  }
  function dashboard() {
    let b = brief.report?.[area],
      live = brief.report || {};
    return (
      title(
        "Briefing de marché",
        `09 h 30 · France     /     15 h 30 · États-Unis     /     Heure de Paris`,
        `<select id="archive" aria-label="Briefing">${opt("", "Dernière lecture", archive)}${(brief.saved || []).map((s) => opt(s, s.slice(0, 10) + " · " + s.slice(11, 13) + " h 30", archive)).join("")}</select>${btn("refresh", "Actualiser")}`,
      ) +
      `<div class="grid">${marketCard("fr")}${marketCard("us")}</div>` +
      (b && !b.error
        ? `<div class="spread toolbar"><div><h2>${area === "fr" ? "Paris · EUR" : "États-Unis · USD"}</h2><p>${b.original ? "Sélection SLMar Quant vérifiée sur les cours locaux" : "Classement CWF indépendant"} · ${b.eligible} titres liquides</p></div>
 <div class="tabs">${btn("area", "France", "fr", area === "fr" ? "active" : "")}${btn("area", "États-Unis", "us", area === "us" ? "active" : "")}</div></div>
 ${b.notes.length ? `<p class="help warn">${esc(b.notes.join(" · "))} · Aperçu sur la dernière clôture disponible</p><br>` : ""}
 ${baskets(b)}
 <div class="box toolbar"><details><summary>Comprendre la sélection et le sentiment</summary>
 <p class="details">Le score va de −100 à +100. Chaque signal vaut +25 ou −25, zéro en cas d’égalité. On observe la référence sur une et cinq séances, la majorité des titres en hausse et la majorité au-dessus de leur moyenne à 20 séances. La barre représente la part des hausses. Sous 90 % de couverture, le score est indisponible. Il ne mesure ni les dépêches ni les cours en direct.</p>
 <p>Momentum 21 séances, confirmation à 5 séances pour les shorts, plafond de deux titres par secteur connu. Deux hypothèses indépendantes à vérifier. Les horaires indiquent la production du bulletin. La clôture est datée séparément. Paris ${esc(live.paris)} · New York ${esc(live.ny)} · Lecture ${live.elapsed_ms} ms.</p></details></div>`
        : `<section class="box empty"><span class="pill">EODHD APIs</span><h2>Construisez votre liste de swing trading</h2><p>Explorez les cours et les comptes de démonstration ou sélectionnez vos propres actions. Aucun appel de données au démarrage.</p><div class="actions">${btn("data", "Ajouter des titres", "", "primary")}${btn("demo", "Essayer AAPL.US")}</div></section>`) +
      watchStrip()
    );
  }
  function watchStrip() {
    return `<div class="spread toolbar"><div class="line"><b>Surveillance</b>${state.watch.length ? state.watch.map(ticker).join("") : "<small>Marquez un titre avec ☆ pour le retrouver ici.</small>"}</div>${btn("journal", state.plans.length + " scénarios", "", "link")}</div>`;
  }

  const fields = {
    totalRevenue: "Chiffre d’affaires",
    revenueYoY: "Croissance du CA",
    grossProfit: "Marge brute en valeur",
    grossMargin: "Marge brute",
    operatingIncome: "Résultat opérationnel",
    operatingMargin: "Marge opérationnelle",
    netIncome: "Résultat net",
    netMargin: "Marge nette",
    incomeYoY: "Croissance du résultat",
    totalCashFromOperatingActivities: "Flux d’exploitation",
    capitalExpenditures: "Investissements",
    freeCashFlow: "Flux de trésorerie libre",
    fcfMargin: "Marge de trésorerie",
    totalAssets: "Actif total",
    totalLiab: "Passif exigible",
    totalStockholderEquity: "Capitaux propres",
    cash: "Trésorerie",
    shortLongTermDebtTotal: "Dette financière",
    longTermDebt: "Dette longue",
    currentRatio: "Liquidité générale",
    debtEquity: "Dette sur fonds propres",
    assetTurnover: "Rotation des actifs",
    fScore: "Score F · proxy sur 9",
    commonStockSharesOutstanding: "Actions en circulation",
    PERatio: "PER",
    ForwardPE: "PER anticipé",
    PriceSalesTTM: "Prix sur ventes",
    PriceBookMRQ: "Prix sur actif net",
    EnterpriseValueEbitda: "VE / EBITDA",
    ReturnOnEquityTTM: "Rentabilité des capitaux",
    DividendYield: "Rendement du dividende",
  };
  const value = (k, v) =>
    !Number.isFinite(v)
      ? "ND"
      : /Margin|YoY|ReturnOn|Yield/.test(k)
        ? fmt(v * 100, 1) + " %"
        : k === "fScore"
          ? v + "/9"
          : short(v);
  function finance(profile) {
    if (!profile)
      return `<div class="box stack"><h2>Comptes et valorisation</h2><p>Ajoutez les comptes annuels et trimestriels pour confronter la tendance au bilan et aux flux de trésorerie.</p><div>${btn("fundamentals", "Charger les fondamentaux · 10 unités", "", "primary")}</div></div>`;
    const periods = profile[period],
      rows = periods.slice(0, 5),
      snap = profile.snapshot;
    const body = table(
      ["Comptes · " + profile.currency, ...rows.map((r) => r.date)],
      Object.keys(fields)
        .filter((k) => rows.some((r) => r.fields[k] != null))
        .map(
          (k) =>
            `<tr><td>${fields[k]}</td>${rows.map((p) => `<td>${value(k, p.fields[k])}</td>`).join("")}</tr>`,
        ),
    );
    const overview = Object.keys(fields)
      .filter((k) => snap[k] != null)
      .map((k) => `<div class="metric"><small>${fields[k]}</small><b>${value(k, snap[k])}</b></div>`)
      .join("");
    return (
      panel(
        "Comptes",
        rows.length
          ? body +
              `<div class="panelbottom"><small>Dernière publication connue · ${esc(rows[0].filed || "ND")} · EODHD APIs</small></div>`
          : '<p class="pad">Période indisponible.</p>',
        `<div class="tabs">${btn("freq", "Annuel", "yearly", period === "yearly" ? "active" : "")}${btn("freq", "Trimestriel", "quarterly", period === "quarterly" ? "active" : "")}</div>`,
      ) +
      (overview
        ? panel(
            "Valorisation et ratios actuels",
            `<div class="grid3 pad">${overview}</div>`,
            `<small>${esc(profile.updated)}</small>`,
          )
        : "")
    );
  }
  function graph(s) {
    if (!s?.tape)
      return `<div class="box stack"><h3>Cours quotidiens</h3><div>${btn("prices", "Ajouter les cours · 1 unité")}</div></div>`;
    const t = s.tape;
    const all = s.bars,
      rows = all.slice(-range),
      off = all.length - rows.length;
    const avg = (i, n) =>
      off + i + 1 < n ? null : all.slice(off + i + 1 - n, off + i + 1).reduce((a, r) => a + r[1], 0) / n;
    const W = 820,
      H = 320,
      step = 746 / rows.length,
      x = (i) => 8 + (i + 0.5) * step;
    const low = Math.min(...rows.map((r) => r[6] || r[1])),
      high = Math.max(...rows.map((r) => r[5] || r[1]));
    const y = (v) => 234 - ((v - low) * 213) / (high - low || 1),
      vol = Math.max(...rows.map((r) => r[2]), 1);
    const grid = Array.from(
      { length: 5 },
      (_, i) =>
        `<path stroke="#283b4c" d="M7 ${22 + 53 * i}h749"/><text x="761" y="${26 + i * 53}" fill="#9aafc4" font-size="12">${fmt(high - (i * (high - low)) / 4)}</text>`,
    ).join("");
    const bars = rows
      .map((r, i) => {
        const o = r[4] || r[1],
          clr = r[1] >= o ? "#62dfbe" : "#ff868b",
          v = (r[2] / vol) * 42;
        return `<g stroke="${clr}"><path d="M${x(i)} ${y(r[5] || r[1])}V${y(r[6] || r[1])}"/><path stroke-width="${Math.max(0.9, step * 0.66)}" d="M${x(i)} ${y(o)}V${y(r[1]) + 0.35}"/><path stroke-width="${Math.max(1, step * 0.67)}" opacity=".47" d="M${x(i)} 291v-${v}"/></g>`;
      })
      .join("");
    const ma = (n, color) =>
      `<polyline fill="none" stroke="${color}" stroke-width="1.7" points="${rows
        .map((_, i) => {
          const a = avg(i, n);
          return a == null ? "" : x(i) + "," + y(a);
        })
        .join(" ")}" />`;
    return `<article class="panel"><div class="pad spread"><div><span class="quote">${fmt(t.close)}</span> ${esc(currency(focus))} · ${gain(t.day)}<small>${esc(t.date)} · ${s.source === "lake" ? "Archive locale · cours bruts" : "EODHD APIs · clôtures"}</small></div><div class="tabs">${[22, 63, 120, 252].map((n, i) => btn("range", ["1 M", "3 M", "6 M", "1 A"][i], n, range === n ? "active" : "")).join("")}</div></div>
 <div class="pad"><svg class="chart" id="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Cours quotidiens et volumes">
 <defs><clipPath id="frame"><rect x="6" y="0" width="750" height="245"/></clipPath></defs>
 ${grid}${bars}<g clip-path="url(#frame)">${ma(20, "#f1bf75")}${ma(50, "#84baff")}</g><text fill="#9aafc4" x="7" y="315" font-size="13">${esc(rows[0][0])}</text><text x="753" text-anchor="end" fill="#9aafc4" y="315" font-size="13">${esc(rows.at(-1)[0])}</text><line id="cross" y1="8" y2="291" stroke="#90a5bb" stroke-dasharray="4 4" opacity="0"/></svg>
 <small id="reading">Survolez une séance pour lire les cours et le volume.</small>
 <div class="metricrow toolbar">${metric("MM20", `<span class="warn">${fmt(t.sma20)}</span>`)}${metric("MM50", `<span class="muted">${fmt(t.sma50)}</span>`)}${metric("ATR 14", fmt(t.atr14))}${metric("Volume / 20 j", fmt(t.volume_ratio20) + "×")}</div>
 <div class="spread"><p>Fourchette des 20 séances précédentes · ${fmt(t.prior_low20)} à ${fmt(t.prior_high20)}</p><p>21 j · ${gain(t.month)}</p></div>
 ${t.price_gap ? '<p class="warn">Discontinuité possible. Vérifiez les opérations sur titre avant d’interpréter les indicateurs.</p>' : ""}</div></article>`;
  }
  function drawCursor() {
    const c = $("#chart");
    if (!c) return;
    const rows = state.stocks[focus].bars.slice(-range);
    c.onpointermove = (e) => {
      const box = c.getBoundingClientRect(),
        v = ((e.clientX - box.left) * 820) / box.width;
      const i = Math.max(0, Math.min(rows.length - 1, Math.floor(((v - 8) * rows.length) / 746))),
        r = rows[i];
      for (let a of ["x1", "x2"]) $("#cross").setAttribute(a, 8 + (746 * (i + 0.5)) / rows.length);
      $("#cross").setAttribute("opacity", "1");
      $("#reading").textContent =
        `${r[0]} · O ${fmt(r[4])}  H ${fmt(r[5])}  B ${fmt(r[6])}  C ${fmt(r[1])} · Volume ${fmt(r[2], 0)}`;
    };
    c.onpointerleave = () => $("#cross").setAttribute("opacity", "0");
  }
  function discussion() {
    const names = Object.keys(state.stocks).filter((t) => t !== focus && state.stocks[t].profile);
    return panel(
      "Interroger les chiffres",
      `<div class="pad stack">
 <label>Modèle local<select id="chooseModel">${models.length ? models.map((m) => opt(m, m, model)).join("") : opt("", "Ollama indisponible", "")}</select></label>
 ${names.length ? `<details><summary>Comparer avec ${compare.length ? esc(compare.join(", ")) : "deux autres sociétés"}</summary>${names.map((n) => `<label class="check"><input type="checkbox" class="peer" value="${esc(n)}" ${compare.includes(n) ? "checked" : ""}>${esc(n)}</label>`).join("")}</details>` : ""}
 <div class="conversation" id="thread">${thread
   .map(
     (
       t,
     ) => `<article><div class="question">${esc(t.question)}</div><div class="prompt">${esc(t.answer)}</div>${!t.cited.length ? '<small class="warn">Réponse sans renvoi explicite. Vérifiez les comptes.</small>' : ""}
 <details><summary>Sources chiffrées · ${t.evidence.length}</summary><pre>${esc(JSON.stringify(t.evidence, null, 2))}</pre></details></article>`,
   )
   .join("")}</div>
 ${!thread.length ? `<div>${["Quel scénario pourrait invalider cette tendance à cinq séances ?", "Les flux de trésorerie confirment-ils le résultat net ?", "Compare les marges et le risque de bilan. Signale les données absentes."].map((t) => btn("askIdea", t, t, "chip")).join("")}</div>` : ""}
 <label>Question<textarea id="question" maxlength="850" rows="3" placeholder="Qu’est-ce qui contredit mon hypothèse ?"></textarea></label>
 <div class="spread">${btn("resetChat", "Effacer", "", "link")}${btn("ask", sending ? "Analyse en cours…" : "Interroger Ollama ↗", "", "primary")}</div>
 <small>Seuls les indicateurs, ratios, trois périodes et deux échanges récents sont transmis au modèle local. Une réponse peut être erronée. Vérifiez les chiffres.</small>
 </div>`,
      `<span class="pill pos">Local</span>`,
    );
  }
  function company() {
    const s = state.stocks[focus];
    if (!s)
      return title("Analyse d’un titre", "Entrez par le briefing ou chargez des comptes.") + welcome();
    return (
      title(
        focus + (s.profile ? " · " + s.profile.name : ""),
        s.profile
          ? [s.profile.sector, s.profile.country, s.profile.quote].filter(Boolean).join(" · ")
          : "Cours quotidiens · " + currency(focus),
        `<select id="focus">${Object.keys(state.stocks)
          .map((t) => opt(t, t, focus))
          .join("")}</select>${watchButton(focus)}${btn("plan", "Créer un scénario", focus, "primary")}`,
      ) +
      `<div class="workspace"><div class="stack">${graph(s)}${finance(s.profile)}</div><div class="stack">${discussion()}</div></div>`
    );
  }
  function welcome() {
    return `<section class="empty panel"><span class="pill">EODHD APIs</span><h2>Commencez par une société</h2><p>La démonstration récupère les données publiques de l’exemple AAPL.US directement auprès d’EODHD. La clé de démonstration ne consomme aucun crédit personnel.</p><div class="actions">${btn("demo", "Charger l’exemple AAPL.US", "", "primary")}${btn("data", "Mes propres titres")}</div></section>`;
  }
  async function ask() {
    const q = $("#question").value.trim();
    if (!q || !model) throw Error("Saisissez une question et sélectionnez un modèle Ollama local.");
    if (sending) return;
    const refs = [focus, ...compare],
      profiles = refs.map(
        (t) =>
          state.stocks[t]?.profile || {
            symbol: t,
            name: "",
            sector: "",
            country: "",
            currency: currency(t),
            quote: currency(t),
            updated: "",
            snapshot: {},
            yearly: [],
            quarterly: [],
          },
      );
    const tapes = Object.fromEntries(
      refs.filter((t) => state.stocks[t]?.tape).map((t) => [t, state.stocks[t].tape]),
    );
    const target = thread,
      request = {
        model,
        question: q,
        frequency: period,
        profiles,
        tapes,
        confirmed: true,
        history: thread.slice(-2).map((t) => ({ question: t.question, answer: t.answer.slice(0, 1200) })),
      };
    sending = true;
    const trigger = $("[data-act=ask]");
    trigger.disabled = true;
    trigger.textContent = "Analyse en cours…";
    try {
      const result = await api("chat", request);
      if (target === thread) {
        thread.push({
          question: q,
          answer: result.text + (result.truncated ? "\nRéponse interrompue." : ""),
          cited: result.cited,
          evidence: result.evidence,
        });
        if (page === "company") render();
      }
    } finally {
      sending = false;
      const el = $("[data-act=ask]");
      if (el) {
        el.disabled = false;
        el.textContent = "Interroger Ollama ↗";
      }
    }
  }

  let discovery = [],
    importing = false,
    cancel = false;
  function dataForm(symbols = "", kind = "prices") {
    discovery = [];
    cancel = false;
    const list = symbols || state.watch.join(", ");
    popup(
      "Données EODHD APIs",
      `<div class="tabs">${["Liste", "ETF", "Secteur US"].map((l, i) => btn("source", l, i, i === 0 ? "active" : "")).join("")}</div>
 <div id="findArea" class="stack" hidden></div>
 <label>Symboles · 50 maximum<textarea id="codes" placeholder="AAPL.US, MSFT.US, SPY.US">${esc(list)}</textarea></label>
 <label>Je souhaite charger<select id="kind">${opt("prices", "Cours quotidiens · 1 unité par titre", kind)}${opt("accounts", "Comptes et valorisation · 10 unités par titre", kind)}${opt("both", "Cours et comptes · 11 unités par titre", kind)}</select></label>
 <label>Clé EODHD personnelle<input type="password" id="key" autocomplete="off" maxlength="160" placeholder="Pour cette fenêtre uniquement"></label>
 <div id="cost" class="help"></div><small>La clé et les symboles demandés sont envoyés à EODHD APIs après confirmation. Aucune actualisation payante automatique. Incluez SPY.US ou CAC.PA pour le screener.</small>
 <div id="progress" role="status"></div><div class="actions">${btn("load", "Vérifier et charger", "", "primary")}${btn("demo", "Exemple public AAPL.US")}<button id="stop" data-act="stop" hidden>Arrêter après ce titre</button></div>
 <p class="terms"><b>Publicité</b> · <a href="https://eodhd.com/pricing?via=slmar" target="_blank" rel="noopener noreferrer sponsored">Comparer les offres EODHD APIs ↗</a><br>Lien affilié. Je peux recevoir une commission sur un abonnement éligible.</p>`,
    );
    $("#codes").oninput = estimate;
    $("#kind").onchange = estimate;
    estimate();
  }
  function codes() {
    return [
      ...new Set(
        $("#codes")
          .value.toUpperCase()
          .split(/[\s,;]+/)
          .filter(Boolean)
          .map((s) => (s.includes(".") ? s : s + ".US")),
      ),
    ];
  }
  function estimate() {
    const n = codes().length,
      kind = $("#kind").value;
    $("#cost").textContent =
      `${n} titres · ${n * (kind === "both" ? 11 : kind === "accounts" ? 10 : 1)} unités estimées · Couverture selon votre abonnement`;
  }
  function source(i) {
    $$("[data-act=source]").forEach((el, j) => el.classList.toggle("active", i === j));
    $("#findArea").hidden = i === 0;
    $("#findArea").innerHTML = !i
      ? ""
      : `${i === 1 ? '<label>ETF<input id="target" value="SPY.US"></label>' : `<label>Secteur<select id="target">${["Technology", "Healthcare", "Financial Services", "Industrials", "Energy", "Utilities", "Consumer Cyclical", "Consumer Defensive", "Communication Services", "Basic Materials", "Real Estate"].map((k) => opt(k, k, "Technology")).join("")}</select></label>`}
 <div>${btn("discover", i === 1 ? "Trouver les composantes · 10 unités" : "Lister les sociétés · 5 unités", i === 1 ? "etf" : "sector")}</div><div id="choices"></div>`;
  }
  function keyValue() {
    const k = $("#key").value.trim();
    if (k.length < 3) throw Error("Indiquez votre clé EODHD.");
    return k;
  }
  const quote = (action, target, key) =>
    api("data", {
      action,
      target,
      key,
      units: action === "prices" ? 1 : action === "sector" ? 5 : 10,
      confirmed: true,
    });
  function loading(on) {
    busy = on;
    $$("dialog button,dialog input,dialog textarea,dialog select").forEach((el) => {
      if (el.id !== "stop") el.disabled = on;
    });
    if ($("#stop")) $("#stop").hidden = !on || !importing;
  }
  async function discover(action) {
    const k = keyValue(),
      v = $("#target").value.trim();
    if (!confirm(`Rechercher ${v} chez EODHD APIs pour environ ${action === "etf" ? 10 : 5} unités ?`))
      return;
    loading(true);
    try {
      discovery = await quote(action, v, k);
      $("#choices").innerHTML =
        `<small>Cochez les titres à ajouter à votre liste.</small>` +
        discovery
          .map(
            ([sym, name]) =>
              `<label class="check"><input type="checkbox" class="discovery" value="${esc(sym)}" ${codes().includes(sym) ? "checked" : ""}>${esc(sym)} · ${esc(name)}</label>`,
          )
          .join("");
    } finally {
      loading(false);
    }
  }
  async function loadData(demo = false) {
    if (!modal.open) dataForm("AAPL.US", "both");
    const names = demo ? ["AAPL.US"] : codes(),
      k = demo ? "demo" : keyValue(),
      kind = demo ? "both" : $("#kind").value;
    if (
      !names.length ||
      names.length > 50 ||
      names.some((n) => !/^[A-Z0-9][A-Z0-9_-]{0,23}\.[A-Z0-9]{1,8}$/.test(n))
    )
      throw Error("Vérifiez les symboles et la taille de la liste.");
    if (new Set([...Object.keys(state.stocks), ...names]).size > 120)
      throw Error("Limite locale de 120 titres. Retirez des titres du screener.");
    if (
      !confirm(
        demo
          ? "Charger depuis EODHD les comptes et les cours de démonstration AAPL.US avec le jeton public ?"
          : `${$("#cost").textContent}\n${names.join(", ")}\nLancer ces requêtes EODHD ?`,
      )
    )
      return;
    cancel = false;
    importing = true;
    loading(true);
    $("#key").value = "";
    const actions = kind === "both" ? ["prices", "accounts"] : [kind];
    let loaded = 0;
    let failure = "";
    try {
      for (const name of names) {
        if (cancel) break;
        $("#progress").textContent = `${loaded + 1} / ${names.length} · ${name}`;
        for (const op of actions) {
          const x = await quote(op, name, k);
          const prev = state.stocks[name] || {};
          if (op === "prices" && prev.bars?.at(-1)?.[0] > x.tape.date)
            throw Error("Des cours plus récents sont déjà disponibles.");
          state.stocks[name] = op === "prices" ? { ...prev, ...x, source: "api" } : { ...prev, profile: x };
        }
        loaded++;
      }
    } catch (e) {
      failure = e.message;
    } finally {
      importing = false;
      loading(false);
      $("#progress").textContent = "";
      $("#stop").hidden = true;
    }
    if (state.stocks[names[0]]) {
      focus = names[0];
      market = focus.endsWith(".PA") ? "PA" : "US";
      thread = [];
      compare = [];
      screenResult = null;
      screenDay = "";
      page = names.length === 1 ? "company" : "screen";
      await persist();
      if (page === "screen") await recalc();
      render();
    }
    if (failure) throw Error(`${loaded} titres complets. Import arrêté. ${failure}`);
    modal.close();
    say(`${loaded} titres chargés. Aucun renouvellement automatique.`);
  }
  const knobs = {
    longs: ["Longs", 0, 5],
    shorts: ["Shorts", 0, 5],
    days: ["Momentum · séances", 5, 126],
    horizon: ["Test · séances", 1, 60],
    price: ["Cours minimum", 0, 10000000],
    liquidity: ["Valeur médiane échangée", 0, 1e12],
    capital: ["Capital fictif", 1, 1e9],
    weight: ["Plafond par titre · %", 0.1, 10],
    sector: ["Titres par secteur", 1, 5],
    limit: ["Univers mensuel", 1, 50],
  };
  function strategy() {
    popup(
      "Stratégie de sélection",
      `<p>Le screener personnel utilise vos propres séries. Le briefing quotidien conserve ses critères cinq par cinq.</p><div class="formgrid">${Object.entries(
        knobs,
      )
        .map(
          ([k, [label, min, max]]) =>
            `<label>${label}<input type="number" min="${min}" max="${max}" step="${["price", "weight"].includes(k) ? "any" : "1"}" id="rule-${k}" required value="${state.rules[k]}"></label>`,
        )
        .join("")}</div>
 <p>Un zéro désactive un sens. Le classement mensuel utilise 126 séances antérieures. Le volume médian doit atteindre 50 000 titres sur 20 séances. Plafond de 15 % du capital par panier.</p>
 <div class="actions">${btn("saveRules", "Appliquer", "", "primary")}${btn("defaults", "Réinitialiser")}</div>`,
    );
  }
  function stocksFor(m) {
    return Object.entries(state.stocks)
      .filter(([t, s]) => t.endsWith("." + m) && s.bars?.length)
      .map(([symbol, s]) => ({ symbol, sector: s.profile?.sector || "", bars: s.bars }));
  }
  async function recalc() {
    const stocks = stocksFor(market);
    screenResult = null;
    if (!stocks.length) return;
    if (stocks.length > 51) throw Error("Limitez le screener à 51 séries par marché.");
    const journal = state.books.filter((b) => b.market === market);
    screenResult = await api("screen", {
      stocks,
      rules: state.rules,
      benchmark: market === "PA" ? "CAC.PA" : "SPY.US",
      at: screenDay,
      journal,
    });
  }
  function screen() {
    const r = screenResult;
    const names = Object.keys(state.stocks).filter((t) => t.endsWith("." + market));
    return (
      title(
        "Screener personnel",
        "Univers et règles indépendants du briefing quotidien.",
        `<select id="market">${opt("US", "États-Unis", market)}${opt("PA", "Paris", market)}</select>${btn("strategy", "Stratégie")}${btn("data", "Ajouter", "", "primary")}`,
      ) +
      `<div class="stack">` +
      (r
        ? `<section class="box spread">
 <div><h2>${r.members.length} membres · décision du ${r.cutoff || "ND"}</h2><p>${state.rules.days} séances de momentum · évolution sur ${state.rules.horizon} séances · ${fmt(r.micros / 1000, 1)} ms</p></div>
 <div class="actions"><input id="asof" type="date" aria-label="Clôture" value="${r.at}" min="${r.dates[0]}" max="${r.dates.at(-1)}">${btn("last", "Dernière")}</div></section>
 <div class="help">Indice sur cinq séances · ${gain(r.trend?.[1])} · Les prix, les classifications disponibles et l’historique importé délimitent ce test. Les événements et les conditions de vente à découvert restent à contrôler.</div>
 ${baskets(r, true)}`
        : welcome()) +
      (names.length
        ? panel(
            "Mon univers",
            table(
              ["Action", "Dernière séance", "5 j", "PER", "Sélection", ""],
              names.map((t) => {
                const s = state.stocks[t];
                return `<tr><td>${ticker(t)} ${watchButton(t)}</td><td>${esc(s.tape?.date || "ND")}</td><td>${gain(s.tape?.week)}</td><td>${fmt(s.profile?.snapshot?.PERatio)}</td><td>${esc(r?.reasons?.[t] || (r?.members.includes(t) ? "Membre" : s.tape ? "Référence" : "Cours absents"))}</td><td>${btn("remove", "Retirer", t, "link")}</td></tr>`;
              }),
            ),
            btn("reload", "Actualiser les cours", names.join(", "), "link"),
          )
        : "") +
      "</div>"
    );
  }
  function riskForm(t) {
    const s = state.stocks[t];
    popup(
      "Scénario · " + t,
      `<p>Montants en ${esc(currency(t))}. Dernière clôture ${fmt(s.tape?.close)}. Vous fixez les niveaux et les limites.</p>
 <div class="formgrid"><label>Sens<select id="side"><option value="long">Long</option><option value="short">Short</option></select></label>
 ${[
   ["entry", "Déclencheur"],
   ["stop", "Invalidation"],
   ["target", "Objectif"],
   ["budget", "Risque accepté"],
   ["ceiling", "Exposition maximale"],
 ]
   .map(([k, l]) => `<label>${l}<input id="${k}" type="number" min=".0001" step="any"></label>`)
   .join("")}</div>
 <label>Thèse et condition d’abandon<textarea maxlength="1200" id="note"></textarea></label>
 <div class="help" id="size">Taille en actions entières. Une ouverture en écart peut dépasser le risque calculé.</div>
 <div class="actions">${btn("size", "Calculer", t)}${btn("savePlan", "Inscrire au journal", t, "primary")}</div>`,
    );
    modal.oninput = () => {
      if ($("#size")) $("#size").textContent = "Recalculez après modification.";
    };
  }
  async function sizing(t, save) {
    const values = Object.fromEntries(
      ["entry", "stop", "target", "budget", "ceiling"].map((k) => [k, Number($("#" + k).value)]),
    );
    values.side = $("#side").value;
    const size = await api("plan", values);
    $("#size").textContent =
      `${size.shares} actions · exposition ${fmt(size.notional)} · risque théorique ${fmt(size.risk)} · gain potentiel ${fmt(size.gain)} · ${fmt(size.multiple)} R. Hors écart et frais.`;
    if (save) {
      state.plans.unshift({
        id: crypto.randomUUID(),
        date: new Date().toISOString().slice(0, 10),
        ticker: t,
        values,
        size,
        note: $("#note").value.trim(),
        status: "À suivre",
      });
      await persist();
      modal.close();
      page = "journal";
      render();
    }
  }
  function journal() {
    const books = state.books.filter((b) => b.market === market);
    return (
      title(
        "Journal de swing",
        keep
          ? "Enregistré dans ce profil de navigateur."
          : "Session en mémoire. Activez la conservation avant de quitter.",
        btn("settings", "Confidentialité"),
      ) +
      `<div class="stack">${
        state.plans.length
          ? state.plans
              .map((p) => {
                const v = p.values,
                  s = p.size,
                  t = state.stocks[p.ticker]?.tape;
                return panel(
                  p.ticker + " · " + v.side.toUpperCase(),
                  `<div class="pad stack"><p class="prompt">${esc(p.note || "Aucune note")}</p>
 <div class="metricrow">${metric("Entrée", fmt(v.entry))}${metric("Invalidation", fmt(v.stop))}${metric("Objectif", fmt(v.target))}${metric("Quantité", s.shares)}${metric("Risque", fmt(s.risk))}${metric("Objectif / risque", fmt(s.multiple) + " R")}</div>
 <div class="spread"><p>${p.date} · ${currency(p.ticker)} · Clôture ${fmt(t?.close)} du ${esc(t?.date || "ND")}</p>
 <div class="actions">${ticker(p.ticker)}${btn("planStatus", p.status === "À suivre" ? "Archiver" : "Rétablir", p.id)}</div></div></div>`,
                  `<span class="pill">${esc(p.status)}</span>`,
                );
              })
              .join("")
          : '<div class="box"><p>Ouvrez une action puis « Créer un scénario » pour noter votre déclencheur et votre invalidation.</p></div>'
      }
 ${panel(
   "Tests de paniers",
   books.length
     ? table(
         ["Date", "Sens", "Titres", "Échéance", "État", "Rendement", "Résultat brut"],
         books.map((b, i) => {
           const o = screenResult?.outcomes[i];
           return `<tr><td>${b.at}</td><td>${b.side}</td><td>${esc(b.picks.map((p) => p.symbol).join(", "))}</td><td>${b.horizon} j</td><td>${esc(o?.status || "Cours manquants")}</td><td>${gain(o?.performance)}</td><td>${fmt(o?.pnl)}</td></tr>`;
         }),
       )
     : `<p class="pad">Choisissez une date passée dans le screener, puis suivez une hypothèse sur papier.</p>`,
   `<select id="market">${opt("US", "États-Unis", market)}${opt("PA", "Paris", market)}</select>`,
 )}
 <p>Ces scénarios indépendants ne représentent pas un portefeuille exécuté. Prix bruts, hors frais et emprunt. Un écart peut dépasser le risque prévu. Le modèle ne voit pas ces notes.</p></div>`
    );
  }

  function render() {
    for (const n of $$("nav button")) n.classList.toggle("active", n.dataset.nav === page);
    main.innerHTML = { brief: dashboard, company, screen, journal }[page]();
    if (page === "company") {
      drawCursor();
      if ($("#thread")) $("#thread").scrollTop = $("#thread").scrollHeight;
    }
  }
  async function refresh(name = "") {
    const res = await api("brief", { name });
    brief = res;
    archive = name;
    if (page === "brief") render();
  }
  async function openStock(t) {
    if (!state.stocks[t]) {
      const s = await api("chart", { symbol: t });
      state.stocks[t] = s;
      await persist();
    } else if (state.stocks[t].source === "lake") {
      try {
        Object.assign(state.stocks[t], await api("chart", { symbol: t }));
      } catch {
        say("Cours locaux indisponibles. Dernière lecture conservée.");
      }
    }
    if (focus !== t) {
      thread = [];
      compare = [];
    }
    focus = t;
    page = "company";
    render();
  }
  async function act(a, v) {
    switch (a) {
      case "close":
        modal.close();
        return;
      case "brief":
        page = "brief";
        return refresh();
      case "company":
        page = "company";
        break;
      case "screen":
      case "journal":
        screenDay = "";
        await recalc();
        page = a;
        break;
      case "ticker":
        return openStock(v);
      case "watch":
        state.watch = state.watch.includes(v) ? state.watch.filter((t) => t !== v) : [...state.watch, v];
        await persist();
        break;
      case "area":
        area = v;
        break;
      case "refresh":
        return refresh();
      case "settings":
        return settings();
      case "models":
        await getModels();
        return settings();
      case "applySettings": {
        const next = $("#keep").checked;
        if (
          keep &&
          !next &&
          !confirm("Effacer la copie enregistrée dans ce navigateur ? La session actuelle reste ouverte.")
        )
          return;
        const clear = keep && !next;
        keep = next;
        model = $("#model").value;
        await persist(clear);
        modal.close();
        break;
      }
      case "data":
        return dataForm();
      case "source":
        return source(Number(v));
      case "demo":
        return loadData(true);
      case "load":
        return loadData();
      case "stop":
        cancel = true;
        return;
      case "discover":
        return discover(v);
      case "fundamentals":
        return dataForm(focus, "accounts");
      case "prices":
        return dataForm(focus, "prices");
      case "reload":
        return dataForm(v, "prices");
      case "freq":
        period = v;
        thread = [];
        break;
      case "range":
        range = Number(v);
        break;
      case "askIdea":
        $("#question").value = v;
        $("#question").focus();
        return;
      case "ask":
        return ask();
      case "resetChat":
        thread = [];
        break;
      case "plan":
        return riskForm(v);
      case "size":
      case "savePlan":
        return sizing(v, a === "savePlan");
      case "planStatus": {
        const item = state.plans.find((p) => p.id === v);
        item.status = item.status === "À suivre" ? "Archivé" : "À suivre";
        await persist();
        break;
      }
      case "strategy":
        return strategy();
      case "defaults": {
        const r = (await api("init")).rules;
        for (let k in r) $("#rule-" + k).value = r[k];
        return;
      }
      case "saveRules": {
        const next = {};
        for (const k in knobs) {
          const el = $("#rule-" + k);
          if (!el.reportValidity()) return;
          next[k] = Number(el.value);
        }
        if (next.longs + next.shorts === 0) throw Error("Activez au moins un sens.");
        state.rules = next;
        await recalc();
        await persist();
        modal.close();
        break;
      }
      case "last":
        screenDay = "";
        await recalc();
        break;
      case "follow": {
        const basket = screenResult.baskets.find((b) => b.side === v);
        if (!basket?.sized) throw Error("Sélection incomplète.");
        const at = screenResult.at,
          horizon = state.rules.horizon;
        if (
          state.books.some(
            (b) =>
              b.at === at &&
              b.market === market &&
              b.side === v &&
              JSON.stringify(state.rules) === JSON.stringify(b.rules),
          )
        )
          throw Error("Hypothèse déjà enregistrée.");
        if (
          !confirm(
            "Observer cette hypothèse sur papier malgré les contrôles en attente ? Aucun ordre ne sera transmis.",
          )
        )
          return;
        state.books.unshift({
          market,
          at,
          side: v,
          picks: basket.picks,
          flags: basket.flags,
          horizon,
          rules: state.rules,
        });
        screenDay = "";
        await recalc();
        await persist();
        page = "journal";
        break;
      }
      case "remove": {
        if (
          !confirm(
            `Retirer ${v} et ses cours de l’espace local ? Les notes restent au journal. Les tests utilisant ce titre ne pourront plus être calculés.`,
          )
        )
          return;
        delete state.stocks[v];
        if (v === focus) {
          focus = "";
          thread = [];
        }
        compare = compare.filter((t) => t !== v);
        await persist();
        await recalc();
        break;
      }
      default:
        return;
    }
    render();
  }
  async function safely(fn) {
    try {
      warn("");
      await fn();
    } catch (e) {
      warn(e.message || "Opération interrompue.");
    }
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-act]");
    if (!b || b.disabled || (busy && b.dataset.act !== "stop")) return;
    safely(() => act(b.dataset.act, b.dataset.id || ""));
  });
  document.addEventListener("change", (e) =>
    safely(async () => {
      const t = e.target;
      if (t.id === "archive") return refresh(t.value);
      if (t.id === "market") {
        market = t.value;
        screenDay = "";
        await recalc();
        render();
      }
      if (t.id === "focus") return openStock(t.value);
      if (t.id === "chooseModel") {
        model = t.value;
        thread = [];
        await persist();
        render();
      }
      if (t.id === "asof") {
        screenDay = t.value;
        await recalc();
        render();
      }
      if (t.classList.contains("discovery")) {
        const ids = new Set(codes());
        if (t.checked) ids.add(t.value);
        else ids.delete(t.value);
        $("#codes").value = [...ids].join(", ");
        estimate();
      }
      if (t.classList.contains("peer")) {
        const peers = $$(".peer:checked");
        if (peers.length > 2) {
          t.checked = false;
          throw Error("Trois titres au maximum.");
        }
        compare = peers.map((p) => p.value);
        thread = [];
        render();
      }
    }),
  );
  document.addEventListener("keydown", (e) => {
    if (e.target.id === "question" && (e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      safely(ask);
    }
  });
  let lastSlot = "";
  async function clock() {
    const parts = Object.fromEntries(
      new Intl.DateTimeFormat("sv-SE", {
        timeZone: "Europe/Paris",
        hourCycle: "h23",
        hour: "2-digit",
        minute: "2-digit",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        weekday: "short",
      })
        .formatToParts(new Date())
        .map((x) => [x.type, x.value]),
    );
    const ny = Number(parts.hour) >= 15 && !(Number(parts.hour) === 15 && Number(parts.minute) < 30);
    if (!lastSlot) area = ny ? "us" : "fr";
    const id = parts.year + parts.month + parts.day + parts.hour;
    if (
      ["09", "15"].includes(parts.hour) &&
      Number(parts.minute) >= 30 &&
      Number(parts.minute) < 35 &&
      id !== lastSlot
    ) {
      const active = ny ? "us" : "fr";
      const data = await api("brief", {});
      lastSlot = id;
      if (!data.report[active]?.open) return;
      if (page === "brief" && !archive && !modal.open) {
        area = active;
        brief = data;
        render();
      }
      say("Briefing disponible · " + (ny ? "États-Unis" : "France"));
    }
  }
  await safely(async () => {
    const defaults = await api("init");
    state.rules = defaults.rules;
    await storage();
    focus = Object.keys(state.stocks)[0] || "";
    await clock();
    lastSlot = lastSlot || "loaded";
    await refresh();
    getModels().catch(() => {});
    setInterval(() => clock().catch(() => {}), 30000);
  });
})();
