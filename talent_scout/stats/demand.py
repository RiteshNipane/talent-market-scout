"""Summarize the volume, recency and concentration of relevant job advertisements."""

from collections import Counter
from statistics import median


def percent(count: int, total: int) -> float | None:
    """Preserve the distinction between an empty denominator and zero observations."""
    return round(100 * count / total, 1) if total else None


def demand(ledger: list[dict]) -> dict:
    """Use all relevant postings as the denominator, including anonymous or undated ads."""
    n = len(ledger)
    ages = [r["age_days"] for r in ledger if r["age_days"] is not None]
    employers = Counter(r["company"] for r in ledger if r["company"])
    ranked = sorted(employers.items(), key=lambda item: (-item[1], item[0]))
    recent = {
        str(days): [r["id"] for r in ledger if r["age_days"] is not None and r["age_days"] <= days]
        for days in (7, 14, 30)
    }
    return {
        "dated": len(ages),
        "median_age": median(ages) if ages else None,
        "recent_ids": recent,
        "recent_pct": {d: percent(len(ids), n) for d, ids in recent.items()},
        "employers": ranked[:10],
        "employer_count": len(ranked),
        "known_employers_n": sum(employers.values()),
        "top_employer_pct": percent(max(employers.values(), default=0), n),
        "top_three_pct": percent(sum(count for _, count in ranked[:3]), n),
    }
