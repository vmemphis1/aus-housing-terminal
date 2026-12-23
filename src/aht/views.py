"""Rich renderables for each screen of the terminal."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from rich import box
from rich.console import Group, RenderableType
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import model, replay
from .charts import ChartSpec, Guide, MapPoint, Marker, Series, momentum_map, sparkline, time_chart
from .data import Dataset
from .regions import BY_CODE, REGIONS, Region
from .theme import (
    ACCENT,
    CRITICAL,
    DOWN,
    DWELLINGS,
    FAINT,
    HOUSES,
    MUTED,
    PHASE_COLOR,
    REFERENCE,
    TEXT,
    UNITS,
    UP,
    coloured,
    day_long,
    money,
    month_long,
    phase_text,
    plain,
    quarter,
    rent_when,
    signed,
    vacancy_when,
)

GROUP_ORDER = {"Capital": 0, "Aggregate": 1, "Regional": 2}
PHASES = ("Rising", "Top forming", "Falling", "Bottom forming")
CITY_SECTIONS = ("momentum", "residuals", "prices", "recent")


@dataclass
class Context:
    """The loaded data plus a cache of model results for one render width."""

    dataset: Dataset
    width: int
    _cache: dict[str, Any] = field(default_factory=dict)

    def analysis(self, ptype: str) -> dict[str, list[dict[str, Any]]]:
        if ptype not in self._cache:
            self._cache[ptype] = model.analyse(self.dataset.releases, ptype)
        return self._cache[ptype]

    def replay(self, ptype: str) -> dict[str, Any]:
        key = "replay:" + ptype
        if key not in self._cache:
            self._cache[key] = replay.run(self.dataset, ptype)
        return self._cache[key]

    def valuation(self) -> list[dict[str, Any]]:
        if "valuation" not in self._cache:
            by_type = {t: self.analysis(t) for t in ("dwellings", "houses", "units")}
            self._cache["valuation"] = model.valuation(self.dataset, by_type)
        return self._cache["valuation"]

    def signal(self, ptype: str, code: str) -> dict[str, Any] | None:
        return next((s for s in self.analysis(ptype)["signals"] if s["region"] == code), None)

    def points(self, ptype: str, code: str) -> list[dict[str, Any]]:
        return [p for p in self.analysis(ptype)["series"] if p["region"] == code]


# --------------------------------------------------------------------------- building blocks

def header(ctx: Context, title: str, detail: str = "") -> RenderableType:
    grid = Table.grid(expand=True)
    grid.add_column(no_wrap=True, overflow="ellipsis")
    grid.add_column(justify="right", no_wrap=True)
    compact = ctx.width < 110
    left = Text()
    left.append(" AHT " if compact else " AUS HOUSING TERMINAL ", style=f"bold #0d1117 on {ACCENT}")
    left.append(f"  {title}", style="bold")
    parts = [p for p in (detail, month_long(ctx.dataset.latest)) if p]
    left.append("  " + " · ".join(parts), style=MUTED)
    if ctx.dataset.demo:
        right = Text(" DEMO DATA " if compact else " DEMO DATA · synthetic figures ", style="bold #ffffff on #b62324")
    else:
        right = Text("" if compact else f"Cotality HVI · {len(ctx.dataset.releases)} releases", style=MUTED)
    grid.add_row(left, right)
    return grid


def panel(body: RenderableType, title: str | None = None) -> Panel:
    return Panel(body, title=Text(title, style=f"bold {TEXT}") if title else None, title_align="left",
                 border_style=FAINT, box=box.ROUNDED, padding=(0, 1))


def _lines(lines: list[Text]) -> Group:
    for line in lines:
        line.no_wrap = True
        line.overflow = "crop"
    return Group(*lines)


def side_by_side(width: int, *items: tuple[str, Callable[[int, str], RenderableType]]) -> RenderableType:
    """Lay panels out in one row when there is room, otherwise stack them.

    Each item is (title, build) where build(inner_width, title) returns the panel.
    """
    count = len(items)
    if width >= 110 and count > 1:
        gap = 1
        col = (width - gap * (count - 1)) // count
        grid = Table.grid(padding=0)
        for k in range(count):
            grid.add_column(width=col)
            if k < count - 1:
                grid.add_column(width=gap)
        cells: list[RenderableType] = []
        for k, (title, build) in enumerate(items):
            cells.append(build(col - 4, title))
            if k < count - 1:
                cells.append(Text(""))
        grid.add_row(*cells)
        return grid
    return Group(*(build(width - 4, title) for title, build in items))


def tiles(width: int, cards: list[tuple[str, Text, str]]) -> RenderableType:
    per_row = len(cards) if width >= 20 * len(cards) else max(1, min(3, width // 24))
    grid = Table.grid(expand=True, padding=(0, 1))
    for _ in range(per_row):
        grid.add_column(ratio=1)
    row: list[RenderableType] = []
    for label, value, note in cards:
        body = Group(Text(label, style=MUTED, no_wrap=True, overflow="ellipsis"), value,
                     Text(note or " ", style=MUTED, no_wrap=True, overflow="ellipsis"))
        row.append(Panel(body, border_style=FAINT, box=box.ROUNDED, padding=(0, 1)))
        if len(row) == per_row:
            grid.add_row(*row)
            row = []
    if row:
        grid.add_row(*(row + [Text("")] * (per_row - len(row))))
    return grid


def big(text: str, style: str = "bold") -> Text:
    return Text(text, style=style, no_wrap=True)


def legend(*items: tuple[str, str, str]) -> Text:
    """A chart legend from (glyph, glyph style, label) items."""
    out = Text()
    for glyph, style, label in items:
        out.append(glyph + " ", style=style)
        out.append(label + "  ", style=MUTED)
    return out


def _axis(v: float) -> str:
    """Signed tick label that shows the tick's exact value (ticks are already round numbers)."""
    return "0" if v == 0 else format(v, "+g").replace("-", "−")


