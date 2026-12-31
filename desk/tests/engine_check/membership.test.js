"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const Q = require("../../engines/membership/core.js");
const D = require("../../engines/membership/data.js");
const J = require("../../engines/membership/journal.js");

const us = Q.prepare(D.demo("US")),
  pa = Q.prepare(D.demo("PA"));
const profile = { id: "base", name: "Momentum", rules: { ...Q.defaults } };
const close = us.days.at(-1),
  past = us.days.at(-10);
const screen = (changes = {}, day = close, book = {}) =>
  Q.screen(us, { ...Q.defaults, ...changes }, day, null, book);

test("both markets have separate complete ranks and independent vetoes", () => {
  const [a, b] = screen().sides;
  assert.equal(a.status, "GO");
  assert.equal(b.status, "NO-GO");
  assert.equal(a.picks.length, 5);
  assert.equal(b.picks.length, 5);
  assert.ok(a.picks.every((p) => p.momentum > 0));
  assert.ok(b.picks.every((p) => p.momentum < 0));
  assert.equal(new Set([...a.picks, ...b.picks].map((p) => p.id)).size, 10);
  assert.match(Q.screen(pa, Q.defaults, close).sides[0].reasons.join(" "), /news flag/);
});

test("monthly membership only uses prior observations, regardless of final listing status", () => {
  const r = { ...Q.defaults, members: 25 },
    day = "2022-06-30";
  const a = Q.membership(pa, r, day);
  assert.equal(a.members.length, 25);
  assert.equal(a.lost.length, 9);
  assert.equal(a.cutoff, "2022-05-31");
  const truncated = Q.prepare({
    ...pa,
    stocks: pa.stocks.map((x) => ({
      ...x,
      status: "active",
      bars: x.bars.filter((b) => b[0] <= "2022-06-01"),
    })),
  });
  const b = Q.membership(truncated, r, "2022-06-01");
  assert.deepEqual(a.members, b.members);
  assert.deepEqual(b.lost, []);
});
test("too little history never silently relaxes the window", () => {
  const r = screen({}, us.days[40]);
  assert.equal(r.uni.members.length, 0);
  assert.ok(r.sides.every((x) => x.status === "NO-GO" && x.exposure === 0));
});
test("membership selection and ticker list actually feed screening", () => {
  const id = screen().sides[0].picks[0].id;
  const r = Q.screen(us, { ...Q.defaults, longs: 1, shorts: 0 }, close, [id]);
  assert.deepEqual(
    r.uni.members.map((m) => m.id),
    [id],
  );
  assert.equal(r.sides[0].picks[0].id, id);
  assert.equal(Q.screen(us, Q.defaults, close, []).ranked.length, 0);
});
test("one side may be disabled and invalid parameters are rejected", () => {
  assert.equal(screen({ shorts: 0 }).sides.length, 1);
  assert.equal(screen({ longs: 0 }).sides[0].side, "short");
  for (const change of [
    { longs: 0, shorts: 0 },
    { longs: 6 },
    { shorts: -1 },
    { capital: 0 },
    { lookback: NaN },
    { horizon: 3.5 },
    { members: Infinity },
    { bars: 62 },
    { weight: null },
    { longs: "3" },
  ])
    assert.throws(() => screen(change));
});
for (const size of [1, 2, 3, 4, 5]) {
  test("caps and zero-share veto on both sides at size " + size, () => {
    const r = { longs: size, shorts: size, weight: 10 };
    for (const s of screen(r).sides) {
      assert.equal(s.picks.length, size);
      assert.ok(s.exposure <= 15000);
      assert.ok(s.picks.every((p) => p.shares <= p.shareLimit && p.shares * p.price <= 10000));
      const zero = s.picks.map((p, i) => (i === 0 ? { ...p, shares: 0 } : p));
      assert.match(Q.assess(zero, size, 100000, 100000).reasons.join(" "), /liquidity/);
      assert.match(Q.assess(s.picks, size, 100000, 1).reasons.join(" "), /capital/);
    }
    for (const s of screen(r, close, { cash: 0 }).sides) {
      assert.equal(s.status, "NO-GO");
      assert.equal(s.exposure, 0);
      assert.equal(s.sizingOK, false);
    }
  });
}
test("sector limit and existing holdings apply before taking top names", () => {
  const x = screen({ perSector: 1 }).sides[0];
  assert.equal(new Set(x.picks.map((p) => p.sector)).size, x.picks.length);
  const held = x.picks.map((p) => p.id);
  assert.ok(screen({}, close, { held }).sides.every((s) => s.picks.every((p) => !held.includes(p.id))));
});
test("gaps and low turnover cannot be filled with stale closes", () => {
  const id = screen().sides[0].picks[0].id;
  const newer = Q.prepare({
    ...us,
    stocks: us.stocks.map((s) => (s.id === id ? { ...s, bars: s.bars.slice(0, -1) } : s)),
  });
  assert.match(Q.screen(newer, Q.defaults, close).excluded.find((s) => s.id === id).reason, /Missing/);
  assert.equal(screen({ latest: 1e11 }).ranked.length, 0);
});
test("missing benchmark, sector and external checks prevent a full pass", () => {
  const data = Q.prepare({
    ...us,
    source: "csv",
    stocks: us.stocks.slice(1).map((s) => ({ ...s, sector: "" })),
  });
  const card = Q.screen(data, Q.defaults, close).sides[0];
  assert.equal(card.status, "NO-GO");
  for (const reason of [/trend missing/, /Sector/, /events/]) assert.match(card.reasons.join(), reason);
});
test("lookback and horizon are independent", () => {
  const x = screen({ lookback: 10, horizon: 2 }).sides[0];
  const y = screen({ lookback: 10, horizon: 40 }).sides[0];
  assert.deepEqual(x.picks, y.picks);
  assert.notDeepEqual(x.picks, screen().sides[0].picks);
});
const csv = "market,currency,listing_id,ticker,date,close,volume,status,sector,adjusted_close\n";
const one = "PA,EUR,one,TEST,2025-01-03,12.42,12345,active,Energy,12.41";
test("strict CSV schema, identity, dates, currency and numeric validation", () => {
  const good = D.fromCSV(csv + one, "PA");
  assert.deepEqual(D.fromCSV(D.toCSV(good), "PA"), good);
  for (const bad of [
    one.replace("EUR", "USD"),
    one.replace("2025-01-03", "2025-02-29"),
    one.replace("TEST", "=SUM(0)"),
    one.replace("Energy", "<img>"),
    one.replace("12.42", "NaN"),
    one.replace("12345", "-1"),
    one + "\n" + one,
    one + "\n" + one.replace("one", "two"),
    one + "\n" + one.replace("01-03", "01-04").replace("TEST", "XYZ"),
  ]) {
    assert.throws(() => D.fromCSV(csv + bad, "PA"));
  }
  assert.throws(() => D.fromCSV("nonsense", "US"));
});
test("price history, ticker parsing, overlap and refresh validation", () => {
  assert.deepEqual(D.tickers("abc abc.us SPY, a-b", "US"), ["ABC", "SPY", "A-B"]);
  assert.throws(() => D.tickers("AAA.PA", "US"));
  const old = D.history("US", [{ symbol: "ZZZ", rows: [["2025-01-01", 50, 120, 23]] }]);
  const next = structuredClone(old);
  next.stocks[0].bars.push(["2025-01-02", 50, 120, 23]);
  D.validateRefresh(old, next);
  assert.throws(() => D.validateRefresh(next, old));
  assert.throws(() => D.validateRefresh(old, { market: "US", source: "api", stocks: [] }));
  assert.throws(() => D.history("US", [{ symbol: "ZZZ", rows: [["2025-01-01", 0, 120, 23]] }]));
});

