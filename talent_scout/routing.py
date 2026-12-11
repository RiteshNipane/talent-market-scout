from langgraph.types import Send
from .config import BATCH_SIZE, MAX_ANALYSED, MAX_RETRIES


def route_after_intake(state):
    return "clarify" if state["questions"] else "plan_search"


def route_tool_call(state):
    return "fetch_tools" if state["messages"][-1].tool_calls else "normalize_dedupe"


def route_after_fetch(state):
    rows = state["relevant"]
    source_failed = state.get("fetch_stopped") or (
        state.get("fetch_log") and state["fetch_log"][-1]["error"]
    )
    if (
        not source_failed
        and len(rows) < state["search_plan"]["min_relevant"]
        and state["retry_count"] < MAX_RETRIES
    ):
        return "broaden_search"
    rows = rows[:MAX_ANALYSED]
    if not rows:
        return "aggregate"
    return [
        Send("analyze_batch", {"scope": state["parsed_request"], "rows": rows[i : i + BATCH_SIZE]})
        for i in range(0, len(rows), BATCH_SIZE)
    ]
