"""Find new Home Value Index releases on Cotality's website and save them as release files.

Cotality publishes each month's results in an article on cotality.com/au that
links to the release PDF. The fetcher:

1. reads the site map and lists every Australian insights article,
2. opens the articles it has not seen (or that changed since last time) and
   collects the PDF links in them,
3. downloads each Home Value Index PDF it has not handled yet, parses it with
   :mod:`aht.cotality` and writes ``releases/YYYY-MM.json``.

What it has seen is kept in ``.fetch-state.json`` inside the data folder, so
later runs only open new articles. A release file you wrote by hand is never
overwritten, and each month keeps the figures from the first PDF found for it,
as docs/data-format.md asks.
"""

from __future__ import annotations

import functools
import json
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .cotality import ParseError, UnreadablePDF, parse_pdf

SITEMAP_URL = "https://www.cotality.com/sitemap.xml"
ARTICLE_PREFIX = "https://www.cotality.com/au/insights/articles/"
STATE_FILE = ".fetch-state.json"
USER_AGENT = f"aus-housing-terminal/{__version__}"
# Bump when the parser changes, so PDFs it could not read before are tried again.
PARSER_VERSION = 1
# The CA bundle macOS keeps up to date, for Pythons that come without one.
MACOS_CA_FILE = "/etc/ssl/cert.pem"

# Cotality publishes each month's results on the first working day of the next month, so the
# app checks often in the first week of a month until that release is in, and daily otherwise.
RELEASE_WEEK_DAYS = 7
RELEASE_WEEK_HOURS = 3
QUIET_HOURS = 24


def sydney_now() -> datetime:
    """The time in Sydney, where Cotality publishes. Falls back to UTC+10 without a time zone database."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Australia/Sydney"))
    except Exception:  # noqa: BLE001 - zoneinfo missing or no tz data
        return datetime.now(timezone(timedelta(hours=10)))


def expected_release(today: datetime) -> str:
    """The release due to be published this month: last month's results, as YYYY-MM."""
    first = today.replace(day=1)
    previous = first - timedelta(days=1)
    return f"{previous.year:04d}-{previous.month:02d}"


def check_interval(data_dir: Path, now: datetime | None = None) -> tuple[float, str]:
    """Seconds until the next scheduled check, and a sentence saying why."""
    now = now or sydney_now()
    due = expected_release(now)
    have = (Path(data_dir) / "releases" / f"{due}.json").exists()
    if now.day <= RELEASE_WEEK_DAYS and not have:
        return RELEASE_WEEK_HOURS * 3600, (
            f"Every {RELEASE_WEEK_HOURS} hours until the {month_name(due)} release is in, "
            f"then daily until next month's release week.")
    if have:
        return QUIET_HOURS * 3600, (
            f"Daily. The {month_name(due)} release is in; checks speed up to every "
            f"{RELEASE_WEEK_HOURS} hours in the first week of next month.")
    return QUIET_HOURS * 3600, (
        f"Daily. The {month_name(due)} release has not been found yet; checks speed up to every "
        f"{RELEASE_WEEK_HOURS} hours in the first week of each month.")


def month_name(as_at: str) -> str:
    return datetime.strptime(as_at, "%Y-%m").strftime("%B %Y")

_SITEMAP_ENTRY = re.compile(r"<url>\s*<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]+)</lastmod>)?", re.S)
_PDF_LINK = re.compile(r"https?://(?:discover|pages)\.cotality\.com/[^\"'\s<>]+?\.pdf", re.I)
_PUBLISHED = re.compile(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})')
_HVI_NAME = re.compile(r"\bHVI\b|home[\s_-]*value[\s_-]*index", re.I)

# PDF outcomes that are final (the PDF is not downloaded again).
DONE = {"saved", "unreadable", "duplicate", "kept"}

Getter = Callable[[str], bytes]


def extra_ca_file(context: ssl.SSLContext) -> str | None:
    """A CA bundle to add to ``context`` when Python found none of its own, else None.

    The python.org installers for macOS ship without CA certificates until their
    "Install Certificates" script is run, so every HTTPS request fails with
    CERTIFICATE_VERIFY_FAILED. Use certifi if it is installed, else the bundle
    macOS keeps in /etc/ssl. A bundle set with $SSL_CERT_FILE counts as Python's own.
    """
    paths = ssl.get_default_verify_paths()
    if paths.cafile or paths.capath or context.get_ca_certs():
        return None
    try:
        import certifi
    except ImportError:
        return MACOS_CA_FILE if Path(MACOS_CA_FILE).is_file() else None
    return certifi.where()


@functools.cache
def ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    cafile = extra_ca_file(context)
    if cafile:
        context.load_verify_locations(cafile)
    return context


