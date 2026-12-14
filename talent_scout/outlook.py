"""Demand-side signals for a reproducible hiring outlook."""

from . import config as cfg
from .schemas import HiringOutlook


def signals(stats: dict) -> dict:
    """Calculate signal values before removing posting-level evidence from writer input."""
    n = stats["relevant"]
    return {
        "volume_ratio": n / stats["target"],
        "top_three_pct": stats["top_three_pct"],
        "disclosure_pct": stats["disclosure_pct"],
        "skill_breadth": stats["skill_breadth"],
        "weekly_pct": stats["recent_pct"]["7"],
        "employer_count": stats["employer_count"],
        "senior_share": (
            sum(r["seniority"] in {"senior", "lead"} for r in stats["ledger"]) / n if n else None
        ),
    }


def suggested_outlook(stats: dict, pack: dict) -> HiringOutlook:
    """Default to Competitive when evidence cannot distinguish either directional case."""
    n = stats["relevant"]
    label = "Competitive"
    reason = f"Demand-side proxy based on {n} relevant postings with limited directional evidence."
    if (
        n
        and pack["volume_ratio"] < 1
        and (pack["skill_breadth"] == 0 or pack["senior_share"] >= cfg.SENIOR_DOMINANCE)
    ):
        label = "Hard to fill"
        reason = f"Demand-side proxy: {n} relevant postings fell short of the search target of {stats['target']}."
    elif (
        pack["volume_ratio"] >= 1
        and pack["employer_count"] >= 3
        and pack["top_three_pct"] < cfg.BROAD_EMPLOYER_SHARE
        and pack["skill_breadth"] >= cfg.MIN_SKILL_BREADTH
        and not stats["thin"]
    ):
        label = "Favourable"
        reason = f"Demand-side proxy: the top three employers held {pack['top_three_pct']}% of postings in a broad market."
    elif (
        n
        and pack["weekly_pct"] is not None
        and pack["weekly_pct"] >= cfg.STRONG_WEEKLY_SHARE
        and pack["disclosure_pct"] < cfg.MIN_DISCLOSURE_PCT
    ):
        reason = f"Demand-side proxy: {pack['weekly_pct']}% of postings appeared within 7 days and pay disclosure was limited."
    return HiringOutlook(label=label, reason=reason)
