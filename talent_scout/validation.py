"""Guard the factual numbers in each narrative field before accepting a draft."""

import re
from decimal import Decimal, ROUND_HALF_UP

from .schemas import BriefNarrative

NUMBER = re.compile(
    r"(?<![\w.])[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*(?:%|percent\b))?", re.I
)


def numbers(text: str) -> list[tuple[Decimal, bool]]:
    """Keep percentages distinct from counts and normalize thousands separators."""
    result = []
    for token in NUMBER.findall(text):
        token = token.lower().replace(",", "").replace("−", "-").replace("percent", "%").strip()
        result.append((Decimal(token.rstrip("%").strip()), token.endswith("%")))
    return result


def supported(value: tuple[Decimal, bool], allowed: list[tuple[Decimal, bool]]) -> bool:
    """Round a measured decimal to the precision claimed by the writer."""
    number, unit = value
    precision = Decimal(1).scaleb(number.as_tuple().exponent)
    return any(
        unit == other_unit
        and (number == other or other.quantize(precision, rounding=ROUND_HALF_UP) == number)
        for other, other_unit in allowed
    )


THIN_TERMS = ("thin", "limited", "small sample", "insufficient")
PAY_TERMS = (
    "most",
    "minority",
    "undisclosed",
    "limited pay",
    "few",
    "no relevant posting disclosed",
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def sentences(text: str) -> list[str]:
    return [s for s in SENTENCE_END.split(text.strip()) if s]


def has_number(text: str) -> bool:
    return bool(numbers(text))


def append_clause(summary: str, clause: str) -> str:
    """Attach a required caveat without adding a fourth sentence."""
    parts = sentences(summary)
    if len(parts) < 3:
        return f"{summary.strip()} {clause.capitalize()}."
    parts[-1] = parts[-1].rstrip(".!? ") + f"; {clause}."
    return " ".join(parts)


def repair_draft(draft: BriefNarrative, payload: dict) -> BriefNarrative:
    """Fix what Python can fix, so one stray digit or missing caveat never discards a good draft.

    Numeric prose is dropped, not trusted: a summary sentence with a number is removed, and an
    insight with a number is blanked so the caller keeps the deterministic text for that slot.
    """
    stats = payload["market_stats"]
    kept = [s for s in sentences(draft.summary) if not has_number(s)]
    summary = " ".join(kept[:3])
    narrative = summary.casefold()
    if summary and stats["thin"] and not any(t in narrative for t in THIN_TERMS):
        summary = append_clause(summary, "the evidence in this search is limited")
    narrative = summary.casefold()
    if (
        summary
        and stats["relevant"]
        and stats["n_disclosed"] < stats["relevant"] / 2
        and not any(t in narrative for t in PAY_TERMS)
    ):
        summary = append_clause(summary, "most postings did not disclose pay")
    insights = ["" if has_number(t) else t.strip() for t in draft.insight_texts]
    return BriefNarrative(summary=summary or draft.summary, insight_texts=insights)


def validate_draft(draft: BriefNarrative, payload: dict) -> BriefNarrative:
    """Return a repaired draft, or raise ValueError when it is unusable.

    Python owns every number, so numeric prose is stripped rather than rejected. Only a draft
    that cannot be repaired (too little prose left) triggers a retry or the next provider.
    """
    if len(draft.insight_texts) != 5:
        raise ValueError("Supply one qualitative insight for each measured dimension.")
    fixed = repair_draft(draft, payload)
    if len(sentences(fixed.summary)) < 2 or has_number(fixed.summary):
        raise ValueError(
            "Summary must be two or three qualitative sentences with no digits or percentages."
        )
    if sum(bool(t) for t in fixed.insight_texts) < 3:
        raise ValueError("Insights must be qualitative text with no digits or percentages.")
    return fixed
