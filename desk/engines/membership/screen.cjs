// The CWF research tool sends offline input over stdin. No browser, profile or broker access.
"use strict";
const fs = require("node:fs");
const Q = require("./core.js");
const data = require("./data.js");
const journal = require("./journal.js");

function study({market, source, rows, members, asOf}) {
  const snapshot = source === "demo" ? data.demo(market)
    : source === "csv" ? data.fromCSV(rows, market) : data.history(market, rows);
  const dataset = Q.prepare({...snapshot, id: "local", name: source});
  const day = asOf || dataset.days.at(-1);
  const report = Q.screen(dataset, {...Q.defaults, members}, day);
  const {uni, sides, rules} = report;
  // A list of today's constituents contains no end-of-sample status evidence.
  const bias = source === "cwf" ? null : {
    survivors: uni.survivors.map(s => s.id), laterExcluded: uni.lost,
  };
  const observations = sides.filter(side => side.picks.length).map(side => {
    const frozen = journal.snapshot(dataset, {name:"Momentum", id:"base", rules}, report, side.side, day);
    return {side:side.side, status:side.status, observation:journal.evaluate(frozen, dataset)};
  });
  return {source, market, asOf:day, cutoff:uni.cutoff, prior:uni.prior,
    coverage:source === "cwf" ? "Current CWF list only. Survivor comparison unavailable." :
      "Check listing coverage and inactive securities before interpreting.",
    members:uni.members, excluded:uni.excluded, rejectedAtScreen:report.excluded,
    trend:report.trend, bias, rules, sides, observations,
    scope:"Paper observations only. No broker, no fills and no capital allocation."};
}

try {
  process.stdout.write(JSON.stringify(study(JSON.parse(fs.readFileSync(0, "utf8")))));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
