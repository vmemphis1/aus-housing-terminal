"""Read the figures out of a Cotality Home Value Index PDF.

Each monthly release is a ten-page PDF. Two parts of it hold what the model
needs:

* **The index tables** (usually page 4): one row per measure (Month, Quarter,
  YTD, Annual, Total return, Gross yield, Median value) for dwellings, houses
  and units, with one column for each of 18 regions in a fixed order.
* **"Change in dwelling values over key time periods"** (usually page 2): the
  change from the most recent peak and the month of that peak for each region.

The as-at month comes from the "Index results as at 30 November 2026" line.

Parsing works on the text layer that pdfplumber extracts. Some older releases
were exported with every page as an image and have no text layer; those raise
:class:`UnreadablePDF` so the caller can flag the month for manual entry.
"""

from __future__ import annotations

import io
import re
from typing import Any

from .data import validate_release

# Column order of the index tables. RNT (rest of NT) is published but not modelled.
TABLE_COLUMNS = ("SYD", "MEL", "BNE", "ADL", "PER", "HOB", "DRW", "CBR",
                 "RNSW", "RVIC", "RQLD", "RSA", "RWA", "RTAS", "RNT", "CAP", "REG", "AUS")
ROW_FIELDS = {"Month": "m", "Quarter": "q", "Annual": "a", "Gross yield": "yield", "Median value": "median"}
ROW_LABELS = ("Month", "Quarter", "YTD", "Annual", "Total return", "Gross yield", "Median value")
SECTIONS = ("Dwellings", "Houses", "Units")

# Names used in the "from peak" table. Combined capitals and regionals wrap over
# several lines there and cannot be read reliably, so they are left out.
PEAK_NAMES = {
    "Sydney": "SYD", "Melbourne": "MEL", "Brisbane": "BNE", "Adelaide": "ADL", "Perth": "PER",
    "Hobart": "HOB", "Darwin": "DRW", "Canberra": "CBR", "Regional NSW": "RNSW", "Regional Vic": "RVIC",
    "Regional Qld": "RQLD", "Regional SA": "RSA", "Regional WA": "RWA", "Regional Tas": "RTAS",
    "National": "AUS",
}

MONTHS = {name: i for i, name in enumerate(
    ("january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"), start=1)}

_AS_AT = re.compile(r"Index results as at\s*(\d{1,2})\s*(?:st|nd|rd|th)?\s+([A-Za-z]+)\s*(\d{4})?")
_PEAK = re.compile(
    r"(?<![A-Za-z])(" + "|".join(sorted(map(re.escape, PEAK_NAMES), key=len, reverse=True)) + r")\s+"
    r"(?:(?P<at><at peak>)|(?P<pct>[-−]?\d+(?:\.\d+)?)%\s+(?P<mon>[A-Z][a-z]{2})\s*-?\s*(?P<yy>\d{2}))(?=\s|$)"
)
_SHORT_MONTHS = {m[:3]: i for m, i in MONTHS.items()}
_VALUE = re.compile(r"^(?:[-−]?\$?[\d,]+(?:\.\d+)?%?|na|n/a|[-–—])$", re.I)


class ParseError(Exception):
    """The PDF does not look like a Home Value Index release."""


class UnreadablePDF(ParseError):
    """The PDF has no text layer (every page is an image)."""


def is_footer_char(obj: dict[str, Any]) -> bool:
    """The "Media enquiries" footer is set in IBM Plex Mono. In some releases it sits on
    the same line as the last table row, so its letters interleave with the figures."""
    return obj.get("object_type") == "char" and "Mono" in str(obj.get("fontname", ""))


def pdf_pages(data: bytes) -> list[str]:
    """Text of each page, in reading order, without the footer."""
    import pdfplumber  # imported here so the terminal starts without loading it

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return [page.filter(lambda obj: not is_footer_char(obj)).extract_text() or "" for page in pdf.pages]


def parse_pdf(data: bytes, published: str | None = None) -> dict[str, Any]:
    """Parse a release PDF into the JSON structure in docs/data-format.md."""
    return parse_pages(pdf_pages(data), published)


def parse_pages(pages: list[str], published: str | None = None) -> dict[str, Any]:
    """Parse the extracted page text. ``published`` (YYYY-MM-DD) helps when the as-at line has no year."""
    text = "\n".join(pages)
    if len(re.sub(r"\s+", "", text)) < 2000:
        raise UnreadablePDF("the PDF has no text layer (its pages are images)")
    as_at = _as_at(text, published)
    regions: dict[str, dict[str, dict[str, Any]]] = {}
    table_page = next((p for p in pages if len(re.findall(r"^\s*Median value\s+\$", p, re.M)) >= 2), None)
    if table_page is None:
        raise ParseError("could not find the Home Value Index tables")
    _read_tables(table_page, regions)
    _read_peaks(pages, as_at, regions)
    release = {"asAt": as_at, "source": f"Cotality Home Value Index, results as at {_month_name(as_at)}",
               "regions": regions}
    problems = validate_release(release, as_at)
    if problems:
        raise ParseError("parsed figures failed validation: " + "; ".join(problems[:3]))
    return release


