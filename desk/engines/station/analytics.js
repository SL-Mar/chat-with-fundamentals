"use strict";
// Price-only calculations for the CWF station. Data order is oldest to newest.
// This module has no network access and no link to broker orders.
const StationMath = (() => {
  function normalise(daily, hourly, paris) {
    const zone = paris ? "Europe/Paris" : "America/New_York";
    const fmt = new Intl.DateTimeFormat("sv-SE", {
      timeZone: zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    function series(raw, intraday) {
      let last = null;
      return raw.map(([when, c, v, adjusted, open, h, l]) => {
        if (
          (intraday ? !Number.isSafeInteger(when) : !/^\d{4}-\d{2}-\d{2}$/.test(when)) ||
          (last != null && last >= when) ||
          !good(c) ||
          !good(open) ||
          !good(l) ||
          !good(h) ||
          h < Math.max(c, open) ||
          l > Math.min(c, open) ||
          !Number.isFinite(v) ||
          v < 0
        )
          throw Error("Missing or unordered OHLCV history.");
        const t = intraday ? fmt.format(new Date(when * 1000)) : when;
        last = when;
        return {
          t,
          day: t.slice(0, 10),
          minute: intraday ? Number(t.slice(-5, -3)) * 60 + Number(t.slice(-2)) : 0,
          open,
          h,
          l,
          c,
          v,
          adjusted,
        };
      });
    }
    return attachVwap(series(hourly, true), series(daily, false), paris);
  }
  function aggregate(rows, period) {
    const buckets = [];
    for (const b of rows) {
      const key =
        period === "week"
          ? Math.floor((Date.parse(b.day + "T00:00Z") + 3 * 86400000) / 604800000)
          : Math.floor(b.time / (period * 60));
      const last = buckets.at(-1);
      if (last?.key === key) {
        last.h = Math.max(last.h, b.h);
        last.l = Math.min(last.l, b.l);
        last.c = b.c;
        last.v += b.v;
        if (period === "week") {
          last.t = b.t;
          last.day = b.day;
        } else last.vwap = b.vwap;
      } else buckets.push({ ...b, key, vwap: period === "week" ? null : b.vwap });
    }
    return buckets;
  }
  function tradeBars(bars, period, paris) {
    const clock = new Intl.DateTimeFormat("sv-SE", {
      timeZone: paris ? "Europe/Paris" : "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    let stamp = null,
      total = 0,
      volume = 0;
    const source = bars.map((b) => {
      const t = clock.format(new Date(b.time * 1000)),
        day = t.slice(0, 10);
      if (stamp !== day) {
        total = 0;
        volume = 0;
        stamp = day;
      }
      if (b.volume > 0) {
        total += (b.volume * (b.high + b.low + b.close)) / 3;
        volume += b.volume;
      }
      return {
        t,
        day,
        time: b.time,
        open: b.open,
        h: b.high,
        l: b.low,
        c: b.close,
        v: b.volume,
        vwap: volume ? total / volume : null,
      };
    });
    return aggregate(source, period);
  }
  const good = (v) => Number.isFinite(v) && v > 0;
  function indicators(bars) {
    const output = { 20: [], 50: [], 200: [], upper: [], lower: [], vwap: [] };
    const sums = [0, 0, 0];
    let squares = 0;
    bars.forEach((b, i) => {
      [20, 50, 200].forEach((n, j) => {
        sums[j] += b.c - (bars[i - n]?.c ?? 0);
        output[n].push(i + 1 < n ? null : sums[j] / n);
      });
      squares += b.c * b.c - (bars[i - 20]?.c ?? 0) ** 2;
      const mid = output[20][i],
        w = mid == null ? null : 2 * Math.sqrt(Math.max(0, squares / 20 - mid * mid));
      output.upper.push(mid == null ? null : mid + w);
      output.lower.push(mid == null ? null : mid - w);
      output.vwap.push(good(b.vwap) ? b.vwap : null);
    });
    return output;
  }
  // A swing is confirmed only after two following bars. Cluster nearby extremes
  // and count distinct tests of a level. All prices are in displayed units.
  function levels(bars) {
    const pivots = [],
      current = bars.at(-1)?.c;
    if (!current || bars.length < 8) return [];
    const tolerance = Math.max(
      current * 0.0006,
      (bars.slice(-20).reduce((s, b) => s + b.h - b.l, 0) / Math.min(20, bars.length)) * 0.28,
    );
    for (let i = 2; i < bars.length - 2; i++) {
      for (const k of ["h", "l"]) {
        const p = bars[i][k],
          cluster = bars.slice(i - 2, i + 3).map((b) => b[k]);
        if (
          (k === "h" ? Math.max(...cluster) : Math.min(...cluster)) !== p ||
          Math.max(...cluster) === Math.min(...cluster)
        )
          continue;
        const old = pivots.find((x) => Math.abs(p - x.price) <= tolerance);
        if (old) {
          if (i - old.index < 3) continue;
          old.price = (old.price * old.count + p) / (old.count + 1);
          old.count++;
          old.index = i;
        } else pivots.push({ price: p, count: 1, index: i });
      }
    }
    return [-1, 1]
      .map(
        (side) =>
          pivots
            .filter((x) => (x.price - current) * side > tolerance * 0.2)
            .sort(
              (a, b) =>
                Math.min(3, b.count) - Math.min(3, a.count) ||
                Math.abs(a.price - current) - Math.abs(b.price - current),
            )[0],
      )
      .filter(Boolean);
  }
  function attachVwap(hourly, daily, paris) {
    // Hourly HLC3 is an estimate. Reject broken intraday sequences and partial daily coverage.
    const bins = new Map();
    for (const b of hourly) {
      if (!bins.has(b.day)) bins.set(b.day, []);
      bins.get(b.day).push(b);
    }
    const dailyVwap = new Map();
    for (const [day, bars] of bins) {
      const first = bars[0].minute;
      let sums = 0,
        volume = 0,
        valid = paris ? [540, 600].includes(first) : first === 570;
      for (let j = 0; j < bars.length; j++) {
        const b = bars[j];
        if (b.minute !== first + j * 60 || !Number.isFinite(b.v) || b.v < 0) valid = false;
        sums += ((b.h + b.l + b.c) / 3) * b.v;
        volume += b.v;
        b.vwap = valid && volume > 0 ? sums / volume : null;
      }
      if (valid && bars.at(-1).minute === (paris ? 1020 : 930) && volume > 0)
        dailyVwap.set(day, sums / volume);
    }
    for (const b of daily) b.vwap = dailyVwap.get(b.day) ?? null;
    return { hourly, daily };
  }
  const scans = {
    high20: ["20-bar high", "Close above the highest high of the prior 20 bars."],
    high55: ["55-bar high", "Close above the highest high of the prior 55 bars."],
    squeeze: [
      "Bollinger squeeze",
      "Close above the prior upper band after bandwidth ranked in the bottom fifth of 60 bars.",
    ],
    inside: ["Inside bar", "An inside bar followed by a close above its parent bar’s high."],
    resistance: [
      "Volume breakout",
      "Close above repeated resistance on at least 1.5 times the prior 20-bar median volume.",
    ],
    gap: ["Gap and hold", "Open above the previous high and stay above it through the close."],
  };
  function scan(input) {
    const a = input.slice(-85),
      b = a.at(-1),
      prev = a.at(-2),
      parent = a.at(-3),
      hist = a.slice(0, -1);
    if (a.length < 2 || !good(b.c) || !good(b.open) || !good(b.v)) return {};
    const hit = {};
    const add = (name, price) => {
      if (good(price) && b.c > price)
        hit[name] = { price, close: b.c, at: b.t, pct: 100 * (b.c / price - 1) };
    };
    if (b.open > prev.h && b.l > prev.h) add("gap", prev.h);
    if (parent && prev.h < parent.h && prev.l > parent.l) add("inside", parent.h);
    for (const n of [20, 55])
      if (hist.length >= n) add("high" + n, Math.max(...hist.slice(-n).map((p) => p.h)));
    if (hist.length >= 79) {
      const { upper, lower, 20: mid } = indicators(hist);
      const widths = upper.map((v, i) => (v == null ? null : (v - lower[i]) / mid[i])).slice(-60);
      if (widths.at(-1) <= [...widths].sort((a, b) => a - b)[11]) add("squeeze", upper.at(-1));
    }
    if (hist.length >= 20) {
      const vols = hist
        .slice(-20)
        .map((p) => p.v)
        .sort((a, b) => a - b);
      const avg = (vols[9] + vols[10]) / 2;
      if (good(avg) && b.v >= avg * 1.5) {
        const level = levels(hist).find((p) => p.price > prev.c && p.count >= 2);
        if (level) {
          add("resistance", level.price);
          if (hit.resistance) hit.resistance.relative = b.v / avg;
        }
      }
    }
    return hit;
  }

  const definitions = {
    ma: ["SMA 20 / 50", "Buy when SMA 20 crosses above SMA 50. Exit when it falls to or below it."],
    vw: ["Close above VWAP", "Buy above session VWAP. Exit on a close at or below it."],
    channel: ["20-bar breakout", "Buy above the previous 20 highs. Exit below the previous 10 lows."],
    bands: ["Bollinger re-entry", "Buy back inside the lower band. Exit at the middle band."],
    rsi: ["RSI recovery", "Buy when 14-bar RSI recovers above 30. Exit at 50."],
    macd: ["MACD crossover", "Buy when MACD (12, 26) crosses above its 9-bar signal. Exit on reversal."],
  };
  function ema(xs, n) {
    let value = null,
      sum = 0,
      count = 0;
    return xs.map((x) => {
      if (x == null) return null;
      if (count < n) {
        sum += x;
        count++;
        if (count === n) value = sum / n;
      } else value += (2 * (x - value)) / (n + 1);
      return value;
    });
  }
  function relativeStrength(xs) {
    let up = 0,
      down = 0;
    return xs.map((c, i) => {
      if (!i) return null;
      const d = c - xs[i - 1],
        gain = Math.max(d, 0),
        loss = Math.max(-d, 0);
      if (i <= 14) {
        up += gain / 14;
        down += loss / 14;
      } else {
        up = (up * 13 + gain) / 14;
        down = (down * 13 + loss) / 14;
      }
      return i < 14 ? null : up + down === 0 ? 50 : (100 * up) / (up + down);
    });
  }
  function decisions(bars, kind) {
    const c = bars.map((b) => b.c);
    const cross = (diff) =>
      diff.map((x, i) =>
        x == null ? null : diff[i - 1] == null || x > 0 === diff[i - 1] > 0 ? "hold" : x > 0,
      );
    if (kind === "vw") return bars.map((b) => (b.vwap == null ? null : b.c > b.vwap));
    if (kind === "macd") {
      const fast = ema(c, 12),
        slow = ema(c, 26);
      const line = slow.map((s, i) => (s == null ? null : fast[i] - s)),
        sig = ema(line, 9);
      return cross(sig.map((s, i) => (s == null ? null : line[i] - s)));
    }
    if (kind === "rsi") {
      const r = relativeStrength(c);
      return r.map((v, i) =>
        v == null ? null : v >= 50 ? false : r[i - 1] != null && r[i - 1] <= 30 && v > 30 ? true : "hold",
      );
    }
    if (kind === "channel") {
      return bars.map((b, i) => {
        if (i < 20) return null;
        if (b.c > Math.max(...bars.slice(i - 20, i).map((p) => p.h))) return true;
        if (b.c < Math.min(...bars.slice(i - 10, i).map((p) => p.l))) return false;
        return "hold";
      });
    }
    const values = indicators(bars);
    if (kind === "ma") return cross(values[50].map((x, i) => (x == null ? null : values[20][i] - x)));
    if (kind === "bands") {
      return c.map((v, i) => {
        if (values.lower[i] == null) return null;
        if (v >= values[20][i]) return false;
        if (i > 0 && values.lower[i - 1] != null && c[i - 1] <= values.lower[i - 1] && v > values.lower[i])
          return true;
        return "hold";
      });
    }
    throw Error("Unknown preset");
  }
  function compare(input, frame) {
    const bars = input.slice(-(frame === "1H" ? 2400 : 1250));
    const common = bars.findIndex((b, i) => i >= 49 && good(b.vwap));
    const minimum = common >= 49 && common + 1 < bars.length ? common : bars.length >= 51 ? 49 : 0;
    return Object.keys(definitions)
      .map((kind) => ({ kind, r: test(bars, kind, minimum) }))
      .sort((a, b) => (b.r?.last?.index ?? -1) - (a.r?.last?.index ?? -1));
  }
  function test(bars, kind, minimum = 0) {
    const flags = decisions(bars, kind);
    // Determine the desired position on close. Change exposure only at the next open.
    const start = flags.findIndex((x, i) => i >= minimum && x != null);
    if (start < 0 || start + 1 >= bars.length) return null;
    let cash = 100,
      units = 0,
      entries = 0,
      exits = 0,
      gaps = 0,
      high = 100,
      drawdown = 0,
      last = null,
      plan = null;
    const nav = [],
      hold = [],
      base = bars[start + 1].open;
    for (let i = start; i < bars.length; i++) {
      const b = bars[i];
      if (i > start) {
        if (plan === true && cash > 0) {
          units = cash / b.open;
          cash = 0;
          entries++;
        } else if (plan === false && units > 0) {
          cash = units * b.open;
          units = 0;
          exits++;
        }
        const amount = cash + units * b.c;
        nav.push(amount);
        hold.push((100 * b.c) / base);
        high = Math.max(high, amount);
        drawdown = Math.min(drawdown, 100 * (amount / high - 1));
      }
      plan = null;
      if (flags[i] === null) {
        gaps++;
        continue;
      }
      if (typeof flags[i] === "boolean" && flags[i] !== units > 0) plan = flags[i];
      if (plan !== null) last = { at: b.t, index: i, enter: plan };
    }
    return {
      kind,
      entries,
      exits,
      nav,
      hold,
      drawdown,
      from: bars[start + 1].t,
      to: bars.at(-1).t,
      last,
      position: units > 0,
      gaps,
      missing: flags.at(-1) == null,
      pending: plan,
    };
  }
  // Treasury rates and the real rate are quoted in percentage points.
  // Never mix observations across dates or infer a missing yield from another maturity.
  function curve(rates, target, valuation = null) {
    const byName = new Map(rates.map((x) => [x.name, x]));
    const ten = byName.get("US 10Y");
    const isPoint = (p) =>
      /^\d{4}-\d{2}-\d{2}$/.test(p?.date) &&
      p.date <= target &&
      Number.isFinite(p.value) &&
      Math.abs(p.value) <= 100;
    const spread = (short) => {
      if (!isPoint(ten) || !isPoint(short) || ten.date !== short.date) return null;
      const bp = Math.round((ten.value - short.value) * 1000) / 10;
      return {
        bp,
        date: ten.date,
        current: ten.date === target,
        slope: bp > 0 ? "Upward" : bp < 0 ? "Inverted" : "Flat",
      };
    };
    let stocksVsBonds = null;
    if (
      valuation &&
      good(valuation.forwardPE) &&
      isPoint(valuation.realTen) &&
      valuation.date === valuation.realTen.date
    ) {
      const earningsYield = 100 / valuation.forwardPE;
      stocksVsBonds = {
        date: valuation.date,
        current: valuation.date === target,
        earningsYield,
        gapBP: Math.round((earningsYield - valuation.realTen.value) * 1000) / 10,
      };
    }
    return { versus2Y: spread(byName.get("US 2Y")), versus3M: spread(byName.get("US 3M")), stocksVsBonds };
  }
  return {
    curve,
    scans,
    scan,
    definitions,
    decisions,
    compare,
    relativeStrength,
    ema,
    indicators,
    levels,
    attachVwap,
    test,
    normalise,
    aggregate,
    tradeBars,
  };
})();
if (typeof module !== "undefined") module.exports = StationMath;
