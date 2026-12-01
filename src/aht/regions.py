"""Regions covered by the Cotality Home Value Index monthly release."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Region:
    code: str
    name: str
    group: str  # "Capital", "Aggregate" or "Regional"


REGIONS: tuple[Region, ...] = (
    Region("SYD", "Sydney", "Capital"),
    Region("MEL", "Melbourne", "Capital"),
    Region("BNE", "Brisbane", "Capital"),
    Region("ADL", "Adelaide", "Capital"),
    Region("PER", "Perth", "Capital"),
    Region("HOB", "Hobart", "Capital"),
    Region("DRW", "Darwin", "Capital"),
    Region("CBR", "Canberra", "Capital"),
    Region("RNSW", "Regional NSW", "Regional"),
    Region("RVIC", "Regional Vic", "Regional"),
    Region("RQLD", "Regional Qld", "Regional"),
    Region("RSA", "Regional SA", "Regional"),
    Region("RWA", "Regional WA", "Regional"),
    Region("RTAS", "Regional Tas", "Regional"),
    Region("CAP", "Combined capitals", "Aggregate"),
    Region("REG", "Combined regionals", "Aggregate"),
    Region("AUS", "National", "Aggregate"),
)

BY_CODE: dict[str, Region] = {r.code: r for r in REGIONS}
CODES: tuple[str, ...] = tuple(r.code for r in REGIONS)
CAPITALS: tuple[str, ...] = tuple(r.code for r in REGIONS if r.group == "Capital")

PROPERTY_TYPES: tuple[str, ...] = ("dwellings", "houses", "units")

_ALIASES = {
    "sydney": "SYD", "melbourne": "MEL", "brisbane": "BNE", "adelaide": "ADL",
    "perth": "PER", "hobart": "HOB", "darwin": "DRW", "canberra": "CBR",
    "national": "AUS", "australia": "AUS", "capitals": "CAP", "combined capitals": "CAP",
    "regionals": "REG", "combined regionals": "REG", "combined regional": "REG",
    "regional nsw": "RNSW", "regional vic": "RVIC", "regional qld": "RQLD",
    "regional sa": "RSA", "regional wa": "RWA", "regional tas": "RTAS",
}


def resolve_region(text: str) -> Region:
    """Accept a code (``syd``) or a name (``Sydney``, ``regional nsw``)."""
    key = " ".join(text.strip().split())
    code = key.upper() if key.upper() in BY_CODE else _ALIASES.get(key.lower())
    if code is None:
        known = ", ".join(CODES)
        raise ValueError(f"Unknown region '{text}'. Use a code ({known}) or a name such as 'Sydney'.")
    return BY_CODE[code]


def resolve_type(text: str) -> str:
    key = text.strip().lower()
    aliases = {"dwelling": "dwellings", "all": "dwellings", "house": "houses", "unit": "units",
               "apartments": "units", "apartment": "units"}
    key = aliases.get(key, key)
    if key not in PROPERTY_TYPES:
        raise ValueError(f"Unknown property type '{text}'. Use dwellings, houses or units.")
    return key