def _month_name(as_at: str) -> str:
    name = next(k for k, v in MONTHS.items() if v == int(as_at[5:]))
    return f"{name.title()} {as_at[:4]}"


def _as_at(text: str, published: str | None) -> str:
    match = _AS_AT.search(text)
    if not match:
        raise ParseError("could not find the 'Index results as at' date")
    month = MONTHS.get(match.group(2).lower())
    if month is None:
        raise ParseError(f"unexpected month name '{match.group(2)}'")
    if match.group(3):
        year = int(match.group(3))
    else:
        year = _infer_year(month, text, published)
    return f"{year}-{month:02d}"


def _infer_year(month: int, text: str, published: str | None) -> int:
    """The as-at month is the latest such month before the release was published."""
    if published and re.match(r"^\d{4}-\d{2}", published):
        pub_year, pub_month = int(published[:4]), int(published[5:7])
        return pub_year if month < pub_month else pub_year - 1
    copyright_year = re.search(r"©\s*(\d{4})", text)
    if copyright_year:
        return int(copyright_year.group(1))
    raise ParseError("the 'as at' date has no year and the publication date is unknown")


def _tokens(line: str) -> list[str]:
    line = re.sub(r"\bn\s+a\b", "na", line, flags=re.I).replace("−", "-")
    # Some releases lose the space between values: "$791,000$505,082" or "1.2%-0.4%".
    line = re.sub(r"(?<=\S)(?=\$)", " ", line)
    line = re.sub(r"%(?=\S)", "% ", line)
    return line.split()


def _value(token: str, label: str) -> float | None:
    if token.lower() in ("na", "n/a", "-", "–", "—"):
        return None
    cleaned = token.replace("$", "").replace(",", "").rstrip("%")
    try:
        number = float(cleaned)
    except ValueError as exc:
        raise ParseError(f"unexpected value '{token}' in the {label} row") from exc
    return int(number) if label == "Median value" else number


def _read_tables(page: str, regions: dict[str, dict[str, dict[str, Any]]]) -> None:
    section_index = -1
    seen_in_section: set[str] = set()
    rows_read = 0
    for raw in page.splitlines():
        line = raw.strip()
        if line in SECTIONS:
            section_index = SECTIONS.index(line)
            seen_in_section = set()
            continue
        label = next((lab for lab in ROW_LABELS if line.startswith(lab + " ")), None)
        if label is None:
            continue
        values = _tokens(line[len(label):])
        if not all(_VALUE.match(v) for v in values):
            continue  # commentary that happens to start with "Annual" or "Month"
        if label == "Month" and (section_index < 0 or "Month" in seen_in_section):
            # No section heading was extracted: sections follow each other in order.
            section_index += 1
            seen_in_section = set()
        if not 0 <= section_index < len(SECTIONS):
            raise ParseError("found more table sections than dwellings, houses and units")
        seen_in_section.add(label)
        if len(values) != len(TABLE_COLUMNS):
            raise ParseError(f"the {SECTIONS[section_index]} {label} row has {len(values)} values, "
                             f"expected {len(TABLE_COLUMNS)}")
        if label not in ROW_FIELDS:
            continue
        ptype = SECTIONS[section_index].lower()
        for code, token in zip(TABLE_COLUMNS, values, strict=True):
            if code == "RNT":
                continue
            value = _value(token, label)
            if value is not None:
                regions.setdefault(code, {}).setdefault(ptype, {})[ROW_FIELDS[label]] = value
        rows_read += 1
    if rows_read < len(SECTIONS) * len(ROW_FIELDS):
        raise ParseError(f"read {rows_read} table rows, expected {len(SECTIONS) * len(ROW_FIELDS)}")


def _read_peaks(pages: list[str], as_at: str, regions: dict[str, dict[str, dict[str, Any]]]) -> None:
    page = next((p for p in pages if re.search(r"From\s+Peak|peak\s+date", p, re.I)), None)
    if page is None:
        return
    found: dict[str, tuple[float, str]] = {}
    for line in page.splitlines():
        for m in _PEAK.finditer(line):
            code = PEAK_NAMES[m.group(1)]
            if code in found:
                continue
            if m.group("at"):
                found[code] = (0.0, as_at)
                continue
            month = _SHORT_MONTHS.get(m.group("mon").lower())
            if month is None:
                continue
            peak = f"{2000 + int(m.group('yy'))}-{month:02d}"
            if peak > as_at:
                continue
            found[code] = (float(m.group("pct").replace("−", "-")), peak)
    for code, (pct, peak) in found.items():
        dwellings = regions.setdefault(code, {}).setdefault("dwellings", {})
        month = dwellings.get("m")
        # In some layouts a name and its figures land on different lines. Drop any
        # pairing the month's own change contradicts rather than misattribute it.
        if pct > 0 or (peak == as_at and (pct != 0 or (month is not None and month < 0))):
            continue
        dwellings["from_peak"] = pct
        dwellings["peak"] = peak
