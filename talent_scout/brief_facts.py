"""Construct all authoritative insight denominators and the deterministic fallback."""

from .confidence import confidence
from . import config as cfg
from .schemas import HiringOutlook, Insight, MarketBrief, Recommendations


def insight(text: str, n: int, coverage: float, ids: list[str], thin: bool) -> Insight:
    """Bind text to the actual denominator, coverage, and evidence before writing."""
    return Insight(
        text=text,
        n_postings=n,
        confidence=confidence(n, coverage, thin),
        confidence_rationale=f"Support {n}, coverage {coverage:.0%}."
        + (" Thin sample." if thin else ""),
        evidence_posting_ids=ids[:5],
    )


def insight_facts(stats: dict) -> list[Insight]:
    """Describe volume, pay, skill prevalence, employer concentration and recency."""
    n, thin, ids = stats["relevant"], stats["thin"], stats["evidence_ids"]
    pay = stats["n_disclosed"]
    skill = next(iter(stats["skills"]), None)
    recent = stats["recent_pct"]["7"]
    return [
        insight(
            f"The sample contained {n} relevant postings.", n, float(bool(n)), ids["relevant"], thin
        ),
        insight(
            f"{pay} postings listed pay." if pay else "No relevant posting disclosed pay.",
            pay,
            pay / n if n else 0,
            ids["disclosed"],
            thin,
        ),
        insight(
            (
                f"{skill['name']} appeared in {skill['count']} postings."
                if skill
                else "The snippets contained no identified skills."
            ),
            n,
            skill["count"] / n if skill and n else 0,
            skill["example_posting_ids"] if skill else [],
            thin,
        ),
        insight(
            (
                f"The top three employers accounted for {stats['top_three_pct']}% of relevant postings."
                if stats["employer_count"]
                else "Employer concentration is unavailable."
            ),
            n,
            stats["known_employers_n"] / n if n else 0,
            ids["top_three"],
            thin,
        ),
        insight(
            (
                f"{recent}% of relevant postings appeared within 7 days."
                if stats["dated"]
                else "Recency is unavailable from the posting dates."
            ),
            n,
            stats["dated"] / n if n else 0,
            stats["recent_ids"]["7"],
            thin,
        ),
    ]


def baseline(stats: dict, outlook: HiringOutlook) -> MarketBrief:
    """Produce a complete brief from aggregate facts when every writer fails."""
    n = stats["relevant"]
    summary = (
        f"The search for {stats['role']} in {stats['location']} returned {n} relevant postings. "
    )
    summary += (
        "Thin data limits this assessment."
        if stats["thin"]
        else "The sample describes advertised demand."
    )
    if n and stats["n_disclosed"] < n / 2:
        summary += " Most postings did not disclose pay."
    lead_skills = supported_lead_skills(stats["skills"], n)
    salary_n = stats["n_disclosed"]
    return MarketBrief(
        summary=summary,
        insights=insight_facts(stats),
        outlook=outlook,
        skill_evidence=stats["skills"],
        recommendations=Recommendations(
            job_title=stats["role"],
            salary_band=stats["salary_band"],
            lead_skills=lead_skills,
            salary_n_disclosed=salary_n,
            salary_confidence=confidence(salary_n, salary_n / n if n else 0, stats["thin"]),
            lead_skill_basis_postings=n,
        ),
    )


def supported_lead_skills(skills: list[dict], relevant: int) -> list[str]:
    """Filter low-support skills before recommending them as hiring priorities."""
    if not relevant:
        return []
    return [
        skill["name"]
        for skill in skills
        if skill["count"] >= cfg.MIN_SKILL_POSTINGS
        or skill["count"] / relevant >= cfg.MIN_SKILL_SHARE
    ][:5]
