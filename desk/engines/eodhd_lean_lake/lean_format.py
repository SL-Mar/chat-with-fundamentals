"""LEAN on-disk equity formats: daily zips, factor files and map files.

Daily bars: equity/<market>/daily/<ticker>.zip holding <ticker>.csv with rows
  yyyyMMdd 00:00,open,high,low,close,volume   (prices in deci-cents: x 10,000)
Factor files: equity/<market>/factor_files/<ticker>.csv with rows
  yyyyMMdd,priceFactor,splitFactor,referencePrice ; dated the last bar before each ex-date,
  cumulative over later events, closed by the sentinel 20501231,1,1,0
Map files: equity/<market>/map_files/<ticker>.csv with the first trading date and a terminal
  row (the delisting date for dead tickers, 20501231 for live ones). An earlier company that
  traded under the same ticker gets <ticker>.1.csv (and its own factor file), as in LEAN's data.
"""
from __future__ import annotations

import zipfile
from bisect import bisect_left
from pathlib import Path

from .events import Event, Series

PRICE_SCALE = 10_000
FAR_FUTURE = "20501231"
ZIP_STAMP = (2020, 1, 1, 0, 0, 0)  # fixed member timestamp: identical input gives identical zips


def ymd(iso: str) -> str:
    return iso.replace("-", "")


def write_daily_zip(daily_dir: Path, ticker: str, s: Series) -> Path:
    t = ticker.lower()
    daily_dir.mkdir(parents=True, exist_ok=True)
    rows = [f"{ymd(d)} 00:00,{round(o * PRICE_SCALE)},{round(h * PRICE_SCALE)},{round(lo * PRICE_SCALE)},{round(c * PRICE_SCALE)},{v}"
            for d, o, h, lo, c, v in zip(s.dates, s.opens, s.highs, s.lows, s.closes, s.volumes)]
    out = daily_dir / f"{t}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo(f"{t}.csv", date_time=ZIP_STAMP)
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, "\n".join(rows) + "\n")
    return out


def read_daily_bars(daily_dir: Path, ticker: str) -> tuple[list[str], list[float], list[int]]:
    """(iso dates, closes, volumes) from a LEAN daily zip."""
    t = ticker.lower()
    with zipfile.ZipFile(daily_dir / f"{t}.zip") as zf:
        text = zf.read(f"{t}.csv").decode()
    dates, closes, volumes = [], [], []
    for line in filter(None, text.splitlines()):
        parts = line.split(",")
        day = parts[0].split(" ")[0]
        dates.append(f"{day[:4]}-{day[4:6]}-{day[6:]}")
        closes.append(int(parts[4]) / PRICE_SCALE)
        volumes.append(int(parts[5]))
    return dates, closes, volumes


def read_daily_zip(daily_dir: Path, ticker: str) -> tuple[list[str], list[float]]:
    dates, closes, _ = read_daily_bars(daily_dir, ticker)
    return dates, closes


def factor_rows(dates: list[str], closes: list[float], events: list[Event]) -> list[tuple[str, float, float, float]]:
    by_row: dict[str, list[Event]] = {}
    for e in sorted(events, key=lambda e: e.date):
        i = bisect_left(dates, e.date) - 1
        if i >= 0:
            by_row.setdefault(dates[i], []).append(e)
    rows, price_factor, split_factor = [], 1.0, 1.0
    for row_date in sorted(by_row, reverse=True):
        for e in by_row[row_date]:
            if e.kind == "split":
                split_factor *= e.factor
            else:
                price_factor *= e.factor
        rows.append((row_date, price_factor, split_factor, closes[bisect_left(dates, row_date)]))
    return rows[::-1]


def with_start_row(rows: list[tuple[str, float, float, float]], first_date: str, first_close: float) -> list[tuple[str, float, float, float]]:
    """LEAN treats a factor file with no row at or before the first bar as having no usable history
    (it logs a later starting date and skips the data), so open the file on the first bar, as QuantConnect's files do."""
    if rows and rows[0][0] <= first_date:
        return rows
    price_factor, split_factor = (rows[0][1], rows[0][2]) if rows else (1.0, 1.0)
    return [(first_date, price_factor, split_factor, first_close)] + rows


def write_factor_file(factor_dir: Path, ticker: str, rows: list[tuple[str, float, float, float]]) -> Path:
    factor_dir.mkdir(parents=True, exist_ok=True)
    out = factor_dir / f"{ticker.lower()}.csv"
    lines = [f"{ymd(d)},{pf:.10g},{sf:.10g},{ref:.10g}" for d, pf, sf, ref in rows] + [f"{FAR_FUTURE},1,1,0"]
    out.write_text("\n".join(lines) + "\n")
    return out


def read_factor_file(factor_dir: Path, ticker: str) -> list[tuple[str, float, float]]:
    rows = []
    for line in filter(None, (factor_dir / f"{ticker.lower()}.csv").read_text().splitlines()):
        d, pf, sf, *_ = line.split(",")
        rows.append((d, float(pf), float(sf)))
    return rows


def factor_at(rows: list[tuple[str, float, float]], iso: str) -> float:
    i = bisect_left([r[0] for r in rows], ymd(iso))
    if i == len(rows):
        raise ValueError(f"{iso} is beyond the factor file sentinel")
    return rows[i][1] * rows[i][2]


def write_map_file(map_dir: Path, name: str, first_date: str, delisted: str | None, ticker: str | None = None) -> Path:
    """name is the map file (fb, or fb.1 for an earlier company that traded as fb); ticker is what it traded as."""
    map_dir.mkdir(parents=True, exist_ok=True)
    t = (ticker or name).lower()
    out = map_dir / f"{name.lower()}.csv"
    out.write_text(f"{ymd(first_date)},{t}\n{ymd(delisted) if delisted else FAR_FUTURE},{t}\n")
    return out
