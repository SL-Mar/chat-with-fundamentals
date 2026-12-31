import datetime as dt
import json
import zipfile

import pytest

from eodhd_lean_lake import lean_format as lf
from eodhd_lean_lake.build import MARKETS, build, lean_ticker, listing
from eodhd_lean_lake.client import MissingKey
from eodhd_lean_lake.store import RawStore
from eodhd_lean_lake.universe import build_universe


def business_days(n, start=dt.date(2018, 1, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


DAYS = business_days(600)


def write_raw(raw, code, closes, volume=1e6, dates=DAYS, splits=(), highs=None):
    raw.mkdir(parents=True, exist_ok=True)
    vols = volume if isinstance(volume, list) else [volume] * len(closes)
    eod = [dict(date=d, open=c, high=(highs[i] if highs else c * 1.01), low=c * 0.99, close=c, adjusted_close=c, volume=v)
           for i, (d, c, v) in enumerate(zip(dates, closes, vols))]
    for kind, body in (("eod", eod), ("splits", [dict(date=d, split=s) for d, s in splits]), ("div", [])):
        (raw / f"{code}.{kind}.json").write_text(json.dumps({"status": 200, "data": body}))


def write_lists(raw, live, dead, exchange="PA"):
    (raw / "lists").mkdir(parents=True, exist_ok=True)
    for kind, codes in (("active", live), ("delisted", dead)):
        rows = [dict(Code=c, Type="Common Stock", Exchange=exchange) for c in codes]
        (raw / "lists" / f"{exchange}.{kind}.json").write_text(json.dumps({"status": 200, "data": rows}))


def offline(tmp_path):
    return RawStore(tmp_path / "raw", None)


def built(tmp_path, code, closes, **kw):
    write_raw(tmp_path / "raw", code, closes, kw.pop("volume", 1e6), **kw)
    (r,) = build(offline(tmp_path), "fr", tmp_path, codes=[code], include_delisted=False)
    return r, tmp_path / "equity" / "euronext"


def adjusted(base, name, ticker):
    dates, closes, _ = lf.read_daily_bars(base / "daily", ticker)
    rows = lf.read_factor_file(base / "factor_files", name)
    return dates, [c * lf.factor_at(rows, d) for d, c in zip(dates, closes)]


def test_offline_build_needs_no_key_and_a_missing_ticker_asks_for_one(tmp_path):
    r, _ = built(tmp_path, "AAA", [10.0] * 50)
    assert r["status"] == "ok"
    with pytest.raises(MissingKey):
        build(offline(tmp_path), "fr", tmp_path, codes=["NOTCACHED"], include_delisted=False)


def test_cached_error_response_reads_as_no_data(tmp_path):
    raw = tmp_path / "raw"
    write_raw(raw, "ERR", [10.0] * 5)
    (raw / "ERR.eod.json").write_text(json.dumps({"status": 404, "data": {"error": "not found"}}))
    (r,) = build(offline(tmp_path), "fr", tmp_path, codes=["ERR"], include_delisted=False)
    assert r["status"] == "no_bars"


def test_us_listing_keeps_exchange_venues_and_drops_otc(tmp_path):
    raw = tmp_path / "raw"
    (raw / "lists").mkdir(parents=True)
    rows = [dict(Code="REAL", Type="Common Stock", Exchange="NASDAQ"), dict(Code="PINKY", Type="Common Stock", Exchange="PINK")]
    (raw / "lists" / "US.active.json").write_text(json.dumps({"status": 200, "data": rows}))
    assert set(listing(offline(tmp_path), MARKETS["us"], delisted=False)) == {"REAL"}


def test_reused_ticker_becomes_two_lean_securities(tmp_path):
    old, new = DAYS[:200], business_days(200, dt.date(2021, 1, 4))
    r, base = built(tmp_path, "RE", [5.0] * 200 + [80.0] * 200, dates=old + new)
    assert [c["map_file"] for c in r["companies"]] == ["re.1", "re"]
    assert (base / "map_files" / "re.1.csv").read_text() == f"{lf.ymd(old[0])},re\n{lf.ymd(old[-1])},re\n"
    assert (base / "map_files" / "re.csv").read_text() == f"{lf.ymd(new[0])},re\n{lf.FAR_FUTURE},re\n"
    assert len(lf.read_daily_bars(base / "daily", "re")[0]) == 400
    assert (base / "factor_files" / "re.1.csv").exists() and (base / "factor_files" / "re.csv").exists()


def test_phantom_split_is_ignored(tmp_path):
    r, base = built(tmp_path, "PH", [10.0] * 100, splits=[(DAYS[50], "10.000000/1.000000")])
    assert r["companies"][0]["repairs"] == {"phantom_split_ignored": 1}
    _, adj = adjusted(base, "ph", "ph")
    assert adj[0] == pytest.approx(10.0)


def test_bad_print_dropped_and_level_break_neutralized(tmp_path):
    closes = [10.0 + 0.01 * i for i in range(100)]
    closes[40] = 1000.0                                    # one bad print
    closes[70:] = [c * 100 for c in closes[70:]]           # permanent switch to another price unit
    r, base = built(tmp_path, "GL", closes)
    rep = r["companies"][0]["repairs"]
    assert rep["bad_print_bar_dropped"] == 1 and rep["level_break_neutralized"] == 1 and not r["unreliable"]
    dates, adj = adjusted(base, "gl", "gl")
    assert DAYS[40] not in dates
    assert max(abs(b / a - 1) for a, b in zip(adj, adj[1:])) < 0.01


def test_too_many_repairs_flag_the_company_unreliable_but_keep_it(tmp_path):
    closes = [10.0] * 100
    for i in range(10, 90, 10):
        closes[i] = 100.0
    r, base = built(tmp_path, "BAD", closes)
    assert r["unreliable"] and (base / "daily" / "bad.zip").exists()


def test_ohlc_written_to_lean_brackets_open_and_close(tmp_path):
    highs = [10.1] * 30
    highs[5], highs[6] = 500.0, 9.0                        # wild high, then inverted bar
    r, base = built(tmp_path, "OH", [10.0] * 30, highs=highs)
    assert r["companies"][0]["repairs"] == {"ohlc_extreme_capped": 1, "ohlc_inverted_widened": 1}
    with zipfile.ZipFile(base / "daily" / "oh.zip") as z:
        for line in z.read("oh.csv").decode().splitlines():
            _, o, h, low, c, _ = line.split(",")
            assert int(low) <= min(int(o), int(c)) <= max(int(o), int(c)) <= int(h)


def market(tmp_path, live2_volume=None):
    """Three live companies, one that collapses and delists, a renamed copy, and an unreliable one."""
    raw = tmp_path / "raw"
    n = len(DAYS)
    write_raw(raw, "BIG", [50.0 + 0.05 * i for i in range(n)], 9e6)
    write_raw(raw, "MID", [30.0 + 0.02 * i for i in range(n)], live2_volume or 5e6)
    write_raw(raw, "SMALL", [20.0] * n, 1e6)
    cut = 400
    write_raw(raw, "DEAD", [40.0 * (1 - 0.002 * i) for i in range(cut)], 2e7, dates=DAYS[:cut])
    write_raw(raw, "BIGOLD", [50.0 + 0.05 * i for i in range(n)], 9e6)   # vendor's copy under the old code
    glitchy = [25.0] * n
    for i in range(10, n - 10, 10):
        glitchy[i] = 250.0
    write_raw(raw, "GLITCH", glitchy, 3e7)
    write_lists(raw, ["BIG", "MID", "SMALL", "GLITCH"], ["DEAD", "BIGOLD"])
    build(offline(tmp_path), "fr", tmp_path)
    return build_universe(tmp_path, "euronext", 3, "2018-01-01", workers=2)


def test_universe_keeps_dead_companies_counts_copies_once_and_skips_unreliable(tmp_path):
    paths = market(tmp_path)
    all_ = json.loads(paths["all"].read_text())["members"]
    surv = json.loads(paths["survivors"].read_text())["members"]
    early = sorted(all_)[2]
    assert all_[early] == ["DEAD", "BIG", "MID"] or set(all_[early]) == {"DEAD", "BIG", "MID"}
    assert "DEAD" not in {t for ms in surv.values() for t in ms}
    every = [t for ms in all_.values() for t in ms]
    companies = json.loads(paths["all"].read_text())["companies"]
    assert companies["DEAD"]["alive"] is False and companies["DEAD"]["last"] == DAYS[399] and companies["BIG"]["alive"]
    assert "GLITCH" not in every and not ({"BIG", "BIGOLD"} <= set(all_[early]))
    assert min(all_) >= DAYS[125]                          # 126 bars of history before the first selection


def test_bars_after_the_market_data_end_are_ignored(tmp_path):
    raw = tmp_path / "raw"
    late = business_days(len(DAYS) + 40)                    # one company runs two months past the others
    write_raw(raw, "LATE", [10.0] * len(late), 1e6, dates=late)
    write_raw(raw, "A", [10.0] * len(DAYS), 2e6)
    write_raw(raw, "B", [10.0] * len(DAYS), 3e6)
    write_lists(raw, ["LATE", "A", "B"], [])
    build(offline(tmp_path), "fr", tmp_path)
    members = json.loads(build_universe(tmp_path, "euronext", 2, "2018-01-01", workers=1)["all"].read_text())["members"]
    assert max(members) <= DAYS[-1]


def test_membership_uses_only_past_bars(tmp_path):
    a = json.loads(market(tmp_path / "a")["all"].read_text())["members"]
    future = [5e6] * 450 + [1e3] * (len(DAYS) - 450)       # MID's volume dries up later
    b = json.loads(market(tmp_path / "b", future)["all"].read_text())["members"]
    cut = DAYS[449]
    assert {d: m for d, m in a.items() if d <= cut} == {d: m for d, m in b.items() if d <= cut}
    assert a != b


def test_report_measures_the_bias_and_books_the_delisting_loss(tmp_path):
    report = json.loads(market(tmp_path)["report"].read_text())
    ew = report["equal_weight"]
    assert report["members_ever_delisted"] == 1 and report["members_ever_performance_delisted"] == 1
    assert ew["survivorship_gap_per_year"] > 0
    assert ew["all_listed"]["total_return"] < ew["survivors_only"]["total_return"]


def test_us_share_classes_use_lean_spelling():
    assert lean_ticker(MARKETS["us"], "BRK-B") == "brk.b" and lean_ticker(MARKETS["fr"], "AB-C") == "ab-c"


def test_warrants_rights_and_units_filed_as_common_stock_are_dropped(tmp_path):
    raw = tmp_path / "raw"
    (raw / "lists").mkdir(parents=True)
    rows = [dict(Code=c, Type="Common Stock", Exchange=e, Name=n) for c, e, n in (
        ("SBNY", "NASDAQ", "Signature Bank"), ("SBNYW", "NASDAQ", "Signature Bank WT PUR COM STK"),
        ("ACHR-WT", "NYSE", "Archer Aviation Inc. WT"), ("ABCDU", "NASDAQ", "Acquisition Corp Unit"),
        ("EPD", "NYSE", "Enterprise Products Partners L.P. Common Units"), ("XYZR", "NYSE", "Rights Issue Co Rights"))]
    (raw / "lists" / "US.active.json").write_text(json.dumps({"status": 200, "data": rows}))
    assert set(listing(offline(tmp_path), MARKETS["us"], delisted=False)) == {"SBNY", "EPD"}


def test_earlier_holder_code_joins_the_ticker_and_the_new_holder_starts_after_it(tmp_path):
    raw = tmp_path / "raw"
    old_days, all_days = DAYS[:300], DAYS
    write_raw(raw, "BB_old", [5.0] * 300, dates=old_days)               # the first company, gone
    write_raw(raw, "BB", [20.0 + 0.01 * i for i in range(len(all_days))], dates=all_days)  # vendor gives the new holder its older bars too
    write_lists(raw, ["BB"], ["BB_old"])
    (r,) = build(offline(tmp_path), "fr", tmp_path)
    base = tmp_path / "equity" / "euronext"
    assert r["codes"] == ["BB", "BB_old"] or sorted(r["codes"]) == ["BB", "BB_old"]
    assert [(c["map_file"], c["first"], c["last"]) for c in r["companies"]] == [("bb.1", DAYS[0], DAYS[299]), ("bb", DAYS[300], DAYS[-1])]
    assert not r["delisted"] and not (base / "daily" / "bb_old.zip").exists()
    dates, closes, _ = lf.read_daily_bars(base / "daily", "bb")
    assert len(dates) == len(DAYS) and closes[299] == pytest.approx(5.0)


def test_named_ticker_brings_its_earlier_holders(tmp_path):
    raw = tmp_path / "raw"
    write_raw(raw, "BB_old", [5.0] * 100, dates=DAYS[:100])
    write_raw(raw, "BB", [20.0] * 200, dates=DAYS[100:300])
    write_lists(raw, ["BB"], ["BB_old"])
    (r,) = build(offline(tmp_path), "fr", tmp_path, codes=["BB"])
    assert [c["map_file"] for c in r["companies"]] == ["bb.1", "bb"]


def test_old_code_repeating_the_current_bars_is_a_copy_not_an_earlier_holder(tmp_path):
    raw = tmp_path / "raw"
    closes = [20.0 + 0.01 * i for i in range(300)]
    write_raw(raw, "BB_old", closes[:250], dates=DAYS[:250])
    write_raw(raw, "BB", closes, dates=DAYS[:300])
    write_lists(raw, ["BB"], ["BB_old"])
    (r,) = build(offline(tmp_path), "fr", tmp_path)
    assert r["copies_skipped"] == ["BB_old"] and r["codes"] == ["BB"]
    assert [(c["map_file"], c["first"]) for c in r["companies"]] == [("bb", DAYS[0])]


def test_bars_before_a_level_break_are_never_used_for_selection(tmp_path):
    # Europlasma's case: the vendor's early prices are on a wrong scale (x1000 here), so the value traded
    # there is absurd and would rank first. The company competes only from its last level break onward.
    raw = tmp_path / "raw"
    write_raw(raw, "SCALE", [10_000.0] * 300 + [10.0] * 300, [1e6] * 300 + [1.5e7] * 300)  # value 1e10 -> 1.5e8
    write_raw(raw, "BIG", [100.0] * len(DAYS), 1e6)
    write_raw(raw, "MID", [50.0] * len(DAYS), 1e6)
    write_lists(raw, ["SCALE", "BIG", "MID"], [])
    build(offline(tmp_path), "fr", tmp_path)
    manifest = json.loads((tmp_path / "equity" / "euronext" / "manifest.json").read_text())
    (scale,) = [c for t in manifest["tickers"] for c in t["companies"] if c["map_file"] == "scale"]
    assert scale["level_breaks"] == [DAYS[300]]
    members = json.loads(build_universe(tmp_path, "euronext", 2, "2018-01-01", workers=1)["all"].read_text())["members"]
    with_scale = sorted(d for d, ids in members.items() if "SCALE" in ids)
    assert with_scale and min(with_scale) >= DAYS[300 + 125]   # 126 bars after the break, then it ranks first
    assert all(ids == ["BIG", "MID"] for d, ids in members.items() if d < DAYS[300])


def test_a_level_break_with_continuous_value_traded_is_a_real_event(tmp_path):
    # Atos's case: the price falls 100 times in a day (a dilution) but the value traded does not jump,
    # so the earlier bars are on the right scale and the company stays selectable before the break.
    raw = tmp_path / "raw"
    write_raw(raw, "REAL", [10_000.0] * 300 + [100.0] * 300, [1e6] * 300 + [1e8] * 300)
    write_raw(raw, "BIG", [100.0] * len(DAYS), 1e6)
    write_raw(raw, "MID", [50.0] * len(DAYS), 1e6)
    write_lists(raw, ["REAL", "BIG", "MID"], [])
    build(offline(tmp_path), "fr", tmp_path)
    members = json.loads(build_universe(tmp_path, "euronext", 2, "2018-01-01", workers=1)["all"].read_text())["members"]
    assert any("REAL" in ids for d, ids in members.items() if d < DAYS[300])


def test_a_renamed_copy_with_rounding_differences_counts_once(tmp_path):
    # Total traded as FP until 2021 and EODHD keeps FP as a delisted copy of TTE; the two copies'
    # prices differ in the seventh digit, which must not make them two companies.
    raw = tmp_path / "raw"
    closes = [100.0 + 0.37 * (i % 7) for i in range(len(DAYS))]
    write_raw(raw, "NEW", closes, 1e6)
    write_raw(raw, "OLD", [c * (1 + 3e-6) for c in closes[:500]], 1e6, dates=DAYS[:500])
    write_raw(raw, "MID", [50.0] * len(DAYS), 1e6)
    write_lists(raw, ["NEW", "MID"], ["OLD"])
    build(offline(tmp_path), "fr", tmp_path)
    members = json.loads(build_universe(tmp_path, "euronext", 2, "2018-01-01", workers=1)["all"].read_text())["members"]
    assert all(set(ids) == {"NEW", "MID"} for ids in members.values())


def test_volume_is_restored_for_a_split_the_vendor_applied_only_to_adjusted_prices(tmp_path):
    # Atos's 2024 rights issue: EODHD declares a split, its raw close does not show it, but its adjusted
    # close and its volume do. The price ignores the split; the volume is restored for it.
    raw = tmp_path / "raw"
    raw.mkdir(parents=True)
    n, k = 100, 50
    eod = [dict(date=d, open=10.0, high=10.1, low=9.9, close=10.0, adjusted_close=10.0 * (100 if i < k else 1),
                volume=1000) for i, d in enumerate(DAYS[:n])]
    for kind, body in (("eod", eod), ("splits", [dict(date=DAYS[k], split="1.000000/100.000000")]), ("div", [])):
        (raw / f"ATOS.{kind}.json").write_text(json.dumps({"status": 200, "data": body}))
    (r,) = build(offline(tmp_path), "fr", tmp_path, codes=["ATOS"], include_delisted=False)
    assert r["companies"][0]["repairs"] == {"phantom_split_ignored": 1, "volume_unadjusted": 1}
    _, _, volumes = lf.read_daily_bars(tmp_path / "equity" / "euronext" / "daily", "atos")
    assert volumes[0] == 100_000 and volumes[-1] == 1000
