"""Publication cutoffs, revision isolation and scoring on invented figures only."""

from __future__ import annotations

import csv
import json
from dataclasses import replace

import pytest

from aht import model, replay
from aht.data import Dataset, Release, load

START = model.month_index("2020-01")


def release(offset: int, growth: float, **figures: float) -> Release:
    return Release(model.month_label(START + offset), published=model.month_label(START + offset + 1) + "-02",
                   regions={"SYD": {"dwellings": {"m": growth, **figures}}})


@pytest.fixture
def forming() -> Dataset:
    return Dataset([release(i, g) for i, g in enumerate([1.0] * 6 + [0.7, 0.3])], [], False, "synthetic")


def test_revision_erases_revised_marker_but_cannot_rewrite_vintage(forming) -> None:
    original = replay.run(forming)["rows"]
    assert len(original) == 1
    signal = original[0]
    assert (signal["published"], signal["month"], signal["warning"]) == ("2020-09-02", "2020-08", "Top")
    prefix = model.analyse(forming.releases)
    assert signal["surprise_z"] == prefix["signals"][0]["surprise_z"]
    assert prefix["series"][-1]["warning"] == "Top"

    # A subsequent quarter figure revises the fitted path through August.
    forming.releases.append(release(8, 0.5, q=4))
    revised = model.analyse(forming.releases)["series"][-2]
    assert revised["month"] == "2020-08" and revised["warning"] is None
    assert revised["surprise_z"] != signal["surprise_z"]
    assert replay.run(forming)["rows"][0] == signal


def test_shifted_onset_does_not_reissue_a_warning(forming) -> None:
    forming.releases.append(release(8, 0.2, q=1.7))
    assert model.analyse(forming.releases)["series"][-1]["warning"] == "Top"
    assert [r["warning"] for r in replay.run(forming)["rows"]] == ["Top", None]


def test_publication_order_same_day_and_late_backfill(forming) -> None:
    forming.releases += [release(8, 0.5), release(9, 0.1)]
    forming.releases[7].published = "2020-10-02"  # simultaneous August and September reports
    forming.releases.reverse()
    report = replay.run(forming)
    assert report["vintages"] == 9
    assert [r["month"] for r in report["rows"]] == ["2020-09", "2020-10"]
    forming.releases[2].published = "2020-10-15"  # unavailable for the September fit
    report = replay.run(forming)
    assert report["vintages"] == 10
    assert [r["month"] for r in report["rows"]] == ["2020-10"]


@pytest.mark.parametrize("day", [None, "2020-09-31", "2020-07-01", "2020-08-30", "not a date"])
def test_bad_or_missing_date_excluded_from_real_replay(forming, day) -> None:
    forming.releases[-1].published = day
    report = replay.run(forming)
    assert report["excluded_months"] == ["2020-08"] and not report["rows"]
    assert report["summary"]["hit_rate"] is report["summary"]["turn_coverage"] is None
    assert model.analyse(forming.releases)["signals"]  # revised charts still usable


def test_no_imputed_signals_for_missing_regions_types_or_months(forming) -> None:
    assert not replay.run(forming, "units")["rows"]
    assert not replay.run(forming)["by_region"]["MEL"]["eligible"]
    forming.releases[-1].regions["SYD"]["dwellings"] = {"a": 5}
    assert not replay.run(forming)["rows"]
    forming.releases.append(release(8, 0.1))
    assert not replay.run(forming)["rows"]


def test_outcome_requires_follow_up_even_for_an_early_hit(forming) -> None:
    # Publication September. Revised peak October. September + 9 + 4 = October next year.
    forming.releases.extend(release(i, 0.1 if i <= 9 else -1) for i in range(8, 21))
    report = replay.run(forming)
    assert report["rows"][0]["outcome"] == "Censored"
    assert report["summary"]["judged"] == 0
    forming.releases.append(release(21, -1))
    row = replay.run(forming)["rows"][0]
    assert (row["outcome"], row["turn_month"], row["lead_months"]) == ("Hit", "2020-10", 1)
    assert row["required_through"] == "2021-10"
    del forming.releases[16]
    assert replay.run(forming)["rows"][0]["outcome"] == "Censored"


def test_only_future_turns_of_same_kind_match_once_and_at_most_nine_months_out() -> None:
    signals = [{"region": "SYD", "published": f"2020-0{i}-01", "warning": "Top"} for i in (1, 2)]
    series = [{"region": "SYD", "month": model.month_label(START + i), "first_print": 0} for i in range(-3, 16)]
    turns = [{"region": "SYD", "month": month, "kind": kind} for month, kind in
             [("2020-01", "Top"), ("2020-02", "Bottom"), ("2020-10", "Top"), ("2020-12", "Top")]]
    rows, covered = replay._evaluate(signals, {"series": series, "turns": turns})
    assert [r["outcome"] for r in rows] == ["Hit", "False alarm"]
    assert rows[0]["lead_months"] == 9
    assert covered == {"SYD": 2}


def test_demo_regression(demo) -> None:
    report = replay.run(demo)
    assert report["estimated"] == report["vintages"] == 37
    assert report["last"] == "2026-11-01"
    summary = report["summary"]
    assert (summary["eligible"], summary["opportunities"], summary["mature_signals"]) == (510, 629, 272)
    assert (summary["warnings"], summary["judged"], summary["censored"]) == (30, 17, 13)
    assert (summary["hits"], summary["false_alarms"], summary["turns"]) == (8, 9, 18)
    assert summary["hit_rate"] == 8 / 17 and summary["turn_coverage"] == 8 / 18
    assert summary["lead_histogram"] == {1: 1, 2: 2, 3: 2, 4: 2, 5: 1}
    assert summary["median_lead"] == 3
    assert len({(r["region"], r["month"]) for r in report["rows"]}) == 510
    assert not replay.run(replace(demo, releases=demo.releases[:7]))["rows"]


def test_replay_cli_and_exports_load_article_and_manual_dates(forming, tmp_path, run_cli) -> None:
    folder = tmp_path / "releases"
    folder.mkdir()
    for r in forming.releases:
        dates = {"published": r.published}
        if r == forming.releases[-1]:
            dates = {"origin": {"published": r.published, "fetched": "2026-01-01"}}
        (folder / f"{r.as_at}.json").write_text(json.dumps({"asAt": r.as_at, "regions": r.regions, **dates}))
    assert load(tmp_path).releases[-1].published == "2020-09-02"
    args = ["--data-dir", str(tmp_path)]
    code, output = run_cli(*args, "replay", "--region", "sydney", "--no-color", width=80)
    assert code == 0 and "2020-09-02" in output and "Censored" in output
    assert max(map(len, output.splitlines())) <= 80
    code, output = run_cli(*args, "export", "replay", "-f", "json")
    result = json.loads(output)
    assert code == 0 and result["summary"]["judged"] == 0
    assert result["rows"][0]["warning"] == "Top"
    code, output = run_cli(*args, "export", "replay")
    row, = csv.DictReader(output.splitlines())
    assert code == 0 and (row["warning"], row["published"], row["outcome"]) == ("Top", "2020-09-02", "Censored")
