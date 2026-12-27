"""Status page: one static, self-contained HTML file. Everything shown is escaped."""
from __future__ import annotations

from html import escape

from eodhd_lean_lake.client import SIGNUP

from . import market
from .config import Fund
from .desk.ledger import Ledger
from .journal import Journal
from .lake import Lake

STYLE = ("body{background:#0f1620;color:#dbe3ee;font:14px/1.45 Inter,Helvetica,Arial,sans-serif;margin:24px auto;"
         "max-width:980px;padding:0 16px}h1{font-size:22px;margin:0}h2{font-size:15px;margin:22px 0 6px;color:#9fb0c5}"
         "table{border-collapse:collapse;width:100%}td,th{padding:4px 8px;border-bottom:1px solid #243244;text-align:left}"
         "td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.k{display:flex;gap:28px;flex-wrap:wrap;margin:14px 0}"
         ".cta{background:#16304d;border:1px solid #2f5f95;border-radius:8px;padding:12px 16px;margin:16px 0}"
         ".cta a{color:#fff;font-weight:700;font-size:16px}.cta span{color:#9fb0c5;font-size:12px}"
         ".steps{display:flex;gap:6px;flex-wrap:wrap}.steps div{flex:1 1 105px;border-radius:6px;padding:7px 9px;"
         "background:#1a2636;border-left:4px solid #4b5b70;font-size:12px;color:#9fb0c5}.steps b{display:block;color:#fff;"
         "font-size:13px}.steps .ok{border-color:#4fbf7a}.steps .cut{border-color:#e0a83a}.steps .stop{border-color:#ff6b6b}"
         "details{margin:4px 0;background:#141d2a;border-radius:6px;padding:6px 10px}summary{cursor:pointer;color:#fff}"
         "li{margin:2px 0}code{color:#b9d4ff}"
         ".k div{font-size:12px;color:#9fb0c5}.k b{display:block;font-size:20px;color:#fff}svg{width:100%;height:auto;"
         "background:#141d2a;border-radius:6px}.m{color:#9fb0c5}.bad{color:#ff8f8f}p{margin:6px 0}")


def _curve(values: list[float]) -> str:
    if len(values) < 2:
        return "<p class=m>Not enough sessions for a curve yet.</p>"
    low, high = min(values), max(values)
    span = (high - low) or 1.0
    points = " ".join(f"{8 + 944 * i / (len(values) - 1):.1f},{172 - 160 * (v - low) / span:.1f}" for i, v in enumerate(values))
    return (f'<svg viewBox="0 0 960 180" role="img" aria-label="Fund value"><polyline points="{points}" fill="none" '
            f'stroke="#6fb1ff" stroke-width="2"/></svg>')


def _summary(entry: dict) -> str:
    body, kind = entry["body"], entry["kind"]
    if kind == "orders.frozen":
        return f"{body['count']} orders frozen, {body['sha256'][:12]}"
    if kind == "risk.decision":
        return f"{body['verdict']}, brake {body['brake']}, {len(body['limits'])} limits applied"
    if kind == "acct.nav":
        return f"value {body['value']:,.0f}, day {body['ret']:+.2%}"
    if kind == "exec.fill":
        return f"{len(body['fills'])} filled, {len(body['unfilled'])} not filled"
    if kind == "pod.scale":
        return f"exposure scale {body['scale']}"
    if kind in ("cycle.stopped", "cycle.skipped"):
        return str(body.get("reason", ""))
    if kind == "compliance.proof":
        return f"{body['result']} ({len(body['checks'])} checks)"
    if kind == "pod.targets":
        return f"{len(body['targets'])} names"
    if kind == "analyst.note":
        return f"{body['symbol']}: {body['flag']}"
    return ""


NOTES = {"live": "", "simulated": "Simulated book: nothing was decided in advance. ",
         "demo": "Demonstration on invented prices: no real company, no real result. "}
