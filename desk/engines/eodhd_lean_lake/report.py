"""One self-contained HTML report from one or more LEAN backtest result files, with a data-quality panel."""
from __future__ import annotations

import datetime as dt
import json
from html import escape
from pathlib import Path

from .svg import line_chart

STATS = ["Start Equity", "End Equity", "Net Profit", "Compounding Annual Return", "Drawdown",
         "Annual Standard Deviation", "Sharpe Ratio", "Total Orders", "Total Fees", "Portfolio Turnover"]
SIGNUP = "https://eodhd.com/pricing?via=slmar"


def load_run(path: Path, label: str | None = None) -> dict:
    """Daily equity, drawdown, statistics and filled orders from a LEAN result JSON."""
    raw = json.loads(path.read_text())
    series = raw.get("charts", {}).get("Strategy Equity", {}).get("series", {}).get("Equity", {}).get("values") or []
    daily: dict[dt.date, float] = {}
    for row in series:
        if isinstance(row, list) and len(row) >= 2:
            daily[dt.datetime.fromtimestamp(row[0], dt.timezone.utc).date()] = float(row[-1])
    equity = sorted(daily.items())
    peak, drawdown = 0.0, []
    for d, v in equity:
        peak = max(peak, v)
        drawdown.append((d, (v / peak - 1) * 100 if peak else 0.0))
    orders = []
    for o in (raw.get("orders") or {}).values():
        if o.get("status") != 3:  # filled only
            continue
        orders.append(dict(date=str(o.get("lastFillTime") or o.get("time", ""))[:10], symbol=o["symbol"]["value"],
                           quantity=o["quantity"], price=o["price"], value=o["quantity"] * o["price"],
                           currency=o.get("priceCurrency", ""), tag=o.get("tag") or ""))
    orders.sort(key=lambda o: o["date"])
    return dict(label=label or path.stem, equity=equity, drawdown=drawdown, stats=raw.get("statistics") or {}, orders=orders)


def yearly_returns(equity: list[tuple[dt.date, float]]) -> dict[int, float]:
    out, prev = {}, None
    for year in sorted({d.year for d, _ in equity}):
        last = [v for d, v in equity if d.year == year][-1]
        start = prev if prev is not None else equity[0][1]
        out[year] = (last / start - 1) * 100 if start else 0.0
        prev = last
    return out


def delistings(run: dict) -> list[tuple[dt.date, str]]:
    return [(dt.date.fromisoformat(o["date"]), o["symbol"])
            for o in run["orders"] if "delist" in o["tag"].lower()]


def _stats_table(runs: list[dict]) -> str:
    head = "".join(f"<th>{escape(r['label'])}</th>" for r in runs)
    rows = "".join(f"<tr><td>{escape(k)}</td>" + "".join(f"<td>{escape(str(r['stats'].get(k, '')))}</td>" for r in runs) + "</tr>"
                   for k in STATS if any(k in r["stats"] for r in runs))
    return f"<table><tr><th></th>{head}</tr>{rows}</table>"


def _yearly_table(runs: list[dict]) -> str:
    per = [yearly_returns(r["equity"]) for r in runs]
    years = sorted({y for p in per for y in p})
    head = "".join(f"<th>{escape(r['label'])}</th>" for r in runs)
    cell = lambda v: "<td></td>" if v is None else f"<td class='{'pos' if v >= 0 else 'neg'}'>{v:+.1f}%</td>"
    rows = "".join(f"<tr><td>{y}</td>" + "".join(cell(p.get(y)) for p in per) + "</tr>" for y in years)
    return f"<table><tr><th>Year</th>{head}</tr>{rows}</table>"


def _orders_table(run: dict, limit: int = 200) -> str:
    rows = "".join(
        f"<tr><td>{escape(o['date'])}</td><td>{escape(o['symbol'])}</td><td>{'Buy' if o['quantity'] > 0 else 'Sell'}</td>"
        f"<td class='num'>{abs(o['quantity']):,.0f}</td><td class='num'>{o['price']:,.2f}</td>"
        f"<td class='num'>{abs(o['value']):,.0f} {escape(o['currency'])}</td><td>{escape(o['tag'])}</td></tr>"
        for o in run["orders"][:limit])
    more = f"<p class='muted'>{len(run['orders']) - limit} more trades not shown.</p>" if len(run["orders"]) > limit else ""
    return ("<table><tr><th>Date</th><th>Symbol</th><th>Side</th><th>Shares</th><th>Price</th><th>Value</th><th>Note</th></tr>"
            f"{rows}</table>{more}")


