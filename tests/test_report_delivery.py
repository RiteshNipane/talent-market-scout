"""Check the two interview reports, the writer boundary, and the JSON-to-Markdown export."""

import json
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda

from talent_scout.cli import drive, save_run
from talent_scout.graph import build_graph
from talent_scout.offline import FixtureModel
from talent_scout.render import render
from talent_scout.schemas import MarketBrief, MarketStats, SkillStat
from talent_scout.tools.cache import page_path, save_page
from talent_scout.tools.search import make_search_tool

FIXTURES = Path(__file__).parent / "fixtures"


class UnreliableWriter(FixtureModel):
    """Return correct observations but bogus metadata and confidence."""

    def with_structured_output(self, schema: type) -> RunnableLambda:
        original = super().with_structured_output(schema)
        if schema is not MarketBrief:
            return original

        def respond(messages: list) -> MarketBrief:
            payload = json.loads(messages[-1][1])
            assert set(payload) == {"market_stats", "signals", "run_notes"}
            assert (
                "ledger" not in payload["market_stats"] and "snippet" not in payload["market_stats"]
            )
            draft = original.invoke(messages)
            for insight in draft.insights:
                insight.n_postings = 999
                insight.confidence = "High"
                insight.evidence_posting_ids = ["invented"]
            draft.recommendations.salary_band = None
            draft.run_notes = None
            return draft

        return RunnableLambda(respond)


@pytest.mark.parametrize(
    "case,market,qa",
    [
        ("Data Analyst, Bangalore", 0, []),
        ("Engineer, India", 1, ["software engineer", "Hyderabad"]),
    ],
)
def test_both_reports_export_evidence(
    tmp_path: Path, case: str, market: int, qa: list[str]
) -> None:
    """Drive an actual interrupt and resume and reload each output through its public schema."""
    fixture = json.loads((FIXTURES / "adzuna_cached_markets.json").read_text())[market]
    path = page_path(tmp_path, fixture["country"], 1, fixture["query"])
    save_page(path, {"results": fixture["results"]})
    answers = iter(qa)
    graph = build_graph(
        model=UnreliableWriter(),
        search=make_search_tool(tmp_path, offline=True, source_name="adzuna"),
    )
    result = drive(graph, case, ask=lambda question: next(answers))
    folder = tmp_path / "report"
    save_run(folder, result, {})
    report = json.loads((folder / "brief.json").read_text(encoding="utf8"))
    stats = MarketStats.model_validate(report["market_stats"])
    brief = MarketBrief.model_validate(report)
    assert brief.run_notes.answers_given == qa and brief.run_notes.live_calls == 0
    assert brief.run_notes.postings_relevant == stats.relevant == 1 and stats.thin
    assert brief.metadata.provider_and_model_per_node["write_brief"].startswith("fixture/")
    assert all(
        i.n_postings <= 1 and i.confidence == "Low" and "invented" not in i.evidence_posting_ids
        for i in brief.insights
    )
    assert len(brief.insights) == 5 and brief.recommendations.salary_band == stats.salary_band
    assert render(brief.model_dump())["brief_markdown"] == (folder / "brief.md").read_text(
        encoding="utf8"
    )


def test_markdown_snapshot() -> None:
    """A public JSON brief fully determines the Markdown, including escaped evidence cells."""
    from talent_scout.schemas import Insight, Recommendations, HiringOutlook

    brief = MarketBrief(
        summary="Fixture summary. Evidence is limited.",
        insights=[
            Insight(
                text=s,
                confidence_rationale="One record.",
                n_postings=1,
                evidence_posting_ids=["j:1"],
            )
            for s in ["Demand", "Pay", "Skills", "Recency"]
        ],
        recommendations=Recommendations(
            job_title="Data Analyst",
            lead_skills=["SQL"],
            salary_n_disclosed=1,
            lead_skill_basis_postings=1,
        ),
        outlook=HiringOutlook(label="Competitive", reason="Demand-side proxy based on 1 posting."),
        skill_evidence=[
            SkillStat(name="SQL | BI", count=1, share_pct=100, example_posting_ids=["j:1"])
        ],
    )
    assert render(brief.model_dump())["brief_markdown"] == (
        FIXTURES / "brief_snapshot.md"
    ).read_text(encoding="utf8")