STEPS = (("Data", ("data.event", "data.replayed")), ("Settle", ("acct.nav",)), ("Strategies", ("pod.scale",)),
         ("Notes", ("analyst.note",)), ("Proposal", ("pm.book",)), ("Risk", ("risk.decision",)),
         ("Compliance", ("compliance.proof",)), ("Freeze", ("orders.frozen",)))


def _cta(lead: str) -> str:
    return (f'<div class=cta>{escape(lead)} <a href="{escape(SIGNUP)}" rel="sponsored noopener">Compare EODHD APIs plans for '
            "real data</a><br><span>Ad · Affiliate link · the author may earn a commission if you subscribe. "
            "Keep your key private. The client sends it to EODHD APIs for authentication.</span></div>")


def _steps(entries: list[dict], date: str) -> str:
    """The night's cycle, desk by desk: green passed, amber cut, red stopped, grey not run."""
    night = [e for e in entries if e["cycle"] == date]
    stopped = next((e for e in reversed(night) if e["kind"] == "cycle.stopped"), None)
    cards, halted = [], False
    for name, kinds in STEPS:
        entry = next((e for e in reversed(night) if e["kind"] in kinds), None)
        if entry is None:
            first_missing = stopped is not None and not halted and name != "Notes"
            halted = halted or first_missing
            text, tone = (stopped["body"]["reason"], "stop") if first_missing else ("not run", "")
        else:
            body = entry["body"]
            tone = {"cut": "cut", "refuse": "stop", "fail": "stop"}.get(body.get("verdict") or body.get("result"), "ok")
            text = _summary(entry) or "done"
        cards.append(f"<div class={tone or 'off'}><b>{escape(name)}</b>{escape(text[:90])}</div>")
    return "<div class=steps>" + "".join(cards) + "</div>"


def _sources(fund: Fund, entries: list[dict], date: str, demo: bool) -> str:
    """What the night's decision was built from, call by call."""
    data = next((e["body"] for e in reversed(entries) if e["cycle"] == date and e["kind"] in ("data.event", "data.replayed")), {})
    exchange = fund.market.exchange
    rows = [("Daily prices of the whole exchange, delisted shares included", f"eod-bulk-last-day/{exchange}",
             f"{data.get('bars', 0):,} shares that session"),
            ("Splits and dividends", f"eod-bulk-last-day/{exchange}?type=splits, type=dividends", "every night"),
            ("Shares listed and delisted", f"exchange-symbol-list/{exchange}", "monthly"),
            ("Index fund for the trend and the hedge", f"eod/{fund.benchmark}.{exchange}", "once, then nightly")]
    if fund.overlay.long_yield:
        rows.append(("Yields for the curve and the return on cash", f"eod/{fund.overlay.long_yield}", "nightly"))
    if fund.pods.earnings_drift > 0:
        rows.append(("Earnings dates, actual and estimate", "calendar/earnings", "nightly"))
    rows += [("Sector of each share, for the sector limit", "fundamentals (General::Sector)", "once a share"),
             ("News for the Analyst (optional desk)", "news", "shares that moved")]
    body = "".join(f"<tr><td>{escape(a)}</td><td><code>{escape(b)}</code></td><td>{escape(c)}</td></tr>" for a, b, c in rows)
    lead = ("The demo uses invented prices. These are the inputs from EODHD APIs available for real markets."
            if demo else "The fund can use these inputs from EODHD APIs. Some depend on the strategy and market.")
    return (f"<h2>The data behind the decision</h2><p class=m>{escape(lead)}</p><table><tr><th>What</th>"
            f"<th>Endpoint on EODHD APIs</th><th>When</th></tr>{body}</table>")


