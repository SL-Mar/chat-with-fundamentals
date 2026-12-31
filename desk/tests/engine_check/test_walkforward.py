"""Walk-forward: the choice for a block uses only the block before it, and the measures are the textbook ones."""
import pytest

from paper_fund import walkforward as wf
from paper_fund.journal import Journal
from conftest import world_sessions

DAYS = world_sessions()


def test_grid_and_variant(world):
    fund, _ = world
    grid = wf.grid(fund)
    assert len(grid) == 6 and wf.default(fund) == "mom60-stop10" and wf.default(fund) in grid
    tuned = wf.variant(fund, grid["mom30-stop15"])
    assert (tuned.pods.momentum, tuned.pods.earnings_drift, tuned.limits.drawdown_flat) == (0.3, 0.7, 0.15)
    assert tuned.limits.name == fund.limits.name and tuned.digest != fund.digest
    import pickle
    assert pickle.loads(pickle.dumps(tuned)) == tuned                                   # goes to a worker process


def test_folds_never_overlap_their_own_test(monkeypatch):
    monkeypatch.setattr(wf, "TRAIN", 6)
    monkeypatch.setattr(wf, "TEST", 3)
    days = [f"2027-01-{d:02d}" for d in range(1, 21)]
    blocks = wf.folds(days, "2027-01-09")
    assert [(a[0], a[-1], b[0], b[-1]) for a, b in blocks][0] == ("2027-01-03", "2027-01-08", "2027-01-09", "2027-01-11")
    assert all(max(train) < min(test) for train, test in blocks) and [len(b) for _, b in blocks] == [3, 3, 3, 3]
    assert wf.folds(days, "2027-01-03") == wf.folds(days, "2027-01-07")[0:0] + wf.folds(days, "2027-01-03")
    assert all(len(train) == 6 for train, _ in wf.folds(days, "2027-01-03"))           # a block without full training is skipped


def test_the_choice_follows_the_training_block_only(monkeypatch):
    monkeypatch.setattr(wf, "TRAIN", 4)
    monkeypatch.setattr(wf, "TEST", 2)
    days = [f"2027-01-{d:02d}" for d in range(1, 9)]
    steady = dict(zip(days, [0.01, 0.012, 0.01, 0.012, -0.05, -0.05, 0.01, 0.012]))     # good in training, bad after
    base = dict(zip(days, [0.0, 0.001, -0.001, 0.0, 0.02, 0.02, 0.0, 0.001]))
    series, choices = wf.stitch({"steady": steady, "base": base}, days, "2027-01-05", "base")
    assert [c["chosen"] for c in choices] == ["steady", "base"]                         # then it learns, too late
    assert [series[d] for d in days[4:]] == [-0.05, -0.05, 0.0, 0.001]
    flat = {d: 0.0 for d in days}
    assert wf.stitch({"flat": flat, "base": base}, days, "2027-01-05", "base")[1][0]["chosen"] == "base"   # ties keep the default


def test_measures():
    days = [f"2027-01-{d:02d}" for d in range(1, 11)]
    index = dict(zip(days, [0.01, -0.02, 0.015, 0.0, 0.01, -0.01, 0.02, -0.005, 0.0, 0.01]))
    twice = {d: 2 * r + 0.001 for d, r in index.items()}
    m = wf.measure(twice, index)
    assert m["beta"] == pytest.approx(2.0) and m["alpha_annual"] == pytest.approx(0.252) and m["sessions"] == 10
    grown = 1.0
    for r in index.values():
        grown *= 1 + r
    assert m["index_return"] == pytest.approx(grown - 1, abs=1e-4) and m["max_drawdown"] < m["index_max_drawdown"] < 0
    assert m["volatility"] == pytest.approx(2 * m["index_volatility"], abs=1e-3)
    assert wf.measure({days[0]: 0.1}, index) == {"sessions": 1} and wf.sharpe([0.01, 0.01]) == 0.0


