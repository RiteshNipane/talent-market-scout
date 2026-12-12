"""Comparable salary observations and annual pay bands."""

import math
import os
from .. import config as cfg


def percentile(values: list[float], fraction: float) -> float:
    """Linearly interpolate between sorted salary observations."""
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lo, hi = math.floor(index), math.ceil(index)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo)


def annual_pay(row: dict, extracted: dict, local_currency: str) -> tuple[float | None, str]:
    """Normalize a disclosed bound or midpoint, preserving the exclusion reason."""
    lo, hi = row["salary_min"], row["salary_max"]
    listed = (
        row.get("salary_source") == "listed"
        if "salary_source" in row
        else row.get("disclosed", False)
    )
    predicted = str(row.get("salary_is_predicted", "")).lower() in {"1", "true"}
    if not listed or predicted:
        return None, "undisclosed"
    values = [v for v in (lo, hi) if v is not None]
    if (
        not values
        or any(v <= 0 or not math.isfinite(v) for v in values)
        or (len(values) == 2 and lo > hi)
    ):
        return None, "unparseable"
    midpoint = sum(values) / len(values)
    currency = (
        row.get("salary_currency") or row.get("currency") or extracted.get("currency_hint") or ""
    ).upper()
    if currency not in {"", "UNKNOWN", local_currency}:
        return None, "currency mismatch"
    period = row.get("salary_period") or row.get("period")
    if period in (None, "", "unknown"):
        period = extracted.get("pay_period_hint", "unknown")
    period = {"hour": "hourly", "day": "daily", "month": "monthly", "year": "annual"}.get(
        period, period
    )
    if period == "unknown":
        # Small ambiguous numbers could be hourly, daily or monthly; avoid guessing.
        if midpoint < cfg.ANNUAL_FLOOR.get(local_currency, cfg.ANNUAL_FLOOR["default"]):
            return None, "unparseable"
        period = "annual"
    bounds = {
        "hourly": cfg.HOURLY_CEILING,
        "daily": cfg.DAILY_CEILING,
        "monthly": cfg.MONTHLY_CEILING,
        "annual": cfg.ANNUAL_CEILING,
    }
    if period not in bounds or max(values) > bounds[period].get(
        local_currency, bounds[period]["default"]
    ):
        return None, "unparseable"
    factor = {
        "annual": 1,
        "monthly": cfg.MONTHS_PER_YEAR,
        "daily": cfg.DAYS_PER_YEAR,
        "hourly": cfg.HOURS_PER_YEAR,
    }[period]
    annual = midpoint * factor
    if annual > cfg.ANNUAL_CEILING.get(local_currency, cfg.ANNUAL_CEILING["default"]):
        return None, "unparseable"
    return annual, period


def conversion(local: str, requested: str, notes: list[str]) -> tuple[str, float]:
    """Convert only on explicit request with a configured, auditable multiplier."""
    factor = 1.0
    if requested != local:
        try:
            override = os.getenv(f"FX_{local}_{requested}")
            factor = (
                float(override) if override else cfg.FX_PER_USD[requested] / cfg.FX_PER_USD[local]
            )
            if not math.isfinite(factor) or factor <= 0:
                raise ValueError
            notes.append(f"Assumed static conversion: 1 {local} = {factor} {requested}.")
        except (ValueError, KeyError):
            notes.append(f"No configured {local}/{requested} rate. Displaying native {local}.")
            requested, factor = local, 1
    return requested, factor


def pay_band(ledger: list[dict], requested: str) -> tuple[dict | None, int]:
    """Flag outliers in the evidence ledger before interpolating the reported quartiles."""
    pay_values = [r["annual_pay"] for r in ledger if r["annual_pay"] is not None]
    if len(pay_values) >= 4:
        q1, q3 = (percentile(pay_values, q) for q in (0.25, 0.75))
        width = q3 - q1
        for row in ledger:
            pay = row["annual_pay"]
            if (
                pay is not None
                and not q1 - cfg.IQR_FENCE * width <= pay <= q3 + cfg.IQR_FENCE * width
            ):
                row["pay_status"] = "outlier"
    used = [
        r["annual_pay"]
        for r in ledger
        if r["annual_pay"] is not None and r["pay_status"] != "outlier"
    ]
    band = None
    if used:
        band = dict(
            zip(
                ("low", "median", "high"),
                (round(percentile(used, q), 2) for q in (0.25, 0.5, 0.75)),
            )
        )
        band.update(currency=requested, period="annual")
    return band, len(used)