# --------------------------------------------------------------------------- replay

def replay_view(ctx: Context, ptype: str, region: str | None, all_signals: bool) -> RenderableType:
    report = ctx.replay(ptype)
    summary = report["by_region"][region] if region else report["summary"]
    scope = BY_CODE[region].name if region else "All regions"
    rate = summary["hit_rate"]
    leads = " · ".join(f"{months}m × {n}" for months, n in summary["lead_histogram"].items())
    stats = [
        Text(f"{report['vintages']} publication dates · {summary['eligible']}/{summary['opportunities']} "
             f"eligible region signals · {summary['mature_signals']} mature"),
        Text(f"{summary['warnings']} warnings · {summary['judged']} judged · {summary['censored']} censored"),
        Text(f"Hit rate {plain(None if rate is None else 100 * rate, 1, '%')} "
             f"({summary['hits']}/{summary['judged']}) · False alarms {summary['false_alarms']} · "
             f"Turns covered {summary['hits']}/{summary['turns']}", style="bold"),
        Text(f"Median lead {plain(summary['median_lead'])} months · Hit counts by lead {leads or '—'}"),
    ]
    if report["estimated"]:
        stats.append(Text(f"{report['estimated']} demo dates assumed on the first of the following month.", style=ACCENT))
    if report["excluded"]:
        stats.append(Text("Excluded for missing or invalid publication dates · " + ", ".join(report["excluded_months"]),
                          style=ACCENT))
    table = Table(box=box.SIMPLE_HEAD, pad_edge=False, collapse_padding=True, expand=True, header_style=f"bold {MUTED}")
    wide = ctx.width >= 106
    columns = ["Published", "As at", "Area"]
    if ctx.width >= 88 or all_signals:
        columns.append("Phase")
    if wide:
        columns += ["Grad.", "Accel.", "Surp. σ"]
    if ctx.width >= 88 or not all_signals:
        columns.append("Warning")
    for col in [*columns, "Outcome", "Turn", "Lead"]:
        table.add_column(col, no_wrap=True)
    for row in reversed(report["rows"]):
        if (region and row["region"] != region) or (not all_signals and not row["warning"]):
            continue
        cells = [row["published"], row["month"], row["region"]]
        if "Phase" in columns:
            cells.append(phase_text(row["phase"]))
        if wide:
            cells += [signed(row[key]) for key in ("gradient", "accel", "surprise_z")]
        if "Warning" in columns:
            cells.append(row["warning"] or "—")
        table.add_row(*cells, row["outcome"] or "—", row["turn_month"] or "—",
                      f"{row['lead_months']}m" if row["lead_months"] else "—")
    note = (f"Requires {report['history']} consecutive monthly prints. A hit needs a matching revised turn "
            f"1–{report['horizon']} months after publication, with {report['confirmation']} more months to confirm. "
            "Oldest warning gets the match. Gaps and short follow-up are censored. "
            "Results may change with revisions. Small, overlapping samples. Personal analysis only.")
    return Group(header(ctx, "Signal replay", ptype), panel(Group(*stats), scope),
                 table if table.row_count else Text("No eligible signals." if not summary["eligible"] else "No warnings."),
                 Text(note, style=MUTED))


