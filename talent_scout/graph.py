from functools import partial

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from typing import Any
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.base import BaseStore
from langchain_core.tools import BaseTool

from .llm import get_model
from .config import offline_enabled
from .schemas import ParsedRequest, SearchPlan, BatchAnalysis, MarketBrief
from .nodes.analyze_batch import analyze_batch
from .nodes.aggregate import aggregate
from .nodes.write_brief import write_brief
from .nodes.broaden import broaden_query
from .nodes.clarify import clarify
from .nodes.dedupe import normalize_dedupe
from .nodes.fetch import fetch_agent
from .nodes.intake import intake
from .nodes.plan import plan_search
from .nodes.approve import approve_plan
from .routing import route_after_intake, route_tool_call, route_after_dedupe
from .state import ScoutState
from .tools.search import make_search_tool
from .preferences import get_checkpointer, get_preference_store


def build_graph(
    checkpointer: BaseCheckpointSaver | None = None,
    require_plan_approval: bool = False,
    *,
    model: Any = None,
    search: BaseTool | None = None,
    store: BaseStore | None = None,
    offline: bool = False,
) -> CompiledStateGraph:
    """Compile a resumable graph; offline callers replace only external boundaries."""
    offline = offline or offline_enabled()
    if offline and model is None:
        from .offline import FixtureModel

        model = FixtureModel()
    providers = [("fixture", "recorded-demo", model)] if model is not None else None
    search = search or make_search_tool(offline=offline)
    builder = StateGraph(ScoutState)
    for name, node, schema in [
        ("intake", intake, ParsedRequest),
        ("plan_search", plan_search, SearchPlan),
        ("analyze_batch", analyze_batch, BatchAnalysis),
        ("write_brief", write_brief, MarketBrief),
    ]:
        bound = get_model(name, schema=schema, providers=providers)
        builder.add_node(name, partial(node, model=bound))
    agent = get_model("fetch_agent", tools=[search], providers=providers)
    builder.add_node("fetch_agent", partial(fetch_agent, bound=agent))
    builder.add_node(
        "fetch_tools", ToolNode([search], handle_tool_errors="Invalid search arguments.")
    )
    builder.add_node("clarify", clarify)
    builder.add_node("approve_plan", partial(approve_plan, required=require_plan_approval))
    builder.add_node("normalize_dedupe", normalize_dedupe)
    builder.add_node("broaden_query", broaden_query)
    builder.add_node("aggregate", aggregate)
    add_edges(builder)
    # Preferences live in the Store, separate from per-thread graph checkpoints.
    return builder.compile(
        checkpointer=checkpointer or get_checkpointer() or MemorySaver(),
        store=store if store is not None else get_preference_store(),
    )


def add_edges(builder: StateGraph) -> None:
    """Keep every routing decision visible in the exported graph."""
    builder.add_edge(START, "intake")
    builder.add_conditional_edges("intake", route_after_intake, ["clarify", "plan_search"])
    builder.add_edge("clarify", "intake")
    builder.add_edge("plan_search", "approve_plan")
    builder.add_edge("approve_plan", "fetch_agent")
    builder.add_conditional_edges(
        "fetch_agent", route_tool_call, ["fetch_tools", "normalize_dedupe"]
    )
    builder.add_edge("fetch_tools", "fetch_agent")
    builder.add_conditional_edges(
        "normalize_dedupe", route_after_dedupe, ["broaden_query", "analyze_batch", "aggregate"]
    )
    builder.add_edge("broaden_query", "fetch_agent")
    builder.add_edge("analyze_batch", "aggregate")
    builder.add_edge("aggregate", "write_brief")
    builder.add_edge("write_brief", END)
