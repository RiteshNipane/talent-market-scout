from collections import Counter
from datetime import datetime, timezone
from statistics import median
from ..compensation import conversion, pay_band
from ..config import COUNTRY_CURRENCY, MAX_ANALYSED
from ..evidence import build_ledger
from ..state import ScoutState


def aggregate(state: ScoutState) -> dict:
    """Compute all numerical claims and attach the contributing evidence rows."""
    now = datetime.now(timezone.utc)
    plan = state["search_plan"]
    local = COUNTRY_CURRENCY.get(plan["country"], "")
    requested = state["parsed_request"]["currency"].upper() or local
    notes = [
        "Job descriptions are snippets. Skill shares use all analysed relevant postings.",
        "Hourly pay assumes 2,080 hours/year; monthly pay assumes 12 months. "
        "Unlabelled amounts above the documented floor are assumed annual.",
    ]
    requested, factor = conversion(local, requested, notes)
    ledger = build_ledger(state, local, factor, now)
    n = len(ledger)
    band, used_count = pay_band(ledger, requested)
    stats = summarize(ledger, state, band, used_count, now)
    if stats["thin"]:
        notes.append(f"Thin data: {n} analysed against the minimum of {plan['min_relevant']}.")
    if len(state["relevant"]) > MAX_ANALYSED:
        notes.append(f"Analysed up to the first {MAX_ANALYSED} title matches in fetch order.")
    return {"market_stats": stats, "thin_data": stats["thin"], "run_notes": notes}


def summarize(
    ledger: list[dict], state: ScoutState, band: dict | None, used_count: int, now: datetime
) -> dict:
    """Use all analysed relevant rows as the denominator for market shares."""
    plan = state["search_plan"]
    n = len(ledger)
    ages = [r["age_days"] for r in ledger if r["age_days"] is not None]
    employers = Counter(r["company"] for r in ledger if r["company"])
    skills = Counter(s for r in ledger for s in r["skills"])

    def pct(count: int) -> float | None:
        """Keep an empty denominator distinct from zero percent."""
        return round(100 * count / n, 1) if n else None

    disclosed = sum(r["pay_status"] != "undisclosed" for r in ledger)
    return {
        "timestamp": now.isoformat(),
        "role": state["parsed_request"].get("role") or "Role unspecified",
        "location": state["parsed_request"].get("location") or "unspecified location",
        "allowed_titles": plan.get("title_variants", []),
        "analysed": n,
        "thin": n < plan["min_relevant"] or any(p["error"] for p in state.get("fetch_log", [])),
        "target": plan["target_postings"],
        "title_matches": len(state["relevant"]),
        "median_age": median(ages) if ages else None,
        "dated": len(ages),
        "recent_pct": {str(d): pct(sum(age <= d for age in ages)) for d in (7, 14, 30)},
        "employers": employers.most_common(10),
        "top_employer_pct": pct(max(employers.values(), default=0)),
        "skills": [{"name": k, "count": v, "share_pct": pct(v)} for k, v in skills.most_common(10)],
        "n_disclosed": disclosed,
        "disclosure_pct": pct(disclosed),
        "pay_used": used_count,
        "unparseable": sum(r["pay_status"] in {"unparseable", "currency mismatch"} for r in ledger),
        "outliers": sum(r["pay_status"] == "outlier" for r in ledger),
        "salary_band": band,
        "ledger": ledger,
    }
