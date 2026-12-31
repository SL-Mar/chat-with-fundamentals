"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const T = require("../../engines/station/analytics.js");
test("US curve matches dates, warns on old data, and separates real yields from nominal yields", () => {
  const date = "2026-12-15";
  const rates = [
    ["US 2Y", 3.81],
    ["US 10Y", 4.13],
    ["US 3M", 4.22],
  ].map(([name, value]) => ({ name, value, date }));
  const target = "2026-12-16";
  const model = T.curve(rates, target, { realTen: { date, value: 1.94 }, date, forwardPE: 22.5 });
  assert.deepEqual(model.versus2Y, { date, slope: "Upward", current: false, bp: 32 });
  assert.equal(model.versus3M.bp, -9);
  assert.equal(model.versus3M.slope, "Inverted");
  assert.equal(model.stocksVsBonds.gapBP, 250.4);
  rates[0].date = target;
  assert.equal(T.curve(rates, target).versus2Y, null);
  assert.equal(T.curve(rates, target).stocksVsBonds, null);
  assert.equal(T.curve([], target).versus3M, null);
  assert.equal(
    T.curve(rates, target, { realTen: { date, value: 1.94 }, date: target, forwardPE: 20 }).stocksVsBonds,
    null,
  );
});
const row = (c, i, open = c) => ({
  day: "2026-03-16",
  t: String(i),
  open,
  c,
  h: Math.max(c, open) + 1,
  l: Math.min(c, open) - 1,
  v: 100,
});
test("SMA windows require full history and Bollinger bands use two population standard deviations", () => {
  const a = T.indicators(Array.from({ length: 200 }, (_, i) => row(i + 1, i)));
  for (const n of [20, 50, 200]) {
    assert.equal(a[n][n - 2], null);
    assert.equal(a[n][n - 1], (n + 1) / 2);
  }
  assert.equal(a.upper[19], 10.5 + 2 * Math.sqrt(33.25));
  assert.equal(a.lower[19], 10.5 - 2 * Math.sqrt(33.25));
});
test("VWAP uses actual volume, resets by session, withholds incomplete and zero-volume days", () => {
  const day = "2026-03-16";
  const hours = [0, 1, 2, 3, 4, 5, 6].map((i) => ({ ...row(i + 10, i), minute: 570 + i * 60, v: i + 1 }));
  const a = T.attachVwap(hours, [{ day }], false);
  assert.equal(a.hourly[0].vwap, 10);
  assert.equal(a.hourly[1].vwap, 32 / 3);
  assert.equal(a.daily[0].vwap, 14);
  for (const rows of [
    hours.slice(1),
    hours.slice(0, 5),
    hours.filter((r) => r.minute !== 690),
    hours.map((r) => ({ ...r, v: 0 })),
  ]) {
    assert.equal(T.attachVwap(rows, [{ day }], false).daily[0].vwap, null);
  }
  const tomorrow = { ...row(50, 0), day: "2026-03-17", minute: 570 };
  assert.equal(T.attachVwap([...hours, tomorrow], [], false).hourly.at(-1).vwap, 50);
});
test("EODHD rows are dated in the instrument zone across daylight saving, with no silent price substitution", () => {
  const hours = ["2026-03-06T14:30Z", "2026-03-09T13:30Z"].map((t) => [
    Date.parse(t) / 1000,
    10,
    5,
    8,
    10,
    12,
    8,
  ]);
  const data = T.normalise([["2026-03-09", 12, 40, 9, 10, 12, 9]], hours, false);
  assert.equal(data.daily[0].c, 12);
  assert.deepEqual(
    data.hourly.map((r) => r.minute),
    [570, 570],
  );
  assert.throws(() => T.normalise([], hours.reverse(), false), /unordered/);
  assert.throws(() => T.normalise([["2026-01-01", 10, 8, 10, null, 11, 9]], [], false));
});
test("intraday aggregation carries session VWAP and never fills gaps", () => {
  const bars = [0, 1, 15].map((i) => ({
    time: Date.parse("2026-03-10T14:30Z") / 1000 + 60 * i,
    open: 11,
    high: 13,
    low: 9,
    close: 10 + i / 10,
    volume: 15,
  }));
  const out = T.tradeBars(bars, 5, false);
  assert.equal(out.length, 2);
  assert.equal(out[0].v, 30);
  assert.equal(out[0].c, 10.1);
  assert.equal(out[1].v, 15);
  assert.ok(Math.abs(out[1].vwap - (32 + 32.1 + 33.5) / 9) < 1e-8);
});
test("VWAP entry at the next open, then exit at the following open. No signal-close execution", () => {
  const bars = [
    { ...row(20, 0), vwap: 15 },
    { ...row(14, 1, 10), vwap: 15 },
    { ...row(50, 2, 12), vwap: 49 },
  ];
  const a = T.test(bars, "vw");
  assert.deepEqual(a.nav, [140, 120]);
  assert.deepEqual(a.hold, [140, 500]);
  assert.equal(a.entries, 1);
  assert.equal(a.exits, 1);
  assert.equal(a.pending, true);
  assert.equal(a.position, false);
  assert.equal(a.last.at, "2");
  assert.equal(T.test(bars, "ma"), null);
  assert.equal(T.test([row(10, 0), row(11, 1)], "vw"), null);
  const gap = T.test([...bars, { ...row(60, 3, 50), vwap: null }], "vw");
  assert.equal(gap.gaps, 1);
  assert.equal(gap.pending, null);
  assert.equal(gap.position, true);
});
test("a confirmed moving-average cross enters only after an executable bar arrives", () => {
  const a = Array.from({ length: 50 }, (_, i) => row(10, i));
  a.push(row(11, 50, 10));
  let r = T.test(a, "ma");
  assert.equal(r.pending, true);
  assert.equal(r.entries, 0);
  a.push(row(24, 51, 20));
  r = T.test(a, "ma");
  assert.equal(r.entries, 1);
  assert.equal(r.nav.at(-1), 120);
  assert.equal(r.nav[0], 100);
  assert.equal(r.hold[0], 110);
});
test("support and resistance use confirmed pivots and repeated touches", () => {
  const r = [10, 11, 14, 12, 10, 7, 10, 11, 14, 12, 10, 7, 10, 11, 12].map((c, i) => row(c, i));
  const levels = T.levels(r);
  assert.equal(levels.length, 2);
  assert.deepEqual(
    levels.map((v) => v.count),
    [2, 2],
  );
  assert.equal(levels[0].price, 6);
  assert.equal(levels[1].price, 15);
});

