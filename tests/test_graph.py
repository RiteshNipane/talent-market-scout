from __future__ import annotations
from pathlib import Path
import httpx
import pytest
from langgraph.types import Command
from langchain_core.runnables import RunnableLambda

from cli import drive
from talent_scout.graph import build_graph
from talent_scout.schemas import ParsedRequest, SearchPlan
from talent_scout.tools.search import make_search_tool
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
        if expected_hit:
            assert all(call.get("cache_hit") for call in state["model_calls"]), [
                (call["node"], call.get("provider"), call.get("cache_hit"), call.get("calls"))
                for call in state["model_calls"]
            ]
            assert all(call.get("calls", 0) == 0 for call in state["model_calls"])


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


def test_us_prompt_routes_to_adzuna(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A parsed US market reaches Adzuna without a Jooble request or India pause."""
    monkeypatch.setenv("LLM_CACHE_PATH", str(tmp_path / "llm_cache.sqlite3"))
    monkeypatch.setenv("ANALYSIS_CACHE_PATH", str(tmp_path / "analysis_cache.sqlite3"))
    requests = []

    class USRequest(FixtureModel):
        def with_structured_output(self, schema: type) -> RunnableLambda:
            if schema is ParsedRequest:
                return RunnableLambda(
                    lambda _: ParsedRequest(
                        role="Data Analyst",
                        location="Austin",
                        country="us",
                        location_scope="city",
                    )
                )
            if schema is SearchPlan:
                return RunnableLambda(
                    lambda _: SearchPlan(
                        title_variants=["Data Analyst"],
                        country="us",
                        where="Austin",
                        target_postings=1,
                        min_relevant=1,
                    )
                )
            return super().with_structured_output(schema)

    def get(url: str, **kwargs: object) -> httpx.Response:
        requests.append(url)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "us-1",
                        "title": "Data Analyst",
                        "company": {"display_name": "Acme"},
                        "location": {"display_name": "Austin, TX"},
                        "description": "SQL and Python",
                        "created": "2026-12-01T00:00:00Z",
                    }
                ]
            },
        )

    search = make_search_tool(
        tmp_path,
        get=get,
        post=lambda *_args, **_kwargs: pytest.fail("US requests must not call Jooble"),
        credentials={"app_id": "fixture", "app_key": "fixture"},
        reserve=lambda _: None,
    )
    state = drive(
        build_graph(model=USRequest(), search=search),
        "Data Analyst in Austin, Texas",
        ask=lambda _question: pytest.fail("A supported US city should not need clarification"),
    )

    assert len(requests) == 1
    assert "/us/search/1" in requests[0]
    assert state["fetch_log"][0]["source"] == "adzuna"
    assert state["relevant"][0]["id"] == "adzuna:us-1"


def test_unsupported_market_gets_friendly_message_without_search(tmp_path: Path) -> None:
    """Unknown Adzuna markets end with a helpful explanation and no jobs API call."""

    class TexasRequest(FixtureModel):
        def with_structured_output(self, schema: type) -> RunnableLambda:
            if schema is ParsedRequest:
                return RunnableLambda(
                    lambda _: ParsedRequest(
                        role="Software Engineer",
                        location="Tokyo",
                        country="jp",
                        location_scope="region",
                    )
                )
            return super().with_structured_output(schema)

    def unexpected_search(*_args, **_kwargs):
        pytest.fail("Out-of-scope requests must not call a jobs source")

    search = make_search_tool(
        tmp_path,
        get=unexpected_search,
        post=unexpected_search,
        credentials={},
        offline=False,
    )
    graph = build_graph(model=TexasRequest(), search=search)
    state = drive(graph, "Software Engineer in Tokyo, Japan", ask=lambda _question: "Tokyo")

    assert not state["fetch_log"]
    assert "does not support the requested country" in state["brief"]["summary"]
    assert "No job search was run for Tokyo" in state["brief_markdown"]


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
