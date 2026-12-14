"""Exercise validation inside the same bound fallback chain as the graph."""

import json
from collections.abc import Callable

from langchain_core.runnables import RunnableLambda

from talent_scout.llm import get_model
from talent_scout.nodes.analyze_batch import analyze_batch
from talent_scout.schemas import BatchAnalysis


class Stub:
    """Expose a scripted provider at the structured-output boundary."""

    def __init__(self, respond: Callable) -> None:
        self.respond = respond

    def with_structured_output(self, schema: type) -> RunnableLambda:
        """Require the same schema the live adapters receive."""
        assert schema is BatchAnalysis
        return RunnableLambda(self.respond)


def test_batch_correction_then_fallback_keeps_partial_results(monkeypatch) -> None:
    """A malformed primary gets one correction and a partial secondary remains useful."""
    attempts = []

    def invalid(messages: list) -> dict:
        attempts.append(messages[0][1])
        return {"batch_id": "B", "results": [{"id": "x", "seniority": "CEO"}]}

    def partial(messages: list) -> dict:
        payload = json.loads(messages[-1][1])
        assert payload["scope"]["role"] == "Data Analyst"
        assert set(payload["postings"][0]) == {"id", "title", "company", "location", "snippet"}
        return {
            "batch_id": "B",
            "results": [{"id": i, "is_relevant": False} for i in ("x", "invented", "x")],
        }

    task = {"batch_id": "B", "rows": [{"id": "x"}, {"id": "y"}], "scope": {"role": "Data Analyst"}}
    providers = [("primary", "mock", Stub(invalid)), ("secondary", "mock", Stub(partial))]
    model = get_model("analyze_batch", schema=BatchAnalysis, providers=providers)
    result = analyze_batch(task, model)
    assert len(attempts) == 2 and "seniority" in attempts[-1]
    assert result["model_calls"][0]["provider"] == "secondary"
    rows = result["batch_analyses"][0]["results"]
    assert len(rows) == 1 and rows[0]["id"] == "x" and not rows[0]["is_relevant"]
    assert rows[0]["pay_period_hint"] == "unknown" and rows[0]["currency_hint"] is None
    assert "omitted 1" in result["run_notes"][0]
    monkeypatch.setenv("ANALYSIS_CACHE", "0")
    failed = analyze_batch(
        task, get_model("analyze_batch", schema=BatchAnalysis, providers=providers[:1])
    )
    assert "2 postings unanalysed" in failed["errors"][0]


def test_450_postings_one_failed_send_still_completes(tmp_path) -> None:
    """An exhausted batch costs only its own rows at the fan-in barrier."""
    from talent_scout.graph import build_graph
    from talent_scout.offline import FixtureModel, fixture_tool
    from talent_scout.tools.records import parse_row

    class OneFailure(FixtureModel):
        def with_structured_output(self, schema: type) -> RunnableLambda:
            bound = super().with_structured_output(schema)
            if schema is not BatchAnalysis:
                return bound

            def respond(messages: list):
                payload = json.loads(messages[-1][1])
                if payload["batch_id"] == "batch-2":
                    raise ValueError("Invalid fixture batch")
                return bound.invoke(messages)

            return RunnableLambda(respond)

    rows = [
        parse_row({"id": str(i), "title": "Data Analyst", "company": {"display_name": str(i)}})
        for i in range(449)
    ]
    graph = build_graph(model=OneFailure(), search=fixture_tool(tmp_path))
    result = graph.invoke(
        {"raw_request": "Data Analyst", "postings": rows},
        {"configurable": {"thread_id": "450"}},
    )
    stats = result["market_stats"]
    assert stats["title_matches"] == 450 and len(result["batch_analyses"]) == 11
    assert stats["analysed"] == stats["relevant"] == 410 and stats["unanalysed"] == 40
    assert len(stats["evidence_ids"]["unanalysed"]) == 40 and result["brief_markdown"]
