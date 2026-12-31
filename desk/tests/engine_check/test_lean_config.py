import datetime as dt
import json

import pytest

from eodhd_lean_lake.lean_config import PROPERTIES_ROW, easter, euronext_holidays, install_market


def test_easter_known_dates():
    assert [easter(y) for y in (2019, 2024, 2025)] == [dt.date(2019, 4, 21), dt.date(2024, 3, 31), dt.date(2025, 4, 20)]


def test_holidays_are_weekdays_and_include_good_friday():
    days = euronext_holidays(2024, 2024)
    assert dt.date(2024, 3, 29) in days and dt.date(2024, 4, 1) in days and all(d.weekday() < 5 for d in days)


def lean_folder(tmp_path):
    (tmp_path / "market-hours").mkdir()
    (tmp_path / "symbol-properties").mkdir()
    (tmp_path / "market-hours" / "market-hours-database.json").write_text(json.dumps({"entries": {"Equity-usa-[*]": {}}}))
    (tmp_path / "symbol-properties" / "symbol-properties-database.csv").write_text("usa,[*],equity,,USD,1,0.01,1\n")
    return tmp_path


def test_install_is_idempotent_and_keeps_existing_entries(tmp_path):
    root = lean_folder(tmp_path)
    install_market("fr", root)
    install_market("fr", root)
    entries = json.loads((root / "market-hours" / "market-hours-database.json").read_text())["entries"]
    assert set(entries) == {"Equity-usa-[*]", "Equity-euronext-[*]"}
    assert entries["Equity-euronext-[*]"]["exchangeTimeZone"] == "Europe/Paris"
    rows = (root / "symbol-properties" / "symbol-properties-database.csv").read_text().splitlines()
    assert rows.count(PROPERTIES_ROW) == 1 and rows[0].startswith("usa")


def test_install_refuses_a_folder_that_is_not_lean_data(tmp_path):
    with pytest.raises(FileNotFoundError):
        install_market("fr", tmp_path)
    assert install_market("us", tmp_path)["changed"] is False
