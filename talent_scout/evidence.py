"""Build a deterministic evidence row for each successfully analysed posting."""

from datetime import date, datetime, timezone
from rapidfuzz import fuzz, process
from .config import MAX_ANALYSED, SKILL_SIMILARITY
from .compensation import annual_pay

ALIASES = {
    "postgres": "PostgreSQL",
    "psql": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "excel": "Excel",
    "sql": "SQL",
    "python": "Python",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "aws": "AWS",
}


def skill_name(name: str) -> str:
    """Fold aliases and only fuzzy-match longer names to avoid merging SQL and SAS."""
    key = " ".join(name.casefold().split())
    if key in ALIASES:
        return ALIASES[key]
    if len(key) >= 7:
        match = process.extractOne(
            key, ALIASES.keys(), scorer=fuzz.ratio, score_cutoff=SKILL_SIMILARITY
        )
        if match:
            return ALIASES[match[0]]
    return key


def age_days(created: str, today: date) -> int | None:
    """Exclude invalid and future dates from the age sample."""
    try:
        date = datetime.fromisoformat(created).astimezone(timezone.utc).date()
        age = (today - date).days
        return age if age >= 0 else None
    except (ValueError, OverflowError):
        return None


def build_ledger(state: dict, local: str, factor: float, now: datetime) -> list[dict]:
    """Join by ID in fetch order so worker completion order cannot change statistics."""
    # Older saved analyses contained flat rows rather than named batches.
    extracted = {
        row["id"]: row for batch in state["batch_analyses"] for row in batch.get("results", [batch])
    }
    ledger = []
    for row in state["relevant"][:MAX_ANALYSED]:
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
                "reported_pay": row["disclosed"],
                "period_hint": facts["pay_period_hint"],
                "currency_hint": facts["currency_hint"],
                "source_currency": local,
                "age_days": age_days(row["created"], now.date()),
                "pay_status": status,
                "annual_pay": round(pay * factor, 2) if pay is not None else None,
                "skills": sorted({skill_name(s) for s in facts["canonical_skills"] if s.strip()}),
            }
        )
    return ledger
