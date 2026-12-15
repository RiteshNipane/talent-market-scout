"""Demand-side signals for a reproducible hiring outlook."""

from . import config as cfg
from .confidence import confidence
from .schemas import HiringOutlook


def signals(stats: dict) -> dict:
    """Calculate signal values before removing posting-level evidence from writer input."""
    n = stats["relevant"]
    return {
        "relevant_volume": n,
        "top_three_pct": stats["top_three_pct"],
        "disclosure_pct": stats["disclosure_pct"],
        "skill_breadth": stats["skill_breadth"],
        "weekly_pct": stats["recent_pct"]["7"],
        "employer_count": stats["employer_count"],
        "senior_share": (
            sum(r["seniority"] in {"senior", "lead"} for r in stats["ledger"]) / n if n else None
        ),
    }


def elevated_signal_count(pack: dict) -> int:
    """Count fixed-threshold signals that point to broad, active hiring demand."""
    top_three = pack["top_three_pct"]
    senior_share = pack["senior_share"]
    checks = (
        pack["relevant_volume"] >= cfg.OUTLOOK_HIGH_VOLUME,
        pack["employer_count"] >= cfg.OUTLOOK_BROAD_EMPLOYER_COUNT
        and top_three is not None
        and top_three <= cfg.OUTLOOK_BROAD_EMPLOYER_SHARE,
        pack["weekly_pct"] is not None and pack["weekly_pct"] >= cfg.OUTLOOK_HIGH_RECENCY_SHARE,
        pack["disclosure_pct"] is not None
        and pack["disclosure_pct"] >= cfg.OUTLOOK_HIGH_DISCLOSURE_SHARE,
        pack["skill_breadth"] >= cfg.MIN_SKILL_BREADTH,
        senior_share is not None and senior_share >= cfg.OUTLOOK_SENIOR_SHARE,
    )
    return sum(checks)


def evidence_summary(pack: dict) -> str:
    """Name the measured values used by the outlook so its reason is auditable."""
    volume = pack["relevant_volume"]
    posting_word = "posting" if volume == 1 else "postings"
    skill_word = "skill" if pack["skill_breadth"] == 1 else "skills"
    recent = _percent(pack["weekly_pct"])
    disclosed = _percent(pack["disclosure_pct"])
    concentration = _percent(pack["top_three_pct"])
    senior = _percent(pack["senior_share"] * 100 if pack["senior_share"] is not None else None)
    return (
        f"{volume} relevant {posting_word}; {pack['employer_count']} employers; "
        f"top-three employer share {concentration}; postings within 7 days {recent}; "
        f"pay disclosure {disclosed}; {pack['skill_breadth']} broadly shared {skill_word}; "
        f"senior/lead share {senior}."
    )


def _percent(value: float | None) -> str:
    """Keep an absent denominator explicit instead of turning it into zero percent."""
    return "unavailable" if value is None else f"{value:g}%"


def suggested_outlook(stats: dict, pack: dict) -> HiringOutlook:
    """Score only measured market signals and label small samples as low-confidence."""
    n = stats["relevant"]
    score = elevated_signal_count(pack)
    if n < cfg.OUTLOOK_MIN_RELEVANT:
        label = "Competitive"
        outlook_confidence = "Low"
        posting_word = "posting" if n == 1 else "postings"
        verb = "is" if n == 1 else "are"
        reason = (
            "Demand-side proxy: data is thin; "
            f"{n} relevant {posting_word} {verb} below the "
            f"{cfg.OUTLOOK_MIN_RELEVANT}-posting minimum. "
            f"Confidence is Low. {evidence_summary(pack)}"
        )
    else:
        if score >= cfg.OUTLOOK_HARD_TO_FILL_SIGNALS:
            label = "Hard to fill"
        elif score <= cfg.OUTLOOK_FAVOURABLE_MAX_SIGNALS:
            label = "Favourable"
        else:
            label = "Competitive"
        outlook_confidence = confidence(n, 1.0, stats["thin"])
        reason = (
            f"Demand-side proxy: {score} of 6 fixed market signals crossed their thresholds. "
            f"{evidence_summary(pack)}"
        )
    return HiringOutlook(label=label, confidence=outlook_confidence, reason=reason)
