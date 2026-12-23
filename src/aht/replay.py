"""Reconstruct publication-time signals first, then score against later revised turns."""

from __future__ import annotations

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from itertools import groupby
from statistics import median
from typing import Any

from .data import DAY_RE, Dataset, Release
from .model import WINDOW, analyse, month_index, month_label
from .regions import CODES

HORIZON = 9
CONFIRM = 4  # same local extreme and subsequent move as model.analyse
HISTORY = WINDOW + 2  # today's fit and the two previous phases in the warning rule
Row = dict[str, Any]


def _publication(rel: Release, demo: bool) -> str | None:
    """Never substitute the reference month or download time for a publication date."""
    day = rel.published
    if day is None and demo:
        return month_label(month_index(rel.as_at) + 1) + "-01"
    if not isinstance(day, str) or not DAY_RE.fullmatch(day):
        return None
    try:
        date.fromisoformat(day)
    except ValueError:
        return None
    year, month = map(int, rel.as_at.split("-"))
    end = f"{rel.as_at}-{monthrange(year, month)[1]}"
    return day if day >= end else None


def _signals(dated: list[tuple[str, Release]], ptype: str, demo: bool) -> list[Row]:
    """Fit one prefix at a time. Never copy historical markers or outcomes from a later fit."""
    known: list[Release] = []
    observed: dict[str, set[int]] = defaultdict(set)
    active: dict[str, str] = {}
    latest = -1
    rows = []
    for day, group in groupby(dated, key=lambda pair: pair[0]):
        batch = [rel for _, rel in group]
        known.extend(batch)
        for rel in batch:
            for code in CODES:
                if rel.get(code, ptype, "m") is not None:
                    observed[code].add(month_index(rel.as_at))
        t = max(month_index(rel.as_at) for rel in batch)
        if t <= latest:  # late backfill, available to subsequent fits but no new reference month
            continue
        if t != latest + 1:
            active.clear()
        latest = t
        eligible = {c for c in CODES if observed[c].issuperset(range(t - HISTORY + 1, t + 1))}
        for code in active.keys() - eligible:
            del active[code]
        if not eligible:
            continue
        fit = analyse(sorted(known, key=lambda r: r.as_at), ptype)
        month = month_label(t)
        warnings = {p["region"]: p["warning"] for p in fit["series"] if p["month"] == month and p["warning"]}
        for signal in fit["signals"]:
            code = signal["region"]
            if code not in eligible:
                continue
            # The existing two-month rule, evaluated only at the right edge.
            # A revision can shift its onset forward during the same forming spell.
            phase = signal["phase"]
            if active.get(code) != phase:
                active.pop(code, None)
            warning = warnings.get(code) if code not in active else None
            if warning:
                active[code] = phase
            rows.append({"published": day, "estimated_date": any(r.published is None for r in batch),
                         "demo": demo, "type": ptype, **signal, "warning": warning})
    return rows


def _evaluate(signals: list[Row], revised: dict[str, list[Row]]) -> tuple[list[Row], Counter]:
    """One-to-one matching, oldest warning first. Incomplete windows never enter either denominator."""
    observed: dict[str, set[int]] = defaultdict(set)
    for p in revised["series"]:
        if p["first_print"] is not None:
            observed[p["region"]].add(month_index(p["month"]))
    turns = {(t["region"], month_index(t["month"])): t["kind"] for t in revised["turns"]}
    covered: set[tuple[str, int]] = set()
    matched: set[tuple[str, int]] = set()
    rows = []
    for signal in signals:
        code, warning = signal["region"], signal["warning"]
        start = month_index(signal["published"][:7])
        # Every candidate month needs its complete ±4 month neighbourhood.
        end = start + HORIZON + CONFIRM
        mature = observed[code].issuperset(range(start + 1 - CONFIRM, end + 1))
        outcome = None
        lead = None
        if mature:
            for i in range(1, HORIZON + 1):
                key = code, start + i
                if key in turns:
                    covered.add(key)
                    if warning == turns[key] and lead is None and key not in matched:
                        lead = i
                        matched.add(key)
            if warning:
                outcome = "Hit" if lead is not None else "False alarm"
        elif warning:
            outcome = "Censored"
        rows.append({**signal, "required_through": month_label(end), "mature": mature, "outcome": outcome,
                     "turn_month": month_label(start + lead) if lead is not None else None, "lead_months": lead})
    return rows, Counter(code for code, _ in covered)


def _summary(rows: list[Row], opportunities: int, turns: int) -> Row:
    counts = Counter(r["outcome"] for r in rows)
    leads = [r["lead_months"] for r in rows if r["lead_months"] is not None]
    hits = len(leads)
    judged = hits + counts["False alarm"]
    return {
        "eligible": len(rows), "opportunities": opportunities, "mature_signals": sum(r["mature"] for r in rows),
        "warnings": judged + counts["Censored"], "censored": counts["Censored"], "judged": judged,
        "hits": hits, "false_alarms": counts["False alarm"], "hit_rate": hits / judged if judged else None,
        "turns": turns, "turn_coverage": hits / turns if turns else None,
        "median_lead": median(leads) if leads else None,
        "lead_histogram": dict(sorted(Counter(leads).items())),
    }


def run(dataset: Dataset, ptype: str = "dwellings") -> Row:
    dated = []
    excluded = []
    for rel in dataset.releases:
        day = _publication(rel, dataset.demo)
        if day is None:
            excluded.append(rel.as_at)
        else:
            dated.append((day, rel))
    dated.sort(key=lambda pair: (pair[0], pair[1].as_at))
    days = len({day for day, _ in dated})
    signals = _signals(dated, ptype, dataset.demo)
    revised = analyse(sorted((rel for _, rel in dated), key=lambda r: r.as_at), ptype)
    rows, turns = _evaluate(signals, revised)
    return {
        "type": ptype, "demo": dataset.demo, "vintages": days, "files": len(dataset.releases),
        "excluded": len(excluded), "excluded_months": excluded, "estimated": sum(r.published is None for _, r in dated),
        "first": dated[0][0] if dated else None, "last": dated[-1][0] if dated else None,
        "history": HISTORY, "horizon": HORIZON, "confirmation": CONFIRM,
        "rows": rows, "summary": _summary(rows, len(CODES) * days, sum(turns.values())),
        "by_region": {c: _summary([r for r in rows if r["region"] == c], days, turns[c]) for c in CODES},
    }
