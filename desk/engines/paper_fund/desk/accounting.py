"""Fund accountant: settles the frozen orders, applies corporate actions, values the fund, and checks itself."""
from __future__ import annotations

import datetime as dt
import math

from .. import market
from ..config import Fund
from ..lake import Lake
from . import execution
from .ledger import Ledger

STALE_DAYS = 20       # calendar days without a bar: the company has gone
HAIRCUT = 0.30        # loss applied after a collapse (last close under 1, or under half its one-year high)
TOLERANCE = 0.01


class AccountingStop(RuntimeError):
    pass


def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _delist(lake: Lake, ledger: Ledger, date: str, bars: dict) -> list[str]:
    gone = []
    for code, shares in ledger.positions().items():
        last = market.last_close(lake, code, date)
        if code in bars or last is None or _days(last[0], date) <= STALE_DAYS:
            continue
        collapsed = last[1] < 1 or last[1] < 0.5 * market.high(lake, code, last[0], 252)
        price = last[1] * (1 - HAIRCUT) if collapsed else last[1]
        ledger.post(date, "delist", code, -shares, price, shares * price)
        gone.append(code)
    return gone


def value(lake: Lake, ledger: Ledger, date: str) -> tuple[float, float, float]:
    """Long and short market value at the last close up to the date, and the cash."""
    long = short = 0.0
    for code, shares in ledger.positions().items():
        last = market.last_close(lake, code, date)
        if last is None:
            raise AccountingStop(f"no price for {code}")
        long, short = long + max(shares, 0) * last[1], short + min(shares, 0) * last[1]
    return long, short, ledger.cash()


def settle(fund: Fund, lake: Lake, ledger: Ledger, date: str, orders: dict[str, int], *,
           source: str = "", overnight: float | None = None) -> tuple[dict, dict]:
    """Book one session. Returns the bodies of the exec.fill and acct.nav messages; all or nothing."""
    bars, (splits, dividends) = market.day(lake, date), market.actions(lake, date)
    ranks, navs = lake.universe(date[:7]), ledger.navs()
    with ledger.db:
        ledger.db.execute("BEGIN IMMEDIATE")
        if source and (saved := ledger.settled(date, source)):
            row = ledger.db.execute("SELECT value,cash,long,short,ret FROM nav WHERE date=?", (date,)).fetchone()
            positions, cash = ledger.replay()
            if (not row or list(row) != saved[1]["exact"] or positions != ledger.positions()
                    or abs(cash - ledger.cash()) > TOLERANCE or abs(cash - row[1]) > TOLERANCE):
                raise AccountingStop("settlement recovery found differing balances")
            return saved
        if navs and navs[-1][0] >= date:
            raise AccountingStop("settlement would rewrite the ledger")
        involved = set(orders) | ledger.positions().keys()
        if any(c in involved and bar.flag in ("split-mismatch", "identity") for c, bar in bars.items()):
            raise AccountingStop("unresolved split or identity, reconcile the session before continuing")
        if ledger.empty():
            ledger.post(date, "capital", cash=fund.capital)
        held = ledger.positions()
        for code in sorted(held.keys() & splits.keys()):
            ledger.post(date, "split", code, round(held[code] * splits[code]) - held[code])  # whole shares
        held = ledger.positions()
        paid = sorted(held.keys() & dividends.keys())
        for code in paid:
            ledger.post(date, "dividend", code, cash=held[code] * dividends[code])
        fills, unfilled = [], []
        for code, shares in sorted(orders.items()):
            done = execution.fill(fund, code, shares, bars.get(code), splits.get(code), ranks.get(code))
            if done is None:
                unfilled.append(code)
                continue
            ledger.post(date, "buy" if done.shares > 0 else "sell", code, done.shares, done.price,
                        -done.shares * done.price)
            ledger.post(date, "cost", code, cash=-done.cost)
            if done.tax:
                ledger.post(date, "tax", code, cash=-done.tax)
            fills.append([code, done.shares, done.price, round(done.cost + done.tax, 2)])
        delisted = _delist(lake, ledger, date, bars)
        long, short, cash = value(lake, ledger, date)
        carry = 0.0
        # A reference close can size the first orders before the cash is funded.
        if navs and not (fund.fund_at_open and len(navs) == 1):
            previous = navs[-1][0]
            years = _days(previous, date) / 365
            # The prior close financed the overnight interval, including weekends.
            prior_cash, prior_short = ledger.db.execute("SELECT cash,short FROM nav WHERE date=?", (previous,)).fetchone()
            rate = overnight
            if rate is None and fund.overlay.short_yield:
                rate = market.series_at(lake, fund.overlay.short_yield, previous)
            interest = prior_cash * (rate or 0.0) / 100 * years
            borrow = prior_short * fund.costs.borrow * years
            if interest:
                ledger.post(date, "interest", cash=interest)
            if borrow:
                ledger.post(date, "borrow", cash=borrow)
            carry, cash = interest + borrow, ledger.cash()
        total = cash + long + short
        ret = total / navs[-1][1] - 1 if navs else 0.0
        ledger.record_nav(date, total, cash, long, short, ret)
        again, cash_again = ledger.replay()
        now = ledger.positions()
        # Revalue independently of value(), using the entry ledger and a separate price query.
        marks = {}
        for code in sorted(now.keys() | again.keys()):
            row = lake.db.execute("SELECT date,close FROM bars WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1",
                                  (code, date)).fetchone()
            if not row:
                raise AccountingStop(f"no independent mark for {code}")
            marks[code] = list(row)
        longs = math.fsum(max(0, n) * marks[c][1] for c, n in again.items())
        shorts = math.fsum(min(0, n) * marks[c][1] for c, n in again.items())
        gap = max(abs(total - (cash_again + longs + shorts)), abs(cash - cash_again),
                  abs(long - longs), abs(short - shorts),
                  sum(abs(now.get(c, 0) - again.get(c, 0)) * marks[c][1] for c in marks))
        if not math.isfinite(gap) or gap > TOLERANCE:
            raise AccountingStop(f"the two computations differ by {gap:.2f}")
        postings = [list(row) for row in ledger.db.execute(
            "SELECT kind,code,shares,price,cash FROM entries WHERE date=? ORDER BY id", (date,))]
        execution_body = {"date": date, "fills": fills, "unfilled": unfilled}
        nav = {"date": date, "value": round(total, 2), "cash": round(cash, 2), "long": round(long, 2),
               "short": round(short, 2), "ret": round(ret, 6), "positions": len(now),
               "splits": len(held.keys() & splits.keys()), "dividends": len(paid),
               "delisted": delisted, "carry": round(carry, 2), "recon": round(gap, 4),
               "postings": postings, "marks": marks, "exact": [total, cash, long, short, ret]}
        if source:
            ledger.remember(date, source, execution_body, nav)
    return execution_body, nav
