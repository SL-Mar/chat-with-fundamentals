"""End-of-session, price-only rankings. No short orders or assumed stock loan."""

import math
import statistics
from paper_fund import market

BASKET_SIZE = 5


def liquidity(rows, minimum_price):
    """20 consecutive valid closes. Use a robust turnover floor and recent volume."""
    if len(rows) != 20 or any(
        flag
        or not math.isfinite(close)
        or not math.isfinite(volume)
        or close <= 0
        or volume <= 0
        for close, volume, flag in rows
    ):
        return None
    price, volume, _ = rows[-1]
    traded = [c * v for c, v, _ in rows]
    volumes = [v for _, v, _ in rows]
    median = statistics.median(traded)
    adv = statistics.mean(volumes)
    if (
        price < max(5, minimum_price)
        or median < 5_000_000
        or statistics.median(volumes) < 50_000
        or traded[-1] < 1_000_000
    ):
        return None
    return dict(
        turnover=round(median),
        adv=round(adv),
        lastVolume=int(volume),
        shareLimit=math.floor(min(adv, volume) * 0.001),
    )


def baskets(lake, fund, days, risk, nav, cash, fr, held):
    latest = days[-1]
    if len(days) < 22:
        return [], []
    members = {
        code
        for code, rank in lake.universe(latest[:7]).items()
        if rank <= fund.universe.top
    }
    members -= (
        set(fund.restricted)
        | {fund.benchmark}
        | market.untrusted(lake, days[-22], latest)
    )
    members -= {
        row[0]
        for row in lake.db.execute(
            "SELECT DISTINCT code FROM splits WHERE date>? AND date<=?",
            (days[-22], latest),
        )
    }
    monthly = market.total_returns(lake, members, days[-22:], slack=0)
    weekly = market.total_returns(lake, members, days[-6:], slack=0)
    sectors = dict(lake.db.execute("SELECT code,sector FROM sector"))
    weights = risk.get("weights", {})
    # The two baskets are alternatives. Never count proceeds from selling borrowed shares.
    budget = max(0, min(nav * min(fund.limits.name, 0.03), cash * 0.5 / BASKET_SIZE))

    def select(short):
        chosen = []
        counts = {}
        ordered = sorted(
            monthly,
            key=lambda code: (
                short and weekly.get(code, 0) >= 0,
                monthly[code] if short else -monthly[code],
                code,
            ),
        )
        for code in ordered:
            if short:
                if (
                    monthly[code] >= -0.00005
                    or code not in weekly
                    or weights.get(code, 0) > 0
                    or held.get(code, 0) > 0
                ):
                    continue
            elif (
                monthly[code] <= 0.00005
                or weights.get(code, 0) <= 0
                or risk.get("brake") == "flat"
                or risk.get("verdict") not in ("pass", "cut")
            ):
                continue
            sector = sectors.get(code)
            if sector and counts.get(sector, 0) >= 2:
                continue
            rows = lake.db.execute(
                "SELECT date,close,volume,flag FROM bars WHERE code=? AND date BETWEEN ? AND ? ORDER BY date",
                (code, days[-20], latest),
            ).fetchall()
            if [r[0] for r in rows] != days[-20:]:
                continue
            quality = liquidity([r[1:] for r in rows], fund.universe.min_price)
            if not quality or quality["shareLimit"] < 1:
                continue
            price = rows[-1][1]
            shares = min(quality["shareLimit"], math.floor(budget / price))
            name = dict(
                symbol=code + (".PA" if fr else ".US"),
                price=price,
                recent=market.closes(lake, code, latest, 22),
                momentum=round(100 * monthly[code], 2),
                weekMove=round(100 * weekly.get(code, 0), 2),
                liquidity=quality,
                cap=round(budget, 2),
                paperShares=shares,
                sector=sector,
            )
            if not short:
                name["weight"] = round(100 * weights[code], 2)
            chosen.append(name)
            counts[sector] = counts.get(sector, 0) + 1
            if len(chosen) == BASKET_SIZE:
                break
        return chosen

    return select(False), select(True)
