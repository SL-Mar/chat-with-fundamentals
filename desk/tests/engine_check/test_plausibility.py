import json
from collections import Counter

import pytest

from eodhd_lean_lake import lean_format as lf
from eodhd_lean_lake import plausibility as pl
from eodhd_lean_lake.build import build
from eodhd_lean_lake.universe import build_universe
from test_repairs_universe import DAYS, business_days, offline, write_lists, write_raw


def test_market_days_leave_out_a_day_only_a_few_lines_traded():
    days = business_days(30)
    counts = Counter({d: 100 for d in days})
    counts[days[10]] = 3                        # a US holiday: only home-market lines have a bar
    counts[days[20]] = 60                       # a quiet day is still a market day
    assert pl.market_days(counts) == [d for d in days if d != days[10]]


def test_gaps_are_short_runs_without_a_trade_with_the_value_traded_before_them():
    days = business_days(40)
    dates = [d for i, d in enumerate(days) if i not in (5, 20, 21) and not 30 <= i < 37]   # 1, 2 and 7 days missing
    values = [0.0 if d == days[12] else 10.0 for d in dates]                              # no volume: no trade
    starts, before = pl.gaps(dates, values, days, window=3)
    assert starts == [5, 12, 20]                # the seven-day halt is not a holiday
    assert before == [10.0, 10.0, 10.0]


def test_a_gap_counts_only_inside_the_window_and_once_the_company_was_liquid():
    starts, before = [100, 160, 200, 300, 400], [1e9, 1e3, 1e9, 1e9, 1e9]
    assert pl.holiday_gaps(starts, before, 400, 1e9) == 3            # 100 is too old, 160 came before it was liquid
    assert pl.holiday_gaps(starts, before, 400, 1e11) == 0           # it trades far more now than then
    assert pl.holiday_gaps(starts, before, 300, 1e9) == 3


def test_ceiling_is_measured_against_company_500_or_the_top_quarter():
    assert pl.ceiling([float(3000 - i) for i in range(3000)]) == pl.CEILING * 2501     # company 500
    assert pl.ceiling([float(1000 - i) for i in range(1000)]) == pl.CEILING * 751      # company 250 of 1000
    assert pl.ceiling([8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0]) == pl.CEILING * 7.0
    assert pl.ceiling([]) == float("inf")


def market(tmp_path):
    """Five ordinary companies, plus: a home-market line under a local code (no trade on its holidays,
    value in a weak currency), a delisted company with a halt and one vendor gap, and a SPAC shell
    that barely traded before its merger."""
    raw = tmp_path / "raw"
    n = len(DAYS)
    for k, code in enumerate(("A", "B", "C", "D", "E")):
        write_raw(raw, code, [20.0 + k] * n, 1e6 * (k + 1))
    holidays = {i for i in range(15, n, 30)}                      # a holiday every six weeks
    write_raw(raw, "HOME", [5000.0] * (n - len(holidays)), 1e6, dates=[d for i, d in enumerate(DAYS) if i not in holidays])
    halted = [d for i, d in enumerate(DAYS[:450]) if not 200 <= i < 210 and i != 300]   # ten-day halt, one lost bar
    write_raw(raw, "DEAD", [30.0] * len(halted), 6e6, dates=halted)
    write_raw(raw, "SPAC", [10.0] * n, [0 if i % 2 and i < 300 else (100 if i < 300 else 1e7) for i in range(n)])
    write_lists(raw, ["A", "B", "C", "D", "E", "HOME", "SPAC"], ["DEAD"])
    build(offline(tmp_path), "fr", tmp_path)
    paths = build_universe(tmp_path, "euronext", 3, "2018-01-01", workers=2, checks=frozenset({"ceiling", "holidays"}))
    return {k: json.loads(p.read_text()) for k, p in paths.items()}


def test_home_market_line_is_never_selected_and_a_dead_company_with_a_halt_is(tmp_path):
    u = market(tmp_path)
    members = u["all"]["members"]
    assert not any("HOME" in ids for ids in members.values())
    with_dead = [d for d, ids in members.items() if "DEAD" in ids]
    assert with_dead and max(with_dead) >= DAYS[400]                # selected until it delisted
    skipped = u["report"]["implausible"]
    assert skipped["holidays"]["ids"] == ["HOME"] and skipped["holidays"]["still_listed"] == 1
    assert skipped["ceiling"]["companies"] == 0


def test_a_spac_shells_quiet_days_do_not_count_once_it_trades(tmp_path, monkeypatch):
    members = market(tmp_path / "a")["all"]["members"]
    spac = sorted(d for d, ids in members.items() if "SPAC" in ids)
    assert spac and min(spac) <= DAYS[350]       # as soon as most of its last 63 bars come after the merger
    monkeypatch.setattr(pl, "HOLIDAY_LIQUID", 0.0)  # counting the shell's quiet days would hold it back a year
    later = sorted(d for d, ids in market(tmp_path / "b")["all"]["members"].items() if "SPAC" in ids)
    assert not later or min(later) > DAYS[500]


