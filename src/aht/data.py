"""Loading, validating and templating the release files the terminal reads.

A data directory holds two folders of JSON files:

``releases/YYYY-MM.json``
    One file per monthly Home Value Index release, named for the month the
    results are *as at*. Each region lists, per property type, the published
    month / quarter / annual % change, gross yield %, median value and, for
    dwellings, the change from peak.

``rents/YYYY-MM.json``
    One file per quarterly rental review, named for the quarter's last month,
    with median weekly rents, rent changes and the vacancy rate.

Every field is optional: leave out what a release does not publish. See
``docs/data-format.md`` for the full schema.

The fetcher also writes two files from SQM Research (see :mod:`aht.sqm`):
``sqm/weekly-rents.json`` with weekly asking rents and ``sqm/vacancy.json`` with
monthly vacancy rates. Where they cover a region they are used in place of the
rental review files.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from importlib import resources
from pathlib import Path
from typing import Any

from .regions import BY_CODE, CAPITALS, CODES, PROPERTY_TYPES

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
RELEASE_FIELDS = ("m", "q", "a", "yield", "median", "from_peak", "peak")
RENT_FIELDS = ("rent", "q", "a")
ENV_VAR = "AHT_DATA_DIR"
LOCAL_DIR = "private-data"
WEEKLY_RENTS_FILE = "sqm/weekly-rents.json"
VACANCY_FILE = "sqm/vacancy.json"
WEEKLY_COLUMNS = ("date", "houses", "units", "dwellings")
VACANCY_COLUMNS = ("month", "rate", "vacancies")


class DataError(Exception):
    """Raised when a data directory or file cannot be used."""


@dataclass
class Release:
    as_at: str
    source: str = ""
    regions: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    published: str | None = None

    def get(self, region: str, ptype: str, name: str) -> Any:
        value = self.regions.get(region, {}).get(ptype, {}).get(name)
        if name == "peak":
            return value if isinstance(value, str) and MONTH_RE.match(value) else None
        return _num(value)


@dataclass
class RentQuarter:
    as_at: str
    source: str = ""
    regions: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get(self, region: str, ptype: str, name: str) -> float | None:
        return _num(self.regions.get(region, {}).get(ptype, {}).get(name))

    def vacancy(self, region: str) -> float | None:
        return _num(self.regions.get(region, {}).get("vacancy"))


@dataclass
class WeeklyRents:
    """SQM Research's weekly asking rents for one region, oldest reading first."""

    dates: list[str]
    values: dict[str, list[float | None]]
    week_ending: str | None = None

    @property
    def latest_date(self) -> str | None:
        return self.dates[-1] if self.dates else None

    @property
    def as_at(self) -> str | None:
        """The week the latest reading covers: the table's "week ending" date, else SQM's date for it."""
        return self.week_ending or self.latest_date

    def latest(self, ptype: str) -> float | None:
        values = self.values.get(ptype) or []
        return values[-1] if values else None

    def change(self, ptype: str, months: int) -> float | None:
        """% change of the latest reading on the one ``months`` months earlier, as SQM's own table reports it."""
        values = self.values.get(ptype) or []
        if not self.dates or not values or values[-1] is None:
            return None
        last = date.fromisoformat(self.dates[-1])
        year, month = divmod(last.year * 12 + last.month - 1 - months, 12)
        target = date(year, month + 1, min(last.day, 28)).isoformat()
        # The reading on that day, else the closest one in the week before it.
        earlier = [i for i, d in enumerate(self.dates) if d <= target]
        if not earlier:
            return None
        i = earlier[-1]
        if self.dates[i] < (date.fromisoformat(target) - timedelta(days=7)).isoformat() or not values[i]:
            return None
        return round(100 * (values[-1] / values[i] - 1), 2)

    def series(self, ptype: str, since: str | None = None) -> list[tuple[str, float]]:
        values = self.values.get(ptype) or []
        return [(d, v) for d, v in zip(self.dates, values, strict=False) if v is not None and (since is None or d >= since)]


