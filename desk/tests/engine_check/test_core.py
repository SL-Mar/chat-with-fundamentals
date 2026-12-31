import io
import json
import urllib.error

import pytest

from eodhd_lean_lake import lean_format as lf
from eodhd_lean_lake.build import MARKETS, build
from eodhd_lean_lake.client import BudgetExceeded, Client, KeyRefused, MissingKey
from eodhd_lean_lake.events import build_events, derive_adjusted, series_from_payloads
from eodhd_lean_lake.store import RawStore


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener(routes):
    def open_(request, timeout):
        path = request.full_url.split("/api/", 1)[1].split("?", 1)[0]
        result = routes(path, request.full_url)
        if isinstance(result, Exception):
            raise result
        return Reply(json.dumps(result).encode())
    return open_


BARS = [dict(date=d, open=c, high=c, low=c, close=c, adjusted_close=adj, volume=100)
        for d, c, adj in [("2024-01-02", 100, 24.0), ("2024-01-03", 100, 24.0), ("2024-01-04", 26, 26), ("2024-01-05", 30, 30)]]
SPLITS = [dict(date="2024-01-04", split="4.000000/1.000000")]
DIVS = [dict(date="2024-01-03", value=4.0, unadjustedValue=4.0)]


def test_missing_key_points_to_signup_with_disclosure():
    with pytest.raises(MissingKey) as e:
        Client("")
    assert "via=slmar" in str(e.value) and "affiliate" in str(e.value)


def test_client_budget_and_refused_key_never_leak_the_token():
    c = Client("secret", budget=101, opener=opener(lambda p, u: []))
    c.get("eod-bulk-last-day/US")
    c.get("eod/A.US")
    with pytest.raises(BudgetExceeded):
        c.get("eod/B.US")
    refused = Client("secret", opener=opener(lambda p, u: urllib.error.HTTPError(u, 403, "x", {}, None)))
    with pytest.raises(KeyRefused) as e:
        refused.get("eod/A.US")
    assert "secret" not in str(e.value)


def test_split_and_dividend_factors_reproduce_vendor_adjustment():
    s = series_from_payloads("A.US", BARS, SPLITS, DIVS)
    events = build_events(s)
    assert [(e.kind, e.date) for e in events] == [("div", "2024-01-03"), ("split", "2024-01-04")]
    adjusted = derive_adjusted(s.dates, s.closes, events)
    assert adjusted[-2:] == [26, 30] and adjusted[1] == pytest.approx(25.0) and adjusted[0] == pytest.approx(24.0)


def test_factor_file_rows_and_lookup(tmp_path):
    s = series_from_payloads("A.US", BARS, SPLITS, DIVS)
    rows = lf.factor_rows(s.dates, s.closes, build_events(s))
    assert rows == [("2024-01-02", 0.96, 0.25, 100.0), ("2024-01-03", 1.0, 0.25, 100.0)]
    lf.write_factor_file(tmp_path, "A", rows)
    read = lf.read_factor_file(tmp_path, "a")
    assert read[-1] == ("20501231", 1.0, 1.0)
    assert lf.factor_at(read, "2024-01-02") == pytest.approx(0.24) and lf.factor_at(read, "2024-01-05") == 1


def test_daily_zip_round_trip_and_map_files(tmp_path):
    s = series_from_payloads("A.US", BARS, [], [])
    lf.write_daily_zip(tmp_path, "A", s)
    assert lf.read_daily_zip(tmp_path, "a") == (s.dates, s.closes)
    assert lf.write_map_file(tmp_path, "A", "2024-01-02", None).read_text() == "20240102,a\n20501231,a\n"
    assert lf.write_map_file(tmp_path, "B", "2024-01-02", "2024-01-05").read_text() == "20240102,b\n20240105,b\n"


def test_series_drops_unusable_bars_and_records_bad_splits():
    s = series_from_payloads("A.US", BARS + [dict(date="2024-01-08", close=0, adjusted_close=0), "junk"], [dict(date="2024-01-04", split="x")], None)
    assert len(s.dates) == 4 and s.notes and s.dividends == []


