"""The momentum model.

1. **Reconcile.** Each monthly release publishes month, quarter, annual and
   from-peak changes, and revises the previous twelve months. A weighted
   least-squares fit finds the one monthly log-growth path that agrees best
   with every published figure, giving newer releases more weight.
2. **Differentiate.** A quadratic fitted to the last six months of the log
   index gives the gradient (slope at the latest month, % per month) and the
   acceleration (twice the curvature, percentage points per month per month).
3. **Classify.** Gradient and acceleration place each month in one of four
   phases: rising, top forming, falling, bottom forming.
4. **Residuals.** The momentum surprise (this month versus what last month's
   gradient and acceleration implied) and the revision to each first print.

Historical points and surprise scaling use the full supplied release set.
For publication-time signals see :mod:`aht.replay`.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .data import Dataset, Release
from .regions import REGIONS

WINDOW = 6          # months in the trailing quadratic fit
EPS = 0.03          # dead-band on acceleration (% per month per month)
SMOOTH = 0.004      # weight on month-to-month change in growth when reconciling
HALF_LIFE = 4       # months: newer releases outweigh older first prints
RENT_YEARS = 3      # years of rents and vacancy rates in the charts

PHASES = ("Rising", "Top forming", "Falling", "Bottom forming")


def month_index(label: str) -> int:
    year, month = label.split("-")
    return int(year) * 12 + int(month) - 1


def month_label(index: int) -> str:
    return f"{index // 12}-{index % 12 + 1:02d}"


def fixed(value: float, places: int) -> float:
    """Round like JavaScript's ``Number.prototype.toFixed`` (ties away from zero)."""
    quantum = Decimal(1).scaleb(-places)
    return float(Decimal(value).quantize(quantum, rounding=ROUND_HALF_UP))


def _sign(value: float) -> int:
    return (value > 0) - (value < 0)


def solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting."""
    n = len(vector)
    m = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for c in range(n):
        p = c
        for r in range(c + 1, n):
            if abs(m[r][c]) > abs(m[p][c]):
                p = r
        m[c], m[p] = m[p], m[c]
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            for k in range(c, n + 1):
                m[r][k] -= f * m[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = m[r][n]
        for k in range(r + 1, n):
            s -= m[r][k] * x[k]
        x[r] = s / m[r][r]
    return x


def reconcile(releases: list[Release], region: str, ptype: str, t0: int, t1: int) -> tuple[list[float], dict[int, float]]:
    """Weighted least-squares monthly log-growth path for one region and type."""
    n = t1 - t0 + 1
    a = [[0.0] * n for _ in range(n)]
    b = [0.0] * n

    def add(start: int, end: int, pct: float | None, weight: float) -> None:
        if pct is None or start < t0 or end > t1:
            return
        v = math.log1p(pct / 100)
        for i in range(start, end + 1):
            b[i - t0] += weight * v
            row = a[i - t0]
            for j in range(start, end + 1):
                row[j - t0] += weight

    first_print: dict[int, float] = {}
    for rel in releases:
        t = month_index(rel.as_at)
        w = math.pow(0.5, (t1 - t) / HALF_LIFE)
        m = rel.get(region, ptype, "m")
        add(t, t, m, w)
        add(t - 2, t, rel.get(region, ptype, "q"), w)
        add(t - 11, t, rel.get(region, ptype, "a"), w)
        if m is not None:
            first_print[t] = m
        fp, pk = rel.get(region, ptype, "from_peak"), rel.get(region, ptype, "peak")
        if fp is not None and pk:
            add(month_index(pk) + 1, t, fp, w)
    for i in range(1, n):
        a[i][i] += SMOOTH
        a[i - 1][i - 1] += SMOOTH
        a[i][i - 1] -= SMOOTH
        a[i - 1][i] -= SMOOTH
    for i in range(n):
        a[i][i] += 1e-9
    return solve(a, b), first_print


def quad(y: list[float]) -> tuple[float, float]:
    """Slope and curvature at the last point of a least-squares quadratic."""
    k = len(y)
    s = [i - (k - 1) for i in range(k)]
    sums = [0.0] * 5
    ty = [0.0] * 3
    for i, v in enumerate(s):
        for p in range(5):
            sums[p] += v ** p
        for p in range(3):
            ty[p] += y[i] * v ** p
    c = solve([[sums[0], sums[1], sums[2]], [sums[1], sums[2], sums[3]], [sums[2], sums[3], sums[4]]], ty)
    return c[1], 2 * c[2]


def phase(gradient: float | None, accel: float | None) -> str:
    if gradient is None or accel is None:
        return "n/a"
    if gradient >= 0:
        return "Top forming" if accel < -EPS else "Rising"
    return "Bottom forming" if accel > EPS else "Falling"


def _has_type(rel: Release, ptype: str) -> bool:
    return any(rel.get(r.code, ptype, "m") is not None or rel.get(r.code, ptype, "a") is not None for r in REGIONS)


def analyse(releases: list[Release], ptype: str = "dwellings") -> dict[str, list[dict[str, Any]]]:
    """Series, latest signals and turning points for every region with data."""
    months = [month_index(r.as_at) for r in releases if _has_type(r, ptype)]
    if not months:
        return {"series": [], "signals": [], "turns": []}
    t1, t0 = max(months), min(months) - 11
    series: list[dict[str, Any]] = []
    signals: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    for reg in REGIONS:
        code, name = reg.code, reg.name
        if not any(r.get(code, ptype, "m") is not None or r.get(code, ptype, "a") is not None for r in releases):
            continue
        x, first = reconcile(releases, code, ptype, t0, t1)
        n = len(x)
        log_level: list[float] = []
        for i, v in enumerate(x):
            log_level.append((log_level[i - 1] if i else 0.0) + v)
        pts: list[dict[str, Any]] = []
        for i in range(n):
            t = t0 + i
            growth = 100 * math.expm1(x[i])
            p: dict[str, Any] = {
                "region": code, "name": name, "month": month_label(t),
                "index": fixed(100 * math.exp(log_level[i]), 2),
                "growth": fixed(growth, 3), "gradient": None, "accel": None,
                "surprise": None, "surprise_z": None,
                "first_print": first.get(t),
                "revision": None if t not in first else fixed(growth - first[t], 2),
            }
            if i >= WINDOW - 1:
                slope, curve = quad(log_level[i - WINDOW + 1: i + 1])
                p["gradient"] = fixed(100 * slope, 3)
                p["accel"] = fixed(100 * curve, 3)
            pts.append(p)
        for i in range(1, n):
            prev = pts[i - 1]
            if prev["gradient"] is not None:
                pts[i]["surprise"] = fixed(pts[i]["growth"] - (prev["gradient"] + prev["accel"]), 3)
        values = [p["surprise"] for p in pts if p["surprise"] is not None]
        sd = math.sqrt(sum(v * v for v in values) / max(1, len(values) - 1)) or 1.0
        for p in pts:
            if p["surprise"] is not None:
                p["surprise_z"] = fixed(p["surprise"] / sd, 2)
            p["phase"] = phase(p["gradient"], p["accel"])

        warns: list[tuple[int, str]] = []
        for i in range(1, n):
            ph = pts[i]["phase"]
            if "forming" in ph and pts[i - 1]["phase"] == ph and (i < 2 or pts[i - 2]["phase"] != ph):
                warns.append((i, "Top" if ph.startswith("Top") else "Bottom"))
        for i, p in enumerate(pts):
            hit = next((k for (j, k) in warns if j == i), None)
            p["warning"] = hit
            p["warning_outcome"] = None

        level = [p["index"] for p in pts]
        region_turns: list[dict[str, Any]] = []
        for i in range(2, n - 2):
            window = level[max(0, i - 4): min(n, i + 5)]
            after = level[i + 1: min(n, i + 5)]
            kind = None
            if level[i] == max(window) and level[i] >= 1.01 * min(after):
                kind = "Top"
            elif level[i] == min(window) and max(after) >= 1.01 * level[i]:
                kind = "Bottom"
            if kind is None:
                continue
            candidates = [w for w in warns if w[1] == kind and i - 9 <= w[0] <= i]
            w = candidates[-1] if candidates else None
            region_turns.append({
                "region": code, "name": name, "month": pts[i]["month"], "kind": kind, "index": level[i],
                "warned": pts[w[0]]["month"] if w else None, "lead_months": i - w[0] if w else None,
            })
        for i, kind in warns:
            hit = any(t["kind"] == kind and t0 + i - 1 <= month_index(t["month"]) <= t0 + i + 9 for t in region_turns)
            pts[i]["warning_outcome"] = ("Followed by a turn" if hit
                                         else "Too recent to judge" if i > n - 10 else "No turn followed")
        turns.extend(region_turns)

        last = pts[-1]
        peak, low = max(level), min(level)
        to_turn = change = None
        if last["gradient"] is not None and abs(last["accel"]) > EPS and _sign(last["gradient"]) != _sign(last["accel"]):
            to_turn = -last["gradient"] / last["accel"]
            if to_turn > 24:
                to_turn = None
            else:
                change = fixed(last["gradient"] * to_turn / 2, 1)
                to_turn = fixed(to_turn, 1)
        revs = [p["revision"] for p in pts[-3:] if p["revision"] is not None]
        held = 0
        for p in reversed(pts):
            if p["phase"] != last["phase"]:
                break
            held += 1
        signals.append({
            "region": code, "name": name, "group": reg.group, "month": last["month"],
            "growth": last["growth"], "gradient": last["gradient"], "accel": last["accel"],
            "phase": last["phase"], "phase_months": held,
            "months_to_turn": to_turn, "change_to_turn": change, "surprise_z": last["surprise_z"],
            "revision_3m": fixed(sum(revs) / len(revs), 2) if revs else None,
            "from_high": fixed(100 * (last["index"] / peak - 1), 1),
            "from_low": fixed(100 * (last["index"] / low - 1), 1),
        })
        series.extend(pts)
    return {"series": series, "signals": signals, "turns": turns}


def rent_figures(dataset: Dataset, region: str) -> dict[str, Any]:
    """The latest weekly rents and their annual change for one region.

    SQM Research's weekly asking rents where they cover the region (``rent_src`` "sqm"),
    otherwise the newest rental review file that has each figure ("review").
    """
    weekly = dataset.weekly_rents.get(region)
    if weekly is not None and weekly.latest("dwellings") is not None:
        at, annual = weekly.as_at, weekly.change("dwellings", 12)
        return {"rent": weekly.latest("dwellings"), "rent_at": at,
                "H_rent": weekly.latest("houses"), "U_rent": weekly.latest("units"), "HU_rent_at": at,
                "rent_a": None if annual is None else fixed(annual, 1), "rent_a_at": at, "rent_src": "sqm"}

    def last(ptype: str, name: str) -> tuple[float, str] | None:
        for q in reversed(dataset.rents):
            v = q.get(region, ptype, name)
            if v is not None:
                return v, q.as_at
        return None

    rent, h_rent, u_rent, rent_a = (last("dwellings", "rent"), last("houses", "rent"), last("units", "rent"),
                                    last("dwellings", "a"))
    return {"rent": rent[0] if rent else None, "rent_at": rent[1] if rent else None,
            "H_rent": h_rent[0] if h_rent else None, "U_rent": u_rent[0] if u_rent else None,
            "HU_rent_at": (h_rent or u_rent or (None, None))[1],
            "rent_a": rent_a[0] if rent_a else None, "rent_a_at": rent_a[1] if rent_a else None,
            "rent_src": "review" if rent or h_rent or u_rent or rent_a else None}


def vacancy_figures(dataset: Dataset, region: str) -> dict[str, Any]:
    """The latest vacancy rate for one region and its change over twelve months, in % points, to one decimal place."""
    series = vacancy_series(dataset, region, years=None)
    if not series:
        return {"vac": None, "vac_at": None, "vac_chg": None, "vac_src": None}
    at, value = series[-1]
    year_ago = dict(series).get(month_label(month_index(at) - 12))
    return {"vac": fixed(value, 1), "vac_at": at, "vac_chg": None if year_ago is None else fixed(value - year_ago, 1),
            "vac_src": "sqm" if dataset.vacancy.get(region) else "review"}


def _years_before(label: str, years: int) -> str:
    """The same day (YYYY-MM-DD) or month (YYYY-MM) ``years`` years earlier, for comparing labels as text."""
    return f"{int(label[:4]) - years:04d}{label[4:]}"


def valuation(dataset: Dataset, by_type: dict[str, dict[str, list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    """Price-versus-rent and house-versus-unit residuals, one row per region."""
    by_month = {r.as_at: r for r in dataset.releases}
    out: list[dict[str, Any]] = []

    def signal(ptype: str, code: str) -> dict[str, Any] | None:
        return next((s for s in by_type.get(ptype, {}).get("signals", []) if s["region"] == code), None)

    for reg in REGIONS:
        code = reg.code
        typed = [r for r in dataset.releases if r.get(code, "dwellings", "median") is not None]
        if not typed:
            continue
        latest = typed[-1]
        year_ago = by_month.get(month_label(month_index(latest.as_at) - 12))
        ratios = []
        for r in typed:
            h, u = r.get(code, "houses", "median"), r.get(code, "units", "median")
            if h and u is not None:
                ratios.append(u / h)
        ratio = ratios[-1] if ratios else None
        avg = sum(ratios) / len(ratios) if ratios else None
        rents = rent_figures(dataset, code)
        d_y = latest.get(code, "dwellings", "yield")
        d_y_ago = year_ago.get(code, "dwellings", "yield") if year_ago else None
        value_a = latest.get(code, "dwellings", "a")
        rent_a = rents["rent_a"]
        hs, us = signal("houses", code), signal("units", code)
        out.append({
            "region": code, "name": reg.name, "group": reg.group, "month": latest.as_at,
            "D_med": latest.get(code, "dwellings", "median"), "H_med": latest.get(code, "houses", "median"),
            "U_med": latest.get(code, "units", "median"), "D_a": value_a,
            "H_a": latest.get(code, "houses", "a"), "U_a": latest.get(code, "units", "a"),
            "D_y": d_y, "H_y": latest.get(code, "houses", "yield"), "U_y": latest.get(code, "units", "yield"),
            "yield_chg": None if d_y is None or d_y_ago is None else fixed(d_y - d_y_ago, 1),
            **rents,
            "gap": fixed(value_a - rent_a, 1) if rent_a is not None and value_a is not None else None,
            "hu_spread": (fixed(hs["gradient"] - us["gradient"], 2)
                          if hs and us and hs["gradient"] is not None and us["gradient"] is not None else None),
            "ratio": fixed(ratio, 3) if ratio is not None else None,
            "ratio_dev": fixed(100 * (ratio / avg - 1), 1) if ratio is not None and avg else None,
            **vacancy_figures(dataset, code),
        })
    return out


def run(dataset: Dataset) -> dict[str, Any]:
    by_type = {ptype: analyse(dataset.releases, ptype) for ptype in ("dwellings", "houses", "units")}
    return {"types": by_type, "valuation": valuation(dataset, by_type)}


def rent_series(dataset: Dataset, region: str, ptype: str, years: int | None = RENT_YEARS) -> list[tuple[str, float]]:
    """Weekly asking rents from SQM Research where they cover the region, else the rental reviews' quarterly rents.

    ``years`` keeps only the latest years of readings; None keeps them all.
    """
    weekly = dataset.weekly_rents.get(region)
    if weekly is not None and weekly.latest_date:
        return weekly.series(ptype, _years_before(weekly.latest_date, years) if years else None)
    series = [(q.as_at, v) for q in dataset.rents if (v := q.get(region, ptype, "rent")) is not None]
    return [p for p in series if p[0] >= _years_before(series[-1][0], years)] if years and series else series


def vacancy_series(dataset: Dataset, region: str, years: int | None = RENT_YEARS) -> list[tuple[str, float]]:
    """Monthly vacancy rates from SQM Research where they cover the region, else the rental reviews' quarterly ones."""
    series = dataset.vacancy.get(region) or [(q.as_at, v) for q in dataset.rents if (v := q.vacancy(region)) is not None]
    return [p for p in series if p[0] >= _years_before(series[-1][0], years)] if years and series else list(series)


def release_series(releases: list[Release], region: str, ptype: str, name: str) -> list[tuple[str, float]]:
    return [(r.as_at, v) for r in releases if (v := r.get(region, ptype, name)) is not None]
