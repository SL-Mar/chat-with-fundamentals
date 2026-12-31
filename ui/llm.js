"use strict";

// The offline design review supplies an in-memory reader. Only the desktop uses the CWF API.
window.cwfLlmStatus = ({ button, read, preview }) => {
  const states = {
    checking: ["Checking", "Checking the local model on this computer."],
    standby: ["Standby", "Installed locally. The first request will load the model into memory."],
    loaded: ["Loaded", "The selected model is in memory. This check does not test its answers."],
    busy: ["Busy", "CWF is using the local generation queue. New requests may have to wait."],
    offline: ["Offline", "Ollama did not respond. Check that the local service is running, then try again."],
    missing: ["No model", "Refresh models in Settings and select an installed local model."],
    unverified: ["Unverified", "CWF could not confirm the local model files. Check the selection in Settings."],
    off: ["Off", "Local generation is disabled for this session. Rules and saved data remain available."],
    unknown: ["Unknown", "The status check was incomplete. Try again before relying on this reading."],
  };
  const panel = document.createElement("dialog");
  panel.id = "llmPanel";
  panel.setAttribute("aria-labelledby", "llmTitle");
  panel.innerHTML = `
    <div class="llmRow llmTitle">
      <h2 id="llmTitle">Local LLM</h2>
      <button type="button" class="llmClose" aria-label="Close local LLM status">×</button>
    </div>
    <div class="llmBody">
      <div class="llmRow">
        <b class="llmModel"></b>
        <strong class="llmState" role="status"></strong>
      </div>
      <p class="llmReason"></p>
      <dl>
        <div class="llmRow"><dt>Local service</dt><dd>Ollama · 127.0.0.1</dd></div>
        <div class="llmRow"><dt>Model in memory</dt><dd class="llmMemory"></dd></div>
        <div class="llmRow"><dt>CWF queue</dt><dd class="llmQueue"></dd></div>
      </dl>
      <div class="llmRow">
        <small class="llmTime"></small>
        <button type="button" class="llmCheck">Check again</button>
      </div>
    </div>`;
  const find = (selector) => panel.querySelector(selector);
  const retry = find(".llmCheck");
  button.hidden = false;
  button.setAttribute("aria-haspopup", "dialog");
  button.innerHTML = '<i aria-hidden="true"></i><span><span class="llmLocal">Local </span>LLM</span><b></b>';
  let sequence = 0, timer;
  function paint({ state, model, queued, time }) {
    if (!Object.hasOwn(states, state)) state = "unknown";
    const memory = state === "loaded" ? "Yes" : state === "standby" ? "No" : "Unchecked";
    const key = queued > 0 && memory !== "Unchecked" ? "busy" : state;
    const [label, description] = states[key];
    button.dataset.state = panel.dataset.state = key;
    button.querySelector("b").textContent = label;
    button.title = [preview && "Preview", "Local LLM", label, model, time].filter(Boolean).join(" · ");
    button.setAttribute("aria-label", button.title);
    find(".llmState").textContent = label;
    find(".llmModel").textContent = model || "Local model";
    find(".llmReason").textContent = description;
    find(".llmMemory").textContent = memory;
    find(".llmQueue").textContent = !Number.isInteger(queued)
      ? "Unknown" : queued === 0 ? "Idle" : "1 active · " + (queued - 1) + " waiting";
    find(".llmTime").textContent = time ? "Checked " + time : "Checking…";
  }
  function schedule() {
    clearTimeout(timer);
    if (!preview && !document.hidden) timer = setTimeout(refresh, panel.open ? 5000 : 30000);
  }
  async function refresh() {
    clearTimeout(timer);
    const id = ++sequence;
    retry.disabled = true;
    retry.textContent = "Checking…";
    panel.setAttribute("aria-busy", "true");
    let result;
    try {
      result = await read();
    } catch {
      result = { state: "unknown" };
    }
    if (sequence !== id) return;
    paint({ time: new Date().toLocaleTimeString([], { hour12: false }), ...result });
    retry.disabled = false;
    retry.textContent = "Check again";
    panel.setAttribute("aria-busy", "false");
    schedule();
  }
  button.addEventListener("click", () => {
    document.body.append(panel);
    panel.showModal();
    refresh();
  });
  find(".llmClose").addEventListener("click", () => panel.close());
  panel.addEventListener("close", () => {
    if (!panel.open) panel.remove();
    schedule();
  });
  retry.addEventListener("click", refresh);
  if (preview) preview(find(".llmBody"), refresh);
  else document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(timer);
    else refresh();
  });
  paint({ state: "checking" });
  refresh();
  return refresh;
};
