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
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from .regions import BY_CODE, CAPITALS, CODES, PROPERTY_TYPES

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
RELEASE_FIELDS = ("m", "q", "a", "yield", "median", "from_peak", "peak")
RENT_FIELDS = ("rent", "q", "a")
ENV_VAR = "AHT_DATA_DIR"
LOCAL_DIR = "private-data"


class DataError(Exception):
    """Raised when a data directory or file cannot be used."""


@dataclass
class Release:
    as_at: str
    source: str = ""
    regions: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)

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
class Dataset:
    releases: list[Release]
    rents: list[RentQuarter]
    demo: bool
    location: str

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
        releases.append(Release(raw["asAt"], str(raw.get("source", "")), raw.get("regions", {})))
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
    return Dataset(releases, rents, is_demo, str(path))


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
    return {"asAt": month, "source": "", "regions": regions}


def rents_template(month: str) -> dict[str, Any]:
    if not MONTH_RE.match(month) or month[5:] not in ("03", "06", "09", "12"):
        raise DataError("Quarter must be its last month, like 2026-12")
    blank = {"rent": None, "q": None, "a": None}
    covered = list(CAPITALS) + ["CAP", "REG", "AUS"]
    return {"asAt": month, "source": "", "regions": {
        code: {"dwellings": dict(blank), "houses": dict(blank), "units": dict(blank), "vacancy": None}
        for code in covered}}
