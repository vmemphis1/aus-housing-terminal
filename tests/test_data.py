from __future__ import annotations

import json
from pathlib import Path

import pytest

from aht.data import (
    DataError,
    demo_dir,
    load,
    release_template,
    rents_template,
    resolve_data_dir,
    validate_dir,
    validate_release,
    validate_rents,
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
