"""Parsing release PDFs. The page text here mimics the layout pdfplumber extracts
from a Home Value Index PDF, with made-up figures (no Cotality data)."""

from __future__ import annotations

import pytest

from aht.cotality import TABLE_COLUMNS, ParseError, UnreadablePDF, is_footer_char, parse_pages

FILLER = "Commentary about the housing market. " * 80  # real releases have pages of prose


def row(label: str, values: list[str]) -> str:
    assert len(values) == len(TABLE_COLUMNS)
    return f"{label} " + " ".join(values)


def pct(base: float, step: float = 0.1) -> list[str]:
    return [f"{base + step * i:.1f}%" for i in range(len(TABLE_COLUMNS))]


def money(base: int) -> list[str]:
    return [f"${base + 1000 * i:,}" for i in range(len(TABLE_COLUMNS))]


def table_page(headings: bool = True, glue: bool = False) -> str:
    lines = ["Cotality Home Value Index tables", "Capitals Rest of state regions Aggregate indices",
             "Region Sydney Melbourne Brisbane Adelaide Perth Hobart Darwin Canberra Regional NSW Regional Vic "
             "Regional Qld Regional SA Regional WA Regional Tas Regional NT Combined capitals Combined regional National",
             "Annual growth across the capitals slowed again this month."]  # prose that starts like a row
    for k, section in enumerate(("Dwellings", "Houses", "Units")):
        if headings:
            lines.append(section)
        month = pct(-1.0 + k)
        month[14] = "na"  # rest of NT is often not published
        medians = money(500_000 + 100_000 * k)
        median_line = row("Median value", medians)
        if glue:
            median_line = median_line.replace(" $", "$")
            median_line = "Median value " + median_line[len("Median value"):].lstrip()
        lines += [
            row("Month", month),
            row("Quarter", pct(-2.0 + k)),
            row("YTD", pct(1.0)),
            row("Annual", pct(5.0 + k)),
            "Total return " + " ".join(["4.0%"] * 14 + ["n a"] + ["4.0%"] * 3),
            row("Gross yield", pct(3.0 + k / 10)),
            median_line,
        ]
    lines.append("4 © 2026 RP Data Pty Ltd t/as Cotality. Proprietary")
    return "\n".join(lines)


PEAK_PAGE = "\n".join([
    "Change in dwelling values over key time periods",
    "11% Geography From Peak Past 5 Past 10",
    "peak date years years",
    "7% Sydney -5.3% Jan-26 9.5% 49.9%",
    "Melbourne -2.7% Mar 22 17.5% 2.9%",
    "Sydney , -4.0% Brisbane -0.7% May -26 71.2% 116.6%",
    "Adelaide <at peak> 77.2% 3.7%",
    "Perth <at peak> 77.2% 3.7%",  # contradicted by Perth's negative month below
    "Regional NT -4.1% Apr-16 0.8% 0.3%",
    "Combined Regional Tas 0.0% Nov-26 34.8% 120.5%",
    "Hobart 0.1% 2.0% 3.0%",  # the rolling three-month table: no peak date
])


def pages(as_at: str = "Index results as at 30 November 2026", **table) -> list[str]:
    first = f"Home Value Index\n{as_at} Change in dwelling values\n{FILLER}"
    return [first, PEAK_PAGE + "\n" + FILLER, table_page(**table)]


def test_reads_every_table_row() -> None:
    rel = parse_pages(pages())
    assert rel["asAt"] == "2026-11"
    syd, aus = rel["regions"]["SYD"], rel["regions"]["AUS"]
    assert syd["dwellings"]["m"] == -1.0
    assert syd["dwellings"]["q"] == -2.0
    assert syd["dwellings"]["a"] == 5.0
    assert syd["dwellings"]["yield"] == 3.0
    assert syd["dwellings"]["median"] == 500_000
    assert syd["houses"]["m"] == 0.0 and syd["units"]["m"] == 1.0
    assert aus["units"]["median"] == 700_000 + 17_000
    assert set(rel["regions"]) == set(TABLE_COLUMNS) - {"RNT"}


def test_reads_peaks_in_every_layout() -> None:
    regions = parse_pages(pages())["regions"]
    assert regions["SYD"]["dwellings"]["from_peak"] == -5.3
    assert regions["SYD"]["dwellings"]["peak"] == "2026-01"
    assert regions["MEL"]["dwellings"]["peak"] == "2022-03"
    assert regions["BNE"]["dwellings"]["peak"] == "2026-05"
    assert regions["RTAS"]["dwellings"]["from_peak"] == 0.0
    assert regions["RTAS"]["dwellings"]["peak"] == "2026-11"
    assert "peak" not in regions["HOB"]["dwellings"]


def test_at_peak_needs_a_month_that_did_not_fall() -> None:
    regions = parse_pages(pages())["regions"]
    # Adelaide's month is -0.7% in the made-up table, so "<at peak>" cannot be right for it.
    assert regions["ADL"]["dwellings"]["m"] < 0
    assert "peak" not in regions["ADL"]["dwellings"]
    assert "peak" not in regions["PER"]["dwellings"]


def test_tables_without_section_headings_and_with_glued_values() -> None:
    rel = parse_pages(pages(headings=False, glue=True))
    assert rel["regions"]["SYD"]["units"]["median"] == 700_000
    assert rel["regions"]["MEL"]["houses"]["median"] == 601_000


def test_as_at_without_a_year_uses_the_publication_date() -> None:
    assert parse_pages(pages("Index results as at 30th September"), "2025-10-01")["asAt"] == "2025-09"
    assert parse_pages(pages("Index results as at 31st December"), "2026-01-02")["asAt"] == "2025-12"


def test_a_pdf_without_text_is_unreadable() -> None:
    with pytest.raises(UnreadablePDF):
        parse_pages(["© 2025 RP Data Pty Ltd t/as Cotality. Proprietary"] * 10)


def test_a_short_row_is_an_error() -> None:
    broken = pages()
    broken[2] = broken[2].replace("Quarter -2.0% ", "Quarter ", 1)
    with pytest.raises(ParseError, match="Quarter row has 17 values"):
        parse_pages(broken)


def test_missing_tables_is_an_error() -> None:
    with pytest.raises(ParseError, match="tables"):
        parse_pages(pages()[:2])


def test_the_footer_font_is_dropped() -> None:
    assert is_footer_char({"object_type": "char", "fontname": "TGWJIR+IBMPlexMono-Regular"})
    assert not is_footer_char({"object_type": "char", "fontname": "BKZFQB+TWKEverett-Regular"})
    assert not is_footer_char({"object_type": "rect"})
