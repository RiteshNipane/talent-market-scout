import pytest
from langgraph.types import Command

from cli import drive
from talent_scout.graph import build_graph
from .fakes import FixtureModel, fixture_tool


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    for key in ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]:
        monkeypatch.setenv(key, "offline-fixture")


def test_clear_cli_and_cache(tmp_path):
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    for expected_hit in (False, True):
        state = drive(
            graph, "Javascript Developer in Marlow", ask=lambda _: pytest.fail("unexpected pause")
        )
        assert [p["id"] for p in state["relevant"]] == ["129698749"]
        assert state["fetch_log"][0]["cache_hit"] == expected_hit


@pytest.mark.parametrize("answer,expected", [("Javascript Developer", 1), ("idk", 0)])
def test_pause_resume(tmp_path, answer, expected):
    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    config = {"configurable": {"thread_id": "interview"}, "recursion_limit": 150}
    paused = graph.invoke({"raw_request": "engineer in Marlow"}, config)
    assert paused["__interrupt__"][0].value["round"] == 1
    assert not paused["fetch_log"]
    assert not graph.get_state({"configurable": {"thread_id": "different"}}).values
    state = graph.invoke(Command(resume=[answer]), config)
    assert len(state["qa_pairs"]) == state["clarification_rounds"] == 1
    assert len(state["relevant"]) == expected
    if not expected:
        assert any("Unresolved" in note for note in state["run_notes"])


@pytest.mark.parametrize("status", [429, 503, "timeout"])
def test_source_failure_is_data(tmp_path, status):
    state = drive(
        build_graph(model=FixtureModel(), search=fixture_tool(tmp_path, status)),
        "Javascript Developer",
    )
    assert state["errors"] and state["relevant"] == []
    assert state["fetch_log"][0]["http_attempts"] == 3
    assert "offline-fixture" not in str(state["errors"])
