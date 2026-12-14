"""Verify the standalone sample-number auditor against compact offline evidence."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.trace_numbers import trace


def _brief() -> dict:
    first = {
        "id": "jooble:1",
        "source": "jooble",
        "company": "Acme",
        "salary_min": 100_000,
        "salary_max": 200_000,
        "reported_pay": True,
        "period_hint": "year",
        "currency_hint": "INR",
        "source_currency": "INR",
        "age_days": 1,
        "pay_status": "annual",
        "annual_pay": 150_000,
        "skills": ["Python"],
    }
    second = {
        "id": "jooble:2",
        "source": "jooble",
        "company": "Beta",
        "salary_min": None,
        "salary_max": None,
        "reported_pay": False,
        "period_hint": "unknown",
        "currency_hint": None,
        "source_currency": "INR",
        "age_days": 3,
        "pay_status": "undisclosed",
        "annual_pay": None,
        "skills": ["Python", "SQL"],
    }
    ids = ["jooble:1", "jooble:2"]
    ledger = [first, second]
    skills = [
        {"name": "Python", "count": 2, "share_pct": 100.0, "example_posting_ids": ids},
        {"name": "SQL", "count": 1, "share_pct": 50.0, "example_posting_ids": ["jooble:2"]},
    ]
    return {
        "market_stats": {
            "fetched": 3,
            "unique": 2,
            "allowed_titles": ["Data Analyst"],
            "title_matches": 2,
            "analysed": 2,
            "relevant": 2,
            "unanalysed": 0,
            "capped": 0,
            "dated": 2,
            "known_employers_n": 2,
            "employer_count": 2,
            "n_disclosed": 1,
            "pay_used": 1,
            "unparseable": 0,
            "outliers": 0,
            "skill_breadth": 2,
            "median_age": 2,
            "disclosure_pct": 50.0,
            "disclosure_rate": 0.5,
            "recent_ids": {"7": ids, "14": ids, "30": ids},
            "recent_pct": {"7": 100.0, "14": 100.0, "30": 100.0},
            "salary_band": {
                "low": 150_000.0,
                "median": 150_000.0,
                "high": 150_000.0,
                "currency": "INR",
                "period": "annual",
            },
            "skills": skills,
            "ledger": ledger,
            "evidence_ids": {
                "fetched": ["jooble:1", "jooble:2", "jooble:1"],
                "unique": ids,
                "analysed": ids,
                "relevant": ids,
                "unanalysed": [],
                "capped": [],
                "disclosed": ["jooble:1"],
                "pay_used": ["jooble:1"],
            },
        },
        "source_postings": [
            {
                "id": "jooble:1",
                "source": "jooble",
                "title": "Data Analyst",
                "company": "Acme",
                "location": "Bangalore",
                "description": "SQL and Python",
            },
            {
                "id": "jooble:2",
                "source": "jooble",
                "title": "Data Analyst, Reporting",
                "company": "Beta",
                "location": "Bangalore",
                "description": "Python and SQL",
            },
        ],
        "fetch_pages": [
            {
                "source": "jooble",
                "title": "Data Analyst",
                "page": 1,
                "raw": 3,
                "posting_ids": ["jooble:1", "jooble:2", "jooble:1"],
            }
        ],
    }


def test_trace_recomputes_counts_pay_disclosure_and_skills(tmp_path: Path) -> None:
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(_brief()), encoding="utf-8")
    assert trace(path)


def test_trace_fails_if_saved_salary_band_is_wrong(tmp_path: Path) -> None:
    payload = _brief()
    payload["market_stats"]["salary_band"]["median"] = 999_000
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert not trace(path)