def _why(fund: Fund, lake: Lake, journal: Journal, entries: list[dict]) -> str:
    """For the largest orders of the last frozen list: the chain of messages that produced each one."""
    frozen = next((e for e in reversed(entries) if e["kind"] == "orders.frozen" and e["body"]["orders"]), None)
    if frozen is None:
        return ""
    date, orders = frozen["cycle"], frozen["body"]["orders"]
    night = {e["kind"] + ":" + e["who"]: e for e in entries if e["cycle"] == date}
    book, decision = night.get("pm.book:pm"), night.get("risk.decision:risk")
    signals = next((e["body"]["detail"]["signals"] for e in reversed(entries) if e["who"] == "pod.momentum"
                    and e["kind"] == "pod.targets" and e["cycle"] <= date and e["body"]["detail"].get("rebalanced")), {})
    drift = night.get("pod.targets:pod.earnings_drift")
    prices = {code: bar.close for code, bar in market.day(lake, date).items()}
    largest = sorted(orders, key=lambda c: -abs(orders[c]) * prices.get(c, 0.0))[:5]
    out = [f"<h2>Why these orders: the five largest of {escape(date)}</h2><p class=m>Each order can be traced through "
           f"the journal, from the data to the frozen list {escape(frozen['id'])}.</p>"]
    for code in largest:
        lines = []
        if code == fund.benchmark:
            lines.append("Hedge: the macro overlay scales the exposure through the index fund.")
        if code in signals:
            lines.append(f"Momentum pod: 12-month return {signals[code][0]:+.0%} skipping the last month, rank {signals[code][1]}.")
        if drift and code in drift["body"]["detail"]["entries"]:
            lines.append(f"Earnings drift pod: earnings beat confirmed by the price, entered {drift['body']['detail']['entries'][code]}.")
        if book and decision:
            lines.append(f"Portfolio manager ({book['id']}): target {book['body']['weights'].get(code, 0):.2%} of the fund. "
                         f"Risk manager ({decision['id']}): {decision['body']['weights'].get(code, 0):.2%} allowed.")
            lines += [f"Limit applied: {item['limit']}, {item['action']}." for item in decision["body"]["limits"]
                      if item.get("code") == code]
        lines.append(f"Frozen before the next open: {'buy' if orders[code] > 0 else 'sell'} {abs(orders[code]):,} shares.")
        items = "".join(f"<li>{escape(line)}</li>" for line in lines)
        out.append(f"<details><summary>{'Buy' if orders[code] > 0 else 'Sell'} {abs(orders[code]):,} {escape(code)}</summary>"
                   f"<ul>{items}</ul></details>")
    return "".join(out)


