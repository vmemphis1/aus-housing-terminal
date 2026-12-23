"""The fetcher, against a fake website. No network access."""

from __future__ import annotations

import json
import ssl
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from aht import fetch, sqm
from aht.cotality import UnreadablePDF
from aht.data import load, load_sqm
from aht.fetch import (
    SITEMAP_URL,
    Fetcher,
    RentFetcher,
    Scheduler,
    check_interval,
    expected_release,
    is_hvi_pdf,
    parse_article,
    parse_sitemap,
)

A1 = "https://www.cotality.com/au/insights/articles/values-fall-in-october"
A2 = "https://www.cotality.com/au/insights/articles/values-fall-in-november"
A3 = "https://www.cotality.com/au/insights/articles/five-markets-five-moods"
PDF_OCT = "https://discover.cotality.com/hubfs/Article-Reports/COTALITY%20HVI%20NOV%202026%20FINAL.pdf"
PDF_NOV = "https://discover.cotality.com/hubfs/Article-Reports/COTALITY%20HVI%20DEC%202026%20FINAL.pdf"
OTHER_PDF = "https://discover.cotality.com/hubfs/Article-Reports/Chart%20Pack.pdf"


def sitemap(*entries: tuple[str, str]) -> bytes:
    urls = "".join(f"<url>\n  <loc>{u}</loc>\n  <lastmod>{m}</lastmod>\n</url>" for u, m in entries)
    other = "<url><loc>https://www.cotality.com/uk/careers</loc><lastmod>2026-10-01</lastmod></url>"
    return f'<?xml version="1.0"?><urlset>{other}{urls}</urlset>'.encode()


def article(published: str, *pdfs: str) -> bytes:
    links = "".join(f'<a href="{p}">Download</a>' for p in pdfs)
    return f'<script>{{"datePublished": "{published}"}}</script><p>{links}</p>'.encode()


class FakeSite:
    def __init__(self) -> None:
        self.pages: dict[str, bytes] = {
            SITEMAP_URL: sitemap((A1, "2026-11-02"), (A2, "2026-12-01"), (A3, "2026-11-20")),
            A1: article("2026-11-02", PDF_OCT),
            A2: article("2026-12-01", PDF_NOV, PDF_OCT),
            A3: article("2026-11-20", OTHER_PDF),
            PDF_OCT: b"release:2026-10",
            PDF_NOV: b"release:2026-11",
        }
        self.calls: list[str] = []

    def get(self, url: str) -> bytes:
        self.calls.append(url)
        if url not in self.pages:
            raise OSError(f"404 for {url}")
        return self.pages[url]


def fake_parse(data: bytes, published: str | None = None) -> dict:
    text = data.decode()
    if text == "image-only":
        raise UnreadablePDF("the PDF has no text layer (its pages are images)")
    as_at = text.split(":")[1]
    return {"asAt": as_at, "source": f"Test release {as_at}",
            "regions": {"SYD": {"dwellings": {"m": -1.0, "q": -3.0, "a": -5.0, "median": 1_000_000}}}}


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> FakeSite:
    monkeypatch.setattr(fetch, "parse_pdf", fake_parse)
    return FakeSite()


def test_finds_and_saves_new_releases(tmp_path: Path, site: FakeSite) -> None:
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert result.error is None
    assert result.saved == ["2026-10", "2026-11"]
    assert result.articles_read == 3
    saved = json.loads((tmp_path / "releases" / "2026-11.json").read_text())
    assert saved["origin"]["pdf"] == PDF_NOV
    assert saved["origin"]["article"] == A2
    assert OTHER_PDF not in site.calls  # only Home Value Index PDFs are downloaded
    assert site.calls.count(PDF_OCT) == 1  # linked twice, downloaded once
    dataset = load(tmp_path)
    assert [r.as_at for r in dataset.releases] == ["2026-10", "2026-11"]
    assert [r.published for r in dataset.releases] == ["2026-11-02", "2026-12-01"]
    assert not dataset.demo