# --------------------------------------------------------------------------- overview

def headline(ctx: Context, ptype: str) -> Text:
    sig = [s for s in ctx.analysis(ptype)["signals"] if BY_CODE[s["region"]].group == "Capital"]
    names = {phase: [s["name"] for s in sig if s["phase"] == phase] for phase in PHASES}
    out = Text()
    out.append(f"{len(names['Falling'])} of {len(sig)}", style="bold")
    out.append(" capitals falling")
    for phase, verb in (("Bottom forming", "bottoming"), ("Top forming", "topping"), ("Rising", "rising")):
        if names[phase]:
            out.append(" · ")
            out.append(", ".join(names[phase]), style="bold " + PHASE_COLOR[phase])
            out.append(f" {verb}")
    nat = ctx.signal(ptype, "AUS")
    if nat and nat["from_high"] is not None:
        out.append(" · National ")
        out.append_text(coloured(nat["from_high"], 1, "%"))
        out.append(" from high")
    return out


def market_table(ctx: Context, ptype: str) -> Table:
    width = ctx.width
    sig = sorted(ctx.analysis(ptype)["signals"], key=lambda s: GROUP_ORDER[s["group"]])
    wide, medium = width >= 128, width >= 104
    spark = 24 if width >= 150 else 16
    t = Table(box=box.SIMPLE_HEAD, expand=True, show_edge=False, pad_edge=False, collapse_padding=True,
              header_style=f"bold {MUTED}", border_style=FAINT)
    t.add_column("Region", no_wrap=True, min_width=12 if width >= 100 else 4)
    t.add_column("Phase", no_wrap=True, min_width=15)
    t.add_column("Mths", justify="right", no_wrap=True)
    t.add_column("Month %", justify="right", no_wrap=True)
    t.add_column("Gradient", justify="right", no_wrap=True)
    t.add_column("Accel.", justify="right", no_wrap=True)
    t.add_column("Turn in", justify="right", no_wrap=True)
    if medium:
        t.add_column("Further %", justify="right", no_wrap=True)
        t.add_column("Surprise σ", justify="right", no_wrap=True)
    if wide:
        t.add_column("Rev. 3m", justify="right", no_wrap=True)
    t.add_column("From high", justify="right", no_wrap=True)
    if medium:
        t.add_column(f"{spark}-month index", no_wrap=True, min_width=spark)
    group = None
    for s in sig:
        if group is not None and s["group"] != group:
            t.add_section()
        group = s["group"]
        mtt = s["months_to_turn"]
        turn = Text("—", style=MUTED) if mtt is None else Text(
            f"{mtt:.1f}", style=("bold " + PHASE_COLOR["Bottom forming"]) if mtt <= 6 else "")
        z = s["surprise_z"]
        z_text = coloured(z, 2) if z is None or abs(z) < 2 else Text(signed(z, 2), style=f"bold {CRITICAL}")
        row: list[RenderableType] = [
            Text(s["name"] if width >= 100 else s["region"], style="bold" if s["group"] != "Regional" else ""),
            phase_text(s["phase"], bold=False), str(s["phase_months"]),
            coloured(s["growth"], 2), coloured(s["gradient"], 2), coloured(s["accel"], 2), turn,
        ]
        if medium:
            row += [coloured(s["change_to_turn"], 1), z_text]
        if wide:
            rev = s["revision_3m"]
            row.append(Text(signed(rev, 2), style=f"bold {DOWN}") if rev is not None and rev <= -0.4
                       else coloured(rev, 2))
        row.append(coloured(s["from_high"], 1, "%"))
        if medium:
            idx = [p["index"] for p in ctx.points(ptype, s["region"])][-spark:]
            row.append(sparkline(idx, PHASE_COLOR.get(s["phase"], MUTED)))
        t.add_row(*row)
    return t


