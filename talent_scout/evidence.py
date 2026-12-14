"""Build a deterministic evidence row for each successfully analysed posting."""

from datetime import date, datetime, timezone
from .stats.skills import skill_name
from .config import analysis_cap
from .compensation import annual_pay


def age_days(created: str, today: date) -> int | None:
    """Exclude invalid and future dates from the age sample."""
    try:
        parsed = datetime.fromisoformat(created)
        parsed = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        age = (today - parsed.astimezone(timezone.utc).date()).days
        return age if age >= 0 else None
    except (ValueError, OverflowError):
        return None


def build_ledger(
    state: dict, extracted: dict, local: str, factor: float, now: datetime
) -> list[dict]:
    """Join by ID in fetch order so worker completion order cannot change statistics."""
    ledger = []
    for row in state["relevant"][: analysis_cap()]:
        facts = extracted.get(row["id"])
        if not facts or not facts["is_relevant"]:
            continue
        pay, status = annual_pay(row, facts, local)
        ledger.append(
            {
                "id": row["id"],
                "source": row.get("source", "adzuna"),
                "company": row["company"],
                "title": row["title"],
                "created": row["created"],
                "salary_min": row["salary_min"],
                "salary_max": row["salary_max"],
                "reported_pay": status != "undisclosed",
                "seniority": facts.get("seniority", "unknown"),
                "period_hint": facts.get("pay_period_hint", "unknown"),
                "currency_hint": facts.get("currency_hint"),
                "source_currency": local,
                "age_days": age_days(row["created"], now.date()),
                "pay_status": status,
                "annual_pay": round(pay * factor, 2) if pay is not None else None,
                "skills": sorted({skill_name(s) for s in facts["canonical_skills"] if s.strip()}),
            }
        )
    return ledger
