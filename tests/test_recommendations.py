"""Recommendation evidence thresholds and their public Markdown rendering."""

from talent_scout import config as cfg
from talent_scout.brief_facts import baseline, supported_lead_skills
from talent_scout.confidence import confidence
from talent_scout.outlook import suggested_outlook
from talent_scout.render import recommendations
from talent_scout.skill_aliases import SKILL_ALIASES
from talent_scout.stats.skills import skill_name
from talent_scout.validation import validate_draft


def test_lead_skills_need_minimum_support_or_share(monkeypatch) -> None:
    monkeypatch.setattr(cfg, "MIN_SKILL_POSTINGS", 3)
    monkeypatch.setattr(cfg, "MIN_SKILL_SHARE", 0.20)
    skills = [
        {"name": "SQL", "count": 3},
        {"name": "Python", "count": 2},
        {"name": "Rare library", "count": 1},
    ]

    assert supported_lead_skills(skills, relevant=10) == ["SQL", "Python"]
    assert supported_lead_skills(skills, relevant=0) == []


def test_skill_display_casing_includes_etl() -> None:
    assert SKILL_ALIASES["etl"] == "ETL"
    assert [skill_name(name) for name in ("sql", "etl", "python", "excel")] == [
        "SQL",
        "ETL",
        "Python",
        "Excel",
    ]


def test_recommendation_table_shows_salary_evidence_and_skill_denominator() -> None:
    rec = {
        "job_title": "Data Analyst",
        "salary_band": {
            "currency": "INR",
            "median": 500000,
            "low": 400000,
            "high": 600000,
        },
        "salary_n_disclosed": 3,
        "salary_confidence": "Low",
        "lead_skills": ["SQL", "Python"],
        "lead_skill_basis_postings": 10,
    }

    markdown = "\n".join(recommendations(rec))

    assert "| Recommendation | Evidence |" in markdown
    assert "3 disclosed salaries; Low confidence" in markdown
    assert "SQL, Python; based on 10 postings" in markdown


def test_sparse_skills_render_exact_evidence_message() -> None:
    rec = {
        "job_title": "Data Analyst",
        "salary_band": None,
        "salary_n_disclosed": 0,
        "salary_confidence": "Low",
        "lead_skills": [],
        "lead_skill_basis_postings": 2,
    }

    markdown = "\n".join(recommendations(rec))

    assert "not enough evidence for lead skills" in markdown


def test_numeric_guard_accepts_computed_outlook_counts_and_recommendation_values() -> None:
    stats = {
        "role": "Data Analyst",
        "location": "Bangalore",
        "allowed_titles": [],
        "relevant": 10,
        "thin": False,
        "n_disclosed": 3,
        "salary_band": {
            "currency": "INR",
            "low": 400000,
            "median": 500000,
            "high": 600000,
            "period": "annual",
        },
        "skills": [{"name": "SQL", "count": 3, "share_pct": 30.0, "example_posting_ids": ["j:1"]}],
        "evidence_ids": {"relevant": ["j:1"], "disclosed": ["j:1"], "top_three": []},
        "recent_ids": {"7": ["j:1"]},
        "recent_pct": {"7": 20},
        "dated": 10,
        "employer_count": 3,
        "known_employers_n": 10,
        "top_three_pct": 60,
    }
    pack = {
        "relevant_volume": 10,
        "top_three_pct": 60,
        "disclosure_pct": 30,
        "skill_breadth": 1,
        "weekly_pct": 20,
        "employer_count": 3,
        "senior_share": 0.2,
    }
    outlook = suggested_outlook(stats, pack)
    draft = baseline(stats, outlook)
    payload = {
        "market_stats": stats,
        "signals": {"suggested": outlook.model_dump()},
    }

    validate_draft(draft, payload)

    assert draft.recommendations.salary_n_disclosed == 3
    assert draft.recommendations.salary_confidence == confidence(3, 0.3, False)
    assert draft.recommendations.lead_skills == ["SQL"]