def overview(ctx: Context, ptype: str) -> RenderableType:
    return Group(
        header(ctx, "Market overview", ptype),
        Text(""),
        Text("  ").append_text(headline(ctx, ptype)),
        Text(""),
        market_table(ctx, ptype),
    )


# --------------------------------------------------------------------------- city

def city(ctx: Context, region: Region, ptype: str, months: int | None = None,
         sections: tuple[str, ...] = CITY_SECTIONS) -> RenderableType:
    code = region.code
    all_pts = ctx.points(ptype, code)
    if not all_pts:
        return Group(header(ctx, region.name, ptype),
                     Text(f"No {ptype} figures for {region.name} in this data.", style=MUTED))
    pts = all_pts[-months:] if months else all_pts
    s = ctx.signal(ptype, code)
    width = ctx.width
    prev = all_pts[-2] if len(all_pts) > 1 else all_pts[-1]
    peak = max(all_pts, key=lambda p: p["index"])

    status = Text("  ")
    status.append_text(phase_text(s["phase"]))
    status.append(f" for {s['phase_months']} month{'s' if s['phase_months'] != 1 else ''}", style=MUTED)

    if s["months_to_turn"] is None:
        turn_value, turn_note = big("None"), "No turn projected"
    else:
        turn_value = big(f"~{s['months_to_turn']:.1f} mths", "bold " + PHASE_COLOR["Bottom forming"])
        kind = "Bottom" if s["gradient"] < 0 else "Top"
        turn_note = f"{kind} {signed(s['change_to_turn'], 1)}% from here"
    cards = [
        ("Latest month", Text(signed(s["growth"], 2, "%"), style="bold " + (UP if s["growth"] >= 0 else DOWN)),
         month_long(s["month"])),
        ("Gradient", big(signed(s["gradient"], 2, "% a month")), f"Prior month {signed(prev['gradient'], 2)}"),
        ("Acceleration", big(signed(s["accel"], 2, " pts")), f"Prior month {signed(prev['accel'], 2)}"),
        ("Months to turn", turn_value, turn_note),
        ("From series high", big(signed(s["from_high"], 1, "%")), f"Peak {month_long(peak['month'])}"),
    ]

    months_axis = [p["month"] for p in pts]
    turns = [t for t in ctx.analysis(ptype)["turns"] if t["region"] == code and t["month"] in months_axis]
    pos = {m: i for i, m in enumerate(months_axis)}

    def index_chart(w: int, ttl: str) -> Panel:
        markers = [Marker(pos[t["month"]], t["index"], "●", f"bold {TEXT}") for t in turns]
        for i, p in enumerate(pts):
            if p["warning"] == "Top":
                markers.append(Marker(i, p["index"], "▼", "bold " + PHASE_COLOR["Top forming"], -1))
            elif p["warning"] == "Bottom":
                markers.append(Marker(i, p["index"], "▲", "bold " + PHASE_COLOR["Bottom forming"], 1))
        spec = ChartSpec(months_axis, [Series([p["index"] for p in pts],
                                              [PHASE_COLOR.get(p["phase"], MUTED) for p in pts])],
                         y_format=lambda v: f"{v:g}", zero_line=False, markers=markers,
                         unit=f"Index, {month_long(model.month_label(model.month_index(all_pts[0]['month']) - 1))} = 100")
        key = legend(*[("━", PHASE_COLOR[name], name.lower()) for name in PHASES],
                     ("●", TEXT, "turning point"), ("▼▲", MUTED, "revised warning"))
        return panel(_lines(time_chart(spec, w, 14) + [key]), ttl)

    def gradient_chart(w: int, ttl: str) -> Panel:
        spec = ChartSpec(months_axis, [
            Series([p["growth"] for p in pts], "#484f58", "bars"),
            Series([p["first_print"] for p in pts], TEXT, "ticks"),
            Series([p["gradient"] for p in pts], f"bold {HOUSES}"),
        ], y_format=_axis, unit="% a month")
        key = legend(("█", "#484f58", "revised change"), ("─", TEXT, "first print"),
                     ("━", HOUSES, "gradient"))
        return panel(_lines(time_chart(spec, w, 11) + [key]), ttl)

    def accel_chart(w: int, ttl: str) -> Panel:
        spec = ChartSpec(months_axis, [Series([p["accel"] for p in pts],
                                              [PHASE_COLOR.get(p["phase"], MUTED) for p in pts], "bars")],
                         y_format=_axis, include=(model.EPS, -model.EPS),
                         guides=[Guide(model.EPS), Guide(-model.EPS)], unit="Change in gradient, pts a month")
        key = legend(("┈", REFERENCE, f"±{model.EPS:.2f} dead-band"))
        return panel(_lines(time_chart(spec, w, 11) + [key]), ttl)

    def surprise_chart(w: int, ttl: str) -> Panel:
        spec = ChartSpec(months_axis, [Series([p["surprise_z"] for p in pts],
                                              [CRITICAL if p["surprise_z"] is not None and abs(p["surprise_z"]) >= 2
                                               else REFERENCE for p in pts], "bars")],
                         y_format=_axis, include=(2.2, -2.2), ticks=(-2, 0, 2),
                         guides=[Guide(2, CRITICAL), Guide(-2, CRITICAL)], unit="Standard deviations")
        key = legend(("█", CRITICAL, "beyond ±2σ"), ("█", REFERENCE, "within"))
        return panel(_lines(time_chart(spec, w, 11) + [key]), ttl)

    def revision_chart(w: int, ttl: str) -> Panel:
        spec = ChartSpec(months_axis, [Series([p["revision"] for p in pts],
                                              [DOWN if (p["revision"] or 0) < 0 else UP for p in pts], "bars")],
                         y_format=_axis, include=(0.5, -0.5), unit="Revised minus first print, % pts")
        key = legend(("█", UP, "revised up"), ("█", DOWN, "revised down"))
        return panel(_lines(time_chart(spec, w, 11) + [key]), ttl)

    blocks: list[RenderableType] = [header(ctx, region.name, ptype), Text(""), status, tiles(width, cards)]
    if "momentum" in sections:
        blocks += [
            index_chart(width - 4, "Index level"),
            side_by_side(width, ("Gradient (1st derivative)", gradient_chart),
                         ("Acceleration (2nd derivative)", accel_chart)),
        ]
    if "residuals" in sections:
        blocks.append(side_by_side(width, ("Momentum surprise", surprise_chart),
                                   ("Revisions to first prints", revision_chart)))
    if "prices" in sections:
        prices = prices_and_rents(ctx, region)
        if prices is not None:
            blocks.append(prices)
    if "recent" in sections:
        blocks.append(recent_table(pts, width))
    return Group(*blocks)


