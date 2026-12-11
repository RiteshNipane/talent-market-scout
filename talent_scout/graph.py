from functools import partial

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langchain_openai import ChatOpenAI

from .llm import model_for
from .config import settings
from .nodes.analyze import analyze_batch
from .nodes.aggregate import aggregate
from .nodes.brief import write_brief
from .nodes.broaden import broaden_search
from .render import render
from .nodes.clarify import clarify
from .nodes.dedupe import normalize_dedupe
from .nodes.fetch import collect, fetch_agent
from .nodes.intake import intake
from .nodes.plan import plan_search, approve_plan
from .routing import route_after_intake, route_tool_call, route_after_fetch
from .state import ScoutState
from .tools.adzuna import make_search_tool


def build_graph(model=None, search=None, fast=None):
    names = settings() if model is None else None
    fast = fast or model or model_for("fast", 8192)
    fallback = model_for("fallback", 2048) if names and names["fallback"] else None
    model = model or model_for("strong", 2048)
    search = search or make_search_tool()
    builder = StateGraph(ScoutState)
    builder.add_node("intake", partial(intake, model=model))
    builder.add_node("clarify", clarify)
    builder.add_node("plan_search", partial(plan_search, model=model))
    builder.add_node("approve_plan", approve_plan)
    options = {"parallel_tool_calls": False} if isinstance(model, ChatOpenAI) else {}
    builder.add_node(
        "fetch_agent", partial(fetch_agent, bound=model.bind_tools([search], **options))
    )
    builder.add_node(
        "fetch_tools", ToolNode([search], handle_tool_errors="Invalid search arguments.")
    )
    builder.add_node("collect", collect)
    builder.add_node("normalize_dedupe", normalize_dedupe)
    builder.add_node("broaden_search", broaden_search)
    builder.add_node("analyze_batch", partial(analyze_batch, model=fast))
    builder.add_node("aggregate", aggregate)
    builder.add_node(
        "write_brief", partial(write_brief, model=model, fallback=fallback, model_names=names)
    )
    builder.add_node("render", render)
    builder.add_edge(START, "intake")
    builder.add_conditional_edges("intake", route_after_intake, ["clarify", "plan_search"])
    builder.add_edge("clarify", "intake")
    builder.add_conditional_edges(
        "plan_search",
        lambda state: "approve_plan" if state.get("require_plan_approval") else "fetch_agent",
        ["approve_plan", "fetch_agent"],
    )
    builder.add_edge("approve_plan", "fetch_agent")
    builder.add_conditional_edges(
        "fetch_agent", route_tool_call, ["fetch_tools", "normalize_dedupe"]
    )
    builder.add_edge("fetch_tools", "collect")
    builder.add_edge("collect", "fetch_agent")
    builder.add_conditional_edges(
        "normalize_dedupe", route_after_fetch, ["broaden_search", "analyze_batch", "aggregate"]
    )
    builder.add_edge("broaden_search", "fetch_agent")
    builder.add_edge("analyze_batch", "aggregate")
    builder.add_edge("aggregate", "write_brief")
    builder.add_edge("write_brief", "render")
    builder.add_edge("render", END)
    return builder.compile(checkpointer=MemorySaver())
