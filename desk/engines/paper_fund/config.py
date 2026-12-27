"""One fund sleeve = one TOML file. Every threshold lives there, validated on load."""
from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from eodhd_lean_lake.build import MARKETS, Market

NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")
CODE = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,19}")


class ConfigError(ValueError):
    pass


def _number(low: float, high: float, open_low: bool = False) -> Callable[[Any], float]:
    def check(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError("a number is expected")
        if not (low < value if open_low else low <= value) or value > high:
            raise ConfigError(f"must lie between {low} and {high}")
        return float(value)
    return check


def _code(optional: bool) -> Callable[[Any], str]:
    def check(value: Any) -> str:
        if isinstance(value, str) and (CODE.fullmatch(value) or (optional and value == "")):
            return value
        raise ConfigError("an instrument code is expected")
    return check


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100_000:
        raise ConfigError("a whole number is expected")
    return value


FRACTION, PART = _number(0, 1, open_low=True), _number(0, 1)
SECTIONS: dict[str, dict[str, Callable]] = {
    "universe": {"top": _count, "min_price": _number(0, 1e6)},
    "pods": {"momentum": PART, "earnings_drift": PART},
    "overlay": {"long_yield": _code(True), "short_yield": _code(True)},
    "limits": {"name": FRACTION, "sector": FRACTION, "gross": FRACTION, "adv": FRACTION, "band": PART,
               "drawdown_half": FRACTION, "drawdown_flat": FRACTION},
    "costs": {"bps": _number(0, 500), "thin_bps": _number(0, 500), "buy_tax": PART, "buy_tax_top": _count,
              "borrow": PART},
    "gates": {"coverage": FRACTION, "max_jump": FRACTION},
}
TOP = {"name", "market", "capital", "benchmark", "restricted"}


@dataclass(frozen=True)
class Section:
    """Validated values of one table, read as attributes."""
    values: tuple

    def __getattr__(self, key: str) -> Any:
        if key == "values" or key.startswith("__"):      # asked before the values exist, when a copy is being rebuilt
            raise AttributeError(key)
        for name, value in self.values:
            if name == key:
                return value
        raise AttributeError(key)


@dataclass(frozen=True)
class Fund:
    name: str
    market: Market
    capital: float
    benchmark: str
    restricted: frozenset
    universe: Section
    pods: Section
    overlay: Section
    limits: Section
    costs: Section
    gates: Section
    digest: str
    primary_mandates: bool = False
    mandate_names: frozenset = frozenset()
    macro: tuple = ()  # immutable observations available to this invocation
    allocation: str = ""  # optional paper strategy, independent of research arms
    vix_only: bool = False
    experiment: str = ""  # simulator only, never populated by file loading
    fund_at_open: bool = False  # simulation starts at the open after the reference close


def _section(raw: dict, name: str) -> Section:
    table, spec = raw.get(name), SECTIONS[name]
    if not isinstance(table, dict) or set(table) != set(spec):
        raise ConfigError(f"[{name}] holds exactly: {', '.join(spec)}")
    out = []
    for key, check in spec.items():
        try:
            out.append((key, check(table[key])))
        except ConfigError as exc:
            raise ConfigError(f"[{name}] {key}: {exc}") from None
    return Section(tuple(out))


def load(path: Path) -> Fund:
    try:
        text = path.read_text()
        raw = tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path.name}: {type(exc).__name__}") from None
    if set(raw) != TOP | set(SECTIONS):
        raise ConfigError(f"expected exactly: {', '.join(sorted(TOP | set(SECTIONS)))}")
    if not isinstance(raw["name"], str) or not NAME.fullmatch(raw["name"]):
        raise ConfigError("name: lower-case letters, digits and hyphens, at most 24")
    if raw["market"] not in MARKETS:
        raise ConfigError(f"market must be one of {sorted(MARKETS)}")
    if not isinstance(raw["restricted"], list) or not all(isinstance(c, str) and CODE.fullmatch(c) for c in raw["restricted"]):
        raise ConfigError("restricted: a list of instrument codes")
    try:
        capital, benchmark = _number(1000, 1e12)(raw["capital"]), _code(False)(raw["benchmark"])
    except ConfigError as exc:
        raise ConfigError(f"capital or benchmark: {exc}") from None
    sections = {name: _section(raw, name) for name in SECTIONS}
    if sections["pods"].momentum + sections["pods"].earnings_drift > 1 + 1e-9:
        raise ConfigError("[pods] budgets add up to at most 1")
    if sections["limits"].drawdown_half >= sections["limits"].drawdown_flat:
        raise ConfigError("[limits] drawdown_half comes before drawdown_flat")
    return Fund(raw["name"], MARKETS[raw["market"]], capital, benchmark, frozenset(raw["restricted"]),
                digest=hashlib.sha256(text.encode()).hexdigest(), **sections)