def recent_table(pts: list[dict[str, Any]], width: int, count: int = 8) -> Panel:
    t = Table(box=box.SIMPLE_HEAD, expand=True, show_edge=False, pad_edge=False, collapse_padding=True,
              header_style=f"bold {MUTED}")
    for name, justify in (("Month", "left"), ("Revised %", "right"), ("First print", "right"), ("Revision", "right"),
                          ("Gradient", "right"), ("Accel.", "right"), ("Phase", "left"), ("Surprise σ", "right")):
        t.add_column(name, justify=justify, no_wrap=True)
    if width >= 110:
        t.add_column("Warning", no_wrap=True)
    for p in pts[-count:]:
        row: list[RenderableType] = [
            month_long(p["month"]), coloured(p["growth"], 2), signed(p["first_print"], 1),
            coloured(p["revision"], 2), coloured(p["gradient"], 2), coloured(p["accel"], 2),
            phase_text(p["phase"], bold=False), coloured(p["surprise_z"], 2)]
        if width >= 110:
            note = Text("")
            if p["warning"]:
                outcome = f" · {p['warning_outcome'].lower()}" if p["warning_outcome"] else ""
                note = Text(f"{p['warning']}{outcome}",
                            style=PHASE_COLOR["Top forming" if p["warning"] == "Top" else "Bottom forming"])
            row.append(note)
        t.add_row(*row)
    return panel(t, "Recent months")


