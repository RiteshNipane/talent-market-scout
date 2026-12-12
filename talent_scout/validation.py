"""Check field-specific claims before accepting the provider's response."""
import re
from .schemas import MarketBrief


def numbers(text: str) -> list[str]:
    """Keep units and signs in the numeric fingerprint to catch changed claims."""
    return sorted(re.findall(r"(?<!\w)[+-]?\d+(?:[.,]\d+)*(?:%)?", text))


def validate_draft(draft: MarketBrief, payload: dict) -> None:
    """A draft can change phrasing only within its own supported numeric claims."""
    truth = MarketBrief.model_validate(payload["computed_brief"])
    fields = [(draft.summary, truth.summary), (draft.outlook.reason, truth.outlook.reason)]
    fields += [
        (d.text, t.text) for d, t in zip(draft.insights, truth.insights, strict=True)
    ]
    if any(numbers(d) != numbers(t) for d, t in fields):
        raise ValueError("A numeric claim changed in its field")
    if not 2 <= len(re.split(r"(?<=[.!?])\s+", draft.summary.strip())) <= 3:
        raise ValueError("Summary requires two or three sentences")
    if (
        draft.recommendations.job_title not in payload["allowed_titles"]
        or draft.outlook.label != truth.outlook.label
    ):
        raise ValueError("Unsupported title or outlook")
    if (
        "demand-side" not in draft.outlook.reason.casefold()
        or "\n" in draft.outlook.reason.strip()
    ):
        raise ValueError("Outlook requires a one-line demand-side caveat")
