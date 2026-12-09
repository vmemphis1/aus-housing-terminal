from __future__ import annotations

import json
from pathlib import Path

import pytest

from aht import __version__
from aht.cli import main
from aht.regions import resolve_region, resolve_type


def test_overview_shows_the_demo_banner(run_cli) -> None:
    code, out = run_cli()
    assert code == 0
    assert "DEMO DATA" in out
    assert "Sydney" in out and "Regional Tas" in out


@pytest.mark.parametrize(
    "argv",
    [
        ["overview", "--type", "houses"],
        ["city", "sydney"],
        ["city", "MEL", "--type", "units", "--months", "12"],
        ["city", "regional nsw", "-s", "prices", "-s", "recent"],
        ["map"],
        ["map", "--region", "bne", "--type", "house"],
        ["valuation"],
        ["regions"],
        ["data"],
        ["data", "info"],
        ["data", "validate"],
    ],
)
def test_commands_succeed(run_cli, argv: list[str]) -> None:
    code, out = run_cli(*argv)
    assert code == 0
    assert out.strip()


@pytest.mark.parametrize("width", [80, 100, 140, 200])
@pytest.mark.parametrize("command", [[], ["city", "syd"], ["map", "-r", "syd"], ["valuation"]])
def test_output_fits_the_terminal(run_cli, command: list[str], width: int) -> None:
    code, out = run_cli(*command, width=width)
    assert code == 0
    assert max(len(line) for line in out.splitlines()) <= width


def test_options_work_before_or_after_the_command(run_cli) -> None:
    _, before = run_cli("city", "syd", width=90)
    _, after = run_cli("city", "syd", "--width", "90")
    assert before == after


def test_export_json(run_cli) -> None:
    code, out = run_cli("export", "signals", "--format", "json")
    assert code == 0
    rows = json.loads(out)
    assert len(rows) == 17
    assert {"region", "phase", "gradient", "accel", "months_to_turn"} <= set(rows[0])


def test_export_csv_to_a_file(run_cli, tmp_path: Path) -> None:
    target = tmp_path / "series.csv"
    code, out = run_cli("export", "series", "--type", "units", "-o", str(target))
    assert code == 0
    assert "Wrote" in out
    assert target.read_text(encoding="utf-8").startswith("region,name,month,index")


def test_data_template(run_cli) -> None:
    code, out = run_cli("data", "template", "2026-11")
    assert code == 0
    assert json.loads(out)["asAt"] == "2026-11"
    code, out = run_cli("data", "template", "2026-12", "--rents")
    assert "vacancy" in json.loads(out)["regions"]["SYD"]


def test_svg_screenshot(run_cli, tmp_path: Path) -> None:
    target = tmp_path / "shot.svg"
    code, _ = run_cli("valuation", "--svg", str(target))
    assert code == 0
    assert target.read_text(encoding="utf-8").lstrip().startswith("<svg")


@pytest.mark.parametrize("argv", [["city", "atlantis"], ["overview", "--type", "castles"], ["--data-dir", "/no/such/dir"]])
def test_bad_input_is_reported(run_cli, argv: list[str]) -> None:
    code, out = run_cli(*argv)
    assert code == 2
    assert "error" in out


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


@pytest.mark.parametrize(("text", "code"), [("SYD", "SYD"), ("sydney", "SYD"), ("Regional  NSW", "RNSW"),
                                            ("rtas", "RTAS"), ("national", "AUS"), ("Combined capitals", "CAP")])
def test_resolve_region(text: str, code: str) -> None:
    assert resolve_region(text).code == code


@pytest.mark.parametrize(("text", "ptype"), [("house", "houses"), ("Apartments", "units"), ("all", "dwellings")])
def test_resolve_type(text: str, ptype: str) -> None:
    assert resolve_type(text) == ptype


def test_fetch_command_writes_to_private_data(run_cli, monkeypatch: pytest.MonkeyPatch, sqm_site) -> None:
    from aht import fetch

    seen: list[Path] = []
    rent_fetcher = fetch.RentFetcher

    class FakeFetcher:
        def __init__(self, data_dir: Path, progress=None, **kwargs) -> None:
            seen.append(Path(data_dir))
            self.progress = progress

        def run(self) -> fetch.FetchResult:
            self.progress("Reading articles (1 of 2)")
            self.progress("Reading articles (2 of 2)")
            return fetch.FetchResult(started="now", saved=["2026-11"], articles_read=2)

    monkeypatch.setattr(fetch, "Fetcher", FakeFetcher)
    monkeypatch.setattr(fetch, "RentFetcher", lambda path, **kw: rent_fetcher(path, sqm_site.get, delay=0, **kw))
    code, out = run_cli("fetch")
    assert code == 0
    assert seen == [Path.cwd() / "private-data"]
    assert out.count("Reading articles") == 1
    assert "1 new release (2026-11)" in out
    assert out.count("Reading SQM Research weekly rents") == 1 and "Reading SQM Research vacancy rates" in out
    assert "Rents updated to the week ending 4 Dec 2026 (10 regions)" in out
    assert (Path.cwd() / "private-data" / "sqm" / "weekly-rents.json").is_file()

    sqm_site.down = set(sqm_site.down) | {"SYD"}
    code, out = run_cli("fetch")
    assert code == 1
    assert "1 new release (2026-11)" in out and "error: weekly rents: 404 for" in out


def test_serve_and_fetch_are_listed_in_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "serve" in out and "fetch" in out


def test_views_show_sqm_figures(run_cli, sqm_data: Path) -> None:
    code, out = run_cli("--data-dir", str(sqm_data), "city", "syd")
    assert code == 0
    assert "Weekly asking rents" in out and "SQM Research rents to week ending 4 Dec 2026, vacancy to Oct 2026" in out
    code, out = run_cli("--data-dir", str(sqm_data), "city", "rnsw")
    assert code == 0 and "Median weekly rent" in out and "Weekly asking rents" not in out
    code, out = run_cli("--data-dir", str(sqm_data), "valuation", width=200)
    assert code == 0 and "From SQM Research: weekly asking rents to 4 Dec 2026" in out
    code, out = run_cli("--data-dir", str(sqm_data), "data", width=160)
    assert code == 0
    assert "SQM Research · 10 regions · 1 Jan 2022 to week ending 4 Dec 2026" in out
    assert "SQM Research · 9 regions · Jan 2022 to Oct 2026" in out
    code, out = run_cli("--data-dir", str(sqm_data), "data", "validate")
    assert code == 0, out


@pytest.mark.parametrize("width", [80, 100, 140])
@pytest.mark.parametrize("command", [["city", "syd"], ["city", "cap"], ["valuation"]])
def test_output_with_sqm_figures_fits_the_terminal(run_cli, sqm_data: Path, command: list[str], width: int) -> None:
    code, out = run_cli("--data-dir", str(sqm_data), *command, width=width)
    assert code == 0
    assert max(len(line) for line in out.splitlines()) <= width
