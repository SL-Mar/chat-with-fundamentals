"""Read the existing EODHD market and published universe. Never open private user documents."""

import datetime as dt
import json
import math
import os
from pathlib import Path
import sys
from cryptography.fernet import Fernet


def emit(item):
    print(json.dumps(item, separators=(",", ":"), allow_nan=False))


def read(root, name):
    assert name in ("market", "lab-universe")
    return json.loads(
        Fernet((root / "store.key").read_bytes()).decrypt(
            (root / (name + ".enc")).read_bytes()
        )
    )


def clean(row):
    d = str(row["date"])
    if str(dt.date.fromisoformat(d)) != d:
        raise ValueError()
    o, h, l, c, a = (
        float(row[k]) for k in ("open", "high", "low", "close", "adjusted_close")
    )
    v = float(row["volume"])
    if not (
        0 < l <= min(o, c)
        and max(o, c) <= h < 1e10
        and 0 < a < 1e10
        and 0 <= v < 2**53
        and v.is_integer()
        and all(map(math.isfinite, (o, h, l, c, a)))
    ):
        raise ValueError()
    return dict(date=d, open=o, high=h, low=l, close=c, adjusted_close=a, volume=int(v))


def main():
    root = Path(
        os.environ.get(
            "SLMAR_QUANT_SNAPSHOT_DIR", Path.home() / ".local/share/slmar-quant/snapshots"
        )
    )
    universe = read(root, "lab-universe")
    doc = read(root, "market")
    symbols = sorted(set(universe["us"] + universe["fr"] + ["SPY.US"]))
    assets = doc["assets"]
    fx = assets.get("EURUSD.FOREX") or {}
    emit(
        dict(
            updated=doc["updated_at"],
            as_of=universe["as_of"],
            symbols=len(symbols),
            fx=fx.get("price"),
            fx_date=fx.get("price_date"),
        )
    )
    for symbol in symbols:
        asset = assets.get(symbol, {})
        if asset.get("currency") not in ("EUR", "USD") or not symbol.endswith(
            (".US", ".PA")
        ):
            continue
        if asset.get("kind") != "Common Stock" and symbol != "SPY.US":
            continue
        hist = doc["histories"].get(symbol, [])
        good = {}
        invalid = 0
        recent_bad = False
        for ix, row in enumerate(hist):
            try:
                bar = clean(row)
                if bar["date"] in good:
                    raise ValueError()
                good[bar["date"]] = bar
            except (ValueError, TypeError, KeyError, OverflowError):
                invalid += 1
                recent_bad |= ix >= len(hist) - 200
        if not good:
            continue
        fields = (
            "pe",
            "pe_forward",
            "pb",
            "ps",
            "ev_ebitda",
            "fcf_yield",
            "forward_eps_growth",
            "revenue_growth",
            "earnings_growth",
            "operating_margin",
            "roe",
            "profit_margin",
            "net_revisions",
            "surprise_mean",
        )
        metrics = asset.get("metrics") or {}
        fund = {
            k: metrics[k]
            for k in fields
            if isinstance(metrics.get(k), (float, int)) and math.isfinite(metrics[k])
        }
        meta = {
            k: asset.get(k)
            for k in (
                "name",
                "sector",
                "industry",
                "exchange",
                "fundamentals_date",
                "market_cap",
            )
        }
        years = []
        for row in asset.get("annual") or []:
            if not isinstance(row, dict) or not row.get("date"):
                continue
            y = {
                k: row[k]
                for k in (
                    "revenue",
                    "earnings",
                    "free_cash",
                    "operating_cash",
                    "operating_income",
                    "debt",
                    "cash",
                    "shares",
                )
                if isinstance(row.get(k), (float, int)) and math.isfinite(row[k])
            }
            y.update(
                date=str(row["date"])[:10],
                currency=str(row.get("currency") or asset["currency"])[:3],
            )
            years.append(y)
        meta.update(
            annual=sorted(years, key=lambda y: y["date"])[-5:],
            fund=fund,
            invalid=invalid,
            recent_bad=recent_bad or symbol in doc.get("errors", {}),
        )
        emit(
            dict(
                symbol=symbol,
                currency=asset["currency"],
                meta=meta,
                bars=[good[k] for k in sorted(good)],
            )
        )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(
            "Unable to read the local market snapshot. Confirm access to the finance cache and Python cryptography."
        )
