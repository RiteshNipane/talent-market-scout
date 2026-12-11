from functools import partial

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from .llm import model_for
from .nodes.clarify import clarify
from .nodes.dedupe import normalize_dedupe
from .nodes.fetch import collect, fetch_agent
from .nodes.intake import intake
from .nodes.plan import plan_search
from .routing import route_after_intake, route_tool_call
from .state import ScoutState
from .tools.adzuna import make_search_tool


def build_graph(model=None, search=None):
    model = model or model_for("strong", 2048)
    search = search or make_search_tool()
    builder = StateGraph(ScoutState)
    builder.add_node("intake", partial(intake, model=model))
    builder.add_node("clarify", clarify)
    builder.add_node("plan_search", partial(plan_search, model=model))
    builder.add_node("fetch_agent", partial(fetch_agent, bound=model.bind_tools([search])))
    builder.add_node("fetch_tools", ToolNode([search], handle_tool_errors="Invalid search arguments."))
    builder.add_node("collect", collect)
    builder.add_node("normalize_dedupe", normalize_dedupe)
    builder.add_edge(START, "intake")
    builder.add_conditional_edges("intake", route_after_intake, ["clarify", "plan_search"])
    builder.add_edge("clarify", "intake")
    builder.add_edge("plan_search", "fetch_agent")
    builder.add_conditional_edges("fetch_agent", route_tool_call, ["fetch_tools", "normalize_dedupe"])
    builder.add_edge("fetch_tools", "collect")
    builder.add_edge("collect", "fetch_agent")
    builder.add_edge("normalize_dedupe", END)
    return builder.compile(checkpointer=MemorySaver())
