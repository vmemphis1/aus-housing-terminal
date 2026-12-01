"""Text-mode charts: braille time-series charts, sparklines and the momentum map.

Braille characters pack a 2 x 4 grid of dots into one terminal cell, so a chart
40 cells wide and 10 tall has an 80 x 40 dot canvas.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from rich.text import Text

from .theme import FAINT, MUTED, PHASE_COLOR, REFERENCE, month_short

_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
_SPARKS = "▁▂▃▄▅▆▇█"


class Canvas:
    """A braille dot canvas with one style per cell and optional text overlays."""

    def __init__(self, cols: int, rows: int) -> None:
        self.cols, self.rows = max(1, cols), max(1, rows)
        self.width, self.height = self.cols * 2, self.rows * 4
        self._bits = [[0] * self.cols for _ in range(self.rows)]
        self._style: list[list[str | None]] = [[None] * self.cols for _ in range(self.rows)]
        self._overlay: dict[tuple[int, int], tuple[str, str]] = {}

    def dot(self, x: int, y: int, style: str | None) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            r, c = y // 4, x // 2
            self._bits[r][c] |= _DOTS[y % 4][x % 2]
            if style:
                self._style[r][c] = style

    def line(self, x0: int, y0: int, x1: int, y1: int, style: str | None) -> None:
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.dot(x0, y0, style)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def dotted(self, y: int, style: str, step: int = 2) -> None:
        for x in range(0, self.width, step):
            self.dot(x, y, style)

    def put(self, col: int, row: int, text: str, style: str) -> None:
        for k, ch in enumerate(text):
            if 0 <= col + k < self.cols and 0 <= row < self.rows:
                self._overlay[(row, col + k)] = (ch, style)

    def render_row(self, r: int) -> Text:
        out = Text()
        for c in range(self.cols):
            if (r, c) in self._overlay:
                ch, style = self._overlay[(r, c)]
                out.append(ch, style=style)
            elif self._bits[r][c]:
                out.append(chr(0x2800 + self._bits[r][c]), style=self._style[r][c] or "")
            else:
                out.append(" ")
        return out


@dataclass
class Series:
    values: Sequence[float | None]
    style: str | Sequence[str | None] = "white"
    kind: str = "line"  # line | bars | ticks
    label: str = ""

    def style_at(self, i: int) -> str | None:
        return self.style if isinstance(self.style, str) else self.style[i]


@dataclass
class Marker:
    index: int
    value: float
    char: str
    style: str
    row_offset: int = 0


@dataclass
class Guide:
    value: float
    style: str = REFERENCE
    step: int = 3


@dataclass
class ChartSpec:
    months: Sequence[str]
    series: list[Series]
    y_format: Callable[[float], str] = lambda v: f"{v:g}"
    include: Sequence[float] = ()
    guides: list[Guide] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    zero_line: bool = True
    unit: str = ""
    ticks: Sequence[float] = ()


def nice_ticks(lo: float, hi: float, rows: int) -> list[float]:
    """Round values inside [lo, hi] to label: three or more where they fit, never more than one every second row."""
    span = hi - lo
    if span <= 0:
        return [lo]
    most = max(2, (rows + 1) // 2)
    best: list[float] = []
    top = math.floor(math.log10(span))
    for k in range(top + 1, top - 4, -1):
        for m in (5, 2.5, 2, 1):
            step = m * 10.0 ** k
            first, last = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
            ticks = [round(i * step, 10) for i in range(first, last + 1)]
            if len(ticks) > most:
                return best or ticks[:most]
            best = ticks
            if len(ticks) >= 3:
                return ticks
    return best


def nice_bound(value: float) -> float:
    """The smallest round number at or above value (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8 x 10^k)."""
    if value <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(value))
    return next(m * mag for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) if m * mag >= value - 1e-12)


def _signed_g(value: float, suffix: str = "") -> str:
    return "0" if value == 0 else f"{value:+g}{suffix}".replace("-", "\u2212")


def time_chart(spec: ChartSpec, width: int, height: int) -> list[Text]:
    """Render a chart of monthly values: `height` lines of `width` cells.

    The first line is the y-axis title when `spec.unit` is set; the last line is the month axis.
    """
    months = list(spec.months)
    n = len(months)
    values = [v for s in spec.series for v in s.values if v is not None and math.isfinite(v)]
    values += list(spec.include)
    head = [Text(spec.unit, style=MUTED)] if spec.unit else []
    if not values or n == 0:
        return head + [Text("no data", style=MUTED)] + [Text("")] * (height - 1 - len(head))
    lo, hi = min(values), max(values)
    if spec.zero_line and lo > 0 and lo < (hi - lo) * 0.25:
        lo = 0.0
    pad = (hi - lo) * 0.08 or max(abs(hi) * 0.05, 0.5)
    lo, hi = lo - pad, hi + pad
    rows = max(3, height - 1 - len(head))
    ticks = [t for t in spec.ticks if lo <= t <= hi] or nice_ticks(lo, hi, rows)
    labels = [spec.y_format(t) for t in ticks]
    gutter = max(len(s) for s in labels) + 1
    cols = max(8, width - gutter)
    canvas = Canvas(cols, rows)

    def px(i: int) -> int:
        return (canvas.width - 1) // 2 if n == 1 else round(i * (canvas.width - 1) / (n - 1))

    def py(v: float) -> int:
        return round((hi - v) / (hi - lo) * (canvas.height - 1))

    for t in ticks:
        canvas.dotted(py(t), FAINT, 4)
    if spec.zero_line and lo < 0 < hi:
        canvas.dotted(py(0), REFERENCE, 2)
    for g in spec.guides:
        canvas.dotted(py(g.value), g.style, g.step)

    spacing = (canvas.width - 1) / max(1, n - 1)
    bar_w = max(1, int(spacing * 0.6))
    for s in spec.series:
        pts = [(i, v) for i, v in enumerate(s.values) if v is not None and math.isfinite(v)]
        if s.kind == "line":
            for (i0, v0), (i1, v1) in zip(pts, pts[1:], strict=False):
                canvas.line(px(i0), py(v0), px(i1), py(v1), s.style_at(i1))
            if len(pts) == 1:
                canvas.dot(px(pts[0][0]), py(pts[0][1]), s.style_at(pts[0][0]))
        elif s.kind == "bars":
            base = py(0) if lo < 0 < hi else py(lo)
            for i, v in pts:
                for dx in range(bar_w):
                    x = px(i) - bar_w // 2 + dx
                    canvas.line(x, base, x, py(v), s.style_at(i))
        elif s.kind == "ticks":
            for i, v in pts:
                canvas.line(px(i) - 1, py(v), px(i) + 1, py(v), s.style_at(i))
    for m in spec.markers:
        canvas.put(px(m.index) // 2, py(m.value) // 4 + m.row_offset, m.char, m.style)

    tick_rows = {}
    for t, lab in zip(ticks, labels, strict=True):
        tick_rows.setdefault(py(t) // 4, lab)
    lines = list(head)
    for r in range(rows):
        line = Text(tick_rows.get(r, "").rjust(gutter - 1) + " ", style=MUTED)
        line.append_text(canvas.render_row(r))
        lines.append(line)
    lines.append(_x_axis(months, gutter, cols, px))
    return lines


def _x_axis(months: list[str], gutter: int, cols: int, px: Callable[[int], int]) -> Text:
    cells = [" "] * cols
    every = max(1, math.ceil(len(months) / max(1, cols // 9)))
    for i in range(len(months) - 1, -1, -every):
        lab = month_short(months[i])
        start = min(max(0, px(i) // 2 - len(lab) // 2), cols - len(lab))
        if all(c == " " for c in cells[max(0, start - 1): start + len(lab) + 1]):
            cells[start: start + len(lab)] = list(lab)
    return Text(" " * gutter + "".join(cells), style=MUTED)


def sparkline(values: Sequence[float], style: str = "") -> Text:
    vals = [v for v in values if v is not None]
    if not vals:
        return Text("")
    lo, hi = min(vals), max(vals)
    out = Text()
    for v in vals:
        k = 3 if hi == lo else round((v - lo) / (hi - lo) * (len(_SPARKS) - 1))
        out.append(_SPARKS[k], style=style)
    return out


@dataclass
class MapPoint:
    code: str
    x: float
    y: float
    phase: str
    minor: bool = False


def momentum_map(points: list[MapPoint], width: int, height: int, selected: str | None = None,
                 trail: Sequence[tuple[float, float]] = ()) -> list[Text]:
    """Scatter of gradient (x) against acceleration (y) with one labelled dot per region.

    Returns `height` lines: the y-axis title, the plot, the x-axis values and the x-axis title.
    `trail` is the selected region's earlier positions, oldest first.
    """
    xr = nice_bound(max([abs(p.x) for p in points] + [abs(x) for x, _ in trail] + [0.1]) * 1.1)
    yr = nice_bound(max([abs(p.y) for p in points] + [abs(y) for _, y in trail] + [0.05]) * 1.12)
    top, bottom = _signed_g(yr), _signed_g(-yr)
    gutter = max(len(top), len(bottom)) + 1
    cols, rows = max(20, width - gutter), max(8, height - 3)

    def col(x: float) -> int:
        return min(cols - 1, max(0, round((x + xr) / (2 * xr) * (cols - 1))))

    def row(y: float) -> int:
        return min(rows - 1, max(0, round((yr - y) / (2 * yr) * (rows - 1))))

    chars = [[" "] * cols for _ in range(rows)]
    styles: list[list[str]] = [[""] * cols for _ in range(rows)]
    taken = [[False] * cols for _ in range(rows)]

    def put(r: int, c: int, text: str, style: str, claim: bool = True) -> None:
        for k, ch in enumerate(text):
            if 0 <= r < rows and 0 <= c + k < cols:
                chars[r][c + k], styles[r][c + k] = ch, style
                if claim:
                    taken[r][c + k] = True

    def free(r: int, c: int, length: int) -> bool:
        return 0 <= r < rows and c >= 0 and c + length <= cols and not any(taken[r][c: c + length])

    r0, c0 = row(0), col(0)
    for c in range(cols):
        put(r0, c, "\u2500", FAINT, claim=False)
    for r in range(rows):
        put(r, c0, "\u253c" if r == r0 else "\u2502", FAINT, claim=False)
    corners = (("BOTTOM FORMING", 0, False), ("RISING", 0, True), ("FALLING", rows - 1, False),
               ("TOP FORMING", rows - 1, True))
    for text, r, right in corners:
        put(r, cols - len(text) - 1 if right else 1, text, "bold " + PHASE_COLOR[text.capitalize()])

    current = next((p for p in points if p.code == selected), None)
    if current is not None and trail:
        colour = PHASE_COLOR.get(current.phase, MUTED)
        path = [(row(y), col(x)) for x, y in trail] + [(row(current.y), col(current.x))]
        for (ra, ca), (rb, cb) in zip(path, path[1:], strict=False):
            steps = max(abs(rb - ra), abs(cb - ca))
            for k in range(1, steps):
                r, c = round(ra + (rb - ra) * k / steps), round(ca + (cb - ca) * k / steps)
                if not taken[r][c]:
                    put(r, c, "\u00b7", REFERENCE, claim=False)
        for r, c in path[:-1]:
            if not taken[r][c]:
                put(r, c, "\u2218", colour)

    ordered = sorted(points, key=lambda p: (p.code != selected, p.minor))
    placed: list[tuple[MapPoint, int, int]] = []
    for p in ordered:
        r, c = row(p.y), col(p.x)
        glyph = "\u25c9" if p.code == selected else ("\u2022" if p.minor else "\u25cf")
        style = ("bold " if p.code == selected else "") + PHASE_COLOR.get(p.phase, MUTED)
        put(r, c, glyph, style)
        placed.append((p, r, c))
    for p, r, c in placed:
        label = p.code
        style = "bold" if p.code == selected else (MUTED if p.minor else "")
        for rr, cc in ((r, c + 2), (r, c - len(label) - 1), (r - 1, c - len(label) // 2), (r + 1, c - len(label) // 2)):
            if free(rr, cc, len(label)):
                put(rr, cc, label, style)
                break

    gut = {0: top, r0: "0", rows - 1: bottom}
    lines = [Text("Acceleration, pts a month", style=MUTED)]
    for r in range(rows):
        line = Text(gut.get(r, "").rjust(gutter - 1) + " ", style=MUTED)
        for c in range(cols):
            line.append(chars[r][c], style=styles[r][c])
        lines.append(line)
    left, right = _signed_g(-xr, "%"), _signed_g(xr, "%")
    axis = [" "] * cols
    axis[: len(left)] = list(left)
    axis[c0: c0 + 1] = ["0"]
    axis[cols - len(right):] = list(right)
    lines.append(Text(" " * gutter + "".join(axis), style=MUTED))
    lines.append(Text(" " * gutter + "Gradient, % a month \u2192".rjust(cols), style=MUTED))
    return lines