def test_second_run_only_reads_what_changed(tmp_path: Path, site: FakeSite) -> None:
    Fetcher(tmp_path, site.get, delay=0).run()
    site.calls.clear()
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert site.calls == [SITEMAP_URL]
    assert result.saved == [] and result.articles_read == 0

    a4 = "https://www.cotality.com/au/insights/articles/december-results"
    pdf = "https://discover.cotality.com/hubfs/AU-HVI-Jan-2027.pdf"
    site.pages[SITEMAP_URL] = sitemap((A1, "2026-11-02"), (A2, "2026-12-01"), (A3, "2026-11-20"), (a4, "2027-01-02"))
    site.pages[a4] = article("2027-01-02", pdf)
    site.pages[pdf] = b"release:2026-12"
    site.calls.clear()
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert site.calls == [SITEMAP_URL, a4, pdf]
    assert result.saved == ["2026-12"]


def test_never_overwrites_a_hand_entered_file(tmp_path: Path, site: FakeSite) -> None:
    mine = tmp_path / "releases" / "2026-10.json"
    mine.parent.mkdir(parents=True)
    body = {"asAt": "2026-10", "source": "typed in", "regions": {"SYD": {"dwellings": {"m": -0.9}}}}
    mine.write_text(json.dumps(body))
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert result.saved == ["2026-11"]
    assert json.loads(mine.read_text()) == body
    state = json.loads((tmp_path / ".fetch-state.json").read_text())
    assert state["pdfs"][PDF_OCT]["status"] == "kept"


def test_a_second_pdf_for_the_same_month_is_not_applied(tmp_path: Path, site: FakeSite) -> None:
    Fetcher(tmp_path, site.get, delay=0).run()
    corrected = "https://discover.cotality.com/hubfs/COTALITY%20HVI%20DEC%202026%20FINAL%20(1).pdf"
    site.pages[A2] = article("2026-12-01", PDF_NOV, corrected)
    site.pages[corrected] = b"release:2026-11"
    site.pages[SITEMAP_URL] = sitemap((A1, "2026-11-02"), (A2, "2026-12-02"), (A3, "2026-11-20"))
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert result.saved == []
    state = json.loads((tmp_path / ".fetch-state.json").read_text())
    assert state["pdfs"][corrected]["status"] == "duplicate"


def test_unreadable_and_failed_pdfs_are_reported(tmp_path: Path, site: FakeSite) -> None:
    site.pages[PDF_OCT] = b"image-only"
    del site.pages[PDF_NOV]
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert result.error is None
    assert result.saved == []
    assert len(result.problems) == 2
    state = json.loads((tmp_path / ".fetch-state.json").read_text())
    assert state["pdfs"][PDF_OCT]["status"] == "unreadable"
    assert state["pdfs"][PDF_NOV]["status"] == "error"

    # A failed download is retried next time; an unreadable PDF is not.
    site.pages[PDF_NOV] = b"release:2026-11"
    site.calls.clear()
    result = Fetcher(tmp_path, site.get, delay=0).run()
    assert result.saved == ["2026-11"]
    assert PDF_OCT not in site.calls


def test_a_site_map_failure_is_recorded_not_raised(tmp_path: Path) -> None:
    def down(url: str) -> bytes:
        raise OSError("network unreachable")

    result = Fetcher(tmp_path, down, delay=0).run()
    assert result.error and "network unreachable" in result.error
    state = json.loads((tmp_path / ".fetch-state.json").read_text())
    assert "network unreachable" in state["last_error"]
    assert state["last_check"]
    assert result.summary().startswith("Failed")


def test_scheduler_runs_once_and_reports_changes(tmp_path: Path, site: FakeSite) -> None:
    changed: list[bool] = []
    sched = Scheduler(tmp_path, interval=3600, get=site.get, on_change=lambda: changed.append(True), delay=0)
    assert sched.due()
    result = sched.run_once()
    assert result.saved == ["2026-10", "2026-11"]
    assert changed == [True]
    assert not sched.due()
    assert sched.next_check() is not None
    assert not sched.running


