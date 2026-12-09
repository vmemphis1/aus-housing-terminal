from __future__ import annotations

import json
from pathlib import Path

import pytest

from aht.data import (
    VACANCY_FILE,
    WEEKLY_RENTS_FILE,
    DataError,
    WeeklyRents,
    demo_dir,
    load,
    release_template,
    rents_template,
    resolve_data_dir,
    validate_dir,
    validate_release,
    validate_rents,
    validate_vacancy,
    validate_weekly_rents,
)


def test_demo_data_loads_and_is_flagged(demo) -> None:
    assert demo.demo
    assert len(demo.releases) == 37
    assert len(demo.rents) == 11
    assert demo.latest == "2026-10"


def test_demo_files_are_valid_and_marked_as_demo() -> None:
    assert validate_dir(demo_dir()) == []
    files = list(demo_dir().rglob("*.json"))
    assert files
    for file in files:
        assert json.loads(file.read_text(encoding="utf-8"))["demo"] is True


def test_templates_are_valid() -> None:
    assert validate_release(release_template("2026-11"), "2026-11") == []
    assert validate_rents(rents_template("2026-12"), "2026-12") == []


def test_templates_reject_bad_months() -> None:
    with pytest.raises(DataError):
        release_template("Nov 2026")
    with pytest.raises(DataError):
        rents_template("2026-11")


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        ({"asAt": "2026-13"}, "'asAt' must be a month"),
        ({"asAt": "2026-10", "regions": {"XYZ": {}}}, "unknown region code 'XYZ'"),
        ({"asAt": "2026-10", "regions": {"SYD": {"flats": {}}}}, "unknown property type 'flats'"),
        ({"asAt": "2026-10", "regions": {"SYD": {"dwellings": {"mm": 1}}}}, "unknown field 'mm'"),
        ({"asAt": "2026-10", "regions": {"SYD": {"dwellings": {"m": "big"}}}}, "must be a number"),
        ({"asAt": "2026-10", "regions": {"SYD": {"dwellings": {"m": 25}}}}, "looks too large"),
        ({"asAt": "2026-10", "regions": {"SYD": {"dwellings": {"median": 950}}}}, "should be a dollar value"),
        ({"asAt": "2026-10", "regions": {"SYD": {"dwellings": {"peak": "March"}}}}, "peak must be a month"),
    ],
)
def test_validate_release_finds_problems(raw: dict, fragment: str) -> None:
    problems = validate_release(raw)
    assert any(fragment in p for p in problems), problems


def test_validate_release_checks_the_file_name() -> None:
    assert validate_release({"asAt": "2026-10", "regions": {}}, "2026-09") == ["file name should be 2026-10.json"]


def test_validate_rents_wants_a_quarter_end() -> None:
    problems = validate_rents({"asAt": "2026-10", "regions": {}})
    assert any("quarter's last month" in p for p in problems)