def render(fund: Fund, lake: Lake, ledger: Ledger, journal: Journal, mode: str) -> str:
    """The page of a book. `mode` is live, simulated or demo."""
    navs, entries = ledger.navs(), journal.entries()
    last = {kind: journal.last(kind) for kind in ("pm.book", "risk.decision", "pod.scale", "orders.frozen", "cycle.stopped")}
    out = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>SLMar Quant · {escape(fund.name)}</title>"
           f"<style>{STYLE}</style></head><body><h1>SLMar Quant · {escape(fund.name.upper())}</h1>"
           f"<p class=m>{escape(NOTES[mode])}Paper money only. Not investment advice.</p>",
           '<p><a href="floor.html" style="color:#6fb1ff;font-weight:700">Watch the desks work: replay every message</a></p>']
    if mode == "demo":
        out.append('<p><a href="universe.html" style="color:#6fb1ff">Open universe builder</a></p>')
    if not navs:
        return "".join([*out, "<p>No session booked yet.</p></body></html>"])
    date, value = navs[-1]
    cash, long, short = ledger.db.execute("SELECT cash, long, short FROM nav WHERE date = ?", (date,)).fetchone()
    risk, scale = last["risk.decision"], last["pod.scale"]
    allocation = journal.last("allocation.applied")
    tiles = [("Value", f"{value:,.0f} {fund.market.currency}"), ("Since the start", f"{value / navs[0][1] - 1:+.2%}"),
             ("Long book", f"{long / value:.0%}"), ("Hedge", f"{short / value:.0%}"), ("Cash", f"{cash / value:.0%}"),
             ("Regime", allocation["body"]["regime"] if allocation["cycle"] == date else "pending") if allocation else
             ("Exposure scale", f"{scale['body']['scale']:.1f}" if scale else "n/a"),
             ("Brake", risk["body"]["brake"] if risk else "n/a"), ("As of", date)]
    out.append("<div class=k>" + "".join(f"<div>{escape(k)}<b>{escape(v)}</b></div>" for k, v in tiles) + "</div>")
    stopped, frozen = last["cycle.stopped"], last["orders.frozen"]
    if stopped and (not frozen or stopped["id"] > frozen["id"]):
        out.append(f"<p class=bad>Last cycle stopped by {escape(stopped['body']['desk'])}: {escape(stopped['body']['reason'])}</p>")
    if allocation and allocation["cycle"] == date:
        plan = allocation["body"]
        out.append(f"<h2>Strategy budget · {escape(plan['mode'])}</h2><p>Low beta {plan['low_beta']:.1%} · "
                   f"Momentum {plan['momentum']:.1%} · Cash {plan['cash']:.0%} · "
                   f"Breakout reserve held in cash {plan['breakout_reserve']:.0%}. Before gross and risk limits.</p>")
    out.append(_curve([v for _, v in navs]))
    out.append(f"<h2>The cycle of {escape(entries[-1]['cycle'])}, desk by desk</h2>" + _steps(entries, entries[-1]["cycle"]))
    if last["pm.book"]:
        out.append(f"<h2>Portfolio manager's proposal, {escape(last['pm.book']['cycle'])}</h2><p>{escape(last['pm.book']['body']['memo'])}</p>")
    if risk and risk["cycle"] == date and "projected" in risk["body"] and risk["body"]["verdict"] != "refuse":
        decision = risk["body"]
        var = "unavailable" if decision["var"] is None else f"{decision['var']:.2%}"
        out.append(f"<h2>Next open at current marks</h2><p>Net target {sum(decision['weights'].values()):.2%}, "
                   f"projected net {sum(decision['projected'].values()):.2%}. "
                   f"One-day 95% historical VaR on projected holdings {var}. Actual fills may differ.</p>")
    if risk and risk["body"]["limits"]:
        counts: dict[str, int] = {}
        for item in risk["body"]["limits"]:
            counts[item["limit"]] = counts.get(item["limit"], 0) + 1
        out.append("<h2>Risk manager</h2><p>" + escape(
            f"Verdict {risk['body']['verdict']}: {len(risk['body']['orders'])} orders allowed. Limits applied: "
            + ", ".join(f"{k} ({n})" for k, n in sorted(counts.items()))) + ".</p>")
    held = sorted(((shares * (market.last_close(lake, code, date) or ("", 0.0))[1], code, shares)
                   for code, shares in ledger.positions().items()), reverse=True)
    rows = "".join(f"<tr><td>{escape(code)}</td><td class=n>{shares:,.0f}</td><td class=n>{worth:,.0f}</td>"
                   f"<td class=n>{worth / value:.2%}</td></tr>" for worth, code, shares in held[:15] + held[15:][-1:])
    out.append(f"<h2>Positions ({len(held)}): the fifteen largest and the smallest</h2><table><tr><th>Share</th>"
               f"<th class=n>Shares</th><th class=n>Worth</th><th class=n>Part</th></tr>{rows}</table>")
    out.append(_why(fund, lake, journal, entries))
    out.append(_sources(fund, entries, entries[-1]["cycle"], mode == "demo"))
    lines = "".join(f"<tr><td>{escape(e['id'])}</td><td>{escape(e['cycle'])}</td><td>{escape(e['who'])}</td>"
                    f"<td>{escape(e['kind'])}</td><td>{escape(_summary(e))}</td></tr>" for e in entries[-10:])
    out.append(f"<h2>Journal: last lines of {len(entries)}</h2><table><tr><th>Id</th><th>Session</th><th>Desk</th>"
               f"<th>Message</th><th></th></tr>{lines}</table>")
    out.append(_cta("Every decision above is replayable from the journal.") + "</body></html>")
    return "".join(out)