def prices_and_rents(ctx: Context, region: Region) -> RenderableType | None:
    v = next((r for r in ctx.valuation() if r["region"] == region.code), None)
    if v is None:
        return None
    width = ctx.width
    newest = max((q.as_at for q in ctx.dataset.rents), default=None)
    fresh = v["rent_src"] == "sqm" or v["rent_at"] == newest
    if v["rent"] is None:
        rent_note = "Not covered"
    elif fresh and v["rent_a"] is not None:
        rent_note = f"{signed(v['rent_a'], 1)}% in 12m"
    else:
        rent_note = rent_when(v["rent_at"], v["rent_src"])
    cards = [
        ("Median house", big(money(v["H_med"])), f"{signed(v['H_a'], 1)}% in 12m"),
        ("Median unit", big(money(v["U_med"])), f"{signed(v['U_a'], 1)}% in 12m"),
        ("Median dwelling", big(money(v["D_med"])), f"{signed(v['D_a'], 1)}% in 12m"),
        ("Weekly rent", big("—" if v["rent"] is None else f"${model.fixed(v['rent'], 0):.0f}"), rent_note),
        ("Gross yield", big(plain(v["D_y"], 1, "%")), f"{signed(v['yield_chg'], 1)} pts in 12m"),
        ("Rental vacancy", big(plain(v["vac"], 1, "%")),
         "Not covered" if v["vac"] is None else vacancy_when(v["vac_at"], v["vac_src"])),
    ]
    releases = ctx.dataset.releases
    code = region.code
    weekly = v["rent_src"] == "sqm"
    types = (("dwellings", DWELLINGS), ("units", UNITS), ("houses", HOUSES))
    height = 10

    def key() -> Text:
        return legend(("━", HOUSES, "houses"), ("━", UNITS, "units"), ("━", DWELLINGS, "dwellings"))

    def lines_chart(w: int, ttl: str, name: str, fmt: Callable[[float], str], unit: str) -> Panel:
        data = {t: dict(model.release_series(releases, code, t, name)) for t, _ in types}
        months = sorted(set().union(*[d.keys() for d in data.values()]))
        series = [Series([data[t].get(m) for m in months], style) for t, style in types]
        spec = ChartSpec(months, series, y_format=fmt, zero_line=False, unit=unit)
        return panel(_lines(time_chart(spec, w, height) + [key()]), ttl)

    def rent_chart(w: int, ttl: str) -> Panel:
        data = {t: dict(model.rent_series(ctx.dataset, code, t)) for t, _ in types}
        dates = sorted(set().union(*[d.keys() for d in data.values()]))
        if not dates:
            body = [Text("$ a week", style=MUTED), Text("Not covered by SQM Research or a rental review", style=MUTED)]
            return panel(_lines(body + [Text("") for _ in range(height - 1)]), ttl)
        series = [Series([data[t].get(d) for d in dates], style) for t, style in types]
        spec = ChartSpec(dates, series, y_format=lambda val: f"${val:g}", zero_line=False,
                         unit="$ a week, SQM Research" if weekly else "$ a week, quarterly")
        return panel(_lines(time_chart(spec, w, height) + [key()]), ttl)

    heading = Text("  Prices and rents", style="bold")
    sqm_notes = ([f"rents to week ending {day_long(v['rent_at'])}"] if weekly else []) + (
        [f"vacancy to {month_long(v['vac_at'])}"] if v["vac_src"] == "sqm" else [])
    if sqm_notes:
        heading.append("  SQM Research " + ", ".join(sqm_notes), style=MUTED)
    return Group(
        Text(""),
        heading,
        tiles(width, cards),
        side_by_side(width,
                     ("Median values", lambda w, t: lines_chart(w, t, "median", money, "$")),
                     ("Gross rental yields", lambda w, t: lines_chart(w, t, "yield", lambda val: f"{val:g}%", "%")),
                     ("Weekly asking rents" if weekly else "Median weekly rent", rent_chart)),
    )


