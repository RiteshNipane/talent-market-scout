"""Guard the factual numbers in each narrative field before accepting a draft."""

import re
from decimal import Decimal, ROUND_HALF_UP

from .brief_facts import baseline
from .schemas import HiringOutlook, MarketBrief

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


def validate_draft(draft: MarketBrief, payload: dict) -> None:
    """A number from a different dimension cannot support an unrelated claim."""
    stats = payload["market_stats"]
    truth = baseline(stats, HiringOutlook.model_validate(payload["signals"]["suggested"]))
    if len(draft.insights) != len(truth.insights):
        raise ValueError("Supply one insight for each of the five measured dimensions.")
    fields = [
        ("summary", draft.summary, truth.summary),
        ("outlook", draft.outlook.reason, truth.outlook.reason),
    ]
    fields.extend(
        (f"insight {i}", d.text, t.text)
        for i, (d, t) in enumerate(zip(draft.insights, truth.insights, strict=True), 1)
    )
    problems = []
    for name, actual, expected in fields:
        allowed = numbers(expected)
        claims = numbers(actual)
        if any(not supported(v, allowed) for v in claims) or (allowed and not claims):
            problems.append(name)
    if problems:
        raise ValueError("Unsupported or missing numeric claims in " + ", ".join(problems))
    if not 2 <= len(re.split(r"(?<=[.!?])\s+", draft.summary.strip())) <= 3:
        raise ValueError("Summary requires two or three sentences")
    narrative = " ".join([draft.summary, *(i.text for i in draft.insights)]).casefold()
    if stats["thin"] and not any(
        term in narrative for term in ("thin", "limited", "small sample", "insufficient")
    ):
        raise ValueError("Mention the limited evidence in this search")
    if (
        stats["relevant"]
        and stats["n_disclosed"] < stats["relevant"] / 2
        and not any(
            term in narrative
            for term in (
                "most",
                "minority",
                "undisclosed",
                "limited pay",
                "few",
                "no relevant posting disclosed",
            )
        )
    ):
        raise ValueError("Mention limited pay disclosure")
    if (
        draft.recommendations.job_title not in [stats["role"], *stats["allowed_titles"]]
        or draft.outlook.label != truth.outlook.label
    ):
        raise ValueError("Unsupported title or outlook")
    if "demand-side" not in draft.outlook.reason.casefold() or "\n" in draft.outlook.reason.strip():
        raise ValueError("Outlook requires a one-line demand-side explanation")
