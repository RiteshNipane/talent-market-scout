"""Canonicalize skill mentions and retain their supporting postings."""

from collections import defaultdict

from rapidfuzz import fuzz, process
from ..config import SKILL_SIMILARITY, TOP_SKILLS
from ..skill_aliases import SKILL_ALIASES


def skill_name(name: str) -> str:
    """Only fuzzy-match longer names to avoid conflating short technical acronyms."""
    key = " ".join(name.casefold().split())
    if key in SKILL_ALIASES:
        return SKILL_ALIASES[key]
    if len(key) >= 7:
        match = process.extractOne(
            key, SKILL_ALIASES.keys(), scorer=fuzz.ratio, score_cutoff=SKILL_SIMILARITY
        )
        if match:
            return SKILL_ALIASES[match[0]]
    return key


def skill_counts(ledger: list[dict]) -> tuple[list[dict], int]:
    """Compute breadth over the full skill vocabulary before truncating the display."""
    from ..config import MEDIUM_COVERAGE

    by_skill = defaultdict(list)
    for row in ledger:
        for skill in sorted(set(row["skills"])):
            by_skill[skill].append(row["id"])
    ranked = sorted(by_skill, key=lambda s: (-len(by_skill[s]), s))
    skills = [
        {
            "name": name,
            "count": len(by_skill[name]),
            "share_pct": round(100 * len(by_skill[name]) / len(ledger), 1),
            "example_posting_ids": by_skill[name][:3],
        }
        for name in ranked[:TOP_SKILLS]
    ]
    breadth = sum(len(ids) / len(ledger) >= MEDIUM_COVERAGE for ids in by_skill.values())
    return skills, breadth
