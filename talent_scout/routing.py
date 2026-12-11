def route_after_intake(state):
    return "clarify" if state["questions"] else "plan_search"


def route_tool_call(state):
    return "fetch_tools" if state["messages"][-1].tool_calls else "normalize_dedupe"
