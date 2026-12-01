from __future__ import annotations

import pytest

from aht.charts import ChartSpec, MapPoint, Series, momentum_map, nice_bound, nice_ticks, sparkline, time_chart


def test_nice_ticks_are_round_and_inside_the_range() -> None:
    assert nice_ticks(0.575, 1.225, 7) == [0.6, 0.8, 1.0, 1.2]
    assert nice_ticks(-1.7, 2.3, 9) == [-1.0, 0.0, 1.0, 2.0]


@pytest.mark.parametrize("rows", range(3, 20))
def test_nice_ticks_never_crowd_the_axis(rows: int) -> None:
    ticks = nice_ticks(-1.7, 2.3, rows)
    assert 1 <= len(ticks) <= max(2, (rows + 1) // 2)
    assert all(-1.7 <= t <= 2.3 for t in ticks)


@pytest.mark.parametrize(("value", "expected"), [(1.96, 2.0), (0.37, 0.4), (2.01, 2.5), (0.0, 1.0)])
def test_nice_bound(value: float, expected: float) -> None:
    assert nice_bound(value) == pytest.approx(expected)


def test_time_chart_fits_its_box() -> None:
    months = [f"2025-{m:02d}" for m in range(1, 13)] + [f"2026-{m:02d}" for m in range(1, 11)]
    values = [((-1) ** k) * k / 10 for k in range(len(months))]
    spec = ChartSpec(months, [Series(values, "red", "bars"), Series(values, "blue")], unit="% a month")
    lines = time_chart(spec, 50, 10)
    assert len(lines) == 10
    assert lines[0].plain == "% a month"
    assert all(line.cell_len <= 50 for line in lines)


def test_time_chart_without_data() -> None:
    lines = time_chart(ChartSpec([], [Series([])]), 30, 5)
    assert lines[0].plain == "no data"


def test_momentum_map_fits_its_box() -> None:
    points = [MapPoint("SYD", -0.8, 0.12, "Bottom forming"), MapPoint("ADL", 1.5, -0.04, "Top forming"),
              MapPoint("RNSW", 0.2, -0.09, "Top forming", minor=True)]
    lines = momentum_map(points, 70, 20, selected="SYD", trail=[(-1.4, -0.2), (-1.2, 0.0)])
    assert len(lines) == 20
    assert all(line.cell_len <= 70 for line in lines)
    text = "\n".join(line.plain for line in lines)
    for label in ("SYD", "ADL", "RNSW", "RISING", "FALLING"):
        assert label in text


def test_sparkline() -> None:
    assert sparkline([1, 2, 3]).plain == "▁▅█"
    assert sparkline([]).plain == ""