def test_helpers() -> None:
    assert is_hvi_pdf("https://discover.cotality.com/hubfs/Gated-Content/AU-HVI-May-2026.pdf")
    assert is_hvi_pdf("https://discover.cotality.com/hubfs/Article-Reports/Cotality_HVI_December.pdf")
    assert is_hvi_pdf(PDF_NOV)
    assert not is_hvi_pdf(OTHER_PDF)
    assert not is_hvi_pdf("https://discover.cotality.com/hubfs/Archive.pdf")
    entries = parse_sitemap(sitemap((A1, "2026-11-02")).decode())
    assert entries == [(A1, "2026-11-02")]
    published, links = parse_article(article("2026-12-01", PDF_NOV, PDF_NOV).decode())
    assert published == "2026-12-01" and links == [PDF_NOV]


class FakeContext:
    def __init__(self, *certs: dict) -> None:
        self.certs = list(certs)

    def get_ca_certs(self) -> list[dict]:
        return self.certs


NO_PATHS = ssl.DefaultVerifyPaths(None, None, "SSL_CERT_FILE", "", "SSL_CERT_DIR", "")


def test_no_ca_bundle_is_added_when_python_has_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetch.ssl, "get_default_verify_paths", lambda: NO_PATHS._replace(cafile="/etc/ssl/certs/ca.crt"))
    assert fetch.extra_ca_file(FakeContext()) is None
    monkeypatch.setattr(fetch.ssl, "get_default_verify_paths", lambda: NO_PATHS._replace(capath="/etc/ssl/certs"))
    assert fetch.extra_ca_file(FakeContext()) is None
    monkeypatch.setattr(fetch.ssl, "get_default_verify_paths", lambda: NO_PATHS)
    assert fetch.extra_ca_file(FakeContext({"subject": ()})) is None  # e.g. Windows' certificate store


def test_python_without_certificates_falls_back_to_certifi_then_macos(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # python.org's macOS Python before "Install Certificates" is run.
    monkeypatch.setattr(fetch.ssl, "get_default_verify_paths", lambda: NO_PATHS)
    bundle = tmp_path / "cert.pem"
    bundle.write_text("")
    monkeypatch.setattr(fetch, "MACOS_CA_FILE", str(bundle))

    monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(where=lambda: "/certifi/cacert.pem"))
    assert fetch.extra_ca_file(FakeContext()) == "/certifi/cacert.pem"
    monkeypatch.setitem(sys.modules, "certifi", None)  # not installed
    assert fetch.extra_ca_file(FakeContext()) == str(bundle)
    bundle.unlink()
    assert fetch.extra_ca_file(FakeContext()) is None


SYD = timezone(timedelta(hours=11))


def test_schedule_speeds_up_in_release_week_until_the_release_is_in(tmp_path: Path) -> None:
    early = datetime(2026, 12, 2, 9, tzinfo=SYD)
    seconds, why = check_interval(tmp_path, early)
    assert seconds == 3 * 3600 and "November 2026" in why

    (tmp_path / "releases").mkdir()
    (tmp_path / "releases" / "2026-11.json").write_text("{}")
    seconds, why = check_interval(tmp_path, early)
    assert seconds == 24 * 3600 and "is in" in why

    late = datetime(2026, 12, 20, 9, tzinfo=SYD)
    (tmp_path / "releases" / "2026-11.json").unlink()
    assert check_interval(tmp_path, late)[0] == 24 * 3600
    assert expected_release(datetime(2027, 1, 3, tzinfo=SYD)) == "2026-12"


def test_scheduler_uses_the_release_cycle_or_a_fixed_interval(tmp_path: Path, site: FakeSite) -> None:
    now = datetime(2026, 12, 2, 9, tzinfo=SYD)
    sched = Scheduler(tmp_path, get=site.get, delay=0, clock=lambda: now)
    assert sched.current_interval()[0] == 3 * 3600
    sched.run_once()  # saves 2026-11, the release due in December
    assert sched.current_interval()[0] == 24 * 3600

    fixed = Scheduler(tmp_path, interval=600, get=site.get, delay=0)
    assert fixed.current_interval()[0] == 600
    assert "--interval" in fixed.current_interval()[1]