def store(tmp_path, routes_, budget=10_000):
    return RawStore(tmp_path / "raw", Client("t", budget=budget, opener=opener(routes_)))


def with_events(path, url):
    if path.startswith("splits/"):
        return SPLITS
    return DIVS if path.startswith("div/") else routes(path, url)


def routes(path, url):
    if path == "exchange-symbol-list/PA":
        if "delisted=1" in url:
            return [dict(Code="GONE", Type="Common Stock"), dict(Code="LIVE", Type="Common Stock")]
        return [dict(Code="LIVE", Type="Common Stock"), dict(Code="FUND", Type="FUND")]
    if path.startswith("eod/"):
        return [] if "NOBARS" in path else BARS
    return []


def test_build_writes_lean_tree_for_france_with_delisted_names(tmp_path):
    reports = build(store(tmp_path, routes), "fr", tmp_path)
    by = {r["symbol"]: r for r in reports}
    assert set(by) == {"GONE.PA", "LIVE.PA"} and by["GONE.PA"]["delisted"] and not by["LIVE.PA"]["delisted"]
    base = tmp_path / "equity" / MARKETS["fr"].lean
    assert (base / "daily" / "gone.zip").exists() and (base / "factor_files" / "live.csv").exists()
    assert (base / "map_files" / "gone.csv").read_text().splitlines()[-1] == "20240105,gone"
    assert (base / "map_files" / "live.csv").read_text().splitlines()[-1] == "20501231,live"
    assert json.loads((base / "manifest.json").read_text())["lean_market"] == "euronext"


def test_build_reports_tickers_without_bars_instead_of_failing(tmp_path):
    reports = build(store(tmp_path, routes), "fr", tmp_path, codes=["NOBARS"], include_delisted=False)
    assert reports == [dict(symbol="NOBARS.PA", status="no_bars")]


def test_adjustment_is_derived_and_the_vendor_gap_is_only_reported(tmp_path):
    (r,) = build(store(tmp_path, with_events), "fr", tmp_path, codes=["LIVE"], include_delisted=False)
    assert r["adjustment"].startswith("derived") and r["worst_vs_vendor"] == pytest.approx(1 / 24, abs=1e-6)


def test_placeholder_bars_are_dropped_and_noted():
    junk = dict(date="2024-01-08", open=999999.9999, high=999999.9999, low=999999.9999, close=999999.9999, adjusted_close=999999.9999)
    s = series_from_payloads("A.PA", BARS + [junk], [], [])
    assert len(s.dates) == 4 and "placeholder bar dropped on 2024-01-08" in s.notes


def test_partial_rebuild_keeps_other_manifest_entries(tmp_path):
    build(store(tmp_path, routes), "fr", tmp_path)
    build(store(tmp_path, routes), "fr", tmp_path, codes=["LIVE"], include_delisted=False)
    entries = {t["symbol"]: t for t in json.loads((tmp_path / "equity" / "euronext" / "manifest.json").read_text())["tickers"]}
    assert set(entries) == {"GONE.PA", "LIVE.PA"} and not entries["LIVE.PA"]["unreliable"]


def test_factor_files_always_open_on_the_first_bar(tmp_path):
    assert lf.with_start_row([], "2024-01-02", 100.0) == [("2024-01-02", 1.0, 1.0, 100.0)]
    rows = [("2024-01-03", 0.96, 0.25, 100.0)]
    assert lf.with_start_row(rows, "2024-01-02", 99.0) == [("2024-01-02", 0.96, 0.25, 99.0)] + rows
    assert lf.with_start_row([("2024-01-02", 0.5, 1.0, 1.0)], "2024-01-02", 1.0) == [("2024-01-02", 0.5, 1.0, 1.0)]
    build(store(tmp_path, with_events), "fr", tmp_path, codes=["LIVE"], include_delisted=False)
    assert (tmp_path / "equity" / "euronext" / "factor_files" / "live.csv").read_text().splitlines()[0] == "20240102,0.96,0.25,100"
