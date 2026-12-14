from langgraph.types import Send
from .config import BATCH_SIZE, MAX_QUESTIONS, MAX_RETRIES, analysis_cap, max_tokens_per_run
from .model_usage import token_total
from .state import ScoutState


def route_after_intake(state: ScoutState) -> str:
    """Only incomplete requests with clarification budget left can pause."""
    if state["needs_clarification"] and state.get("clarification_rounds", 0) < MAX_QUESTIONS:
        return "clarify"
    return "plan_search"


def route_tool_call(state: ScoutState) -> str:
    """Execute proposed calls or pass the completed dialogue to deduplication."""
    return "fetch_tools" if state["messages"][-1].tool_calls else "normalize_dedupe"


def route_after_dedupe(state: ScoutState) -> str | list[Send]:
    """Try widening before the empty branch; an empty Send list cannot reach the writer."""
    rows = state["relevant"]
    plan = state["search_plan"]
    token_cap = max_tokens_per_run()
    if token_cap and token_total(state.get("model_calls", [])) >= token_cap:
        return "aggregate"
    if len(rows) < plan["min_relevant"] and state["retry_count"] < MAX_RETRIES:
        return "broaden_query"
    if not rows:
        return "aggregate"
    scope = {**state["parsed_request"], "title_variants": plan["title_variants"]}
    selected = rows[: analysis_cap()]
    return [
        Send(
            "analyze_batch",
            {
                "batch_id": f"batch-{i // BATCH_SIZE + 1}",
                "scope": scope,
                "rows": selected[i : i + BATCH_SIZE],
            },
        )
        for i in range(0, len(selected), BATCH_SIZE)
    ]