# ---------------------------------------------------------------------- SQM Research rents and vacancy rates

def sqm_files(path: Path) -> dict[str, int]:
    return {p.name: p.stat().st_mtime_ns for p in (path / "sqm").iterdir()}


def test_rents_and_vacancy_rates_are_saved_for_every_region(tmp_path: Path, sqm_site) -> None:
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert result.error is None and result.problems == []
    assert result.rents == list(sqm.RENT_REGIONS) and result.vacancy == list(sqm.VACANCY_REGIONS)
    assert (result.rents_to, result.vacancy_to) == ("2026-12-04", "2026-10")
    assert result.summary() == ("Rents updated to the week ending 4 Dec 2026 (10 regions) · "
                                "Vacancy updated to October 2026 (9 regions)")

    weekly, vacancy = load_sqm(tmp_path)
    syd = weekly["SYD"]
    assert (syd.latest_date, syd.as_at) == ("2026-12-01", "2026-12-04")
    assert syd.latest("houses") == sqm_site.rent("SYD", len(syd.dates) - 1)[0]
    assert set(vacancy) == set(sqm.VACANCY_REGIONS) and vacancy["AUS"][-1] == ("2026-10", 2.37)

    body = json.loads((tmp_path / "sqm" / "weekly-rents.json").read_text())
    assert body["columns"] == ["date", "houses", "units", "dwellings"]
    assert body["regions"]["MEL"]["page"] == sqm.rents_url("MEL") and body["regions"]["MEL"]["fetched"]
    state = json.loads((tmp_path / ".fetch-state.json").read_text())["sqm"]
    assert state["last_success"] and state["last_error"] is None and state["last_result"] == result.summary()


def test_a_check_with_nothing_new_reads_two_pages(tmp_path: Path, sqm_site) -> None:
    RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    files = sqm_files(tmp_path)
    sqm_site.calls.clear()
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert sqm_site.calls == [sqm.rents_url("SYD"), sqm.vacancy_url("SYD")]
    assert not result.changed
    assert result.summary() == "Rents unchanged, to the week ending 4 Dec 2026 · Vacancy unchanged, to October 2026"
    assert sqm_files(tmp_path) == files


def test_a_new_week_reads_every_rents_page(tmp_path: Path, sqm_site) -> None:
    RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    sqm_site.advance()
    sqm_site.calls.clear()
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert sqm_site.calls == [sqm.rents_url(code) for code in sqm.RENT_REGIONS] + [sqm.vacancy_url("SYD")]
    assert (result.rents, result.vacancy, result.rents_to) == (list(sqm.RENT_REGIONS), [], "2026-12-11")
    assert load_sqm(tmp_path)[0]["AUS"].latest_date == "2026-12-08"


def test_a_region_that_fails_is_tried_again_next_time(tmp_path: Path, sqm_site) -> None:
    sqm_site.down = {"HOB"}
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert result.error is None
    assert [p.split(":")[0] for p in result.problems] == ["weekly rents, Hobart", "vacancy rates, Hobart"]
    assert "HOB" not in result.rents and result.summary().endswith("(8 regions) · 2 problems")

    sqm_site.down.clear()
    sqm_site.calls.clear()
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert sqm_site.calls == [sqm.rents_url("SYD"), sqm.rents_url("HOB"), sqm.vacancy_url("SYD"), sqm.vacancy_url("HOB")]
    assert (result.rents, result.vacancy, result.problems) == (["HOB"], ["HOB"], [])
    assert list(load_sqm(tmp_path)[0]) == list(sqm.RENT_REGIONS)


def test_figures_that_fail_validation_are_not_saved(tmp_path: Path, sqm_site, monkeypatch: pytest.MonkeyPatch) -> None:
    rent = sqm_site.rent
    monkeypatch.setattr(sqm_site, "rent", lambda code, n: (60_000, 450, 520) if code == "PER" else rent(code, n))
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert len(result.problems) == 1 and "Perth" in result.problems[0] and "failed validation" in result.problems[0]
    assert "PER" not in load_sqm(tmp_path)[0]


