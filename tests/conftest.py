from __future__ import annotations

import io
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from aht import fetch, sqm
from aht.cli import main
from aht.data import Dataset, demo_dir, load


def _offline() -> None:
    raise OSError("tests never use the network")


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Never pick up a real ./private-data folder or $AHT_DATA_DIR, or reach a real website, while testing."""
    monkeypatch.delenv("AHT_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))
    monkeypatch.setattr(fetch, "ssl_context", _offline)


@pytest.fixture(scope="session")
def demo() -> Dataset:
    return load(demo_dir())


@pytest.fixture
def run_cli():
    """Run the CLI in-process and return (exit code, output)."""

    def run(*argv: str, width: int = 120) -> tuple[int, str]:
        stream = io.StringIO()
        code = main(["--width", str(width), *argv], stream=stream)
        return code, stream.getvalue()

    return run


# ---------------------------------------------------------------------- a fake SQM Research site

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def reading_days(first: date, last: date) -> list[date]:
    """SQM dates its weekly readings the 1st, 8th, 15th and 22nd of each month."""
    days, year, month = [], first.year, first.month
    while (year, month) <= (last.year, last.month):
        days += [day for d in (1, 8, 15, 22) if first <= (day := date(year, month, d)) <= last]
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return days


def rents_page(rows: list[tuple[str, float, float, float]], week_ending: date) -> bytes:
    """A weekly rents page laid out like SQM's: the chart's data, then a table for the latest week."""
    data = [{"date": d, "houses_all": h, "houses_3": h - 10, "units_all": u, "units_2": u + 5, "combined": c}
            for d, h, u, c in rows]
    when = f"{week_ending.day:02d} {MONTHS[week_ending.month - 1]} {week_ending.year}"
    return (f"<html><script>var chartData = {json.dumps(data, separators=(',', ':'))};</script>"
            f'<table><tr><td colspan="2">Week ending\n    <br>{when}</td><td>($)</td></tr>'
            f'<tr><td class="text-nowrap">Combined</td>\n\n<td>{rows[-1][3]:.2f}</td></tr></table></html>').encode()


def vacancy_page(rows: list[tuple[str, float, int]]) -> bytes:
    """A vacancy rates page laid out like SQM's, which writes most numbers as strings."""
    data = [{"year": int(m[:4]), "month": int(m[5:]), "properties": "250000", "listings": str(n), "vr": f"{rate / 100:.4f}"}
            for m, rate, n in rows]
    return f"<html><script>var vacancyData = {json.dumps(data, separators=(',', ':'))};</script></html>".encode()


class FakeSqm:
    """SQM Research's weekly rents and vacancy rate pages for every region, with made-up figures."""

    def __init__(self) -> None:
        self.first = date(2022, 1, 1)
        self.last = date(2026, 12, 1)  # the newest weekly reading, for the week ending three days later
        self.vacancy_to = "2026-10"
        self.down: set[str] = set()    # regions whose pages fail to load
        self.calls: list[str] = []

    def advance(self) -> None:
        """Publish the next week's rents."""
        day = self.last
        self.last = day + timedelta(days=7) if day.day < 22 else date(day.year + day.month // 12, day.month % 12 + 1, 1)

    @staticmethod
    def rent(code: str, n: int) -> tuple[float, float, float]:
        """Houses, units and dwellings rents for a region's n-th weekly reading."""
        k = sqm.RENT_REGIONS.index(code)
        return 600 + 25 * k + n, 450 + 20 * k + n / 2, 520 + 22 * k + n * 0.75

    def rent_rows(self, code: str) -> list[tuple[str, float, float, float]]:
        return [(day.isoformat(), *self.rent(code, n)) for n, day in enumerate(reading_days(self.first, self.last))]

    def vacancy_rows(self, code: str) -> list[tuple[str, float, int]]:
        k = sqm.VACANCY_REGIONS.index(code)
        months = sorted({day.isoformat()[:7] for day in reading_days(self.first, self.last)})
        months = [m for m in months if m <= self.vacancy_to]
        return [(m, round(1 + 0.1 * k + 0.01 * i, 2), 1000 * (k + 1) + 10 * i) for i, m in enumerate(months)]

    def get(self, url: str) -> bytes:
        self.calls.append(url)
        for code in sqm.RENT_REGIONS:
            if url == sqm.rents_url(code) and code not in self.down:
                return rents_page(self.rent_rows(code), self.last + timedelta(days=3))
        for code in sqm.VACANCY_REGIONS:
            if url == sqm.vacancy_url(code) and code not in self.down:
                return vacancy_page(self.vacancy_rows(code))
        raise OSError(f"404 for {url}")


@pytest.fixture
def sqm_site() -> FakeSqm:
    return FakeSqm()


@pytest.fixture
def sqm_data(tmp_path: Path, sqm_site: FakeSqm) -> Path:
    """A data folder with the demo releases and rental reviews, and SQM figures read from the fake site."""
    path = tmp_path / "with-sqm"
    shutil.copytree(demo_dir(), path)
    result = fetch.RentFetcher(path, sqm_site.get, delay=0).run()
    assert result.error is None and not result.problems
    return path
