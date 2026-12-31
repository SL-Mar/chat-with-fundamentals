"""Synthetic market and a fake EODHD client. No real vendor data and no network in the tests."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from paper_fund import config

ROOT = Path(__file__).resolve().parents[2] / "engines" / "funds"
D1, D2, D3 = "2027-01-11", "2027-01-12", "2027-01-13"


def share(code: str, isin: str = "", kind: str = "Common Stock", exchange: str = "NYSE", name: str = "") -> dict:
    return {"Code": code, "Name": name or f"{code} Inc", "Exchange": exchange, "Type": kind,
            "Isin": isin or f"US{code:0>10}"}


def bar(code: str, date: str, close: float, volume: float = 1000.0, **over) -> dict:
    row = {"code": code, "date": date, "open": close, "high": close * 1.01, "low": close * 0.99,
           "close": close, "adjusted_close": close, "volume": volume}
    return {**row, **over}


class FakeClient:
    """Answers the three bulk calls and the two listing calls from dictionaries keyed by date."""

    def __init__(self, listing: list[dict], bars: dict[str, list[dict]], splits: dict | None = None,
                 dividends: dict | None = None, delisted: list[dict] | None = None):
        self.listing, self.bars, self.delisted = listing, bars, delisted or []
        self.extra = {"splits": splits or {}, "dividends": dividends or {}}
        self.calls: list[tuple[str, dict]] = []

    def get(self, path: str, **params):
        self.calls.append((path, params))
        if path.startswith("exchange-symbol-list/"):
            return self.delisted if params.get("delisted") else self.listing
        assert path.startswith("eod-bulk-last-day/")
        if "type" in params:
            return self.extra[params["type"]].get(params["date"], [])
        return self.bars.get(params["date"], [])


@pytest.fixture
def fund() -> config.Fund:
    return config.load(ROOT / "us.toml")


@pytest.fixture
def clock():
    ticks = iter(dt.datetime(2027, 1, 13, 2, 0, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=i) for i in range(10_000))
    return lambda: next(ticks)


def market(n: int = 50) -> tuple[list[dict], dict[str, list[dict]]]:
    """n shares at 100 on D1, +1 % on D2, +1 % on D3."""
    codes = [f"S{i:03d}" for i in range(n)]
    days = {date: [bar(c, date, round(100 * 1.01 ** k, 4)) for c in codes] for k, date in enumerate((D1, D2, D3))}
    return [share(c) for c in codes], days


# A synthetic market for the decision desks: the one the `demo` command shows to a visitor.

import shutil  # noqa: E402

from paper_fund import demo  # noqa: E402

world_code = demo.code


def world_sessions() -> list[str]:
    return demo.sessions()


@pytest.fixture(scope="session")
def _world(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("world")
    demo.build(folder)
    return folder


@pytest.fixture
def world(_world, tmp_path) -> tuple[config.Fund, Path]:
    """A fund on 200 of the synthetic shares and a private copy of the lake."""
    state = tmp_path / "state"
    state.mkdir()
    shutil.copy(_world / "lake.sqlite", state / "lake.sqlite")
    text = (ROOT / "us.toml").read_text().replace("top = 1000", "top = 200")
    (tmp_path / "fund.toml").write_text(text)
    return config.load(tmp_path / "fund.toml"), state
