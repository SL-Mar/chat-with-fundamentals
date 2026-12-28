"use strict";
// This dialog owns the password fields. Saved values are never read back.
window.cwfSetup = ({ $, btn, popup, modal, affiliate, api, say, render, update }) => {
  let providers = { canConfigure: false, coders: [] };
  const named = { eodhd: "EODHD", openrouter: "OpenRouter" };
  function sync(state) {
    providers = state;
    update(!!state.eodhd);
  }
  function section(id, heading, subtitle, link) {
    const saved = providers[id];
    const label = named[id];
    return `<section class="provider" data-provider="${id}">
      <div class="spread"><b>${heading}</b><small class="${saved ? "pos" : ""}">${saved ? "Key found" : "Optional"}</small></div>
      <p>${subtitle}</p>
      <div class="key-field" ${saved ? "hidden" : ""}>
       <input aria-label="${label} API key" placeholder="${label} API key" type="password" maxlength="160" autocomplete="off" spellcheck="false" autocapitalize="off">
       ${btn("keySave", saved ? "Replace key" : "Save key", id, "primary")}
      </div>
      ${saved ? `<div class="line">${btn("keyEdit", "Replace", id, "link")}${btn("keyForget", "Forget key", id, "link")}</div>` : link}
     </section>`;
  }
  function open(focus = "") {
    if (!providers.canConfigure) return;
    const showCoder = providers.coders.length > 0;
    popup(
      "Set up CWF",
      `<div class="provider-list">
      ${section("eodhd", "Market data · EODHD", "Prices, accounts, news and market questions. Save your key, then open a chart or preview an update in Universes.", affiliate())}
      ${showCoder ? section("openrouter", "AI tools · OpenRouter", "Build Views or plan market lookups. Review each paid request before sending it. Saved Views run locally.", '<a href="https://openrouter.ai/settings/keys" rel="noopener noreferrer" target="_blank">Get an OpenRouter key ↗</a>') : ""}
      <small>Keys are stored in private, unencrypted files on this computer. Saving checks the format locally. Access is checked on your first request.</small>
      <div class="actions">${btn("close", "Back to workspace", "", providers.eodhd ? "" : "primary")}
        ${providers.eodhd ? btn("firstTicker", "Open a daily chart", "", "primary") : btn("openPreview", "Try the offline demo", "", "link")}
      </div>
    </div>`,
    );
    if (focus && !providers[focus]) $(`[data-provider="${focus}"] input`)?.focus();
  }
  async function change(id, forget = false) {
    const row = $(`[data-provider="${id}"]`);
    if (!row || !providers.canConfigure) return;
    const field = row.querySelector("input");
    const action = forget ? "forget" : providers[id] ? "replace" : "save";
    if (!forget && !field.value.trim()) {
      field.focus();
      throw Error("Paste your personal " + named[id] + " key.");
    }
    if (
      action !== "save" &&
      !confirm(
        (forget ? "Remove" : "Replace") +
          " the saved " +
          named[id] +
          " key file on this computer? Other CWF windows using this file will be affected.",
      )
    )
      return;
    const key = forget ? "" : field.value.trim();
    field.value = "";
    row.querySelectorAll("button").forEach((el) => (el.disabled = true));
    try {
      const state = await api("credentials", { action, provider: id, key, confirmed: true });
      sync(state);
      if (row.isConnected && modal.open) {
        // Keep the other password input in the dialog while it has unsaved text.
        const other = $(".provider-list .provider:not([data-provider=" + id + "])");
        const draft = other?.querySelector("input").value ? other : null;
        open();
        if (draft) $(`[data-provider="${draft.dataset.provider}"]`)?.replaceWith(draft);
      }
      render();
      say(named[id] + (forget ? " key removed" : " key saved locally"));
    } finally {
      row.querySelectorAll("button").forEach((el) => (el.disabled = false));
    }
  }
  return { sync, open, change, state: () => providers };
};
