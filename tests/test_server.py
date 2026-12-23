"""The web app's HTTP API, served on a random local port."""

from __future__ import annotations

import json
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from aht import sqm
from aht.data import demo_dir
from aht.fetch import RentFetcher
from aht.regions import CODES
from aht.server import App, make_handler


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[App, str]]:
    app = App(tmp_path / "data", fetch=False)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield app, f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def get(url: str) -> tuple[int, dict, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=10) as res:
            return res.status, dict(res.headers), res.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def post(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=b"", method="POST", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_serves_the_app_shell(served) -> None:
    _, base = served
    for path, kind in (("/", "text/html"), ("/app.js", "javascript"), ("/app.css", "text/css"), ("/favicon.svg", "svg")):
        status, headers, body = get(base + path)
        assert status == 200, path
        assert kind in headers["Content-Type"]
        assert body
        assert "default-src 'self'" in headers["Content-Security-Policy"]
    status, _, _ = get(base + "/../pyproject.toml")
    assert status == 404


def test_status_shows_demo_data_until_the_first_fetch(served) -> None:
    _, base = served
    status, _, body = get(base + "/api/status")
    assert status == 200
    data = json.loads(body)
    assert data["data"]["demo"] is True
    assert data["data"]["waiting_for_first_fetch"] is True
    assert data["data"]["latest"] == "2026-10"
    assert data["fetch"]["enabled"] is False
    assert len(data["regions"]) == 17
    assert data["data"]["sqm"]["rents"] is None and data["data"]["sqm"]["vacancy"] is None
    assert data["fetch"]["rents"]["enabled"] is False and data["fetch"]["rents"]["last_check"] is None


@pytest.mark.parametrize("ptype", ["dwellings", "houses", "units"])
def test_analysis(served, ptype: str) -> None:
    _, base = served
    status, _, body = get(f"{base}/api/analysis?type={ptype}")
    assert status == 200
    data = json.loads(body)
    assert {s["region"] for s in data["signals"]} >= {"SYD", "AUS"}
    assert data["series"] and "turns" in data


def test_valuation_and_prices(served) -> None:
    _, base = served
    status, _, body = get(base + "/api/valuation")
    assert status == 200 and len(json.loads(body)) == 17
    status, _, body = get(base + "/api/prices")
    prices = json.loads(body)
    assert status == 200
    assert prices["SYD"]["median"]["houses"][0][0] <= prices["SYD"]["median"]["houses"][-1][0]
    assert prices["SYD"]["rent"]["units"]


def test_bad_requests(served) -> None:
    _, base = served
    assert get(base + "/api/analysis?type=castles")[0] == 400
    assert get(base + "/api/nothing")[0] == 404


def test_refresh_needs_the_custom_header(served) -> None:
    _, base = served
    assert post(base + "/api/refresh")[0] == 403
    status, body = post(base + "/api/refresh", {"X-Requested-With": "aht"})
    assert status == 202
    assert body["started"] is False  # fetching is off in this test


def test_reloads_when_files_appear(served) -> None:
    app, base = served
    releases = app.data_dir / "releases"
    releases.mkdir(parents=True)
    for file in sorted((demo_dir() / "releases").glob("*.json"))[:20]:
        body = json.loads(file.read_text())
        body.pop("demo")
        (releases / file.name).write_text(json.dumps(body))
    data = json.loads(get(base + "/api/status")[2])
    assert data["data"]["demo"] is False
    assert data["data"]["latest"] == "2025-05"
    assert data["data"]["releases"][0]["auto"] is False

    (releases / "2025-03.json").unlink()
    data = json.loads(get(base + "/api/status")[2])
    assert data["data"]["gaps"] == ["2025-03"]


def test_a_broken_file_keeps_the_last_good_data(served) -> None:
    app, base = served
    shutil.copytree(demo_dir() / "releases", app.data_dir / "releases")
    assert json.loads(get(base + "/api/status")[2])["data"]["error"] is None
    (app.data_dir / "releases" / "2026-11.json").write_text("{ not json")
    data = json.loads(get(base + "/api/status")[2])
    assert "not valid JSON" in data["data"]["error"]
    assert data["data"]["latest"] == "2026-10"


def test_sqm_figures_reach_the_web_app(served, sqm_site) -> None:
    app, base = served
    shutil.copytree(demo_dir() / "releases", app.data_dir / "releases")
    RentFetcher(app.data_dir, sqm_site.get, delay=0).run()

    data = json.loads(get(base + "/api/status")[2])
    rents, vacancy = data["data"]["sqm"]["rents"], data["data"]["sqm"]["vacancy"]
    assert (rents["as_at"], rents["first"]) == ("2026-12-04", "2022-01-01")
    assert rents["regions"] == [code for code in CODES if code in sqm.RENT_REGIONS]
    assert (vacancy["as_at"], vacancy["first"], len(vacancy["regions"])) == ("2026-10", "2022-01", 9)
    assert data["data"]["sqm"]["covers"]["vacancy"] == list(sqm.VACANCY_REGIONS)
    checks = data["fetch"]["rents"]
    assert checks["every_hours"] == 12 and checks["last_success"] and checks["last_error"] is None
    assert checks["last_result"].startswith("Rents updated to the week ending 4 Dec 2026")

    prices = json.loads(get(base + "/api/prices")[2])
    weeks = prices["SYD"]["rent"]["dwellings"]
    assert (weeks[0][0], weeks[-1][0]) == ("2023-12-01", "2026-12-01")
    assert prices["AUS"]["vacancy"][-1][0] == "2026-10" and prices["CAP"]["vacancy"] == []
    rows = {r["region"]: r for r in json.loads(get(base + "/api/valuation")[2])}
    assert (rows["SYD"]["rent_src"], rows["SYD"]["vac_src"], rows["SYD"]["rent_at"]) == ("sqm", "sqm", "2026-12-04")
    assert rows["RNSW"]["rent"] is None and rows["RNSW"]["vac"] is None


def test_replay_is_separate_from_revised_history_and_refreshes(served) -> None:
    app, base = served
    assert b'data-route="replay"' in get(base + "/")[2]
    assert get(base + "/api/replay?type=castles")[0] == 400
    status, _, body = get(base + "/api/replay?type=units")
    report = json.loads(body)
    assert status == 200 and report["type"] == "units"
    assert report["summary"]["eligible"] == len(report["rows"]) > 0
    assert all(row["type"] == "units" for row in report["rows"])
    assert "rows" not in json.loads(get(base + "/api/analysis?type=units")[2])
    releases = app.data_dir / "releases"
    releases.mkdir(parents=True)
    shutil.copy(demo_dir() / "releases" / "2026-10.json", releases)
    assert json.loads(get(base + "/api/replay?type=units")[2])["rows"] == []
