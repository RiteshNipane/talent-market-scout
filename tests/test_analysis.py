from __future__ import annotations
from pathlib import Path
from datetime import datetime, timezone

import pytest
from langchain_core.runnables import RunnableLambda

from cli import drive
from talent_scout.graph import build_graph
from talent_scout.nodes.aggregate import aggregate
from talent_scout.compensation import annual_pay
from talent_scout.brief_facts import confidence
from talent_scout.nodes.dedupe import normalize_dedupe
from talent_scout.routing import route_after_dedupe
from talent_scout.schemas import MarketBrief
from talent_scout.tools.adzuna import parse_row
from .fakes import FixtureModel, fixture_tool


@pytest.mark.parametrize(
    "lo,hi,period,predicted,result",
    [
        (20, 30, "hourly", 0, 52000),
        (3000, 4000, "monthly", 0, 42000),
        (50000, 60000, "annual", 0, 55000),
        (50000, 60000, "annual", "1", None),
        (None, None, "annual", 0, None),
        (22, 25, "unknown", 0, None),
        (70, 50, "hourly", 0, None),
    ],
)
def test_salary(
    lo: float | None, hi: float | None, period: str, predicted: int | str, result: float | None
) -> None:
    """Exercise annualization and rejection reasons on source-shaped bounds."""
    row = parse_row(
        {"title": "test", "salary_min": lo, "salary_max": hi, "salary_is_predicted": predicted}
    )
    pay, _ = annual_pay(row, {"currency_hint": "GBP", "pay_period_hint": period}, "GBP")
    assert pay == result


@pytest.mark.parametrize(
    "n,coverage,thin,level",
    [
        (9, 1, False, "Low"),
        (10, 0.1, False, "Low"),
        (29, 1, False, "Medium"),
        (30, 0.6, False, "High"),
        (30, 0.6, True, "Medium"),
        (30, 0.3, False, "Medium"),
        (30, 0.29, False, "Low"),
    ],
)
def test_confidence(n: int, coverage: float, thin: bool, level: str) -> None:
    """Check exact support and coverage cutoffs including the thin-data cap."""
    assert confidence(n, coverage, thin) == level


def test_skill_denominator_and_quartiles() -> None:
    """Recalculate the posting-level votes and pay quartiles on a known ledger."""
    rows, extracted = [], []
    for i, pay in enumerate([200000, 300000, 400000, 500000, 9000000]):
        row = parse_row(
            {
                "id": str(i),
                "title": "Data Analyst",
                "company": {"display_name": str(i)},
                "created": datetime.now(timezone.utc).isoformat(),
                "salary_min": pay,
                "salary_max": pay,
                "salary_is_predicted": 0,
            }
        )
        rows.append(row)
        extracted.append(
            {
                "id": row["id"],
                "is_relevant": True,
                "currency_hint": "",
                "pay_period_hint": "annual",
                "canonical_skills": ["Postgres", "PostgreSQL", "psql"] if i < 2 else [],
            }
        )
    state = {
        "batch_analyses": extracted,
        "search_plan": {"country": "in", "min_relevant": 30, "target_postings": 100},
        "parsed_request": {"currency": ""},
        "relevant": rows,
    }
    stats = aggregate(state)["market_stats"]
    assert stats["skills"] == [
        {
            "name": "PostgreSQL",
            "count": 2,
            "share_pct": 40.0,
            "example_posting_ids": [rows[0]["id"], rows[1]["id"]],
        }
    ]
    assert stats["salary_band"] == {
        "low": 275000,
        "median": 350000,
        "high": 425000,
        "currency": "INR",
        "period": "annual",
    }
    assert stats["n_disclosed"] == 5 and stats["pay_used"] == 4 and stats["outliers"] == 1
    assert stats["recent_pct"]["7"] == 100


def test_dedupe_exact_fuzzy_and_irrelevant() -> None:
    """Keep the first relevant copy and exclude unrelated titles."""
    row = parse_row(
        {
            "id": "a",
            "title": "Senior Data Analyst",
            "location": {"display_name": "Bangalore"},
            "company": {"display_name": "Test Co"},
            "description": "Design market analyses for customers",
        }
    )
    rows = [
        row,
        row | {"id": "b"},
        row | {"id": "c", "title": "Senior Data Analysts"},
        row | {"id": "d", "title": "Chef"},
    ]
    result = normalize_dedupe(
        {"postings": rows, "search_plan": {"title_variants": ["Data Analyst"]}, "fetch_log": []}
    )
    assert result["unique_count"] == 2
    assert result["relevant"] == [row]


@pytest.mark.parametrize("n,expected", [(201, 201), (449, 450), (503, 500)])
def test_graph_fanout_and_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, n: int, expected: int
) -> None:
    """Drive real Send workers and verify that all selected IDs fan back in."""
    for key in ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]:
        monkeypatch.setenv(key, "fixture")
    rows = [
        parse_row({"id": str(i), "title": "Data Analyst", "company": {"display_name": str(i)}})
        for i in range(n)
    ]
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    # Seed existing rows as if resuming with previously fetched pages. The normal graph fetches one more.
    config = {"configurable": {"thread_id": "large"}}
    state = graph.invoke({"raw_request": "Data Analyst", "postings": rows}, config)
    assert sum(len(batch["results"]) for batch in state["batch_analyses"]) == min(n + 1, 500)
    assert state["retry_count"] == 0
    assert len(route_after_dedupe(state)) == (expected + 39) // 40
    assert all(job.arg["scope"]["role"] == "Data Analyst" for job in route_after_dedupe(state))
    assert len(state["market_stats"]["ledger"]) == min(n + 1, 500)
    assert MarketBrief.model_validate(state["brief"]).metadata.run_id == "large"


class BadWriter(FixtureModel):
    """Script a writer that repeatedly changes a computed observation."""

    tries = 0

    def with_structured_output(self, schema: type) -> RunnableLambda:
        """Replace only the model behavior needed by this test."""
        if schema is not MarketBrief:
            return super().with_structured_output(schema)

        def wrong(messages: list) -> MarketBrief:
            """Supply a fabricated count to exercise post-generation validation."""
            self.tries += 1
            draft = super(BadWriter, self).with_structured_output(schema).invoke(messages)
            draft.summary = "We found 9999 postings. Demand is high."
            return draft

        return RunnableLambda(wrong)


def test_thin_and_malformed_writer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject unsupported prose twice and keep the evidence-derived fallback."""
    monkeypatch.setenv("ADZUNA_APP_KEY", "fixture")
    monkeypatch.setenv("ADZUNA_APP_ID", "fixture")
    model = BadWriter()
    result = drive(build_graph(model=model, search=fixture_tool(tmp_path)), "Data Analyst")
    assert model.tries == 2
    assert result["brief"]["run_notes"]["retries_used"] == 2
    assert "9999" not in result["brief_markdown"]
    assert "deterministic brief" in result["brief_markdown"]
    assert "Thin data" in result["brief_markdown"]
    assert result["brief"]["insights"][0]["evidence_posting_ids"] == ["adzuna:5969568911"]