def test_a_variant_runs_and_the_simulated_owner_releases_the_stop(world, monkeypatch):
    fund, state = world
    monkeypatch.setattr(wf, "RELEASE_AFTER", 3)
    crash = DAYS[310]
    import sqlite3
    db = sqlite3.connect(state / "lake.sqlite")
    with db:
        db.execute("UPDATE bars SET open = open * 0.7, high = high * 0.7, low = low * 0.7, close = close * 0.7 "
                   "WHERE date >= ? AND code != 'SPY'", (crash,))
    db.close()
    returns = wf.run(fund, state, "mom60-stop10", wf.grid(fund)["mom60-stop10"], DAYS[300], DAYS[-1])
    journal = Journal(next(state.glob("wf-mom60-stop10-*/journal.jsonl")))
    brakes = [e["body"]["brake"] for e in journal.entries() if e["kind"] == "risk.decision"]
    releases = [e for e in journal.entries() if e["kind"] == "owner.decision"]
    assert len(returns) == len(DAYS) - 301 and min(returns.values()) < -0.1
    assert brakes[10:14] == ["flat"] * 4 and releases and releases[0]["cycle"] == DAYS[313] and brakes[14] != "flat"
    report = wf.validate(fund, state, DAYS[300], DAYS[305], DAYS[-1], {"mom60-stop10": returns})
    assert report["trials"] == 1 and report["walk_forward"] == {"sessions": 0} and report["default_alone"]["index_return"] > 0


def test_no_missing_as_flat():
    with pytest.raises(ValueError, match="missing"):
        wf.measure({"a": 0.01, "b": 0.02, "c": 0.01}, {})
    with pytest.raises(ValueError, match="misaligned"):
        wf.stitch({"default": {"a": .1}, "other": {}}, ["a"], "a", "default")


def test_repeated_shorter_run_cannot_inherit_end(world):
    fund, state = world
    key = wf.default(fund)
    settings = wf.grid(fund)[key]
    first = wf.run(fund, state, key, settings, DAYS[-8], DAYS[-1])
    second = wf.run(fund, state, key, settings, DAYS[-8], DAYS[-5])
    assert max(second) == DAYS[-5]
    assert second == {k: v for k, v in first.items() if k <= DAYS[-5]}
    assert len(list(state.glob("wf-mom60-stop10-*/ledger.sqlite"))) == 2


def test_switch_costs_are_traded_on_one_ledger(world, monkeypatch):
    import sqlite3
    fund, state = world
    monkeypatch.setattr(wf, "TRAIN", 3)
    monkeypatch.setattr(wf, "TEST", 3)
    base, challenger = wf.default(fund), "mom30-stop15"
    # The deliberately artificial candidate returns must only drive selection.
    days = DAYS[-10:]
    select = {base:dict(zip(days[1:], [0.,0.,0.,.04,.05,.04,.5,.5,.5])),
              challenger:dict(zip(days[1:], [.04,.05,.04,.0,.0,.0,.0,.0,.0]))}
    report = wf.validate(fund, state, days[0], days[4], days[-1], select)
    assert [c["chosen"] for c in report["choices"]] == [challenger, base]
    root = state / report["selected_book"]
    db = sqlite3.connect(root / "ledger.sqlite")
    assert db.execute("SELECT COUNT(*) FROM entries WHERE kind='capital'").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM entries WHERE kind='cost' AND date=?", (days[4],)).fetchone()[0] > 0
    navs = db.execute("SELECT date, value FROM nav ORDER BY date").fetchall()
    db.close()
    assert [d for d, v in navs] == days
    assert report["series"]["walk_forward"] == pytest.approx(
        [navs[i][1]/navs[i-1][1]-1 for i in range(4,len(days))])
    entries = Journal(root / "journal.jsonl")
    assert entries.find(days[4], "exec.fill")[0]["body"]["orders_from"] == entries.find(days[3],"orders.frozen")[0]["id"]
    assert report["walk_forward"]["return"] < .5


def test_assess_on_small_prepared_snapshot(world,monkeypatch,tmp_path):
    fund, state = world
    monkeypatch.setattr(wf,"TRAIN",3)
    original = state / "lake.sqlite"
    before = original.read_bytes()
    out = tmp_path / "walk-results"
    out.mkdir()
    result = wf.assess(fund,state,DAYS[-10],DAYS[-5],DAYS[-1],workers=2,output=out)
    assert result["trials"] == 6 and result["walk_forward"]["sessions"] == 5
    assert (out/result["directory"]/result["selected_book"]/"ledger.sqlite").is_file()
    assert not (state/result["directory"]).exists()
    assert original.read_bytes() == before
