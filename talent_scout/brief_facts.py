"""Derive the writer's supported claims and a complete fallback from computed market stats."""
from . import config as cfg
from .schemas import MarketBrief, HiringOutlook, Insight, Recommendations

def confidence(n: int, coverage: float, thin: bool) -> str:
    """Apply support and coverage thresholds, capping a thin sample at Medium."""
    if n < cfg.MEDIUM_N:
        return "Low"
    if n >= cfg.HIGH_N and coverage >= cfg.HIGH_COVERAGE and not thin:
        return "High"
    if n < cfg.HIGH_N or coverage >= cfg.MEDIUM_COVERAGE:
        return "Medium"
    return "Low"


def evidence(text: str, rows: list[dict], total: int, thin: bool) -> Insight:
    """Attach counts and traceable example IDs before any narrative generation."""
    n = len(rows)
    coverage = n / total if total else 0
    return Insight(
        text=text,
        n_postings=n,
        confidence=confidence(n, coverage, thin),
        confidence_rationale=f"{n} supporting records among {total} analysed; "
        + ("thin sample." if thin else "standard thresholds."),
        evidence_posting_ids=[r["id"] for r in rows[:5]],
    )


def baseline(stats: dict) -> MarketBrief:
    """Generate a defensible draft using the evidence ledger and demand signals."""
    n, rows = stats["analysed"], stats["ledger"]
    pay_rows = [r for r in rows if r["pay_status"] != "undisclosed"]
    skills = stats["skills"]
    top = skills[0]["name"] if skills else None
    skill_rows = [r for r in rows if top and top in r["skills"]]
    insights = [
        evidence(
            f"The analysed sample contained {n} relevant {'advertisement' if n == 1 else 'advertisements'}.",
            rows,
            n,
            stats["thin"],
        ),
        evidence(
            f"Employer-disclosed pay appeared in {len(pay_rows)} postings.", pay_rows, n, stats["thin"]
        ),
        evidence(
            (
                f"{len(skill_rows)} postings mentioned {top}."
                if top
                else "No skills were identified in the snippets."
            ),
            skill_rows,
            n,
            stats["thin"],
        ),
    ]
    strong = (
        n >= stats["target"]
        and (stats["disclosure_pct"] or 0) >= 30
        and (stats["recent_pct"]["7"] or 0) >= 50
        and (stats["top_employer_pct"] or 0) < 50
        and len(skills) >= 3
    )
    label = "Hard to fill" if strong else "Competitive"
    if (
        n >= cfg.HIGH_N
        and not stats["thin"]
        and (stats["recent_pct"]["7"] or 0) < 25
        and stats["dated"] == n
    ):
        label = "Favourable"
    reason = f"Demand-side proxy: {n} relevant postings; limited evidence for a firmer assessment."
    if not stats["thin"]:
        reason = (
            f"Demand-side proxy: {stats['recent_pct']['7']}% of the sample was posted within 7 days, "
            f"against a search target of {stats['target']} postings."
        )
    summary = f"The search for {stats['role']} in {stats['location']} returned {n} relevant {'posting' if n == 1 else 'postings'}. " + (
        "The small sample limits this hiring assessment."
        if stats["thin"]
        else "The sample describes advertised employer demand."
    )
    return MarketBrief(
        summary=summary,
        insights=insights,
        outlook=HiringOutlook(label=label, reason=reason),
        recommendations=Recommendations(
            job_title=stats["role"],
            salary_band=stats["salary_band"],
            lead_skills=[s["name"] for s in skills[:5]],
        ),
    )
