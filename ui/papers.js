"use strict";
// Open from Chat with "Research: momentum". Only the extract button calls Ollama.
window.cwfPapers = ({ api, esc, popup, safely, info, $ }) => {
  const request = (action, values) => api("papers", { action, ...values });
  async function search(topic, notice = "") {
    const rows = await request("search", { topic });
    const model = info().model;
    popup(
      "Research notes",
      `<form id="paper-search" class="spread"><input aria-label="Research topic" maxlength="160" required value="${esc(topic)}"><button>Search</button></form>
    <small>Local BM25 search · Five source summaries and your own excerpts. ${model ? "Extract uses local " + esc(model) + "." : "Choose a local Ollama model in Settings for extraction."}</small>
    ${notice ? `<small class="pos">${esc(notice)}</small>` : ""}
    <details id="paper-add"><summary>Add an excerpt</summary>
     <form class="stack"><label>Title or reference<input required maxlength="120" name="title"></label><label>Passage<textarea required name="passage" minlength="40" maxlength="4000" rows="5"></textarea></label>
     <small>Only save text you have permission to use. Stored in your local workspace.</small><button>Save excerpt</button></form></details>
    <div class="paper-list">${
      rows.length
        ? rows
            .map(
              (r) => `<article data-paper="${r.id}"><b>${esc(r.title)}</b>
    <p>${esc(r.passage)}</p><div class="spread">${r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">Original source ↗</a>` : '<button class="link" data-remove>Remove excerpt</button>'}
    ${model ? '<button class="ghost" data-extract>Extract hypothesis</button>' : ""}</div><section></section></article>`,
            )
            .join("")
        : "<p>No passages matched. Try a shorter topic or add an excerpt.</p>"
    }</div>`,
    );
    $("#paper-search").onsubmit = (e) => {
      e.preventDefault();
      safely(() => search(e.currentTarget.querySelector("input").value));
    };
    $("#paper-add form").onsubmit = (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(e.currentTarget));
      safely(async () => {
        await request("save", f);
        await search(topic, "Excerpt saved. Search by a word in the passage to find it again.");
      });
    };
    for (const node of document.querySelectorAll("[data-paper]")) {
      const id = Number(node.dataset.paper),
        remove = node.querySelector("[data-remove]"),
        extract = node.querySelector("[data-extract]");
      if (remove)
        remove.onclick = () =>
          safely(async () => {
            await request("remove", { id });
            await search(topic, "Excerpt removed.");
          });
      if (extract)
        extract.onclick = () =>
          safely(async () => {
            extract.disabled = true;
            const out = node.querySelector("section");
            out.textContent = "Reading the selected passage…";
            try {
              const r = await request("extract", { id, model });
              if (!node.isConnected) return;
              out.innerHTML = `<blockquote>“${esc(r.quote)}”</blockquote><b>Hypothesis · Unverified</b><p>${esc(r.hypothesis)}</p><b>How to test</b><p>${esc(r.test)}</p><b>Failure risk</b><p>${esc(r.risk)}</p><small>Check the source before building a rule. No screen was saved or run.</small>`;
            } catch (e) {
              out.textContent = e.message;
            } finally {
              extract.disabled = false;
            }
          });
    }
  }
  return async (q) => {
    const m = q.match(
      /^(?:research\s*:|(?:search |find )?(?:research )?(?:papers|articles) (?:about|on))\s*(.{2,160})$/i,
    );
    if (!m) return false;
    await search(m[1].trim());
    return true;
  };
};
