import pytest
from langchain_core.runnables import RunnableLambda
from talent_scout.graph import build_graph
from talent_scout.llm import get_model
from talent_scout.routing import route_after_dedupe
from talent_scout.schemas import ParsedRequest
from tests.fakes import FixtureModel, fixture_tool


@pytest.mark.parametrize("text", ["Engineer, Texas", "Manager", "Developer, India"])
def test_guard_overrides_false_clear(text: str, tmp_path) -> None:
    """A model's invented domain or city must never erase literal ambiguity."""
    class Guess(FixtureModel):
        def with_structured_output(self, schema):
            if schema is ParsedRequest:
                return RunnableLambda(lambda _: ParsedRequest(role="Product Designer",location="Boston",country="us"))
            return super().with_structured_output(schema)
    graph = build_graph(model=Guess(), search=fixture_tool(tmp_path))
    state = graph.invoke({"raw_request": text},{"configurable":{"thread_id":"guard"}})
    assert state["__interrupt__"] and state["needs_clarification"]
    assert not state["fetch_log"]


@pytest.mark.parametrize("method",["tools","schema"])
def test_bind_before_fallback(method: str) -> None:
    """Every fallback receives its own schema binding before the primary executes."""
    events = []
    class Adapter:
        def __init__(self, index):
            self.index = index

        def bind(self, _):
            events.append(("bind", self.index))
            def invoke(_):
                events.append(("call", self.index))
                if self.index < 2:
                    raise TimeoutError
                return ParsedRequest(role="Data Analyst")
            return RunnableLambda(invoke)

        bind_tools = bind
        with_structured_output = bind
    providers = [(name,"test",Adapter(i)) for i,name in enumerate(("gemini","groq","nvidia"))]
    options = {"schema": ParsedRequest} if method == "schema" else {"tools":["fake"]}
    _, receipt = get_model("intake",providers=providers,**options).invoke([])
    assert events == [(action,i) for action in ("bind","call") for i in range(3)]
    assert receipt["provider"] == "nvidia"


def test_empty_retry_order() -> None:
    """Empty input first widens twice, then reaches aggregation with no Send."""
    state = {"relevant":[],"search_plan":{"min_relevant":5}}
    assert [route_after_dedupe(state | {"retry_count":i}) for i in range(3)] == [
        "broaden_query","broaden_query","aggregate"]
