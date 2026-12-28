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
    n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: n < 1 ? 6 : 5 });
  const elapsed = (ms) => {
    const s = Math.max(0, Math.floor(ms / 1000));
    if (s < 60) return s + "s";
    if (s < 3600) return Math.floor(s / 60) + "m " + String(s % 60).padStart(2, "0") + "s";
    if (s < 86400) return Math.floor(s / 3600) + "h " + (Math.floor(s / 60) % 60) + "m";
    return Math.floor(s / 86400) + "d " + (Math.floor(s / 3600) % 24) + "h";
  };
  const messages = {
    connecting: "Connecting to EODHD…",
    reconnecting: "Reconnecting · Volume and VWAP will restart",
    denied: "EODHD denied live access. Check your key and stream entitlement.",
    unsupported: "This symbol is unavailable on the selected feed.",
    limit: "EODHD’s live connection or symbol limit was reached.",
    unavailable: "The live service is unavailable.",
    disconnected: "Stream ended. Select Live to reconnect.",
    moved: "Live moved to another CWF window. This chart is back on saved prices.",
  };
  function init(config) {
    ({ request, popup, connected, practice } = config);
  }
  function button(symbol) {
    return !practice && /\.(US|PA)$/.test(symbol)
      ? '<button type="button" class="live-trigger" aria-pressed="false" title="EODHD · Live trades or bid/ask midpoint for this symbol">Live</button>'
      : "";
  }
  // The pending candle lives only on the chart. The saved rows remain
  // the source for studies, rankings, alert checks and the trading journal.
  function preview(node, series, options) {
    const { rows, interval, complete, volume, onBar, through } = options;
    const saved = rows.at(-1);
    const head = node.closest(".price-panel")?.querySelector(".price-head");
    const quote = head?.querySelector(".quote");
    const move = head?.querySelector("[data-close-move]");
    const original = quote
      ? { price: quote.textContent, change: move.textContent, tone: move.className }
      : null;
    let history = null,
      labels,
      last = null;
    // A single execution has zero range. Outline its exact price rather
    // than inventing a wick or using the previous close as an open.
    const marker = {
      draw(target) {
        if (!last || last.high !== last.low) return;
        const x = options.chart.timeScale().timeToCoordinate(last.time);
        const y = series.priceToCoordinate(last.close);
        if (x == null || y == null) return;
        target.useMediaCoordinateSpace(({ context: ctx }) => {
          ctx.save();
          ctx.beginPath();
          ctx.arc(x, y, 5, 0, Math.PI * 2);
          ctx.fillStyle = "#11374ada";
          ctx.fill();
          ctx.strokeStyle = "#81e8ff";
          ctx.lineWidth = 1.5;
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(x, y, 1.8, 0, Math.PI * 2);
          ctx.fillStyle = "#81e8ff";
          ctx.fill();
          ctx.restore();
        });
      },
    };
    const panes = [{ zOrder: () => "top", renderer: () => marker }];
    const primitive = { paneViews: () => panes };

    const group = (date) => {
      if (interval === "1M") return date.slice(0, 7);
      if (interval !== "1W") return date;
      const d = new Date(date + "T00:00:00Z");
      d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
      return d.toISOString().slice(0, 10);
    };
    function update(b) {
      if (!b || typeof b.time !== typeof saved[0] || b.time < saved[0]) return false;
      if (typeof b.time === "string" && through && b.time < through) return false;
      const bar = { ...b };
      if ((interval === "1W" || interval === "1M") && group(b.time) === group(saved[0])) {
        bar.time = saved[0];
        // Add only non-overlapping completed days from this week/month.
        if (through && through < b.time) {
          bar.open = saved[4] ?? saved[1];
          bar.high = Math.max(saved[5] ?? saved[1], b.high);
          bar.low = Math.min(saved[6] ?? saved[1], b.low);
          bar.volume += saved[2] ?? 0;
        }
      }
      if (last && bar.time < last.time) return false;
      if (
        last &&
        last.time === bar.time &&
        last.trades === bar.trades &&
        last.volume === bar.volume &&
        last.close === bar.close
      )
        return true;
      const starting = !history;
      if (starting) {
        history = series.data();
        series.attachPrimitive(primitive);
        const { lastValueVisible, priceLineVisible } = series.options();
        labels = { lastValueVisible, priceLineVisible };
        series.applyOptions({ lastValueVisible: false, priceLineVisible: false });
      }
      last = bar;
      const { time, open, high, low, close } = bar;
      const color = close >= open ? "#52e1fa" : "#ff8b99";
      series.update(
        complete
          ? { time, open, high, low, close, color, wickColor: color, borderColor: color }
          : { time, value: close },
      );
      volume.live(bar);
      // First trade should also be visible if the chart was panned into
      // history. Later updates respect the user's zoom and pan.
      if (starting) {
        const scale = options.chart.timeScale();
        const range = scale.getVisibleLogicalRange();
        const latest = series.data().length - 1;
        if (range && (range.to < latest + 1 || range.from > latest)) {
          const size = range.to - range.from;
          const margin = Math.max(2, size * 0.1);
          scale.setVisibleLogicalRange({ from: latest + margin - size, to: latest + margin });
        }
      }
      if (quote) {
        const reference = rows[rows.length - (time === saved[0] ? 2 : 1)]?.[1];
        const delta = 100 * (close / reference - 1);
        quote.textContent = price(close);
        quote.classList.add("stream-price");
        move.textContent = Number.isFinite(delta) ? (delta > 0 ? "+" : "") + delta.toFixed(2) + " %" : "";
        move.className = delta > 0 ? "pos" : delta < 0 ? "neg" : "muted";
        move.title = "Change from the previous saved close";
      }
      onBar(bar);
      return true;
    }
    function clear() {
      if (!history) return;
      last = null;
      series.detachPrimitive(primitive);
      series.setData(history);
      series.applyOptions(labels);
      history = null;
      volume.live(null);
      if (quote) {
        quote.textContent = original.price;
        quote.classList.remove("stream-price");
        move.textContent = original.change;
        move.className = original.tone;
        move.removeAttribute("title");
      }
      onBar(null);
    }
    return { update, clear };
  }
  function bind(node, series, symbol, options) {
    const host = node.closest(".price-panel,.view-block");
    const start = host.querySelector(".live-trigger");
    if (!start) return () => {};
    const pendingBar = preview(node, series, options);
    const interval = options.interval;
    const venue = symbol.endsWith(".PA") ? "Cboe Europe" : "Cboe EDGX";
    const strip = document.createElement("div");
    strip.className = "live-strip";
    strip.hidden = true;
    node.before(strip);
    let handle = null,
      minutes = null,
      quote = null,
      timeoutId,
      ageTimer;
    function erase() {
      if (quote) series.removePriceLine(quote);
      quote = null;
    }
    function stop() {
      if (current === stop) current = null;
      handle?.abort();
      handle = null;
      clearInterval(ageTimer);
      clearTimeout(timeoutId);
      start.textContent = "Live";
      start.setAttribute("aria-pressed", "false");
      strip.hidden = true;
      minutes?.remove();
      minutes = null;
      erase();
      pendingBar.clear();
    }
    function show(s, error = false) {
      strip.hidden = false;
      strip.classList.toggle("quiet", error);
      strip.textContent = s;
      strip.removeAttribute("title");
    }
    const field = (s, strong = false) => {
      const el = document.createElement(strong ? "b" : "span");
      el.textContent = s;
      return el;
    };
    function socketLabel(socket) {
      const label = field(socket?.unverified ? "Ping unconfirmed" : "Checking socket…");
      label.className = "socket-rtt";
      label.title = "Waiting for a matching reply from the EODHD WebSocket.";
      if (Number.isFinite(socket?.rttMs) && Number.isFinite(socket.checkedAt)) {
        label.dataset.checked = String(socket.checkedAt);
        label.textContent = "Ping " + socket.rttMs + " ms";
        label.title =
          "EODHD socket round trip at " +
          time.format(socket.checkedAt) +
          " local time. Price age is shown separately.";
      }
      return label;
    }
    function updateAge() {
      const age = strip.querySelector("[data-price-time]");
      if (age) age.textContent = elapsed(Date.now() - Number(age.dataset.priceTime)) + " ago";
      // A stalled local stream must not leave the previous ping looking current.
      const ping = strip.querySelector("[data-checked]");
      if (ping && Date.now() - Number(ping.dataset.checked) >= 14000) ping.replaceWith(socketLabel(null));
    }
    function ageLabel(d) {
      const age = field("");
      age.dataset.priceTime = String(d.t);
      age.className = "event-age";
      if (d.received)
        age.title =
          "Received at " +
          time.format(d.received) +
          " local time · Already " +
          elapsed(d.received - d.t) +
          " old on arrival";
      return age;
    }
    function reference(d, midpoint) {
      const delay = elapsed(d.received - d.t);
      const event = midpoint ? "quote" : "trade";
      const comment =
        d.samples > 1
          ? "The latest of " + qty(d.samples) + " older updates arrived " + delay + " after its timestamp."
          : "The last " + event + " was already " + delay + " old when it arrived.";
      strip.hidden = false;
      strip.classList.add("quiet");
      strip.replaceChildren(
        field(venue),
        field((midpoint ? "Last midpoint " : "Last trade ") + price(d.value), true),
        field(time.format(d.t)),
        ageLabel(d),
      );
      strip.title = comment + " Waiting for a fresh " + event + ".";
      minutes.reference(comment);
    }
    function midpointQuote(d) {
      const age = Math.max(0, Math.floor((Date.now() - d.t) / 1000));
      const late = age >= 60;
      const side = (name, value, size) => {
        const el = field(name + " " + price(value) + (size == null ? "" : " × " + qty(size)), true);
        el.className = name === "Bid" ? "bid" : "ask";
        return el;
      };
      strip.hidden = false;
      strip.classList.toggle("quiet", late);
      strip.replaceChildren(
        field((late ? "Last mid " : "Mid ") + price(d.mid), true),
        side("Bid", d.bid, d.bidSize),
        side("Ask", d.ask, d.askSize),
        field("Spread " + price(d.ask - d.bid)),
        ageLabel(d),
        field(time.format(d.t) + "." + String(d.t % 1000).padStart(3, "0") + " · " + venue),
      );
      strip.title =
        "Local quote time. Bid and ask show price × displayed size. Midpoint candles are indicative. The original chart uses saved executions.";
      minutes.update(d, late);
    }
    function trade(d) {
      const age = Math.max(0, Math.floor((Date.now() - d.t) / 1000));
      const late = age >= 60 || d.session === "closed";
      const label = late ? "Last trade" : d.session === "extended" ? "Extended" : "Trade";
      const shown = pendingBar.update(d.bar);
      minutes.update(d, late);
      const n = d.bar?.trades;
      strip.hidden = false;
      strip.classList.toggle("quiet", late);
      const observed = field("");
      const labelBar = field("Partial " + interval + " · ");
      labelBar.className = "base-caption";
      if (shown) observed.append(labelBar, qty(n) + (n === 1 ? " trade · Waiting for next" : " trades"));
      else observed.textContent = "Trade predates chart";
      strip.replaceChildren(
        field(label + " " + price(d.price), true),
        ageLabel(d),
        field(qty(d.size) + (d.size === 1 ? " share · " : " shares · ") + time.format(d.t)),
        observed,
        field("Vol " + qty(d.volume)),
        field("VWAP " + price(d.vwap), true),
        field("since " + time.format(d.start) + " · " + venue),
      );
      strip.title =
        "Local time. Trade count, volume and VWAP cover the connected feed. Recent history is separate. Daily indicators and alerts use saved data.";
      if (late || !shown) {
        erase();
        return;
      }
      if (quote) quote.applyOptions({ price: d.price });
      else
        quote = series.createPriceLine({
          price: d.price,
          title: label,
          color: "#55d9f9",
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          axisLabelColor: "#12475b",
          axisLabelTextColor: "#b5efff",
        });
    }
    function conflictAction(id, useDemo, withHistory, midpoint) {
      const action = document.createElement("button");
      action.type = "button";
      action.className = "live-retry";
      action.textContent = id ? (useDemo ? "Move demo here" : "Move live here") : "Try again";
      action.onclick = () => {
        if (node.isConnected && !handle && !current) void run(useDemo, withHistory, id, midpoint);
        else if (node.isConnected && !handle) start.click();
      };
      strip.append(action);
    }
    async function run(useDemo, withHistory, moveFrom, midpoint) {
      current?.();
      current = stop;
      handle = new AbortController();
      const session = handle;
      minutes = window.cwfMinutes(node, start, strip, symbol, interval, request, session.signal, midpoint);
      start.textContent = "Stop live";
      start.setAttribute("aria-pressed", "true");
      show(messages.connecting);
      const switchFeed = document.createElement("button");
      switchFeed.type = "button";
      switchFeed.className = "live-retry switch-feed";
      switchFeed.textContent = midpoint ? "Switch to trades" : "Switch to midpoint";
      switchFeed.title = midpoint
        ? "Replace quotes with actual trades on this connection."
        : "Replace trades with indicative bid and ask midpoints. Uses one streaming slot.";
      switchFeed.onclick = () => {
        if (node.isConnected && handle === session)
          void run(useDemo, useDemo && midpoint, undefined, !midpoint);
      };
      let end = messages.disconnected,
        conflict = null,
        waitingSince = 0,
        latest = null;
      function armTimeout(connecting) {
        clearTimeout(timeoutId);
        timeoutId = setTimeout(
          () => {
            if (handle === session) {
              stop();
              show("CWF stopped responding. Select Live to reconnect.", true);
            }
          },
          connecting ? 32000 : 18000,
        );
      }
      function marketFrame(d) {
        latest = d;
        if (d.state === "reference") reference(d, midpoint);
        else if (d.state === "quote") midpointQuote(d);
        else if (d.state === "trade") trade(d);
        else {
          waitingSince ||= Date.now();
          const seconds = Math.floor((Date.now() - waitingSince) / 1000);
          show(
            symbol +
              " · " +
              venue +
              (midpoint ? " · Waiting for bid and ask (" : " · No trades received yet (") +
              seconds +
              "s). " +
              (seconds >= 30 ? "Activity or venue coverage may be limited. " : "") +
              (midpoint
                ? "Both prices are needed to draw the midpoint."
                : "The candle starts with the first trade."),
            seconds >= 30,
          );
        }
        strip.append(socketLabel(d.socket));
        if (d.state === "reference" || strip.classList.contains("quiet")) strip.append(switchFeed);
        updateAge();
      }
      ageTimer = setInterval(() => {
        if (
          latest?.state === "waiting" ||
          (latest?.t && Date.now() - latest.t >= 60000 && !strip.classList.contains("quiet"))
        )
          marketFrame(latest);
        else updateAge();
      }, 1000);
      // A reconnect includes backoff, TCP/TLS and provider authorization.
      armTimeout(true);
      try {
        const res = await request(
          "live",
          {
            symbol,
            confirmed: true,
            demo: useDemo,
            interval,
            move_from: moveFrom || undefined,
            midpoint: midpoint || undefined,
          },
          session.signal,
        );
        if (!res.ok) {
          const error = await res.json();
          end = error.error || messages.unavailable;
          if (res.status === 409) {
            conflict = error;
            if (error.move_from) end = "Another window is live. Moving here will stop that stream.";
          }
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
            const connecting = d.state === "connecting" || d.state === "reconnecting";
            armTimeout(connecting);
            if (
              d.state === "waiting" ||
              d.state === "reference" ||
              d.state === (midpoint ? "quote" : "trade")
            ) {
              if (!midpoint) minutes.ready(useDemo, withHistory);
              marketFrame(d);
            } else {
              latest = null;
              waitingSince = 0;
              erase();
              pendingBar.clear();
              minutes.reset();
              end =
                midpoint && d.state === "reconnecting"
                  ? "Reconnecting · Midpoint candles will restart"
                  : messages[d.state] || messages.unavailable;
              show(end, d.state !== "connecting");
            }
          }
        }
      } catch {
        end = messages.disconnected;
      } finally {
        if (handle === session) {
          stop();
          show(end, end !== messages.moved);
          if (conflict) conflictAction(conflict.move_from, useDemo, withHistory, midpoint);
        }
      }
    }
    start.onclick = async () => {
      if (handle) {
        stop();
        return;
      }
      const canDemo = demo.test(symbol);
      popup(
        "Live · " + symbol + " · " + venue,
        `<div class="live-transfer" hidden></div>
      <div class="live-basis" role="group" aria-label="One-minute candle source">
        <button type="button" aria-pressed="true" data-basis="trades">Trades<small>Last execution</small></button>
        <button type="button" aria-pressed="false" data-basis="midpoint">Midpoint<small>Between bid and ask</small></button>
      </div>
      <div class="live-detail" data-about="trades">
        <p>Each trade updates the 1m candle. Volume and VWAP start with the first trade and reset on reconnect.</p>
        ${connected ? '<label class="check"><input type="checkbox" data-minute-history> Include up to 120 recent 1-minute bars</label><small>One extra history request to EODHD. Your plan’s limits apply.</small>' : ""}
        ${canDemo ? "<small>The free trade demo includes recent minute bars when available.</small>" : ""}
      </div>
      <div class="live-detail" data-about="midpoint" hidden>
        <p>Watch the 1m candle move between trades as bids and asks change. Each price is the average of the two.</p>
        <small>Indicative quotes from this venue only. Candles begin on connection. The saved chart, volume, VWAP and alerts stay unchanged.</small>
      </div>
      <small>Ping measures the connection. Prices cover ${venue} only and can be older than your broker’s last trade.</small>
      <small>${connected ? "Uses your local EODHD key and one streaming slot. A live subscription and symbol coverage are required." : "A local EODHD key with live access is needed for subscriber streams."}</small>
      <div class="line">${connected ? '<button class="primary" data-start-live>Start live</button>' : ""}${canDemo ? "<button data-start-demo>Free demo stream</button>" : ""}</div>`,
      );
      const notice = document.querySelector("dialog .live-transfer");
      const sourceButtons = document.querySelectorAll("dialog [data-basis]");
      let midpoint = false;
      for (const source of sourceButtons)
        source.onclick = () => {
          midpoint = source.dataset.basis === "midpoint";
          for (const other of sourceButtons) other.setAttribute("aria-pressed", String(source === other));
          for (const about of document.querySelectorAll("dialog [data-about]"))
            about.hidden = about.dataset.about !== source.dataset.basis;
        };
      const buttons = [...document.querySelectorAll("[data-start-live],[data-start-demo]")];
      let moveFrom, busy;
      if (!current && buttons.length) {
        for (const b of buttons) b.disabled = true;
        try {
          const status = await request("live_status", {}, AbortSignal.timeout(2000));
          if (status.ok) ({ move_from: moveFrom, busy } = await status.json());
        } catch {
          // The server also checks the slot when a stream starts.
        }
        if (!notice?.isConnected || !node.isConnected) return;
      }
      if (moveFrom || busy) {
        notice.hidden = false;
        notice.textContent = moveFrom
          ? "Another CWF window is live. Moving here stops that feed and restores its saved chart."
          : "Another window is using Live and cannot switch automatically. Select Stop live there first.";
      }
      for (const b of buttons) {
        b.disabled = false;
        if (moveFrom) b.textContent = b.hasAttribute("data-start-demo") ? "Move demo here" : "Move live here";
        b.onclick = () => {
          const demo = b.hasAttribute("data-start-demo");
          const dialog = b.closest("dialog");
          const history = !midpoint && (demo || !!dialog.querySelector("[data-minute-history]")?.checked);
          dialog.close();
          if (node.isConnected) void run(demo, history, moveFrom, midpoint);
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
