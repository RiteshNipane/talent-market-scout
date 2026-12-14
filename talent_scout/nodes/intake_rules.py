"""Cheap intake rules for clear role-and-city requests."""

import re

from ..schemas import ParsedRequest

GENERIC = {"engineer", "manager", "developer", "analyst", "scientist"}
INDIA_CITIES = {
    "bangalore",
    "bengaluru",
    "hyderabad",
    "pune",
    "mumbai",
    "chennai",
    "delhi",
    "new delhi",
    "ncr",
    "delhi ncr",
    "gurgaon",
    "gurugram",
    "noida",
    "kolkata",
    "ahmedabad",
}


def fast_parse_request(raw: str, answers: list[dict] | None = None) -> ParsedRequest | None:
    """Parse a specific India-city request only when the literal input is unambiguous."""
    if answers or len(raw) > 200:
        return None
    match = re.fullmatch(
        r"(?P<role>[^,]+?)(?:\s+in\s+|,\s*)(?P<location>[^,]+?)(?:\s*,\s*India)?",
        raw.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None
    role = match.group("role").strip()
    location = match.group("location").strip()
    if role.casefold() in GENERIC or location.casefold() not in INDIA_CITIES:
        return None
    return ParsedRequest(role=role, location=location, country="in", location_scope="city")
