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


def insight_facts(stats: dict) -> list[Insight]:
    """Give each dimension its own denominator and supporting IDs."""
    n, rows = stats["analysed"], stats["ledger"]
    pay_rows = [r for r in rows if r["pay_status"] != "undisclosed"]
    skills = stats["skills"]
    top = skills[0]["name"] if skills else None
    skill_rows = [r for r in rows if top and top in r["skills"]]
    return [
        evidence(
            f"The analysed sample contained {n} relevant {'advertisement' if n == 1 else 'advertisements'}.",
            rows,
            n,
            stats["thin"],
        ),
        evidence(
            f"Employer-disclosed pay appeared in {len(pay_rows)} {'posting' if len(pay_rows)==1 else 'postings'}.",
            pay_rows,
            n,
            stats["thin"],
        ),
        evidence(
            (
                f"{top} appeared in {len(skill_rows)} {'posting' if len(skill_rows)==1 else 'postings'}."
                if top
                else "No skills were identified in the snippets."
            ),
            skill_rows,
            n,
            stats["thin"],
        ),
    ]


def demand_outlook(stats: dict) -> HiringOutlook:
    """Select a cautious demand-side signal using sample volume, recency and coverage."""
    n, skills = stats["analysed"], stats["skills"]
    strong = (
        n >= stats["target"]
        and (stats["disclosure_pct"] or 0) >= cfg.MIN_DISCLOSURE_PCT
        and (stats["recent_pct"]["7"] or 0) >= cfg.STRONG_WEEKLY_SHARE
        and (stats["top_employer_pct"] or 0) < cfg.BROAD_EMPLOYER_SHARE
        and len(skills) >= cfg.MIN_SKILL_BREADTH
    )
    label = "Hard to fill" if strong else "Competitive"
    if (
        n >= cfg.HIGH_N
        and not stats["thin"]
        and (stats["recent_pct"]["7"] or 0) < cfg.SLOW_WEEKLY_SHARE
        and stats["dated"] == n
    ):
        label = "Favourable"
    reason = f"Demand-side proxy with limited evidence from a sample of {n}."
    if not stats["thin"]:
        reason = (
            f"Demand-side proxy: {stats['recent_pct']['7']}% of the sample was posted within 7 days, "
            f"against a search target of {stats['target']} postings."
        )
    return HiringOutlook(label=label, reason=reason)


def baseline(stats: dict) -> MarketBrief:
    """Compose the factual starting brief used by both the writer and its fallback."""
    n, skills = stats["analysed"], stats["skills"]
    summary = (
        f"The search for {stats['role']} in {stats['location']} returned {n} relevant {'posting' if n == 1 else 'postings'}. "
        + (
            "The small sample limits this hiring assessment."
            if stats["thin"]
            else "The sample describes advertised employer demand."
        )
    )
    return MarketBrief(
        summary=summary,
        insights=insight_facts(stats),
        outlook=demand_outlook(stats),
        recommendations=Recommendations(
            job_title=stats["role"],
            salary_band=stats["salary_band"],
            lead_skills=[s["name"] for s in skills[:5]],
        ),
    )