def http_get(url: str, timeout: float = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout, context=ssl_context()) as response:
        return response.read()


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def is_hvi_pdf(url: str) -> bool:
    name = urllib.parse.unquote(url.rsplit("/", 1)[-1])
    return bool(_HVI_NAME.search(name.replace("_", " ")))


def parse_sitemap(xml: str) -> list[tuple[str, str]]:
    """(url, lastmod) for every Australian insights article."""
    out = []
    for loc, lastmod in _SITEMAP_ENTRY.findall(xml):
        loc = loc.strip()
        if loc.startswith(ARTICLE_PREFIX):
            out.append((loc, (lastmod or "").strip()))
    return out


def parse_article(html: str) -> tuple[str | None, list[str]]:
    """The publication date and the distinct PDF links of an article page."""
    published = _PUBLISHED.search(html)
    links = list(dict.fromkeys(m.group(0).replace("&amp;", "&") for m in _PDF_LINK.finditer(html)))
    return (published.group(1) if published else None), links


@dataclass
class FetchResult:
    started: str
    finished: str = ""
    articles_read: int = 0
    saved: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    error: str | None = None

    def summary(self) -> str:
        if self.error:
            return f"Failed: {self.error}"
        parts = [f"{len(self.saved)} new release{'s' if len(self.saved) != 1 else ''}"]
        if self.saved:
            parts[0] += f" ({', '.join(self.saved)})"
        parts.append(f"{self.articles_read} article{'s' if self.articles_read != 1 else ''} read")
        if self.problems:
            parts.append(f"{len(self.problems)} problem{'s' if len(self.problems) != 1 else ''}")
        return " · ".join(parts)


