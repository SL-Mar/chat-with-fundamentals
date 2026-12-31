import pytest

from paper_fund import cycle, scorecard, sessions


def path(start="2025-12-31", end="2026-12-15"):
    rows = [(start, 100.)]
    while rows[-1][0] < end:
        rows.append((sessions.following("us", rows[-1][0]), 105.))
    return rows


def test_matched_local_benchmarks(tmp_path):
    p = tmp_path / "input.csv"
    p.write_text("series,currency,start,end,return_pct,source\n"
                 "SPTR,USD,2025-12-31,2026-12-15,4,series A\n"
                 "SPX,USD,2026-09-15,2026-12-15,-2,series B\n"
                 "SPTR,USD,2026-09-16,2026-12-15,5,different window\n")
    refs = scorecard.references(p)
    rows = path()
    w = scorecard.compare("us", rows, rows[-1][0], refs)["windows"]
    assert w["ytd"]["SPTR"]["gap_pp"] == pytest.approx(1)
    assert w["three_months"]["SPX"]["gap_pp"] == pytest.approx(2)
    assert w["three_months"]["SPTR"]["gap_pp"] is None
    assert w["three_months"]["sessions"] == 64
    for missing in (0, 100, -1):
        gap = rows.copy()
        gap.pop(missing)
        w = scorecard.compare("us", gap, rows[-1][0], refs)["windows"]
        assert w["ytd"]["fund_pct"] is None and w["ytd"]["SPTR"]["gap_pp"] is None
    with pytest.raises(ValueError):
        scorecard.compare("us", rows + [rows[-1]], rows[-1][0], refs)


@pytest.mark.parametrize("data", ["SPTR,EUR,1", "SPY,USD,1", "SPX,USD,NaN", "SPX,USD,1"])
def test_invalid_or_duplicate_observations(tmp_path, data):
    name, currency, value = data.split(",")
    p = tmp_path / "input.csv"
    p.write_text("series,currency,start,end,return_pct,source\n" +
                 f"{name},{currency},2026-01-02,2026-01-05,{value},fixture\n" * 2)
    with pytest.raises(ValueError):
        scorecard.references(p)


def test_roll_previous_and_no_fake_history(world):
    assert scorecard.boundaries("us", "2026-12-07")["three_months"] == "2026-09-04"
    assert scorecard.boundaries("fr", "2026-12-07")["three_months"] == "2026-09-07"
    fund, state = world
    cycle.simulate(fund, state, "2026-11-30", "2026-12-04", "report")
    journal = state / "report" / "journal.jsonl"
    rows = scorecard.read_book(journal, "us")
    with pytest.raises(ValueError, match="market"):
        scorecard.read_book(journal, "fr")
    assert len(rows) == 5
    assert all(w["fund_pct"] is None for w in scorecard.compare("us", rows, rows[-1][0], {})["windows"].values())