test("six chronological presets, one baseline window, no selection based on final returns", () => {
  const a = Array.from({ length: 400 }, (_, i) => ({
    ...row(100 + 12 * Math.sin(i / 8), i),
    vwap: 98 + (i % 5),
  }));
  const output = T.compare(a, "1D");
  assert.equal(output.length, 6);
  assert.equal(new Set(output.map((o) => o.r.from)).size, 1);
  assert.equal(new Set(output.map((o) => JSON.stringify(o.r.hold))).size, 1);
  for (const { kind, r } of output) {
    const cutoff = T.test(a.slice(0, 200), kind, 49);
    assert.deepEqual(cutoff.nav, r.nav.slice(0, cutoff.nav.length));
    assert.ok(r.nav.every(Number.isFinite));
  }
  const ordered = output.map((o) => o.r.last?.index ?? -1);
  assert.deepEqual(
    ordered,
    [...ordered].sort((a, b) => b - a),
  );
});
test("RSI uses Wilder smoothing, MACD seeds with SMA, lower-band re-entry requires crossing back", () => {
  assert.equal(T.relativeStrength(Array(15).fill(5)).at(-1), 50);
  assert.equal(T.relativeStrength(Array.from({ length: 20 }, (_, i) => i)).at(-1), 100);
  assert.deepEqual(T.ema([1, 2, 3, 7], 3), [null, null, 2, 4.5]);
  const rsi = Array.from({ length: 15 }, (_, i) => row(100 - i, i)).concat([row(93, 15), row(110, 16)]);
  assert.deepEqual(T.decisions(rsi, "rsi").slice(-2), [true, false]);
  const a = Array.from({ length: 36 }, (_, i) => row(50, i)).concat([row(30, 36), row(45, 37), row(51, 38)]);
  assert.deepEqual(T.decisions(a, "bands").slice(-3), ["hold", true, false]);
  const m = T.decisions(a, "macd");
  assert.equal(m[32], null);
  assert.equal(m[33], "hold");
  assert.equal(
    T.decisions([...a, ...Array.from({ length: 15 }, (_, i) => row(80 + i, i))], "macd").includes(true),
    true,
  );
});
test("scanner excludes the trigger bar from thresholds, requires a true unfilled gap and volume", () => {
  const a = Array.from({ length: 81 }, (_, i) => row(10, i));
  const b = row(14, 81, 13);
  const result = T.scan([...a, b]);
  assert.equal(result.high20.price, 11);
  assert.equal(result.high55.price, 11);
  assert.equal(result.gap.price, 11);
  assert.equal(result.squeeze.price, 10);
  assert.equal(T.decisions([...a, b], "channel").at(-1), true);
  assert.equal(T.scan([...a, { ...b, l: 10 }]).gap, undefined);
  assert.deepEqual(T.scan([...a, { ...b, v: 0 }]), {});
  assert.equal(T.scan([...a.slice(-20), b]).high55, undefined);
  assert.equal(T.scan([...a, { ...row(10, 82), h: 10.4, l: 9.6 }, b]).inside.price, 11);
});
test("confirmed resistance requires repeated tests and a volume surge", () => {
  const a = [10, 11, 14, 12, 10, 7, 10, 11, 14, 12, 10, 7, 10, 11, 12, 11, 14, 12, 11, 10].map((c, i) =>
    row(c, i),
  );
  assert.equal(T.scan([...a, { ...row(16, 21), v: 149 }]).resistance, undefined);
  const hit = T.scan([...a, { ...row(16, 21), v: 150 }]).resistance;
  assert.equal(hit.price, 15);
  assert.equal(hit.relative, 1.5);
});