def test_one_series_failing_keeps_the_other(tmp_path: Path, sqm_site, monkeypatch: pytest.MonkeyPatch) -> None:
    RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    monkeypatch.setattr(sqm_site, "vacancy_rows", lambda code: [])
    sqm_site.advance()
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert result.error is None
    assert result.problems == ["vacancy rates: the page has no vacancy rate chart data"]
    assert result.summary() == ("Rents updated to the week ending 11 Dec 2026 (10 regions) · "
                                "Vacancy unchanged, to October 2026 · 1 problem")
    assert load_sqm(tmp_path)[1]["SYD"][-1][0] == "2026-10"


def test_sqm_being_unreachable_is_recorded_not_raised(tmp_path: Path) -> None:
    def down(url: str) -> bytes:
        raise OSError("network unreachable")

    result = RentFetcher(tmp_path, down, delay=0).run()
    assert result.error == "weekly rents: network unreachable; vacancy rates: network unreachable"
    assert result.summary().startswith("Failed")
    state = json.loads((tmp_path / ".fetch-state.json").read_text())["sqm"]
    assert state["last_check"] and state["last_success"] is None and "network unreachable" in state["last_error"]
    assert not (tmp_path / "sqm").exists()


def test_a_damaged_file_is_read_again_in_full(tmp_path: Path, sqm_site) -> None:
    RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    (tmp_path / "sqm" / "vacancy.json").write_text('{"regions": {"SYD": {"rows": "oops"}}}')
    sqm_site.calls.clear()
    result = RentFetcher(tmp_path, sqm_site.get, delay=0).run()
    assert result.vacancy == list(sqm.VACANCY_REGIONS) and result.rents == []
    assert len(sqm_site.calls) == 1 + len(sqm.VACANCY_REGIONS)
    assert set(load_sqm(tmp_path)[1]) == set(sqm.VACANCY_REGIONS)


def test_rows_are_written_one_to_a_line() -> None:
    body = {"source": "x", "regions": {"SYD": {"rows": [["2026-12-01", 1.5, None], ["2026-12-08", 2, 3]]}}, "none": {}}
    text = fetch._json_rows(body)
    assert json.loads(text) == body
    assert '\n    ["2026-12-01", 1.5, null],\n    ["2026-12-08", 2, 3]\n' in text


def test_scheduler_checks_rents_every_twelve_hours(tmp_path: Path, site: FakeSite, sqm_site) -> None:
    def get(url: str) -> bytes:
        return sqm_site.get(url) if url.startswith(sqm.SITE) else site.get(url)

    clock = [datetime.now(timezone.utc)]
    changes: list[bool] = []
    sched = Scheduler(tmp_path, interval=7 * 24 * 3600, get=get, delay=0, clock=lambda: clock[0],
                      on_change=lambda: changes.append(True))
    assert sched.rents_due() and sched.next_rents_check() is None
    sched.run_once(force=False)  # nothing has been checked yet, so both are due
    assert sched.last.saved == ["2026-10", "2026-11"] and sched.last_rents.rents == list(sqm.RENT_REGIONS)
    assert changes == [True] and not sched.due()
    last = datetime.fromisoformat(json.loads((tmp_path / ".fetch-state.json").read_text())["sqm"]["last_check"])
    assert datetime.fromisoformat(sched.next_rents_check()) == last + timedelta(hours=12)

    clock[0] += timedelta(hours=13)
    assert sched.rents_due() and not sched.releases_due()
    site.calls.clear()
    sqm_site.advance()
    sched.run_once(force=False)
    assert site.calls == []  # Cotality was not due
    assert sched.last_rents.rents == list(sqm.RENT_REGIONS) and changes == [True, True]

    off = Scheduler(tmp_path, get=get, delay=0, rents=False)
    assert not off.rents_due() and off.next_rents_check() is None