class Fetcher:
    """One fetch run against one data folder. Not thread-safe: use :class:`Scheduler`."""

    def __init__(self, data_dir: Path, get: Getter = http_get, delay: float = 0.5,
                 progress: Callable[[str], None] | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.get = get
        self.delay = delay
        self.progress = progress or (lambda message: None)

    # ------------------------------------------------------------------ state

    @property
    def state_path(self) -> Path:
        return self.data_dir / STATE_FILE

    def load_state(self) -> dict[str, Any]:
        return load_state(self.data_dir)

    def save_state(self, state: dict[str, Any]) -> None:
        _write_json(self.state_path, state)

    # ------------------------------------------------------------------ run

    def run(self) -> FetchResult:
        result = FetchResult(started=now())
        state = self.load_state()
        state["last_check"] = result.started
        try:
            self._discover(state, result)
            self._download(state, result)
            state["last_success"] = now()
            state["last_error"] = None
        except Exception as exc:  # noqa: BLE001 - reported to the user, never raised into the server
            result.error = f"{type(exc).__name__}: {exc}"
            state["last_error"] = result.error
        result.finished = now()
        state["last_result"] = result.summary()
        self.save_state(state)
        return result

    def _pause(self) -> None:
        if self.delay:
            time.sleep(self.delay)

    def _discover(self, state: dict[str, Any], result: FetchResult) -> None:
        self.progress("Reading Cotality's site map")
        entries = parse_sitemap(self.get(SITEMAP_URL).decode("utf-8", "replace"))
        if not entries:
            raise RuntimeError("the site map lists no Australian articles; the site may have changed")
        articles = state["articles"]
        todo = [(url, lastmod) for url, lastmod in entries
                if url not in articles or articles[url].get("lastmod") != lastmod]
        for n, (url, lastmod) in enumerate(todo, 1):
            self.progress(f"Reading articles ({n} of {len(todo)})")
            try:
                published, links = parse_article(self.get(url).decode("utf-8", "replace"))
            except Exception as exc:  # noqa: BLE001 - one bad page should not stop the run
                result.problems.append(f"{url}: {exc}")
                continue
            articles[url] = {"lastmod": lastmod, "published": published, "pdfs": links}
            result.articles_read += 1
            self._pause()

    def _download(self, state: dict[str, Any], result: FetchResult) -> None:
        pdfs: dict[str, dict[str, Any]] = state["pdfs"]
        candidates: dict[str, tuple[str, str | None]] = {}
        for article_url, article in state["articles"].items():
            for link in article.get("pdfs", []):
                if is_hvi_pdf(link) and link not in candidates:
                    candidates[link] = (article_url, article.get("published"))
        todo = []
        for link, (article_url, published) in candidates.items():
            entry = pdfs.get(link, {})
            if entry.get("status") in DONE:
                continue
            if entry.get("status") == "unparsed" and entry.get("parser") == PARSER_VERSION:
                continue
            todo.append((published or "", link, article_url))
        todo.sort()
        releases = self.data_dir / "releases"
        for n, (published, link, article_url) in enumerate(todo, 1):
            self.progress(f"Reading release PDFs ({n} of {len(todo)})")
            entry: dict[str, Any] = {"article": article_url, "published": published or None, "at": now(),
                                     "parser": PARSER_VERSION}
            pdfs[link] = entry
            try:
                data = self.get(link)
            except Exception as exc:  # noqa: BLE001
                entry.update(status="error", message=f"download failed: {exc}")
                result.problems.append(f"{link}: download failed: {exc}")
                continue
            try:
                release = parse_pdf(data, published or None)
            except UnreadablePDF as exc:
                entry.update(status="unreadable", message=str(exc))
                result.problems.append(f"{_name(link)}: {exc}")
                continue
            except ParseError as exc:
                entry.update(status="unparsed", message=str(exc))
                result.problems.append(f"{_name(link)}: {exc}")
                continue
            as_at = release["asAt"]
            entry["as_at"] = as_at
            target = releases / f"{as_at}.json"
            if target.exists():
                existing = _read_json(target)
                origin = existing.get("origin") if isinstance(existing, dict) else None
                if not origin:
                    entry.update(status="kept", message="you have a hand-entered file for this month")
                elif origin.get("pdf") == link:
                    entry.update(status="saved")
                else:
                    entry.update(status="duplicate", message=f"{as_at} already saved from {_name(origin.get('pdf', ''))}")
                continue
            release["origin"] = {"pdf": link, "article": article_url, "published": published or None,
                                 "fetched": now()}
            releases.mkdir(parents=True, exist_ok=True)
            _write_json(target, release)
            entry.update(status="saved")
            result.saved.append(as_at)
            self._pause()
        result.saved.sort()


def _name(link: str) -> str:
    return urllib.parse.unquote(link.rsplit("/", 1)[-1])


def load_state(data_dir: Path) -> dict[str, Any]:
    path = Path(data_dir) / STATE_FILE
    state: dict[str, Any] = {}
    if path.exists():
        loaded = _read_json(path)
        if isinstance(loaded, dict):
            state = loaded
    state.setdefault("version", 1)
    state.setdefault("articles", {})
    state.setdefault("pdfs", {})
    for key in ("last_check", "last_success", "last_error", "last_result"):
        state.setdefault(key, None)
    return state


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_json(path: Path, body: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------------- scheduling

class Scheduler:
    """Runs the fetcher in a background thread: at start-up if the data is stale, then on a
    schedule, and whenever :meth:`trigger` is called.

    With ``interval=None`` (the default) the schedule follows Cotality's release cycle (see
    :func:`check_interval`). A number of seconds gives a fixed interval instead.
    """

    def __init__(self, data_dir: Path, interval: float | None = None, get: Getter = http_get,
                 on_change: Callable[[], None] | None = None, delay: float = 0.5,
                 clock: Callable[[], datetime] = sydney_now) -> None:
        self.data_dir = Path(data_dir)
        self.interval = interval
        self.get = get
        self.delay = delay
        self.clock = clock
        self.on_change = on_change or (lambda: None)
        self.stage: str | None = None
        self.last: FetchResult | None = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._running = False
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._running

    def current_interval(self) -> tuple[float, str]:
        """Seconds between checks right now, and a sentence describing the schedule."""
        if self.interval is not None:
            return self.interval, f"Every {self.interval / 3600:g} hours (set with --interval)."
        return check_interval(self.data_dir, self.clock())

    def _last_check(self) -> datetime | None:
        last = load_state(self.data_dir).get("last_check")
        if not last:
            return None
        try:
            return datetime.fromisoformat(last)
        except ValueError:
            return None

    def next_check(self) -> str | None:
        then = self._last_check()
        if then is None:
            return None
        seconds, _ = self.current_interval()
        return datetime.fromtimestamp(then.timestamp() + seconds, timezone.utc).replace(microsecond=0).isoformat()

    def due(self) -> bool:
        then = self._last_check()
        if then is None:
            return True
        return self.clock().timestamp() - then.timestamp() >= self.current_interval()[0]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="aht-fetch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def trigger(self) -> bool:
        """Ask for a run now. False if one is already running."""
        if self._running:
            return False
        self._wake.set()
        return True

    def run_once(self) -> FetchResult:
        with self._lock:
            self._running = True
            self.stage = "Starting"
            try:
                fetcher = Fetcher(self.data_dir, self.get, self.delay, progress=self._set_stage)
                self.last = fetcher.run()
            finally:
                self._running = False
                self.stage = None
        if self.last.saved:
            self.on_change()
        return self.last

    def _set_stage(self, message: str) -> None:
        self.stage = message

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self._wake.is_set() or self.due():
                self._wake.clear()
                self.run_once()
            self._wake.wait(timeout=60)
