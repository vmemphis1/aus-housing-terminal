from __future__ import annotations

import math

import pytest

from aht import model
from aht.data import Release
from aht.regions import CODES


def test_fixed_rounds_like_javascript_to_fixed() -> None:
    assert model.fixed(0.125, 2) == 0.13
    assert model.fixed(-0.125, 2) == -0.13
    assert model.fixed(1.005, 2) == 1.0  # stored as 1.00499..., as in JavaScript
    assert model.fixed(2.5, 0) == 3.0


def test_month_labels_round_trip() -> None:
    for label in ("2000-06", "2023-01", "2026-12"):
        assert model.month_label(model.month_index(label)) == label


def test_solve() -> None:
    assert model.solve([[2.0, 1.0], [1.0, 3.0]], [3.0, 5.0]) == pytest.approx([0.8, 1.4])


def test_quad_recovers_slope_and_curvature() -> None:
    y = [1 + 0.5 * s + 0.25 * s * s for s in range(-5, 1)]
    slope, curvature = model.quad(y)
    assert slope == pytest.approx(0.5)
    assert curvature == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("gradient", "accel", "expected"),
    [
        (0.5, 0.0, "Rising"),
        (0.5, -0.02, "Rising"),
        (0.5, -0.05, "Top forming"),
        (0.0, -0.10, "Top forming"),
        (-0.5, 0.0, "Falling"),
        (-0.5, 0.02, "Falling"),
        (-0.5, 0.05, "Bottom forming"),
        (None, 0.10, "n/a"),
    ],
)
def test_phase(gradient: float | None, accel: float | None, expected: str) -> None:
    assert model.phase(gradient, accel) == expected


def _compound(path: list[float]) -> float:
    total = 1.0
    for g in path:
        total *= 1 + g / 100
    return (total - 1) * 100


def test_reconcile_recovers_a_known_path() -> None:
    truth = [0.8 * math.sin(k / 4) for k in range(36)]
    t_last = model.month_index("2026-10")
    t_first = t_last - 35
    releases = []
    for k in range(24, 36):
        figures = {"m": truth[k], "q": _compound(truth[k - 2: k + 1]), "a": _compound(truth[k - 11: k + 1])}
        releases.append(Release(model.month_label(t_first + k), "", {"SYD": {"dwellings": figures}}))
    path, first_print = model.reconcile(releases, "SYD", "dwellings", t_first + 13, t_last)
    growth = [math.expm1(v) * 100 for v in path]
    assert growth[-12:] == pytest.approx(truth[-12:], abs=0.02)
    assert first_print[t_last] == truth[-1]


def test_every_region_gets_a_signal(demo) -> None:
    result = model.analyse(demo.releases, "dwellings")
    assert {s["region"] for s in result["signals"]} == set(CODES)
    for s in result["signals"]:
        assert s["phase"] in model.PHASES
        assert s["month"] == demo.latest


def test_series_are_monthly_and_start_near_100(demo) -> None:
    series = model.analyse(demo.releases)["series"]
    syd = [p for p in series if p["region"] == "SYD"]
    months = [model.month_index(p["month"]) for p in syd]
    assert months == list(range(months[0], months[0] + len(months)))
    assert syd[0]["index"] == pytest.approx(100, abs=2)
    assert all(p["gradient"] is None for p in syd[: model.WINDOW - 1])
    assert all(p["gradient"] is not None for p in syd[model.WINDOW - 1:])


def test_months_to_turn_follows_the_curvature(demo) -> None:
    for ptype in ("dwellings", "houses", "units"):
        for s in model.analyse(demo.releases, ptype)["signals"]:
            if s["months_to_turn"] is None:
                continue
            assert s["gradient"] * s["accel"] < 0
            assert 0 < s["months_to_turn"] <= 24
            assert s["months_to_turn"] == pytest.approx(-s["gradient"] / s["accel"], abs=0.06)


def test_demo_regression(demo) -> None:
    """Pinned results for the bundled demo data, so model changes are deliberate."""
    sig = {s["region"]: s for s in model.analyse(demo.releases)["signals"]}
    syd = sig["SYD"]
    assert (syd["phase"], syd["gradient"], syd["accel"], syd["months_to_turn"], syd["change_to_turn"]) == (
        "Bottom forming", -0.844, 0.124, 6.8, -2.9)
    assert (sig["ADL"]["phase"], sig["ADL"]["gradient"]) == ("Top forming", 1.481)
    assert (sig["AUS"]["phase"], sig["AUS"]["gradient"]) == ("Falling", -0.22)


def test_valuation(demo) -> None:
    rows = {r["region"]: r for r in model.run(demo)["valuation"]}
    assert set(rows) == set(CODES)
    syd = rows["SYD"]
    assert syd["D_med"] == 1_250_000
    assert syd["D_y"] == demo.releases[-1].get("SYD", "dwellings", "yield")
    assert syd["rent"] is not None and syd["vac"] is not None
    assert rows["RNSW"]["rent"] is None and rows["RNSW"]["vac"] is None
