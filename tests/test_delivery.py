from __future__ import annotations
import pytest
import json
from pathlib import Path

from langchain_core.runnables import RunnableLambda
from langgraph.types import Command
from streamlit.testing.v1 import AppTest

from cli import drive, save_run
from talent_scout.graph import build_graph
from .fakes import FixtureModel, fixture_tool


def test_quota_counts_retries_across_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second run shares the first run's evaluation allowance."""
    monkeypatch.setenv("ADZUNA_CALL_LIMIT", "2")
    monkeypatch.setenv("ADZUNA_APP_ID", "offline")
    monkeypatch.setenv("ADZUNA_APP_KEY", "offline")
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path, 429))
    for expected in (2, 0):
        state = drive(graph, "Data Analyst")
        assert state["fetch_log"][0]["http_attempts"] == expected
        assert "allowance exhausted" in state["errors"][0]


def test_edit_plan_before_first_fetch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resume an edited plan and verify the query passed to the tool."""
    monkeypatch.setenv("ADZUNA_APP_ID", "offline")
    monkeypatch.setenv("ADZUNA_APP_KEY", "offline")
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    config = {"configurable": {"thread_id": "review"}, "recursion_limit": 150}
    state = graph.invoke({"raw_request": "Data Analyst", "require_plan_approval": True}, config)
    assert state["__interrupt__"][0].value["kind"] == "plan"
    assert state["fetch_log"] == []
    state = graph.invoke(Command(resume={"where": "Bangalore", "min_relevant": 1}), config)
    assert state["plan_approved"] and state["retry_count"] == 0
    assert state["fetch_log"][0]["query"]["where"] == "Bangalore"
    folder = tmp_path / "report"
    save_run(folder, state, {})
    brief = json.loads((folder / "brief.json").read_text(encoding="utf8"))
    assert brief["metadata"]["run_id"] == "review"
    assert brief["market_stats"]["ledger"][0]["salary_max"] == 1200000
    assert (folder / "brief.md").read_text(encoding="utf8") == state["brief_markdown"]


def test_ui_through_both_pauses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise clarification, plan review and the completed Streamlit report."""
    monkeypatch.setenv("SCOUT_HOSTED", "0")
    for key in ["ADZUNA_APP_ID", "ADZUNA_APP_KEY", "GEMINI_API_KEY"]:
        monkeypatch.setenv(key, "offline")
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    monkeypatch.setattr("talent_scout.graph.build_graph", lambda **_: graph)
    path = Path(__file__).parents[1] / "app/streamlit_app.py"
    app = AppTest.from_file(str(path), default_timeout=15).run()
    app.text_area[0].set_value("engineer in Bangalore")
    next(button for button in app.button if button.label == "Plan search").click().run()
    app.text_input[0].set_value("Data Analyst")
    next(button for button in app.button if button.label == "Continue").click().run()
    assert app.subheader[0].value == "Review search plan"
    next(button for button in app.button if button.label == "Approve and search").click().run()
    assert not app.exception
    assert any("Hiring outlook" in block.value for block in app.markdown)


def test_transport_exhaustion_completes_bounded_widening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A source outage still ends in a valid brief after bounded widening."""
    monkeypatch.setenv("ADZUNA_APP_ID", "offline")
    monkeypatch.setenv("ADZUNA_APP_KEY", "offline")
    state = drive(
        build_graph(model=FixtureModel(), search=fixture_tool(tmp_path, 429)),
        "Data Analyst",
    )
    assert len(state["fetch_log"]) == 3
    assert state["brief"]["run_notes"]["errors"]
    assert state["brief"]["recommendations"]["salary_band"] is None


def test_provider_outage_finishes_without_inventing_scope(tmp_path: Path) -> None:
    """Preserve an empty scope when all provider calls fail."""

    class Unavailable(FixtureModel):
        """Simulate exhausted model providers without making a connection."""

        def with_structured_output(self, schema: type) -> RunnableLambda:
            """Replace only the model behavior needed by this test."""

            def fail(_: object) -> None:
                """Simulate a provider timeout."""
                raise TimeoutError

            return RunnableLambda(fail)

    result = drive(
        build_graph(model=Unavailable(), search=fixture_tool(tmp_path)),
        "engineer",
        ask=lambda _: "idk",
    )
    assert not result["fetch_log"]
    assert result["brief"]["run_notes"]["postings_analysed"] == 0
    assert result["brief"]["run_notes"]["errors"]


def test_hosted_ui_needs_durable_store_not_a_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """Public hosted UI still needs durable storage for resumable graph pauses."""
    monkeypatch.setenv("SCOUT_HOSTED", "1")
    monkeypatch.setenv("SCOUT_STORE_DSN", "")
    monkeypatch.setenv("POSTGRES_URL", "")
    monkeypatch.setenv("DATABASE_URL", "")
    path = Path(__file__).parents[1] / "app/streamlit_app.py"
    app = AppTest.from_file(str(path)).run()
    assert app.error and "SCOUT_STORE_DSN" in app.error[0].value
    assert not any(field.label == "Access password" for field in app.text_input)
