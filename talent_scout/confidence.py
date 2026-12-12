"""Confidence is a function of support, coverage, and search quality."""

from typing import Literal
from . import config as cfg


def confidence(n: int, coverage: float, thin_data: bool) -> Literal["Low", "Medium", "High"]:
    """Require both minimums before allowing Medium, even with a large denominator."""
    if n < cfg.MEDIUM_N or coverage < cfg.MEDIUM_COVERAGE:
        return "Low"
    if not thin_data and n >= cfg.HIGH_N and coverage >= cfg.HIGH_COVERAGE:
        return "High"
    return "Medium"
