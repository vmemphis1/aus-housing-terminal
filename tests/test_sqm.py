"""Reading SQM Research's pages, from made-up pages laid out like theirs. No network access."""

from __future__ import annotations

import json

import pytest

from aht import sqm
from aht.regions import BY_CODE


def page(data: list[dict], extra: str = "") -> str:
    return f"<html><script>var a = [1, 2]; var data = {json.dumps(data)};</script>{extra}</html>"


def latest_week(when: str, combined: str) -> str:
    return (f'<table><tr><td colspan="2">Week ending\n  <br>{when}</td><td>($)</td></tr>'
            f'<tr><td class="text-nowrap">Combined</td>\n\n<td>{combined}</td></tr></table>')


def reading(day: str, houses, units, combined) -> dict:
    return {"date": day, "houses_all": houses, "houses_3": 1, "units_all": units, "units_2": 1, "combined": combined}


def test_reads_the_weekly_rents_history() -> None:
    html = page([reading("2026-11-22", 700, 500.5, 610.25), reading("2026-12-01", 710, 505, 615.5)],
                latest_week("04 Dec 2026", "615.50"))
    result = sqm.parse_rents_page(html)
    assert result.rows == [("2026-11-22", 700.0, 500.5, 610.25), ("2026-12-01", 710.0, 505.0, 615.5)]
    assert result.week_ending == "2026-12-04"


def test_readings_are_sorted_and_cleaned() -> None:
    html = page([
        reading("2026-12-01", "1,020.5", 500, 760),
        reading("2026-11-22T00:00:00", 700, 0, 610),     # a zero is a missing figure
        reading("2026-12-01", 710, 505, 615.5),           # a repeat replaces the earlier one
        reading("2026-11-15", None, "", "n/a"),          # nothing in it
        reading("someday", 700, 500, 600),
    ])
    result = sqm.parse_rents_page(html)
    assert result.rows == [("2026-11-22", 700.0, None, 610.0), ("2026-12-01", 710.0, 505.0, 615.5)]
    assert result.week_ending is None  # no latest-week table


def test_a_latest_week_that_disagrees_with_the_chart_is_ignored() -> None:
    rows = [reading("2026-12-01", 710, 505, 615.5)]
    assert sqm.parse_rents_page(page(rows, latest_week("4 December 2026", "$615.50"))).week_ending == "2026-12-04"
    assert sqm.parse_rents_page(page(rows, latest_week("04 Dec 2026", "620.00"))).week_ending is None
    assert sqm.parse_rents_page(page(rows, latest_week("31 Feb 2026", "615.50"))).week_ending is None


def test_reads_vacancy_rates() -> None:
    html = page([
        {"year": 2026, "month": 10, "properties": "250000", "listings": "4,100", "vr": "0.0164"},
        {"year": "2026", "month": "9", "properties": "250000", "listings": 3900, "vr": 0.0156},
        {"year": 2026, "month": 8, "properties": "250000", "listings": "", "vr": "0.0151"},
        {"year": 2026, "month": 13, "properties": "250000", "listings": "1", "vr": "0.01"},
        {"year": 2026, "month": 7, "properties": "250000", "listings": "1", "vr": ""},
    ])
    assert sqm.parse_vacancy_page(html) == [("2026-08", 1.51, None), ("2026-09", 1.56, 3900), ("2026-10", 1.64, 4100)]


@pytest.mark.parametrize("html", [
    "<html>Service unavailable</html>",
    page([{"date": "2026-12-01", "price": 1}]),
    page([{"year": 2026, "month": 10, "vr": "0.01"}]),
    '<script>var data = [{"date": "2026-12-01", "houses_all": 1, ];</script>',
])
def test_pages_without_the_chart_data_are_rejected(html: str) -> None:
    with pytest.raises(sqm.PageError):
        sqm.parse_rents_page(html)


def test_a_chart_with_no_readings_is_rejected() -> None:
    with pytest.raises(sqm.PageError, match="no readings"):
        sqm.parse_rents_page(page([reading("2026-12-01", None, None, None)]))
    with pytest.raises(sqm.PageError, match="no vacancy rate chart data"):
        sqm.parse_vacancy_page(page([reading("2026-12-01", 700, 500, 600)]))
    with pytest.raises(sqm.PageError, match="no readings"):
        sqm.parse_vacancy_page(page([{"year": 2026, "month": 10, "vr": None}]))


def test_every_region_has_a_page() -> None:
    assert all(code in BY_CODE for code in sqm.PAGES)
    assert sqm.rents_url("SYD") == "https://sqmresearch.com.au/property/weekly-rents?region=nsw-Sydney&type=c"
    assert sqm.vacancy_url("AUS") == "https://sqmresearch.com.au/property/vacancy-rates?national=1"
    assert "CAP" in sqm.RENT_REGIONS and "CAP" not in sqm.VACANCY_REGIONS