def test_a_value_traded_far_above_the_market_is_never_selected(tmp_path):
    raw = tmp_path / "raw"
    for k, code in enumerate(("A", "B", "C", "D", "E", "F", "G")):
        write_raw(raw, code, [20.0] * len(DAYS), 1e6 * (k + 1))
    write_raw(raw, "INDEX", [10_000.0] * len(DAYS), 1e9)          # an index level times market volume
    write_lists(raw, ["A", "B", "C", "D", "E", "F", "G", "INDEX"], [])
    build(offline(tmp_path), "fr", tmp_path)
    paths = build_universe(tmp_path, "euronext", 3, "2018-01-01", workers=2, checks=frozenset({"ceiling", "holidays"}))
    members = json.loads(paths["all"].read_text())["members"]
    assert members and all(ids == ["G", "F", "E"] for ids in members.values())
    report = json.loads(paths["report"].read_text())
    assert report["implausible"]["ceiling"]["ids"] == ["INDEX"]


def test_a_split_after_the_last_bar_restores_no_volume(tmp_path):
    # American Power Conversion: a 1:200 split dated ten months after its last bar. Its real split
    # inside the data (vendor-adjusted volume, which does not move) restores the volume before it;
    # the later one must not multiply the whole history by 200.
    raw = tmp_path / "raw"
    n, k = 200, 100
    closes = [1.0] * k + [10.0] * (n - k)
    after = "2019-01-15"                                         # DAYS[199] is 2018-10-05
    write_raw(raw, "APC", closes, 1000, dates=DAYS[:n], splits=[(DAYS[k], "1.000000/10.000000"), (after, "1.000000/200.000000")])
    (r,) = build(offline(tmp_path), "fr", tmp_path, codes=["APC"], include_delisted=False)
    assert r["companies"][0]["repairs"].get("volume_unadjusted") == 1
    _, _, volumes = lf.read_daily_bars(tmp_path / "equity" / "euronext" / "daily", "apc")
    assert volumes[0] == 10_000 and volumes[-1] == 1000


@pytest.mark.parametrize("gap_days", [3, 4])
def test_the_london_case_four_holidays_a_year(gap_days):
    # The London exchange has four holidays a year the US market does not: four gaps make a month
    # implausible, three do not.
    starts = [50 * i for i in range(1, gap_days + 1)]
    assert (pl.holiday_gaps(starts, [1e9] * gap_days, 251, 1e9) >= pl.HOLIDAY_GAPS) == (gap_days == 4)


def test_paris_applies_only_the_calendar_check(tmp_path):
    # The Paris top 250 reaches small caps that do not trade every day, and a few giants trade more
    # than a thousand times company 63: neither the gap count alone nor the ceiling applies.
    raw = tmp_path / "raw"
    for k, code in enumerate(("A", "B", "C")):
        write_raw(raw, code, [20.0] * len(DAYS), 1e6 * (k + 1))
    write_raw(raw, "INDEX", [10_000.0] * len(DAYS), 1e9)
    write_lists(raw, ["A", "B", "C", "INDEX"], [])
    build(offline(tmp_path), "fr", tmp_path)
    paths = build_universe(tmp_path, "euronext", 2, "2018-01-01", workers=2)
    assert all(ids[0] == "INDEX" for ids in json.loads(paths["all"].read_text())["members"].values())
    assert json.loads(paths["report"].read_text())["implausible"] == dict(
        calendar=dict(companies=0, still_listed=0, months=0, ids=[]))


def test_another_markets_line_under_a_paris_code_is_never_selected(tmp_path):
    # BP's New York line filed under a Paris code trades on Paris holidays and not on US ones. A Paris
    # company that got bars on three Paris holidays from a vendor slip, as some did in 2007, trades on
    # every Paris day: it stays.
    raw = tmp_path / "raw"
    n = len(DAYS)
    closed = set(range(25, n, 60))                                   # Paris holidays: only other lines trade
    paris = [d for i, d in enumerate(DAYS) if i not in closed]
    for k, code in enumerate(("A", "B", "C", "D")):
        write_raw(raw, code, [20.0 + k] * len(paris), 1e6 * (k + 1), dates=paris)
    slip = [d for i, d in enumerate(DAYS) if i not in closed or i in (205, 265, 325)]
    write_raw(raw, "SLIP", [30.0] * len(slip), 5e6, dates=slip)
    york = [d for i, d in enumerate(DAYS) if i in closed or i % 30 != 5]   # US holidays: about one every 30 days
    write_raw(raw, "NY", [60.0] * len(york), 1e8, dates=york)
    write_lists(raw, ["A", "B", "C", "D", "SLIP", "NY"], [])
    build(offline(tmp_path), "fr", tmp_path)
    paths = build_universe(tmp_path, "euronext", 3, "2018-01-01", workers=2)
    members = json.loads(paths["all"].read_text())["members"]
    bad = {d: ids for d, ids in members.items() if "NY" in ids or ids[0] != "SLIP"}
    assert members and not bad, bad
    report = json.loads(paths["report"].read_text())["implausible"]
    assert report["calendar"]["ids"] == ["NY"]
