"use strict";
window.cwfLive = (() => {
  let request,
    popup,
    connected = false,
    practice = true,
    current = null;
  const demo = /^(AAPL|MSFT|AMZN|TSLA|INTC|MCD|VTI|SWPPX)\.US$/;
  const time = new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
  const qty = (n) => n.toLocaleString("en-US");
  const price = (n) =>
    n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: n < 1 ? 5 : 4 });
  const messages = {
    connecting: "Connecting to EODHD…",
    waiting: "Connected · Waiting for a trade. The venue may be closed or this symbol may have no coverage.",
    reconnecting: "Reconnecting · Volume and VWAP will restart",
    denied: "EODHD denied live access. Check your key and stream entitlement.",
    unsupported: "This symbol is unavailable on the selected feed.",
    limit: "EODHD’s live connection or symbol limit was reached.",
    unavailable: "The live service is unavailable.",
    disconnected: "Stream ended. Select Live to reconnect.",
  };
  function init(config) {
    ({ request, popup, connected, practice } = config);
  }
  function button(symbol) {
    return !practice && /\.(US|PA)$/.test(symbol)
      ? '<button type="button" class="live-trigger" aria-pressed="false" title="EODHD · Live trades for this symbol">Live</button>'
      : "";
  }
  function bind(node, series, symbol) {
    const host = node.closest(".price-panel,.view-block");
    const start = host.querySelector(".live-trigger");
    if (!start) return () => {};
    const venue = symbol.endsWith(".PA") ? "Cboe Europe" : "Cboe EDGX";
    const strip = document.createElement("div");
    strip.className = "live-strip";
    strip.hidden = true;
    node.before(strip);
    let handle = null,
      quote = null,
      timeoutId;
    function erase() {
      if (quote) series.removePriceLine(quote);
      quote = null;
    }
    function stop() {
      if (current === stop) current = null;
      handle?.abort();
      handle = null;
      clearTimeout(timeoutId);
      start.textContent = "Live";
      start.setAttribute("aria-pressed", "false");
      strip.hidden = true;
      erase();
    }
    function show(s, error = false) {
      strip.hidden = false;
      strip.classList.toggle("quiet", error);
      strip.textContent = s;
    }
    function trade(d) {
      const late = Date.now() - d.t > 60000 || d.session === "closed";
      const label = late ? "Last trade" : d.session === "extended" ? "Extended" : "Live";
      const field = (s, strong = false) => {
        const el = document.createElement(strong ? "b" : "span");
        el.textContent = s;
        return el;
      };
      strip.hidden = false;
      strip.classList.toggle("quiet", late);
      strip.replaceChildren(
        field(label + " " + price(d.price), true),
        field(qty(d.size) + " shares · " + time.format(d.t)),
        field("Vol " + qty(d.volume)),
        field("VWAP " + price(d.vwap), true),
        field("since " + time.format(d.start) + " · " + venue),
      );
      strip.title =
        "Local time. Trade size, volume and trade-weighted VWAP from this connection only. A reconnect or new trading date resets totals.";
      if (late) {
        erase();
        return;
      }
      if (quote) quote.applyOptions({ price: d.price });
      else
        quote = series.createPriceLine({
          price: d.price,
          title: "Live",
          color: "#55d9f9",
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          axisLabelColor: "#12475b",
          axisLabelTextColor: "#b5efff",
        });
    }
    async function run(useDemo) {
      current?.();
      current = stop;
      handle = new AbortController();
      const session = handle;
      start.textContent = "Stop live";
      start.setAttribute("aria-pressed", "true");
      show(messages.connecting);
      let end = messages.disconnected;
      try {
        const res = await request("live", { symbol, confirmed: true, demo: useDemo }, session.signal);
        if (!res.ok) {
          end = (await res.json()).error || messages.unavailable;
          return;
        }
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let pending = "";
        while (!session.signal.aborted) {
          const { value, done } = await reader.read();
          if (done || session !== handle) break;
          pending += decoder.decode(value, { stream: true });
          const lines = pending.split("\n");
          pending = lines.pop();
          for (const row of lines) {
            if (!row) continue;
            const d = JSON.parse(row);
            clearTimeout(timeoutId);
            if (d.state === "trade") trade(d);
            else {
              erase();
              end = messages[d.state] || messages.unavailable;
              show(end);
            }
            timeoutId = setTimeout(() => {
              if (handle === session) {
                stop();
                show("No live updates. Select Live to reconnect.", true);
              }
            }, 18000);
          }
        }
      } catch {
        end = messages.disconnected;
      } finally {
        if (handle === session) {
          stop();
          show(end, true);
        }
      }
    }
    start.onclick = () => {
      if (handle) {
        stop();
        return;
      }
      const canDemo = demo.test(symbol);
      popup(
        "Live trades · " + symbol,
        `<p>Stream one symbol from EODHD via ${venue}. This feed covers only this venue’s executions. Volume and VWAP begin with the first received trade and reset on reconnect.</p>
      <p>Prices update separately from your saved candles. The scanner, levels and alerts still use completed bars. Leaving the chart stops the stream.</p>
      <small>${connected ? "Uses your local EODHD key and one streaming slot. A live subscription and symbol coverage are required." : "A local EODHD key with live access is needed for subscriber streams."}</small>
      <div class="line">${connected ? '<button class="primary" data-start-live>Start live</button>' : ""}${canDemo ? "<button data-start-demo>Free demo stream</button>" : ""}</div>`,
      );
      for (const b of document.querySelectorAll("[data-start-live],[data-start-demo]")) {
        b.onclick = () => {
          b.closest("dialog").close();
          if (node.isConnected) void run(b.hasAttribute("data-start-demo"));
        };
      }
    };
    window.addEventListener("pagehide", stop);
    return () => {
      stop();
      window.removeEventListener("pagehide", stop);
      strip.remove();
    };
  }
  return { init, button, bind };
})();
