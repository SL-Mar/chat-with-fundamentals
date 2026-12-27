"use strict";
const deskTitles = { fr: "France", us: "United States", shipping: "Shipping" };
let decisions = {};

function putActions(states) {
  if (states) decisions = states;
  for (const node of scope.querySelectorAll(".hypothesis[data-ref]")) {
    const label = node.querySelector(".claim small");
    const action = decisions[node.dataset.ref]?.decision;
    if (label && label.dataset.stamp)
      label.textContent =
        label.dataset.stamp +
        (action === "follow" ? " · Following" : action === "discard" ? " · Discarded" : "");
  }
  for (const b of scope.querySelectorAll("[data-action][data-ref]")) {
    const d = decisions[b.dataset.ref] || {};
    const active = b.dataset.action === d.decision;
    b.setAttribute("aria-pressed", String(active));
    b.textContent =
      b.dataset.action === "follow"
        ? active
          ? "Following"
          : "Follow"
        : active
          ? "Discarded"
          : "Discard";
  }
}
function decisionsBar(parent, x, go = true) {
  const row = el("div", "decisions");
  for (const action of ["follow", "discard"]) {
    const button = btn(
      action,
      async () => {
        if (pending) return;
        const d = decisions[x.ref] || {};
        const value = d.decision === action ? "" : action;
        button.disabled = true;
        try {
          await post("/api/dialog", { op: "decision", ref: x.ref, value });
          decisions[x.ref] = { ...d, decision: value };
          putActions();
        } catch (e) {
          row.append(el("small", "warn", e.message));
        } finally {
          button.disabled = false;
        }
      },
      "chip",
    );
    button.dataset.ref = x.ref;
    button.dataset.action = action;
    row.append(button);
  }
  row.setAttribute("aria-label", "Your decision");
  parent.append(row);
  return row;
}
function renderInsight(parent, x) {
  if (x.state && !decisions[x.ref]) decisions[x.ref] = x.state;
  const card = block(parent, "", "", "desk-insight");
  const heading = el("div", "dialogtop");
  heading.append(
    btn(x.title + " ↗", () => openArea(x.area), "inline"),
    el("small", "muted", (x.sample ? "Invented · " : "Through ") + x.asof),
  );
  card.append(heading);
  if (x.warning) card.append(el("p", "warn", x.warning));
  for (const [label, value] of [
    ["Hypothesis", x.headline],
    ["Market", x.view],
    ["Strategy", x.strategy],
    [x.side === "short" ? "Upside risk" : "Bear risk", x.catalysts],
    ["Broker", x.broker],
    ["Decision", [x.status, x.action].filter(Boolean).join(" · ")],
    ["Test", x.protocol],
  ]) {
    if (!value) continue;
    const p = el("div", "brief-line");
    p.append(el("strong", "", label), el("span", "", value));
    card.append(p);
  }
  decisionsBar(card, x, false);
  const proof = el("details", "method");
  proof.append(el("summary", "", "Evidence and quality"));
  ratingPanel(proof, x);
  card.append(proof);
  putActions();
}
function ratingPanel(proof, x) {
  if (x.capital) proof.append(el("p", "muted", "Paper budget · " + x.capital));
  for (const item of x.evidence) proof.append(el("p", "", item));
  if (x.published && x.picks.length)
    proof.append(
      el(
        "small",
        "muted",
        "Quoted " +
          x.published.slice(0, 16).replace("T", " ") +
          " UTC · raw price changes at subsequent available closes, excluding costs and corporate actions.",
      ),
    );
  for (const q of x.picks) {
    const line = el("div", "chips");
    line.append(
      el(
        "b",
        "",
        q.symbol +
          " · " +
          fmt(q.price) +
          (valid(q.weight) ? " · " + fmt(q.weight) + "% target" : ""),
      ),
    );
    if (q.liquidity)
      line.append(
        el(
          "small",
          "muted",
          "20d average " +
            fmt(q.liquidity.adv, 0) +
            " shares · " +
            fmt(q.liquidity.turnover, 0) +
            " median traded · " +
            q.paperShares +
            " shares paper cap" +
            (q.quote ? " · " + fmt(q.quote.bid) + " / " + fmt(q.quote.ask) : ""),
        ),
      );
    if (q.outcomes)
      line.append(
        el(
          "small",
          "muted",
          q.outcomes
            .map(
              (m, i) =>
                "Close " +
                [1, 3, 5][i] +
                " " +
                (m ? pct(m.change, 2) + " (" + m.day + ")" : "pending"),
            )
            .join(" · "),
        ),
      );
    if (!x.sample)
      line.append(
        btn("Chart", () => ask(q.symbol + " chart"), "chip"),
        btn(
          "Research",
          () => draftQuestion("Research " + q.symbol + " for five days", true),
          "chip",
        ),
      );
    proof.append(line);
  }
  const old = decisions[x.ref] || {};
  const field = el("textarea");
  field.placeholder = "What made this useful or unreliable?";
  field.rows = 2;
  field.maxLength = 800;
  field.value = old.note || "";
  field.setAttribute("aria-label", "Assessment of " + x.title);
  const group = el("div", "chips ratings"),
    status = el("small", "muted", old.rating ? "Rated " + old.rating : "");
  for (const value of ["Useful", "Routine", "Unsupported"]) {
    const choose = btn(
      value,
      async () => {
        if (pending) return;
        try {
          await post("/api/dialog", { op: "rating", ref: x.ref, value, note: field.value });
          decisions[x.ref] = { ...(decisions[x.ref] || {}), rating: value, note: field.value };
          for (const b of group.children) b.setAttribute("aria-pressed", String(b === choose));
          status.textContent = "Saved privately · " + value;
        } catch (e) {
          status.textContent = e.message;
        }
      },
      "chip",
    );
    choose.setAttribute("aria-pressed", String(old.rating === value));
    group.append(choose);
  }
  proof.append(field, group, status);
}
function deleteButton(turn, item = null) {
  const b = btn(
    "",
    async () => {
      if (pending) return;
      if (
        item &&
        !window.confirm(
          "Delete this question and its artifact? Costs, ratings and your trade journal stay intact.",
        )
      )
        return;
      setBusy(true);
      try {
        if (item) {
          const r = await post("/api/dialog", { op: "delete_answer", id: item.id, at: item.at });
          update(r.status);
        }
        const nodes = item ? feed.querySelectorAll('[data-answer="' + item.id + '"]') : [turn];
        for (const row of nodes) {
          for (const [card, dispose] of views)
            if (row.contains(card)) {
              dispose();
              views.delete(card);
            }
          row.remove();
        }
        if (!feed.querySelector(".turn")) {
          const row = expanded;
          releaseAnswer();
          row?.node.remove();
          if (item)
            for (const r of panel.querySelectorAll('[data-id="' + item.id + '"]')) r.remove();
        }
      } catch (e) {
        errorNotice(e);
      } finally {
        setBusy(false);
      }
    },
    "trash-action",
  );
  b.title = item ? "Delete answer" : "Dismiss response";
  b.setAttribute("aria-label", b.title);
  b.append(el("i", "fa-trash"));
  if (item) turn.dataset.answer = String(item.id);
  turn.prepend(b);
}
// The desk and its artifacts share the main document in stack.js.
