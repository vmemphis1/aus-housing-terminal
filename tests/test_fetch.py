"""The fetcher, against a fake website. No network access."""

from __future__ import annotations

import json
import ssl
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from aht import fetch
from aht.cotality import UnreadablePDF
from aht.data import load
from aht.fetch import (
    SITEMAP_URL,
    Fetcher,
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
