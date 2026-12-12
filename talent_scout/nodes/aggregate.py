import math
import os
from collections import Counter
from datetime import datetime, timezone
from statistics import median

from rapidfuzz import fuzz, process
from ..config import COUNTRY_CURRENCY, MAX_ANALYSED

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


def skill_name(name):
    key = " ".join(name.casefold().split())
    if key in ALIASES:
        return ALIASES[key]
    if len(key) >= 7:
        match = process.extractOne(key, ALIASES.keys(), scorer=fuzz.ratio, score_cutoff=94)
        if match:
            return ALIASES[match[0]]
    return key


def percentile(values, fraction):
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lo, hi = math.floor(index), math.ceil(index)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo)


def annual_pay(row, extracted, local_currency):
    lo, hi = row["salary_min"], row["salary_max"]
    if not row["disclosed"] or (lo is None and hi is None):
        return None, "undisclosed"
    values = [v for v in (lo, hi) if v is not None]
    if any(v <= 0 or not math.isfinite(v) for v in values) or (len(values) == 2 and lo > hi):
        return None, "unparseable"
    midpoint = sum(values) / len(values)
    currency = extracted["currency_hint"].upper()
    if currency not in {"", "UNKNOWN", local_currency}:
        return None, "currency mismatch"
    period = extracted["pay_period_hint"]
    if period == "unknown":
        # Small ambiguous numbers could be hourly, daily or monthly; avoid guessing.
        if midpoint < (150000 if local_currency == "INR" else 15000):
            return None, "unparseable"
        period = "annual"
    if period == "hourly" and midpoint > (10000 if local_currency == "INR" else 1000):
        return None, "unparseable"
    if period == "monthly" and midpoint > (2000000 if local_currency == "INR" else 100000):
        return None, "unparseable"
    factor = {"annual": 1, "monthly": 12, "hourly": 2080}.get(period)
    return (midpoint * factor, period) if factor else (None, "unparseable")


def age_days(created, today):
    try:
        date = datetime.fromisoformat(created).astimezone(timezone.utc).date()
        age = (today - date).days
        return age if age >= 0 else None
    except (ValueError, OverflowError):
        return None


def aggregate(state):
    now = datetime.now(timezone.utc)
    extracted = {row["id"]: row for row in state["batch_analyses"]}
    plan = state["search_plan"]
    local = COUNTRY_CURRENCY.get(plan["country"], "")
    requested = state["parsed_request"]["currency"].upper() or local
    notes = [
        "Job descriptions are snippets. Skill shares use all analysed relevant postings.",
        "Hourly pay assumes 2,080 hours/year; monthly pay assumes 12 months. "
        "Unlabelled amounts above the documented floor are assumed annual.",
    ]
    factor = 1.0
    if requested != local:
        try:
            factor = float(os.environ[f"FX_{local}_{requested}"])
            if not math.isfinite(factor) or factor <= 0:
                raise ValueError
            notes.append(f"Assumed static conversion: 1 {local} = {factor} {requested}.")
        except (ValueError, KeyError):
            notes.append(f"No configured {local}/{requested} rate. Displaying native {local}.")
            requested, factor = local, 1
    ledger = []
    for row in state["relevant"][:MAX_ANALYSED]:
        facts = extracted.get(row["id"])
        if not facts or not facts["is_relevant"]:
            continue
        pay, status = annual_pay(row, facts, local)
        ledger.append(
            {
                "id": row["id"],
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
    n = len(ledger)
    pay_values = [r["annual_pay"] for r in ledger if r["annual_pay"] is not None]
    if len(pay_values) >= 4:
        q1, q3 = (percentile(pay_values, q) for q in (0.25, 0.75))
        width = q3 - q1
        for row in ledger:
            pay = row["annual_pay"]
            if pay is not None and width > 0 and not q1 - 1.5 * width <= pay <= q3 + 1.5 * width:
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
    ages = [r["age_days"] for r in ledger if r["age_days"] is not None]
    employers = Counter(r["company"] for r in ledger if r["company"])
    skills = Counter(s for r in ledger for s in r["skills"])

    def pct(count):
        return round(100 * count / n, 1) if n else None

    disclosed = sum(r["pay_status"] != "undisclosed" for r in ledger)
    stats = {
        "timestamp": now.isoformat(),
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
        "pay_used": len(used),
        "unparseable": sum(r["pay_status"] in {"unparseable", "currency mismatch"} for r in ledger),
        "outliers": sum(r["pay_status"] == "outlier" for r in ledger),
        "salary_band": band,
        "ledger": ledger,
    }
    if stats["thin"]:
        notes.append(f"Thin data: {n} analysed against the minimum of {plan['min_relevant']}.")
    if len(state["relevant"]) > MAX_ANALYSED:
        notes.append(f"Analysed up to the first {MAX_ANALYSED} title matches in fetch order.")
    return {"market_stats": stats, "thin_data": stats["thin"], "run_notes": notes}