# --------------------------------------------------------------------------- momentum map

def momentum(ctx: Context, ptype: str, selected: str | None = None) -> RenderableType:
    sig = ctx.analysis(ptype)["signals"]
    points = [MapPoint(s["region"], s["gradient"], s["accel"], s["phase"], BY_CODE[s["region"]].group == "Regional")
              for s in sig if s["gradient"] is not None and s["accel"] is not None]
    trail: list[tuple[float, float]] = []
    if selected:
        pts = [p for p in ctx.points(ptype, selected) if p["gradient"] is not None and p["accel"] is not None][-7:-1]
        trail = [(p["gradient"], p["accel"]) for p in pts]
    height = 26 if ctx.width >= 100 else 22
    body = _lines(momentum_map(points, ctx.width - 4, height, selected, trail))
    items = [("●", TEXT, "capital or combined"), ("•", TEXT, "rest of state")]
    if selected and trail:
        items.append(("∘", TEXT, f"{BY_CODE[selected].name}, previous {len(trail)} months"))
    return Group(header(ctx, "Momentum map", ptype), Text(""), panel(body), Text(" ").append_text(legend(*items)))


# --------------------------------------------------------------------------- valuation

def valuation(ctx: Context) -> RenderableType:
    rows = sorted(ctx.valuation(), key=lambda r: GROUP_ORDER[r["group"]])
    newest = max((q.as_at for q in ctx.dataset.rents), default=None)

    def stale(at: str | None, source: str | None) -> str:
        """Marks a rental review figure older than the newest review. SQM Research's figures are all current."""
        return f" ({quarter(at)[:3]})" if source == "review" and at and at != newest else ""

    t = Table(box=box.SIMPLE_HEAD, expand=True, show_edge=False, pad_edge=False, collapse_padding=True,
              header_style=f"bold {MUTED}")
    narrow = ctx.width < 135  # the full headings need about 135 columns
    t.add_column("Region", no_wrap=True)
    full = ("Yield %", "Yield Δ 12m", "Rent growth %", "Value − rent", "House − unit grad.",
            "Unit/house vs avg", "Vacancy %", "Vacancy Δ 12m")
    short = ("Yield", "Yld Δ", "Rent %", "Val−rent", "H−U grad", "U/H dev", "Vac %", "Vac Δ")
    for name in short if narrow else full:
        t.add_column(name, justify="right", no_wrap=True)
    group = None
    for r in rows:
        if group is not None and r["group"] != group:
            t.add_section()
        group = r["group"]
        gap, yc, vac_chg, spread, dev = r["gap"], r["yield_chg"], r["vac_chg"], r["hu_spread"], r["ratio_dev"]
        gap_style = (f"bold {PHASE_COLOR['Bottom forming']}" if gap is not None and gap <= -8
                     else f"bold {DOWN}" if gap is not None and gap >= 8 else MUTED if gap is None else "")
        t.add_row(
            Text(r["region"] if narrow else r["name"], style="bold" if r["group"] != "Regional" else ""),
            plain(r["D_y"], 1),
            Text(signed(yc, 1), style=f"bold {PHASE_COLOR['Bottom forming']}" if yc is not None and yc >= 0.3 else ""),
            "—" if r["rent_a"] is None else signed(r["rent_a"], 1) + stale(r["rent_a_at"], r["rent_src"]),
            Text(signed(gap, 1), style=gap_style),
            Text(signed(spread, 2), style=f"bold {DOWN}" if spread is not None and abs(spread) >= 0.5 else ""),
            Text(signed(dev, 1, "%"), style=f"bold {UNITS}" if dev is not None and abs(dev) >= 3 else ""),
            "—" if r["vac"] is None else plain(r["vac"], 1) + stale(r["vac_at"], r["vac_src"]),
            Text(signed(vac_chg, 1), style=f"bold {DOWN}" if vac_chg is not None and vac_chg >= 0.5 else ""),
        )
    return Group(header(ctx, "Valuation"), Text(""), t, *sources_note(ctx))