@dataclass
class Dataset:
    releases: list[Release]
    rents: list[RentQuarter]
    demo: bool
    location: str
    weekly_rents: dict[str, WeeklyRents] = field(default_factory=dict)
    vacancy: dict[str, list[tuple[str, float]]] = field(default_factory=dict)

    @property
    def latest(self) -> str | None:
        return self.releases[-1].as_at if self.releases else None


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


# --------------------------------------------------------------------------- locating data

def demo_dir() -> Path:
    return Path(str(resources.files("aht") / "demo_data"))


def resolve_data_dir(explicit: str | None = None) -> Path:
    """Pick the data directory: --data-dir, then $AHT_DATA_DIR, then ./private-data, then the demo."""
    for candidate in (explicit, os.environ.get(ENV_VAR)):
        if candidate:
            path = Path(candidate).expanduser()
            if not path.is_dir():
                raise DataError(f"Data directory not found: {path}")
            return path
    local = Path.cwd() / LOCAL_DIR
    if (local / "releases").is_dir():
        return local
    return demo_dir()


def own_data_dir(explicit: str | None = None) -> Path:
    """Where fetched releases are written: --data-dir, then $AHT_DATA_DIR, then ./private-data.

    Unlike :func:`resolve_data_dir` this never falls back to the bundled demo data,
    and the folder does not have to exist yet.
    """
    for candidate in (explicit, os.environ.get(ENV_VAR)):
        if candidate:
            return Path(candidate).expanduser()
    return Path.cwd() / LOCAL_DIR


# --------------------------------------------------------------------------- loading

