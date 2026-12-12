from __future__ import annotations
from pathlib import Path
import pytest
from langchain_core.runnables import RunnableLambda
from talent_scout.graph import build_graph
from talent_scout.llm import get_model
from talent_scout.routing import route_after_dedupe
from talent_scout.schemas import ParsedRequest
from tests.fakes import FixtureModel, fixture_tool


@pytest.mark.parametrize("text", ["Engineer, Texas", "Manager", "Developer, India"])
def test_guard_overrides_false_clear(text: str, tmp_path: Path) -> None:
    """A model's invented domain or city must never erase literal ambiguity."""

    class Guess(FixtureModel):
        """Simulate a confident but unsupported intake interpretation."""

        def with_structured_output(self, schema: type) -> RunnableLambda:
            """Replace only the model behavior needed by this test."""
            if schema is ParsedRequest:
                return RunnableLambda(
                    lambda _: ParsedRequest(
                        role="Product Designer", location="Boston", country="us"
                    )
                )
            return super().with_structured_output(schema)

    graph = build_graph(model=Guess(), search=fixture_tool(tmp_path))
    state = graph.invoke({"raw_request": text}, {"configurable": {"thread_id": "guard"}})
    assert state["__interrupt__"] and state["needs_clarification"]
    assert not state["fetch_log"]


@pytest.mark.parametrize("method", ["tools", "schema"])
def test_bind_before_fallback(method: str) -> None:
    """Every fallback receives its own schema binding before the primary executes."""
    events = []

    class Adapter:
        """Record binding and invocation order in two distinct stages."""

        def __init__(self, index: int) -> None:
            """Record the provider's position in the configured order."""
            self.index = index

        def bind(self, _: object) -> RunnableLambda:
            """Capture binding before any fallback candidate is invoked."""
            events.append(("bind", self.index))

            def invoke(_: object) -> ParsedRequest:
                """Fail earlier providers to exercise the recorded fallback order."""
                events.append(("call", self.index))
                if self.index < 2:
                    raise TimeoutError
                return ParsedRequest(role="Data Analyst")

            return RunnableLambda(invoke)

        bind_tools = bind
        with_structured_output = bind

    providers = [(name, "test", Adapter(i)) for i, name in enumerate(("gemini", "groq", "nvidia"))]
    options = {"schema": ParsedRequest} if method == "schema" else {"tools": ["fake"]}
    _, receipt = get_model("intake", providers=providers, **options).invoke([])
    assert events == [(action, i) for action in ("bind", "call") for i in range(3)]
    assert receipt["provider"] == "nvidia"


def test_empty_retry_order() -> None:
    """Empty input first widens twice, then reaches aggregation with no Send."""
    state = {"relevant": [], "search_plan": {"min_relevant": 5}}
    assert [route_after_dedupe(state | {"retry_count": i}) for i in range(3)] == [
        "broaden_query",
        "broaden_query",
        "aggregate",
    ]


def test_two_inconclusive_rounds_end_in_assumptions(tmp_path: Path) -> None:
    """A specific-looking reply that still leaves ambiguity cannot create an endless loop."""
    from langgraph.types import Command

    graph = build_graph(model=FixtureModel(), search=fixture_tool(tmp_path))
    config = {"configurable": {"thread_id": "two"}, "recursion_limit": 150}
    start = graph.invoke({"raw_request": "Manager"}, config)
    assert start["__interrupt__"]
    second = graph.invoke(Command(resume=["a position", "some place"]), config)
    assert second["__interrupt__"][0].value["round"] == 2
    end = graph.invoke(Command(resume=["a different position"]), config)
    assert end["clarification_rounds"] == 2 and not end["needs_clarification"]
    assert "Unresolved scope" in end["brief_markdown"]


def test_tool_budget_and_artifact_split(tmp_path: Path) -> None:
    """Even an agent that keeps requesting pages stops at six per search round."""
    from langchain_core.messages import AIMessage, ToolMessage
    from talent_scout.config import MAX_CALLS

    class Persistent(FixtureModel):
        """Exercise the hard tool-call budget against a persistent model."""

        def bind_tools(self, tools: list) -> RunnableLambda:
            """Simulate a model that requests every page permitted by the budget."""

            def choose(history):
                page = 1 + sum(isinstance(m, ToolMessage) for m in history)
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": f"p{page}",
                            "name": "search_jobs",
                            "args": {"title": "Javascript Developer", "page": page},
                        }
                    ],
                )

            return RunnableLambda(choose)

    graph = build_graph(model=Persistent(), search=fixture_tool(tmp_path))
    state = graph.invoke(
        {"raw_request": "Javascript Developer"},
        {"configurable": {"thread_id": "budget"}, "recursion_limit": 150},
    )
    assert state["tool_calls_this_round"] == MAX_CALLS
    assert len(state["fetch_log"]) == MAX_CALLS * 3
    assert len(state["postings"]) == 1
    tools = [m for m in state["messages"] if isinstance(m, ToolMessage)]
    assert tools[0].artifact["rows"][0]["id"] == "adzuna:129698749"
    assert "salary_min" not in tools[0].content
    assert state["model_calls"][-1]["node"] == "write_brief"


def test_id_reducer_replay_is_idempotent() -> None:
    """Checkpoint replay or overlapping pages cannot increase the count of the same ID."""
    from talent_scout.state import merge_postings

    rows = [{"id": "A"}, {"id": "B"}]
    assert merge_postings(rows, rows) == rows