def sources_note(ctx: Context) -> list[RenderableType]:
    """Where the rent and vacancy columns come from, when SQM Research's figures are in."""
    ds = ctx.dataset
    weeks = [w.as_at for w in ds.weekly_rents.values() if w.as_at]
    months = [rows[-1][0] for rows in ds.vacancy.values() if rows]
    if not weeks and not months:
        return []
    parts = ([f"weekly asking rents to {day_long(max(weeks))} (capitals, combined capitals, national)"] if weeks else []) + (
        [f"vacancy rates to {month_long(max(months))} (capitals, national)"] if months else [])
    text = Text(f"From SQM Research: {' and '.join(parts)}. Other rows use rental review files, if any.", style=MUTED)
    return [Text(""), Padding(text, (0, 0, 0, 2))]


# --------------------------------------------------------------------------- data info

def data_info(ctx: Context) -> RenderableType:
    ds = ctx.dataset
    t = Table.grid(padding=(0, 2))
    t.add_column(style=MUTED, no_wrap=True)
    t.add_column()
    t.add_row("Location", ds.location)
    t.add_row("Kind", Text("Synthetic demo data", style=f"bold {DOWN}") if ds.demo
              else Text("Your data", style=f"bold {UP}"))
    t.add_row("Releases", f"{len(ds.releases)} · {month_long(ds.releases[0].as_at)} to {month_long(ds.latest)}")
    for ptype in ("dwellings", "houses", "units"):
        have = [r.as_at for r in ds.releases if any(r.get(c.code, ptype, "m") is not None for c in REGIONS)]
        t.add_row(f"  {ptype}", f"{len(have)} releases" + (f" from {month_long(have[0])}" if have else ""))
    t.add_row("Rental reviews", f"{len(ds.rents)} quarters" + (
        f" · {quarter(ds.rents[0].as_at)} to {quarter(ds.rents[-1].as_at)}" if ds.rents else ""))
    weekly = {code: w for code, w in ds.weekly_rents.items() if w.dates}
    if weekly:
        latest = max(w.as_at for w in weekly.values() if w.as_at)
        first = min(w.dates[0] for w in weekly.values())
        t.add_row("Weekly rents", f"SQM Research · {len(weekly)} regions · {day_long(first)} to week ending {day_long(latest)}")
    else:
        t.add_row("Weekly rents", "None yet: aht fetch reads them from SQM Research")
    vacancy = {code: rows for code, rows in ds.vacancy.items() if rows}
    if vacancy:
        latest = max(rows[-1][0] for rows in vacancy.values())
        first = min(rows[0][0] for rows in vacancy.values())
        t.add_row("Vacancy rates", f"SQM Research · {len(vacancy)} regions · {month_long(first)} to {month_long(latest)}")
    else:
        t.add_row("Vacancy rates", "None yet: aht fetch reads them from SQM Research")
    t.add_row("Latest source", ds.releases[-1].source or "—")
    return Group(header(ctx, "Data"), Text(""), t)