function observation(side = "long", date = past, changes = {}) {
  return J.snapshot(us, profile, screen(changes, date), side, "2026-01-03T12:00Z");
}
test("a paper replay closes at the configured session and freezes the opening rules", () => {
  const entry = observation("long", past, { horizon: 3 });
  const rec = J.record([], entry, us, true);
  assert.equal(rec.outcome.state, "Closed");
  assert.equal(rec.outcome.day, us.days.at(-7));
  const copy = structuredClone(rec);
  const partial = J.visibleOutcome(rec, us, us.days.at(-9));
  assert.equal(partial.state, "Open");
  assert.equal(partial.day, us.days.at(-9));
  const marked = J.account([rec], us.id, profile.id, 100000, us.days.at(-9), us);
  assert.equal(marked.realized, 0);
  assert.equal(marked.unrealized, partial.pnl);
  assert.equal(marked.reserved, rec.exposure);
  assert.equal(J.account([rec], us.id, profile.id, 100000, close).realized, rec.outcome.pnl);
  J.settle([rec], { ...us, days: [] });
  assert.deepEqual(rec, copy);
  assert.throws(() => J.record([rec], entry, us, true));
  assert.throws(() => J.record([rec], observation("short", us.days.at(-20)), us, true));
});
test("follow does not reserve cash or permit a zero-size replay", () => {
  const rec = J.record([], observation(), us);
  const a = J.account([rec], us.id, profile.id, 100000, close);
  assert.equal(a.cash, 100000);
  assert.equal(a.realized, 0);
  assert.throws(() => J.record([], observation("long", past, { capital: 1 }), us, true));
});
test("short outcomes reverse price returns, missing marks and revisions remain unresolved", () => {
  const e = observation("short"),
    p = e.picks[0];
  const result = J.evaluate(e, us);
  assert.equal(result.state, "Closed");
  const x = result.changes[0];
  assert.ok(Math.abs(((p.price - x.exit) / p.price) * 100 - x.ret) < 1e-8);
  const partial = { ...us, byId: new Map(us.byId) };
  const stock = us.byId.get(p.id);
  partial.byId.set(p.id, { ...stock, bars: stock.bars.filter((b) => b[0] !== us.days.at(-9)) });
  assert.equal(J.evaluate(e, partial).state, "Missing close");
  partial.byId.set(p.id, { ...stock, bars: stock.bars.filter((b) => b[0] !== past) });
  assert.equal(J.evaluate(e, partial).state, "Revised history");
});
