"""Read SQM Research's weekly rents and vacancy rate pages.

SQM Research publishes two series on its website that otherwise have to be
typed in from a rental review:

* **Weekly rents**: the median advertised ("asking") rent for all houses, all
  units and all dwellings (SQM's "combined") in each capital city, about once a
  week. The capital city average weights the eight capitals by their dwelling
  counts; the national figure covers the whole country.
* **Vacancy rates**: each month, the share of the estimated rental stock that has
  been advertised for three weeks or more, for each capital and Australia.

Each page draws its chart from a JSON array in the HTML that holds the whole
history: weekly rents from August 2009 (four readings a month, dated the 1st,
8th, 15th and 22nd) and vacancy rates from January 2005. The weekly rents page
also has a table headed "Week ending 04 Dec 2026" for the latest reading.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any

SITE = "https://sqmresearch.com.au"
RENTS_PAGE = SITE + "/property/weekly-rents?"
VACANCY_PAGE = SITE + "/property/vacancy-rates?"

# Each region's page, as the query string SQM's own city links use.
PAGES = {
    "SYD": "region=nsw-Sydney&type=c",
    "MEL": "region=vic-Melbourne&type=c",
    "BNE": "region=qld-Brisbane&type=c",
    "ADL": "region=sa-Adelaide&type=c",
    "PER": "region=wa-Perth&type=c",
    "HOB": "region=tas-Hobart&type=c",
    "DRW": "region=nt-Darwin&type=c",
    "CBR": "region=act-Canberra&type=c",
    "CAP": "avg=1",
    "AUS": "national=1",
}
RENT_REGIONS: tuple[str, ...] = tuple(PAGES)
# SQM publishes no capital city average for vacancy.
VACANCY_REGIONS: tuple[str, ...] = tuple(code for code in PAGES if code != "CAP")

# Property type -> key in the rents chart data. SQM also has 3-bed houses and 2-bed units.
RENT_KEYS = {"houses": "houses_all", "units": "units_all", "dwellings": "combined"}

_MONTHS = {name: i for i, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_WEEK_ENDING = re.compile(r"Week\s+ending\s*(?:<br\s*/?>\s*)?(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", re.I)
_COMBINED_CELL = re.compile(r"<td[^>]*>\s*Combined\s*</td>\s*<td[^>]*>\s*\$?([\d,]+(?:\.\d+)?)\s*</td>", re.I)


class PageError(Exception):
    """The page does not look like an SQM Research weekly rents or vacancy rate page."""


@dataclass
class RentPage:
    """One region's weekly rents: SQM's date for each reading and the houses, units and dwellings rents."""

    rows: list[tuple[str, float | None, float | None, float | None]]
    week_ending: str | None


def rents_url(code: str) -> str:
    return RENTS_PAGE + PAGES[code]


def vacancy_url(code: str) -> str:
    return VACANCY_PAGE + PAGES[code]


def _arrays(html: str, first_key: str) -> Iterator[list[dict[str, Any]]]:
    """Every JSON array of objects in the page whose objects start with ``first_key``."""
    for match in re.finditer(r'\[\s*\{\s*"' + re.escape(first_key) + r'".*?\}\s*\]', html, re.S):
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(data, list) and data and all(isinstance(item, dict) for item in data):
            yield data


def _number(value: Any) -> float | None:
    """A number from the chart data, which writes some as strings. Blank or non-numeric is None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        try:
            value = float(value.replace(",", ""))
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _iso_day(text: Any) -> str | None:
    try:
        return date.fromisoformat(str(text)[:10]).isoformat()
    except ValueError:
        return None


def parse_rents_page(html: str) -> RentPage:
    """The weekly rents history in a region's page, oldest first."""
    data = next((d for d in _arrays(html, "date") if {"date", *RENT_KEYS.values()} <= set(d[0])), None)
    if data is None:
        raise PageError("the page has no weekly rents chart data")
    by_date: dict[str, tuple[float | None, float | None, float | None]] = {}
    for item in data:
        day = _iso_day(item.get("date"))
        if day is None:
            continue
        values = [_number(item.get(key)) for key in RENT_KEYS.values()]
        values = [v if v is not None and v > 0 else None for v in values]
        if any(v is not None for v in values):
            by_date[day] = (values[0], values[1], values[2])
    if not by_date:
        raise PageError("the weekly rents chart data has no readings")
    rows = [(day, *by_date[day]) for day in sorted(by_date)]
    return RentPage(rows, _week_ending(html, rows[-1][3]))


def _week_ending(html: str, last_combined: float | None) -> str | None:
    """The "Week ending" date of the latest-reading table, if that table shows the chart's last reading."""
    match = _WEEK_ENDING.search(html)
    month = _MONTHS.get(match.group(2).lower()) if match else None
    if match is None or month is None:
        return None
    try:
        day = date(int(match.group(3)), month, int(match.group(1)))
    except ValueError:
        return None
    combined = _COMBINED_CELL.search(html)
    if combined and last_combined is not None and abs(float(combined.group(1).replace(",", "")) - last_combined) > 0.01:
        return None  # the table and the chart disagree, so the date may not belong to the last reading
    return day.isoformat()


def parse_vacancy_page(html: str) -> list[tuple[str, float, int | None]]:
    """(month, vacancy rate %, vacant listings) for every month in a region's page, oldest first."""
    data = next((d for d in _arrays(html, "year") if {"year", "month", "vr"} <= set(d[0])), None)
    if data is None:
        raise PageError("the page has no vacancy rate chart data")
    by_month: dict[str, tuple[float, int | None]] = {}
    for item in data:
        year, month, rate = _number(item.get("year")), _number(item.get("month")), _number(item.get("vr"))
        if year is None or month is None or rate is None or not 1 <= month <= 12 or rate < 0:
            continue
        listings = _number(item.get("listings"))
        by_month[f"{int(year):04d}-{int(month):02d}"] = (round(rate * 100, 2), None if listings is None else int(listings))
    if not by_month:
        raise PageError("the vacancy rate chart data has no readings")
    return [(month, *by_month[month]) for month in sorted(by_month)]
