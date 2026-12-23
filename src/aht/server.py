"""The web app: a small JSON API over the model, the browser UI, and the fetch scheduler.

``aht serve`` starts it. The server uses only the standard library. It binds to
127.0.0.1 by default because the figures it serves are Cotality's and should
stay on your machine (see the README).
"""

from __future__ import annotations

import json
import math
import mimetypes
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, model, sqm
from .data import DataError, Dataset, demo_dir, load
from .fetch import RENTS_HOURS, Scheduler, load_state
from .regions import CODES, PROPERTY_TYPES, REGIONS
from .views import Context

STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/app.css": "app.css",
                "/favicon.svg": "favicon.svg"}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _clean(value: Any) -> Any:
    """Make model output safe for strict JSON (no NaN or infinity)."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


class App:
    """Holds the data folder, reloads it when files change, and runs the fetcher."""

    def __init__(self, data_dir: Path, fetch: bool = True, interval_hours: float | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.interval_hours = interval_hours
        self._lock = threading.Lock()
        self._signature: tuple | None = None
        self._ctx: Context | None = None
        self._error: str | None = None
        self.scheduler: Scheduler | None = None
        if fetch:
            self.scheduler = Scheduler(self.data_dir, interval=None if interval_hours is None else interval_hours * 3600,
                                       on_change=self.invalidate)

    # ------------------------------------------------------------------ data

    def _files(self) -> list[Path]:
        return sorted([*self.data_dir.glob("releases/*.json"), *self.data_dir.glob("rents/*.json"),
                       *self.data_dir.glob("sqm/*.json")])

    def has_own_data(self) -> bool:
        return any(self.data_dir.glob("releases/*.json"))

    def invalidate(self) -> None:
        with self._lock:
            self._signature = None

    def context(self) -> Context:
        """The loaded data, reloaded whenever a file in the data folder is added, removed or changed."""
        files = self._files()
        signature = tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists())
        with self._lock:
            if self._ctx is not None and signature == self._signature:
                return self._ctx
            path = self.data_dir if self.has_own_data() else demo_dir()
            try:
                dataset = load(path)
                self._error = None
            except DataError as exc:
                self._error = str(exc)
                if self._ctx is not None:  # keep showing the last data that loaded
                    self._signature = signature
                    return self._ctx
                dataset = load(demo_dir())
            self._ctx = Context(dataset, 120)
            self._signature = signature
            return self._ctx

    # ------------------------------------------------------------------ API bodies

    def status(self) -> dict[str, Any]:
        ctx = self.context()
        ds: Dataset = ctx.dataset
        state = load_state(self.data_dir)
        releases = []
        origins = self._origins()
        for rel in ds.releases:
            origin = origins.get(rel.as_at)
            releases.append({"as_at": rel.as_at, "source": rel.source,
                             "pdf": origin.get("pdf") if origin else None,
                             "article": origin.get("article") if origin else None,
                             "published": rel.published,
                             "auto": origin is not None})
        pdfs = []
        for url, entry in state["pdfs"].items():
            pdfs.append({"url": url, "name": unquote(url.rsplit("/", 1)[-1]), **{
                k: entry.get(k) for k in ("status", "as_at", "message", "published", "article")}})
        pdfs.sort(key=lambda p: p.get("published") or "", reverse=True)
        months = [r.as_at for r in ds.releases]
        gaps = []
        if months and not ds.demo:
            for i in range(model.month_index(months[0]), model.month_index(months[-1]) + 1):
                label = model.month_label(i)
                if label not in months:
                    gaps.append(label)
        sched = self.scheduler
        weekly, vacancy = ds.weekly_rents, ds.vacancy
        return _clean({
            "version": __version__,
            "data": {
                "location": str(self.data_dir), "loaded_from": ds.location, "demo": ds.demo,
                "waiting_for_first_fetch": not self.has_own_data(), "latest": ds.latest,
                "releases": releases, "gaps": gaps,
                "rents": [{"as_at": q.as_at, "source": q.source} for q in ds.rents],
                "sqm": {
                    "rents": {
                        "as_at": max((w.as_at for w in weekly.values() if w.as_at), default=None),
                        "first": min((w.dates[0] for w in weekly.values() if w.dates), default=None),
                        "regions": [c for c in CODES if c in weekly and weekly[c].dates],
                    } if any(w.dates for w in weekly.values()) else None,
                    "vacancy": {
                        "as_at": max(rows[-1][0] for rows in vacancy.values() if rows),
                        "first": min(rows[0][0] for rows in vacancy.values() if rows),
                        "regions": [c for c in CODES if vacancy.get(c)],
                    } if any(vacancy.values()) else None,
                    "covers": {"rents": list(sqm.RENT_REGIONS), "vacancy": list(sqm.VACANCY_REGIONS)},
                },
                "error": self._error,
            },
            "fetch": {
                "enabled": sched is not None,
                "running": bool(sched and sched.running),
                "stage": sched.stage if sched else None,
                "schedule": sched.current_interval()[1] if sched else None,
                "next_check": sched.next_check() if sched else None,
                "last_check": state.get("last_check"), "last_success": state.get("last_success"),
                "last_error": state.get("last_error"), "last_result": state.get("last_result"),
                "articles_known": len(state["articles"]),
                "pdfs": pdfs,
                "rents": {
                    "enabled": bool(sched and sched.rents),
                    "every_hours": RENTS_HOURS,
                    "next_check": sched.next_rents_check() if sched else None,
                    **{k: state["sqm"].get(k) for k in ("last_check", "last_success", "last_error", "last_result")},
                },
            },
            "regions": [{"code": r.code, "name": r.name, "group": r.group} for r in REGIONS],
            "phases": list(model.PHASES), "eps": model.EPS,
        })

    def _origins(self) -> dict[str, dict[str, Any]]:
        out = {}
        for file in self.data_dir.glob("releases/*.json"):
            try:
                body = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(body, dict) and isinstance(body.get("origin"), dict):
                out[file.stem] = body["origin"]
        return out

    def analysis(self, ptype: str) -> dict[str, Any]:
        if ptype not in PROPERTY_TYPES:
            raise ValueError(f"unknown property type '{ptype}'")
        return _clean(self.context().analysis(ptype))

    def replay(self, ptype: str) -> dict[str, Any]:
        if ptype not in PROPERTY_TYPES:
            raise ValueError(f"unknown property type '{ptype}'")
        return _clean(self.context().replay(ptype))

    def valuation(self) -> list[dict[str, Any]]:
        return _clean(self.context().valuation())

    def prices(self) -> dict[str, Any]:
        ds = self.context().dataset
        out: dict[str, Any] = {}
        for reg in REGIONS:
            code = reg.code
            entry = {
                "median": {t: model.release_series(ds.releases, code, t, "median") for t in PROPERTY_TYPES},
                "yield": {t: model.release_series(ds.releases, code, t, "yield") for t in PROPERTY_TYPES},
                "rent": {t: model.rent_series(ds, code, t) for t in PROPERTY_TYPES},
                "vacancy": model.vacancy_series(ds, code),
            }
            out[code] = entry
        return _clean(out)

    def refresh(self) -> dict[str, Any]:
        if self.scheduler is None:
            return {"started": False, "reason": "Automatic fetching is turned off (--no-fetch)."}
        started = self.scheduler.trigger()
        return {"started": started, "reason": None if started else "A check is already running."}


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    web = resources.files("aht") / "web"

    class Handler(BaseHTTPRequestHandler):
        server_version = f"aht/{__version__}"
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - signature from the base class
            return  # keep the console quiet; errors are reported in the UI

        def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            for key, value in SECURITY_HEADERS.items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, body: Any, status: int = 200) -> None:
            self._send(status, json.dumps(body, allow_nan=False, separators=(",", ":")).encode(),
                       "application/json; charset=utf-8")

        def do_HEAD(self) -> None:  # noqa: N802 - http.server naming
            self.do_GET()

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            query = parse_qs(url.query)
            try:
                if url.path in STATIC_FILES:
                    name = STATIC_FILES[url.path]
                    body = (web / name).read_bytes()
                    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
                    if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml"):
                        ctype += "; charset=utf-8"
                    self._send(200, body, ctype)
                elif url.path == "/api/status":
                    self._json(app.status())
                elif url.path == "/api/analysis":
                    self._json(app.analysis(query.get("type", ["dwellings"])[0]))
                elif url.path == "/api/replay":
                    self._json(app.replay(query.get("type", ["dwellings"])[0]))
                elif url.path == "/api/valuation":
                    self._json(app.valuation())
                elif url.path == "/api/prices":
                    self._json(app.prices())
                else:
                    self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:  # noqa: BLE001 - report instead of dropping the connection
                self._json({"error": f"{type(exc).__name__}: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def do_POST(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(min(length, 65536))
            # A custom header cannot be sent cross-site without a CORS preflight, which this server never grants.
            if self.headers.get("X-Requested-With") != "aht":
                self._json({"error": "missing X-Requested-With header"}, HTTPStatus.FORBIDDEN)
                return
            if url.path == "/api/refresh":
                self._json(app.refresh(), HTTPStatus.ACCEPTED)
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    return Handler


def serve(data_dir: Path, host: str = "127.0.0.1", port: int = 8050, fetch: bool = True,
          interval_hours: float | None = None, open_browser: bool = False, echo=print) -> None:
    app = App(data_dir, fetch=fetch, interval_hours=interval_hours)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0', '::') else host}:{httpd.server_port}/"
    echo(f"aus-housing-terminal {__version__} serving {url}")
    echo(f"data folder: {app.data_dir}" + ("" if app.has_own_data() else " (empty: showing demo data until the first fetch)"))
    if app.scheduler:
        app.scheduler.start()
        echo(f"checking Cotality for new releases. Schedule: {app.scheduler.current_interval()[1]}")
        echo(f"checking SQM Research for weekly rents and vacancy rates every {RENTS_HOURS} hours")
    else:
        echo("automatic fetching is off")
    if host not in ("127.0.0.1", "localhost", "::1"):
        echo("warning: the server is reachable from other machines. Cotality's figures are proprietary; "
             "do not expose this to the internet.")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        echo("stopped")
    finally:
        if app.scheduler:
            app.scheduler.stop()
        httpd.server_close()
