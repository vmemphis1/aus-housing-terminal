"""Colours and number formatting shared by every view."""

from __future__ import annotations

from rich.terminal_theme import TerminalTheme
from rich.text import Text

ACCENT = "#ffb000"
TEXT = "#e6edf3"
MUTED = "#8b949e"
FAINT = "#30363d"
REFERENCE = "#6e7681"
UP = "#3fb950"
DOWN = "#f85149"
HOUSES = "#58a6ff"
UNITS = "#d29922"
DWELLINGS = "#e6edf3"
CRITICAL = "#ff7b72"

PHASE_COLOR = {
    "Rising": "#3fb950",
    "Top forming": "#d29922",
    "Falling": "#f85149",
    "Bottom forming": "#58a6ff",
    "n/a": MUTED,
}

MINUS = "−"

# A dark theme for SVG screenshots (`--svg`), close to GitHub's dark palette.
SVG_THEME = TerminalTheme(
    (13, 17, 23),
    (230, 237, 243),
    [(72, 79, 88), (255, 123, 114), (63, 185, 80), (210, 153, 34),
     (88, 166, 255), (188, 140, 255), (57, 197, 207), (177, 186, 196)],
    [(110, 118, 129), (255, 161, 152), (86, 211, 100), (227, 179, 65),
     (121, 192, 255), (210, 168, 255), (86, 212, 221), (240, 246, 252)],
)


def signed(value: float | None, places: int = 2, suffix: str = "") -> str:
    if value is None:
        return "—"
    sign = "+" if value > 0 else MINUS if value < 0 else ""
    return f"{sign}{abs(value):.{places}f}{suffix}"


def plain(value: float | None, places: int = 1, suffix: str = "") -> str:
    return "—" if value is None else f"{value:.{places}f}{suffix}"


def coloured(value: float | None, places: int = 2, suffix: str = "", *, invert: bool = False,
             bold: bool = False) -> Text:
    """A signed number coloured by direction (green up, red down; `invert` swaps)."""
    text = signed(value, places, suffix)
    if value is None or value == 0:
        return Text(text, style=MUTED if value is None else "")
    good = (value > 0) != invert
    return Text(text, style=("bold " if bold else "") + (UP if good else DOWN))


def money(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000:
        return f"${value / 1_000_000:.2f}M"
    return f"${round(value / 1000):,}k"


def phase_text(phase: str, bold: bool = True) -> Text:
    colour = PHASE_COLOR.get(phase, MUTED)
    out = Text("● ", style=colour)
    out.append(phase, style=("bold " if bold else "") + colour)
    return out


MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def month_long(label: str | None) -> str:
    if not label:
        return "—"
    return f"{MONTH_NAMES[int(label[5:7]) - 1]} {label[:4]}"


def month_short(label: str) -> str:
    return f"{MONTH_NAMES[int(label[5:7]) - 1]} {label[2:4]}"


def quarter(label: str | None) -> str:
    if not label:
        return "—"
    return f"{('Mar', 'Jun', 'Sep', 'Dec')[(int(label[5:7]) - 1) // 3]} qtr {label[:4]}"


def day_long(label: str | None) -> str:
    """'2026-12-04' as '4 Dec 2026'."""
    if not label:
        return "—"
    return f"{int(label[8:10])} {MONTH_NAMES[int(label[5:7]) - 1]} {label[:4]}"


def rent_when(label: str | None, source: str | None) -> str:
    """When a rent figure is from: a week for SQM Research's weekly rents, else a rental review's quarter."""
    return f"Wk to {day_long(label)}" if source == "sqm" else quarter(label)


def vacancy_when(label: str | None, source: str | None) -> str:
    """When a vacancy rate is from: a month for SQM Research's monthly rates, else a rental review's quarter."""
    return month_long(label) if source == "sqm" else quarter(label)
