"use strict";
const MarketData = ((Q) => {
  const { check, markets } = Q;
  const header = "market,currency,listing_id,ticker,date,close,volume,status";
  const codePattern = /^[A-Z0-9][A-Z0-9_.-]{0,27}$/;
  function dayOK(s) {
    return (
      /^\d{4}-\d\d-\d\d$/.test(s) &&
      Number.isFinite(Date.parse(s)) &&
      new Date(s).toISOString().slice(0, 10) === s
    );
  }
  function tickers(text, market) {
    const codes = text
      .toUpperCase()
      .split(/[,;\s]+/)
      .filter(Boolean)
      .map((s) => {
        if (/\.(PA|US)$/.test(s)) {
          check(s.endsWith("." + market), `${s} belongs to another market.`);
          s = s.slice(0, -3);
        }
        check(
          codePattern.test(s),
          "Invalid ticker. Use letters, numbers, dots, underscores or hyphens.",
        );
        return s;
      });
    return [...new Set(codes)];
  }

  function number(s) {
    return /^\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(String(s)) ? Number(s) : NaN;
  }
  function bar(date, close, volume, adjusted, where) {
    const price = number(close),
      v = number(volume),
      a = adjusted == null || adjusted === "" ? null : number(adjusted);
    check(
      dayOK(date) &&
        date <= new Date().toISOString().slice(0, 10) &&
        price > 0 &&
        price < 1e10 &&
        Number.isSafeInteger(v) &&
        v >= 0 &&
        v < 1e13 &&
        (a === null || (a > 0 && a < 1e10)),
      "Invalid date, price or volume at " + where + ".",
    );
    return [date, price, v, a];
  }
  function ordered(rows, symbol) {
    rows.sort((a, b) => a[0].localeCompare(b[0]));
    check(rows.length > 0, "Empty series for " + symbol + ".");
    for (let i = 0; i < rows.length; i++) {
      check(!i || rows[i][0] !== rows[i - 1][0], "Duplicate date for " + symbol + ".");
      check(
        (rows[i][3] == null) === (rows[0][3] == null),
        "Use adjusted closes consistently for " + symbol + ".",
      );
    }
    return rows;
  }
  function fromCSV(text, market) {
    const lines = text
      .replace(/^\uFEFF/, "")
      .trim()
      .split(/\r?\n/);
    const columns = lines.shift()?.trim().toLowerCase();
    check(
      [header, header + ",sector", header + ",sector,adjusted_close"].includes(columns),
      "Unexpected header. Use the sample CSV and leave optional fields empty.",
    );
    check(lines.length <= 500000, "Split files larger than 500,000 rows.");
    const entries = new Map(),
      symbols = new Map();
    const length = columns.split(",").length;
    for (let i = 0; i < lines.length; i++) {
      if (!lines[i].trim()) continue;
      const row = lines[i].split(",").map((x) => x.trim());
      const [m, ccy, id, symbol, date, close, vol, status, sector = "", adj] = row;
      check(
        row.length === length && m === market && ccy === markets[market].currency,
        `Check columns, market and currency on row ${i + 2}.`,
      );
      check(
        /^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/.test(id) &&
          codePattern.test(symbol) &&
          ["active", "ended", "stale"].includes(status) &&
          /^[\p{L}\d &./()-]{0,50}$/u.test(sector) &&
          !/^[-.]/.test(sector),
        "Check the listing ID, ticker, sector and status on row " + (i + 2) + ".",
      );
      if (!entries.has(id)) {
        check(entries.size < 5000, "Limit each market to 5,000 listings.");
        entries.set(id, { id, symbol, status, sector, bars: [] });
      }
      const s = entries.get(id);
      check(
        s.symbol === symbol && s.status === status && s.sector === sector,
        "Inconsistent listing on row " + (i + 2) + ".",
      );
      s.bars.push(bar(date, close, vol, adj, "row " + (i + 2)));
    }
    check(entries.size, "The file contains no price records.");
    for (const stock of entries.values()) {
      ordered(stock.bars, stock.symbol);
      const prior = symbols.get(stock.symbol) || [];
      check(
        prior.every((p) => p.bars.at(-1)[0] < stock.bars[0][0] || stock.bars.at(-1)[0] < p.bars[0][0]),
        "Overlapping listing IDs for " + stock.symbol + ".",
      );
      symbols.set(stock.symbol, [...prior, stock]);
    }
    return { market, source: "csv", stocks: [...entries.values()] };
  }
  function history(market, packet) {
    check(packet.length > 0, "No series received.");
    return {
      market,
      source: "api",
      stocks: packet.map(({ symbol, rows, sector = "" }) => {
        check(codePattern.test(symbol), "Invalid feed symbol.");
        return {
          id: market + "-" + symbol,
          symbol,
          sector,
          status: "active",
          bars: ordered(
            rows.map((row) => bar(row[0], row[1], row[2], row[3], symbol)),
            symbol,
          ),
        };
      }),
    };
  }
  function validateRefresh(previous, next) {
    check(
      previous.market === next.market && previous.source === next.source,
      "Choose the same market and source.",
    );
    const current = new Map(next.stocks.map((x) => [x.id, x]));
    for (const old of previous.stocks) {
      const stock = current.get(old.id);
      check(
        stock?.symbol === old.symbol,
        "Missing or changed listing " + old.symbol + ". Save as a new universe instead.",
      );
      const dates = new Set(stock.bars.map((b) => b[0]));
      check(
        old.bars.every((b) => dates.has(b[0])),
        "History would be lost for " + old.symbol + ". Save separately.",
      );
      check(old.bars[0][3] === null || stock.bars[0][3] !== null, "Adjusted closes would be lost.");
    }
  }
  function toCSV(data) {
    const lines = [header + ",sector,adjusted_close"];
    for (const s of data.stocks)
      for (const [d, c, v, a] of s.bars)
        lines.push(
          [
            data.market,
            markets[data.market].currency,
            s.id,
            s.symbol,
            d,
            c,
            v,
            s.status,
            s.sector,
            a ?? "",
          ].join(","),
        );
    return lines.join("\r\n") + "\r\n";
  }
  // Deterministic simulated listings, including entrants and later exits.
  // Never read from a provider or the user's own market to produce these bars.
  function demo(market) {
    const days = [];
    for (let n = Date.UTC(2021, 5, 1); n <= Date.UTC(2026, 11, 18); n += 86400000) {
      const date = new Date(n);
      if (date.getUTCDay() % 6) days.push(date.toISOString().slice(0, 10));
    }
    const stocks = [];
    const sectors = [
      "Industrials",
      "Technology",
      "Utilities",
      "Financials",
      "Energy",
      "Health care",
      "Materials",
      "Consumer",
    ];
    const round = (n) => Math.round(n * 100) / 100;
    for (let i = 0; i <= 72; i++) {
      let seed = 1051703 + i * 4903 + (market === "US" ? 801 : 0);
      const random = () => {
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        return seed / 4294967296;
      };
      const symbol = i
        ? (market === "US" ? "U" : "P") + String(i).padStart(3, "0")
        : markets[market].benchmark;
      const start = i >= 57 ? 450 + (i - 57) * 38 : 0;
      const end = i > 0 && i <= 56 && i % 3 === 0 ? 460 + ((i * 17) % 920) : days.length;
      const bars = [];
      let price = i ? 35 + random() * 80 : 150;
      const vol = 300000 + 1200000 * random();
      for (let j = start; j < end; j++) {
        const drift = i ? Math.sin(j / 48 + i * 0.73) * 0.0025 : 0.00015;
        let move = drift + (random() - 0.5) * (i ? 0.035 : 0.012);
        if (!i && j >= end - 6) move = 0.002;
        price = Math.max(9, price * (1 + move));
        bars.push([days[j], round(price), Math.floor(vol * (0.62 + random() * 0.76)), null]);
      }
      stocks.push({
        id: "TEST-" + symbol,
        symbol,
        sector: i ? sectors[(i - 1) % 8] : "Index proxy",
        status: end === days.length ? "active" : "ended",
        bars,
      });
    }
    return {
      market,
      source: "demo",
      name: (market === "US" ? "US" : "Paris") + " practice",
      id: "demo-" + market,
      stocks,
    };
  }
  return { demo, markets, fromCSV, toCSV, tickers, history, validateRefresh, dayOK };
})(typeof module !== "undefined" ? require("./core.js") : Quant);
if (typeof module !== "undefined") module.exports = MarketData;
