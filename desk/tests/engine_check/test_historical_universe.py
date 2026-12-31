import csv
import sqlite3

import pytest

from paper_fund import historical_universe as h

END = h.INDEX["2014-12-31"]
DATES = h.DAYS[END - 125:END + 1]


def cohort(dates=DATES, prices=None, volumes=None, cutoff="2014-12-31"):
    return dict(h.candidates("x", dates[0], dates, prices or [5] * len(dates),
                             volumes or [10] * len(dates), 5, 0.4, cutoff))


def test_calendar_and_publication():
    assert h.DECISIONS["2015-01"] == "2014-12-31"
    assert h.DECISIONS["2026-09"] == "2026-08-31"
    assert "2018-12-05" not in h.INDEX and "2025-01-09" not in h.INDEX
    assert "2021-12-31" in h.INDEX
    assert list(cohort()) == ["2015-01"]


def test_window_age_price_and_last_bar():
    assert cohort(DATES[-100:])
    assert not cohort(DATES[-99:])
    assert not cohort(DATES[:-1])
    assert not cohort([h.DAYS[END - 126]] + DATES[-99:])
    assert not cohort(prices=[4.99] * 126)
    assert not cohort(prices=[5] * 125 + [10])
    assert not cohort(volumes=[10] * 125 + [0])
    assert cohort(volumes=[100] * 63 + [10] * 63)["2015-01"].liquidity == 50


def test_no_future_information():
    dates = DATES + h.DAYS[END + 1:END + 45]
    later = cohort(dates, [5] * 126 + [1] * 44, [10] * 126 + [0] * 44, dates[-1])
    assert later["2015-01"] == cohort()["2015-01"]
    with pytest.raises(ValueError, match="duplicate"):
        cohort(DATES + DATES[-1:])


def test_ties_duplicates_and_reuse(tmp_path):
    a = h.Candidate("AAA", "2014-01-01", 100, (100,) * 20)
    twin = h.Candidate("ZZZ", "2012-01-01", 100, (100.001,) * 20)
    b = h.Candidate("BBB", "2014-01-01", 100, (90,) * 20)
    assert h.rank([twin, b, a], 2, 200) == [a, b]
    assert h.rank([a, b, twin], 2, 200) == [a, b]
    assert a.key != a._replace(first="2015-10-10").key
    with pytest.raises(ValueError, match="distinct"):
        h.rank([a, twin], 2, 200)
    h.write_month(tmp_path, "2015-01", [a, b])
    with (tmp_path / "2015-01.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert set(rows[0]) == {"month", "as_of", "rank", "security_id", "median_dollars"}
    assert rows[0]["security_id"] == a.key and "AAA" not in rows[0].values()


def test_snapshot_calendar_hole_is_rejected(tmp_path):
    path = tmp_path / "sample.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE sessions(date TEXT)")
    db.executemany("INSERT INTO sessions VALUES (?)", [(DATES[0],), (DATES[2],)])
    db.commit()
    db.close()
    with pytest.raises(ValueError, match="calendar"):
        h.check_snapshot(path, None, {}, tmp_path)