def _quality(manifest: dict | None) -> str:
    if not manifest:
        return "<p class='muted'>No manifest given: run with --manifest to show how the data was built.</p>"
    tickers = manifest.get("tickers", [])
    ok = [t for t in tickers if t.get("status") == "ok"]
    failed = [t for t in tickers if t.get("status") != "ok"]
    repairs: dict = {}
    for t in ok:
        for c in t.get("companies", []):
            for k, n in c.get("repairs", {}).items():
                repairs[k] = repairs.get(k, 0) + n
    reused = sum(len(t.get("companies", [])) > 1 for t in ok)
    items = [f"<li>{len(ok)} tickers built from EODHD, {sum(bool(t.get('delisted')) for t in ok)} of them delisted.</li>",
             "<li>Adjusted from declared splits and dividends; defects repaired rather than dropped"
             + (": " + ", ".join(f"{escape(k.replace('_', ' '))} {n}" for k, n in sorted(repairs.items()) if k != "unreliable") if repairs else "")
             + ".</li>"]
    if reused:
        items.append(f"<li>{reused} tickers were used by more than one company over time; each company is a separate LEAN security.</li>")
    unreliable = [t for t in ok if t.get("unreliable")]
    if unreliable:
        items.append(f"<li class='warn'>{len(unreliable)} kept in the data but never selected (more than 5% of bars repaired): "
                     + ", ".join(escape(t["symbol"]) for t in unreliable[:30]) + (" and more" if len(unreliable) > 30 else "") + ".</li>")
    if failed:
        items.append(f"<li class='warn'>{len(failed)} not built: " + ", ".join(escape(f"{t['symbol']} ({t.get('status')})") for t in failed[:20]) + "</li>")
    return "<ul>" + "".join(items) + "</ul>"


CSS = """body{background:#0f1216;color:#d8dee6;font:14px/1.5 system-ui,sans-serif;margin:0;padding:24px 32px;max-width:1000px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;color:#fff}.muted{color:#8a96a3}
table{border-collapse:collapse;margin:8px 0}td,th{padding:4px 10px;border-bottom:1px solid #222a33;text-align:left}
th{color:#8a96a3;font-weight:600}.num{text-align:right}.pos{color:#6fcf97}.neg{color:#eb5757}.warn{color:#f2c94c}
.chart{width:100%;height:auto;background:#141920;border:1px solid #222a33;border-radius:6px}
.grid{stroke:#222a33}.axis{fill:#8a96a3;font-size:11px}.marker{stroke:#eb5757;stroke-dasharray:4 3}
.marker-label{fill:#eb5757;font-size:11px}.legend span{margin-right:18px}.legend i{display:inline-block;width:12px;height:3px;margin-right:6px;vertical-align:middle}
footer{margin-top:32px;color:#8a96a3;font-size:12px}a{color:#4ea1ff}"""


def render(runs: list[dict], title: str, manifest: dict | None = None, note: str = "") -> str:
    markers = sorted({m for r in runs for m in delistings(r)})
    first, last = min(r["equity"][0][0] for r in runs), max(r["equity"][-1][0] for r in runs)
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{escape(title)}</title><style>{CSS}</style></head><body>",
             f"<h1>{escape(title)}</h1><p class='muted'>LEAN backtest, {first} to {last}. {escape(note)}</p>",
             "<h2>Equity</h2>", line_chart([(r["label"], r["equity"]) for r in runs], markers=markers),
             "<p class='muted'>Red dashed lines: positions LEAN closed because the stock was delisted.</p>" if markers else "",
             "<h2>Drawdown</h2>", line_chart([(r["label"], r["drawdown"]) for r in runs], fmt=lambda v: f"{v:.0f}%", floor_zero=True),
             "<h2>Statistics</h2>", _stats_table(runs), "<h2>Yearly returns</h2>", _yearly_table(runs),
             "<h2>Data quality</h2>", _quality(manifest)]
    for r in runs:
        parts += [f"<h2>Trades: {escape(r['label'])}</h2>", _orders_table(r)]
    parts.append("<footer>Built with EODHD data and eodhd-lean-lake. This historical simulation is for research only. "
                 f"<a href='{SIGNUP}'>EODHD plans</a> is an affiliate link. The author may earn a commission on eligible subscriptions.</footer></body></html>")
    return "".join(parts)


def write_report(results: list[tuple[Path, str | None]], out: Path, title: str, manifest: Path | None = None, note: str = "") -> Path:
    runs = [load_run(path, label) for path, label in results]
    runs = [r for r in runs if r["equity"]]
    if not runs:
        raise ValueError("no equity curve found in the given LEAN result files")
    out.write_text(render(runs, title, json.loads(manifest.read_text()) if manifest else None, note))
    return out
