"""Parse only numeric salaries explicitly present in a source listing."""

import re
from dataclasses import dataclass

AMOUNT = re.compile(
    r"(?<!\w)(?P<number>\d[\d,]*(?:\.\d+)?)\s*(?P<scale>k|lpa|lakhs?|lacs?|crores?|cr)?(?!\w)",
    re.IGNORECASE,
)
SCALES = {
    "k": 1_000,
    "lpa": 100_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "cr": 10_000_000,
}
CURRENCIES = (
    "INR",
    "USD",
    "GBP",
    "EUR",
    "CAD",
    "AUD",
    "NZD",
    "SGD",
    "ZAR",
    "BRL",
    "MXN",
    "PLN",
    "CHF",
    "UAH",
)


@dataclass(frozen=True)
class ListedSalary:
    """Numeric salary bounds and source-stated units, if the text has them."""

    minimum: float | None = None
    maximum: float | None = None
    currency: str | None = None
    period: str | None = None


def parse_salary(text: object, default_currency: str) -> ListedSalary:
    """Keep competitive/negotiable text out of pay statistics and normalize common suffixes."""
    value = " ".join(str(text or "").split())
    if not value or re.search(r"\b(competitive|negotiable|undisclosed|not listed)\b", value, re.I):
        return ListedSalary()

    matches = list(AMOUNT.finditer(value))[:2]
    if not matches:
        return ListedSalary()
    # A trailing unit such as "8-12 LPA" applies to both bounds.
    shared_scale = next(
        (match.group("scale") for match in reversed(matches) if match.group("scale")), None
    )
    amounts = []
    for match in matches:
        raw = float(match.group("number").replace(",", ""))
        scale = (match.group("scale") or shared_scale or "").casefold()
        multiplier = SCALES.get(scale, 1)
        amounts.append(raw * multiplier)

    currency = listed_currency(value, default_currency)
    period = listed_period(value)
    low, high = (amounts[0], amounts[-1])
    if low > high:
        low, high = high, low
    return ListedSalary(low, high, currency, period)


def listed_currency(text: str, default_currency: str) -> str:
    """Prefer an explicit code or symbol; otherwise use the request market's currency."""
    upper = text.upper()
    for code in CURRENCIES:
        if re.search(rf"\b{code}\b", upper):
            return code
    if "₹" in text or re.search(r"\bRS(?:\.|\b)", upper):
        return "INR"
    if "£" in text:
        return "GBP"
    if "€" in text:
        return "EUR"
    if "$" in text and default_currency in {"USD", "CAD", "AUD", "NZD", "SGD"}:
        return default_currency
    if "$" in text:
        return "USD"
    return default_currency or ""


def listed_period(text: str) -> str | None:
    """Return a period only when a unit is stated with the numeric amount."""
    lower = text.casefold()
    if re.search(r"\b(hour|hourly|per hour|/hr|/hour)\b", lower):
        return "hourly"
    if re.search(r"\b(day|daily|per day|/day)\b", lower):
        return "daily"
    if re.search(r"\b(month|monthly|per month|/month)\b", lower):
        return "monthly"
    if "lpa" in lower or re.search(r"\b(annual|annually|year|yearly|per annum)\b", lower):
        return "annual"
    return None
