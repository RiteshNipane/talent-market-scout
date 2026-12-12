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
    "changes,label",
    [
        ({}, "Favourable"),
        ({"volume_ratio": 0.7, "skill_breadth": 0}, "Hard to fill"),
        ({"volume_ratio": 0.7, "senior_share": 0.6}, "Hard to fill"),
        ({"top_three_pct": 80, "disclosure_pct": 0}, "Competitive"),
    ],
)
def test_signal_decision_table(changes: dict, label: str) -> None:
    stats = {"target": 100, "relevant": 100, "thin": False}
    pack = {
        "volume_ratio": 1,
        "top_three_pct": 40,
        "disclosure_pct": 50,
        "skill_breadth": 4,
        "weekly_pct": 70,
        "employer_count": 10,
        "senior_share": 0.1,
    } | changes
    result = suggested_outlook(stats, pack)
    assert result.label == label and numbers(result.reason)


def test_outlook_with_no_dated_postings_uses_neutral_reason() -> None:
    """An absent date denominator is not evidence for a recent-posting claim."""
    stats = {"target": 10, "relevant": 1, "thin": True}
    pack = {
        "volume_ratio": 0.1,
        "top_three_pct": 100,
        "disclosure_pct": 0,
        "skill_breadth": 1,
        "weekly_pct": None,
        "employer_count": 1,
        "senior_share": 0,
    }

    result = suggested_outlook(stats, pack)

    assert result.label == "Competitive"
    assert "limited directional evidence" in result.reason


def test_numeric_guard_rounding_and_units() -> None:
    assert supported(numbers("33 percent")[0], numbers("33.3%"))
    assert supported(numbers("85,000.00")[0], numbers("85000"))
    assert not supported(numbers("33")[0], numbers("33.3%"))
    assert not supported(numbers("34%")[0], numbers("33.3%"))