def _write(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")


def test_load_a_user_folder(tmp_path: Path) -> None:
    release = release_template("2026-10")
    release["regions"]["SYD"]["dwellings"].update(m=-0.5, q=-1.2, a=3.0)
    _write(tmp_path / "releases" / "2026-10.json", release)
    data = load(tmp_path)
    assert not data.demo
    assert data.latest == "2026-10"
    assert data.releases[0].get("SYD", "dwellings", "m") == -0.5
    assert data.rents == []


def test_load_reports_bad_files(tmp_path: Path) -> None:
    (tmp_path / "releases").mkdir()
    (tmp_path / "releases" / "2026-10.json").write_text("{", encoding="utf-8")
    with pytest.raises(DataError, match="not valid JSON"):
        load(tmp_path)


def test_load_needs_a_releases_folder(tmp_path: Path) -> None:
    with pytest.raises(DataError, match="No 'releases' folder"):
        load(tmp_path)


def test_data_folder_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    explicit, env = tmp_path / "explicit", tmp_path / "env"
    explicit.mkdir()
    env.mkdir()
    (tmp_path / "private-data" / "releases").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AHT_DATA_DIR", str(env))
    assert resolve_data_dir(str(explicit)) == explicit
    assert resolve_data_dir() == env
    monkeypatch.delenv("AHT_DATA_DIR")
    assert resolve_data_dir().resolve() == (tmp_path / "private-data").resolve()


def test_demo_is_the_fallback() -> None:
    assert resolve_data_dir() == demo_dir()


def test_missing_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(DataError, match="not found"):
        resolve_data_dir(str(tmp_path / "nowhere"))


# --------------------------------------------------------------------------- SQM Research files

def test_weekly_rents_compare_with_the_same_week_a_year_earlier() -> None:
    rents = WeeklyRents(["2025-12-01", "2025-12-08", "2026-11-22", "2026-12-01"],
                        {"dwellings": [500.0, 502.0, 515.0, 520.0], "units": [None, None, None, None]},
                        week_ending="2026-12-04")
    assert (rents.latest_date, rents.as_at, rents.latest("dwellings")) == ("2026-12-01", "2026-12-04", 520.0)
    assert rents.change("dwellings", 12) == 4.0
    assert rents.change("dwellings", 1) is None  # no reading in the week up to 1 Nov 2026
    assert rents.change("units", 12) is None and rents.change("houses", 12) is None
    assert rents.series("dwellings", since="2026-01-01") == [("2026-11-22", 515.0), ("2026-12-01", 520.0)]
    assert WeeklyRents(["2026-12-01"], {"dwellings": [520.0]}).as_at == "2026-12-01"
    assert WeeklyRents([], {}).as_at is None


def test_a_missing_week_falls_back_to_the_reading_before_it() -> None:
    assert WeeklyRents(["2025-11-24", "2026-12-01"], {"dwellings": [500.0, 520.0]}).change("dwellings", 12) == 4.0
    assert WeeklyRents(["2025-11-20", "2026-12-01"], {"dwellings": [500.0, 520.0]}).change("dwellings", 12) is None


SQM_RENTS = {"regions": {"SYD": {"page": "https://example.test/syd", "week_ending": "2026-12-04",
                                 "rows": [["2026-11-22", 700.0, 500.0, 600.0], ["2026-12-01", 710.0, None, 610.0]]}}}
SQM_VACANCY = {"regions": {"SYD": {"rows": [["2026-09", 1.5, 1200], ["2026-10", 1.6, None]]}}}


def test_load_reads_sqm_research_files(tmp_path: Path) -> None:
    _write(tmp_path / "releases" / "2026-10.json", release_template("2026-10"))
    data = load(tmp_path)
    assert data.weekly_rents == {} and data.vacancy == {}
    _write(tmp_path / WEEKLY_RENTS_FILE, SQM_RENTS)
    _write(tmp_path / VACANCY_FILE, SQM_VACANCY)
    data = load(tmp_path)
    syd = data.weekly_rents["SYD"]
    assert (syd.as_at, syd.latest("dwellings"), syd.latest("units")) == ("2026-12-04", 610.0, None)
    assert data.vacancy == {"SYD": [("2026-09", 1.5), ("2026-10", 1.6)]}
    assert validate_dir(tmp_path) == []


def rows(*rows: list) -> dict:
    return {"regions": {"SYD": {"rows": list(rows)}}}


@pytest.mark.parametrize(
    ("check", "raw", "fragment"),
    [
        (validate_weekly_rents, [], "'regions' must be an object"),
        (validate_weekly_rents, {"regions": {"XYZ": {"rows": []}}}, "unknown region code 'XYZ'"),
        (validate_weekly_rents, {"regions": {"SYD": []}}, "expected an object with a 'rows' list"),
        (validate_weekly_rents, rows(["2026-12-01", 700, 600]), "each row must be [date, houses, units, dwellings]"),
        (validate_weekly_rents, rows(["1 Dec 2026", 700, 500, 600]), "'1 Dec 2026' should be a date like \"2026-12-01\""),
        (validate_weekly_rents, rows(["2026-12-08", 700, 500, 600], ["2026-12-01", 700, 500, 600]),
         "rows must be in date order without repeats"),
        (validate_weekly_rents, rows(["2026-12-01", 700_000, 500, 600]), "houses = 700000 should be a weekly rent"),
        (validate_weekly_rents, rows(["2026-12-01", 700, "500", 600]), "units = '500' should be a weekly rent"),
        (validate_weekly_rents, {"regions": {"SYD": {"week_ending": "4 Dec", "rows": []}}}, "week_ending should be a date"),
        (validate_vacancy, rows(["2026-10-01", 1.5, 10]), "should be a month like"),
        (validate_vacancy, rows(["2026-10", 1.5, 10], ["2026-10", 1.5, 10]), "must be in month order without repeats"),
        (validate_vacancy, rows(["2026-10", 45, 100]), "rate = 45 should be a vacancy rate"),
        (validate_vacancy, rows(["2026-10", 1.5, -1]), "vacancies = -1 should be a count"),
        (validate_vacancy, rows(["2026-10", 1.5, 2.5]), "vacancies = 2.5 should be a count"),
    ],
)
def test_sqm_files_are_checked(check, raw, fragment: str) -> None:
    problems = check(raw)
    assert any(fragment in p for p in problems), problems


def test_a_bad_sqm_file_is_reported(tmp_path: Path) -> None:
    _write(tmp_path / "releases" / "2026-10.json", release_template("2026-10"))
    _write(tmp_path / VACANCY_FILE, rows(["2026-10", 45, 100]))
    assert validate_dir(tmp_path) == ["sqm/vacancy.json: SYD 2026-10: rate = 45 should be a vacancy rate in % or null"]
    with pytest.raises(DataError, match="vacancy.json"):
        load(tmp_path)
