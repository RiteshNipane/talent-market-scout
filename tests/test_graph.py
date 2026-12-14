from __future__ import annotations
from pathlib import Path
import pytest
from langgraph.types import Command

from cli import drive
from talent_scout.graph import build_graph
from .fakes import FixtureModel, fixture_tool


@pytest.fixture(autouse=True)
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use local test settings to isolate the suite from machine credentials."""
    for key in ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]:
        monkeypatch.setenv(key, "offline-fixture")


def test_clear_cli_and_cache(tmp_path: Path) -> None:
    """Repeat an identical CLI request to prove cache replay."""
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    for expected_hit in (False, True):
        state = drive(
            graph, "Data Analyst in Bangalore", ask=lambda _: pytest.fail("unexpected pause")
        )
        assert [p["id"] for p in state["relevant"]] == ["adzuna:5969568911"]
        assert state["fetch_log"][0]["cache_hit"] == expected_hit


@pytest.mark.parametrize("answer,expected", [("Data Analyst", 1), ("idk", 0)])
def test_pause_resume(tmp_path: Path, answer: str, expected: int) -> None:
    """Resume a clarification checkpoint and inspect the correct thread."""
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    config = {"configurable": {"thread_id": "interview"}, "recursion_limit": 150}
    paused = graph.invoke({"raw_request": "engineer in Bangalore"}, config)
    assert paused["__interrupt__"][0].value["round"] == 1
    assert not paused["fetch_log"]
    assert not graph.get_state({"configurable": {"thread_id": "different"}}).values
    state = graph.invoke(Command(resume=[answer]), config)
    assert len(state["qa_pairs"]) == state["clarification_rounds"] == 1
    assert len(state["relevant"]) == expected
    if not expected:
        assert any("Unresolved" in note for note in state["run_notes"])


def test_server_guards_recheck_browser_intake_before_search(tmp_path: Path) -> None:
    """A browser result cannot skip required role and India-city clarification."""
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    paused = graph.invoke(
        {
            "local_intake": {
                "role": "Engineer",
                "location": "India",
                "country": "in",
                "location_scope": "country",
                "ambiguities": [],
            }
        },
        {"configurable": {"thread_id": "browser-guard"}},
    )

    pause = paused["__interrupt__"][0].value
    assert pause["kind"] == "clarification"
    assert len(pause["questions"]) == 2
    assert not paused["fetch_log"]


@pytest.mark.parametrize("status", [429, 503, "timeout"])
def test_source_failure_is_data(tmp_path: Path, status: int | str) -> None:
    """Keep HTTP failures in the audit trail without exposing query credentials."""
    state = drive(
        build_graph(model=FixtureModel(), search=fixture_tool(tmp_path, status)),
        "Data Analyst",
    )
    assert state["errors"] and state["relevant"] == []
    assert state["fetch_log"][0]["http_attempts"] == 3
    assert "offline-fixture" not in str(state["errors"])