def load(path: Path) -> Dataset:
    releases_dir, rents_dir = path / "releases", path / "rents"
    if not releases_dir.is_dir():
        raise DataError(f"No 'releases' folder in {path}")
    releases, rents, demo_flags = [], [], []
    for file in sorted(releases_dir.glob("*.json")):
        raw = _read(file)
        problems = validate_release(raw, file.stem)
        if problems:
            raise DataError(f"{file}: {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""))
        demo_flags.append(bool(raw.get("demo")))
        origin = raw.get("origin")
        published = origin.get("published") if isinstance(origin, dict) else raw.get("published")
        releases.append(Release(raw["asAt"], str(raw.get("source", "")), raw.get("regions", {}), published))
    if rents_dir.is_dir():
        for file in sorted(rents_dir.glob("*.json")):
            raw = _read(file)
            problems = validate_rents(raw, file.stem)
            if problems:
                raise DataError(f"{file}: {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""))
            demo_flags.append(bool(raw.get("demo")))
            rents.append(RentQuarter(raw["asAt"], str(raw.get("source", "")), raw.get("regions", {})))
    if not releases:
        raise DataError(f"No release files in {releases_dir}")
    releases.sort(key=lambda r: r.as_at)
    rents.sort(key=lambda r: r.as_at)
    is_demo = path.resolve() == demo_dir().resolve() or (bool(demo_flags) and all(demo_flags))
    weekly, vacancy = load_sqm(path)
    return Dataset(releases, rents, is_demo, str(path), weekly, vacancy)


def load_sqm(path: Path) -> tuple[dict[str, WeeklyRents], dict[str, list[tuple[str, float]]]]:
    """SQM Research's weekly rents and vacancy rates by region, or empty when they have not been fetched."""
    weekly: dict[str, WeeklyRents] = {}
    vacancy: dict[str, list[tuple[str, float]]] = {}
    for name, check in ((WEEKLY_RENTS_FILE, validate_weekly_rents), (VACANCY_FILE, validate_vacancy)):
        file = path / name
        if not file.is_file():
            continue
        raw = _read(file)
        problems = check(raw)
        if problems:
            raise DataError(f"{file}: {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""))
        for code, body in raw["regions"].items():
            rows = body.get("rows") or []
            if name == WEEKLY_RENTS_FILE:
                values = {ptype: [_num(row[k]) for row in rows] for k, ptype in enumerate(WEEKLY_COLUMNS[1:], start=1)}
                weekly[code] = WeeklyRents([row[0] for row in rows], values, body.get("week_ending"))
            else:
                vacancy[code] = [(row[0], float(row[1])) for row in rows if _num(row[1]) is not None]
    return weekly, vacancy


def _read(file: Path) -> dict[str, Any]:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DataError(f"{file}: not valid JSON ({exc.msg}, line {exc.lineno})") from exc
    if not isinstance(data, dict):
        raise DataError(f"{file}: expected a JSON object")
    return data


# --------------------------------------------------------------------------- validation

def validate_release(raw: dict[str, Any], stem: str | None = None) -> list[str]:
    problems: list[str] = []
    as_at = raw.get("asAt")
    if not isinstance(as_at, str) or not MONTH_RE.match(as_at):
        return ["'asAt' must be a month like \"2026-10\""]
    if stem is not None and stem != as_at:
        problems.append(f"file name should be {as_at}.json")
    regions = raw.get("regions")
    if not isinstance(regions, dict):
        return problems + ["'regions' must be an object keyed by region code"]
    for code, types in regions.items():
        if code not in BY_CODE:
            problems.append(f"unknown region code '{code}'")
            continue
        if not isinstance(types, dict):
            problems.append(f"{code}: expected an object of property types")
            continue
        for ptype, figures in types.items():
            if ptype not in PROPERTY_TYPES:
                problems.append(f"{code}: unknown property type '{ptype}'")
                continue
            if not isinstance(figures, dict):
                problems.append(f"{code}.{ptype}: expected an object")
                continue
            for name, value in figures.items():
                if name not in RELEASE_FIELDS:
                    problems.append(f"{code}.{ptype}: unknown field '{name}'")
                elif name == "peak":
                    if value is not None and not (isinstance(value, str) and MONTH_RE.match(value)):
                        problems.append(f"{code}.{ptype}.peak must be a month like \"2026-02\"")
                elif value is not None and _num(value) is None:
                    problems.append(f"{code}.{ptype}.{name} must be a number or null")
                elif name == "m" and value is not None and abs(value) > 10:
                    problems.append(f"{code}.{ptype}.m = {value} looks too large for a monthly % change")
                elif name == "median" and value is not None and not 10_000 <= value <= 20_000_000:
                    problems.append(f"{code}.{ptype}.median = {value} should be a dollar value")
    return problems


def validate_rents(raw: dict[str, Any], stem: str | None = None) -> list[str]:
    problems: list[str] = []
    as_at = raw.get("asAt")
    if not isinstance(as_at, str) or not MONTH_RE.match(as_at):
        return ["'asAt' must be a month like \"2026-09\""]
    if as_at[5:] not in ("03", "06", "09", "12"):
        problems.append("'asAt' should be a quarter's last month (03, 06, 09 or 12)")
    if stem is not None and stem != as_at:
        problems.append(f"file name should be {as_at}.json")
    regions = raw.get("regions")
    if not isinstance(regions, dict):
        return problems + ["'regions' must be an object keyed by region code"]
    for code, body in regions.items():
        if code not in BY_CODE:
            problems.append(f"unknown region code '{code}'")
            continue
        if not isinstance(body, dict):
            problems.append(f"{code}: expected an object")
            continue
        for key, value in body.items():
            if key == "vacancy":
                if value is not None and _num(value) is None:
                    problems.append(f"{code}.vacancy must be a number or null")
            elif key in PROPERTY_TYPES:
                if not isinstance(value, dict):
                    problems.append(f"{code}.{key}: expected an object")
                    continue
                for name, v in value.items():
                    if name not in RENT_FIELDS:
                        problems.append(f"{code}.{key}: unknown field '{name}'")
                    elif v is not None and _num(v) is None:
                        problems.append(f"{code}.{key}.{name} must be a number or null")
            else:
                problems.append(f"{code}: unknown key '{key}'")
    return problems


def _validate_series(raw: Any, columns: tuple[str, ...], key_re: re.Pattern[str], example: str,
                     check: Callable[[list[Any]], str | None]) -> list[str]:
    """Shared checks for the SQM files: known regions, each with rows of ``columns`` in date order.

    The first column is the row's date or month, written like ``example``.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("regions"), dict):
        return ["'regions' must be an object keyed by region code"]
    problems: list[str] = []
    for code, body in raw["regions"].items():
        if code not in BY_CODE:
            problems.append(f"unknown region code '{code}'")
            continue
        rows = body.get("rows") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            problems.append(f"{code}: expected an object with a 'rows' list")
            continue
        previous = ""
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns):
                problems.append(f"{code}: each row must be [{', '.join(columns)}]")
                break
            key = row[0]
            if not isinstance(key, str) or not key_re.match(key):
                problems.append(f"{code}: {key!r} should be a {columns[0]} like {example}")
                break
            if key <= previous:
                problems.append(f"{code}: rows must be in {columns[0]} order without repeats ({key})")
                break
            previous = key
            problem = check(row)
            if problem:
                problems.append(f"{code} {key}: {problem}")
                break
    return problems


def validate_weekly_rents(raw: Any) -> list[str]:
    def check(row: list[Any]) -> str | None:
        for name, value in zip(WEEKLY_COLUMNS[1:], row[1:], strict=True):
            if value is not None and (_num(value) is None or not 20 <= value <= 20_000):
                return f"{name} = {value!r} should be a weekly rent in dollars or null"
        return None

    problems = _validate_series(raw, WEEKLY_COLUMNS, DAY_RE, '"2026-12-01"', check)
    for code, body in (raw.get("regions") or {}).items() if isinstance(raw, dict) else ():
        week = body.get("week_ending") if isinstance(body, dict) else None
        if week is not None and not (isinstance(week, str) and DAY_RE.match(week)):
            problems.append(f"{code}: week_ending should be a date like \"2026-12-04\" or null")
    return problems


def validate_vacancy(raw: Any) -> list[str]:
    def check(row: list[Any]) -> str | None:
        rate, count = row[1], row[2]
        if rate is not None and (_num(rate) is None or not 0 <= rate <= 30):
            return f"rate = {rate!r} should be a vacancy rate in % or null"
        if count is not None and (not isinstance(count, int) or isinstance(count, bool) or count < 0):
            return f"vacancies = {count!r} should be a count or null"
        return None

    return _validate_series(raw, VACANCY_COLUMNS, MONTH_RE, '"2026-10"', check)


def validate_dir(path: Path) -> list[str]:
    """Every problem in every file, for `aht data validate`."""
    out: list[str] = []
    for folder, check in (("releases", validate_release), ("rents", validate_rents)):
        directory = path / folder
        if not directory.is_dir():
            if folder == "releases":
                out.append(f"missing folder: {directory}")
            continue
        for file in sorted(directory.glob("*.json")):
            try:
                raw = _read(file)
            except DataError as exc:
                out.append(str(exc))
                continue
            out.extend(f"{file.name}: {p}" for p in check(raw, file.stem))
    for name, series_check in ((WEEKLY_RENTS_FILE, validate_weekly_rents), (VACANCY_FILE, validate_vacancy)):
        file = path / name
        if not file.is_file():
            continue
        try:
            raw = _read(file)
        except DataError as exc:
            out.append(str(exc))
            continue
        out.extend(f"{name}: {p}" for p in series_check(raw))
    return out


# --------------------------------------------------------------------------- templates

def release_template(month: str) -> dict[str, Any]:
    if not MONTH_RE.match(month):
        raise DataError("Month must look like 2026-11")
    blank = {"m": None, "q": None, "a": None, "yield": None, "median": None}
    regions = {}
    for code in CODES:
        regions[code] = {
            "dwellings": {**blank, "from_peak": None, "peak": None},
            "houses": dict(blank),
            "units": dict(blank),
        }
    return {"asAt": month, "published": None, "source": "", "regions": regions}


def rents_template(month: str) -> dict[str, Any]:
    if not MONTH_RE.match(month) or month[5:] not in ("03", "06", "09", "12"):
        raise DataError("Quarter must be its last month, like 2026-12")
    blank = {"rent": None, "q": None, "a": None}
    covered = list(CAPITALS) + ["CAP", "REG", "AUS"]
    return {"asAt": month, "source": "", "regions": {
        code: {"dwellings": dict(blank), "houses": dict(blank), "units": dict(blank), "vacancy": None}
        for code in covered}}
