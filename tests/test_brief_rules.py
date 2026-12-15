"""Confidence, outlook, and numeric guard boundaries."""

import pytest
from talent_scout.confidence import confidence
from talent_scout.outlook import suggested_outlook
from talent_scout.validation import numbers, supported


@pytest.mark.parametrize(
    "n,c,thin,expected",
    [
        (9, 1, False, "Low"),
        (10, 0.299, False, "Low"),
        (10, 0.30, False, "Medium"),
        (29, 0.60, False, "Medium"),
        (30, 0.599, False, "Medium"),
        (30, 0.60, False, "High"),
        (30, 0.60, True, "Medium"),
        (50, 0.29, True, "Low"),
    ],
)
def test_support_and_coverage(n: int, c: float, thin: bool, expected: str) -> None:
    assert confidence(n, c, thin) == expected


@pytest.mark.parametrize(
    "relevant,changes,label",
    [
        (
            80,
            {
                "top_three_pct": 80,
                "weekly_pct": 10,
                "disclosure_pct": 0,
                "skill_breadth": 1,
                "employer_count": 3,
                "senior_share": 0.1,
            },
            "Favourable",
        ),
        (
            100,
            {
                "top_three_pct": 45,
                "weekly_pct": 20,
                "disclosure_pct": 0,
                "skill_breadth": 1,
                "employer_count": 10,
                "senior_share": 0.1,
            },
            "Competitive",
        ),
        (
            100,
            {
                "top_three_pct": 40,
                "weekly_pct": 60,
                "disclosure_pct": 35,
                "skill_breadth": 4,
                "employer_count": 10,
                "senior_share": 0.6,
            },
            "Hard to fill",
        ),
    ],
)
def test_signal_decision_table(relevant: int, changes: dict, label: str) -> None:
    stats = {"relevant": relevant, "thin": False, "target": 1}
    pack = {
        "relevant_volume": relevant,
        "top_three_pct": 80,
        "disclosure_pct": 0,
        "skill_breadth": 1,
        "weekly_pct": 10,
        "employer_count": 3,
        "senior_share": 0.1,
    }
    pack.update(changes)
    result = suggested_outlook(stats, pack)
    assert result.label == label and numbers(result.reason)
    assert result.confidence in {"Low", "Medium", "High"}


def test_outlook_uses_fixed_market_signals_not_search_target() -> None:
    """Changing the user-selected search target cannot change the signal pack or label."""
    from talent_scout.outlook import signals

    stats = {
        "relevant": 80,
        "target": 1,
        "thin": False,
        "top_three_pct": 80,
        "disclosure_pct": 0,
        "skill_breadth": 1,
        "recent_pct": {"7": 10},
        "employer_count": 3,
        "ledger": [{"seniority": "mid"}] * 80,
    }
    first = signals(stats)
    second = signals(stats | {"target": 500})

    assert first == second
    assert "volume_ratio" not in first
    assert suggested_outlook(stats, first) == suggested_outlook(stats | {"target": 500}, second)


def test_thin_outlook_is_competitive_low_confidence_and_cites_counts() -> None:
    """Small samples retain a supported label but cannot look more certain than Low."""
    stats = {"relevant": 12, "thin": False}
    pack = {
        "relevant_volume": 12,
        "top_three_pct": 100,
        "disclosure_pct": 50,
        "skill_breadth": 4,
        "weekly_pct": 80,
        "employer_count": 12,
        "senior_share": 0.8,
    }

    result = suggested_outlook(stats, pack)

    assert result.label == "Competitive"
    assert result.confidence == "Low"
    assert "data is thin" in result.reason
    assert "12" in result.reason and "30" in result.reason


def test_outlook_without_dates_reports_recency_as_unavailable() -> None:
    stats = {"relevant": 1, "thin": True}
    pack = {
        "relevant_volume": 1,
        "top_three_pct": 100,
        "disclosure_pct": 0,
        "skill_breadth": 1,
        "weekly_pct": None,
        "employer_count": 1,
        "senior_share": 0,
    }

    result = suggested_outlook(stats, pack)

    assert result.confidence == "Low"
    assert "postings within 7 days unavailable" in result.reason


def test_numeric_guard_rounding_and_units() -> None:
    assert supported(numbers("33 percent")[0], numbers("33.3%"))
    assert supported(numbers("85,000.00")[0], numbers("85000"))
    assert not supported(numbers("33")[0], numbers("33.3%"))
    assert not supported(numbers("34%")[0], numbers("33.3%"))
