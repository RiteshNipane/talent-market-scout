import re
from langchain_core.messages import RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from ..config import MAX_RETRIES


def broaden_query(state: dict) -> dict:
    """Spend one widening attempt and start an independent tool dialogue."""
    plan = state["search_plan"].copy()
    round_no = state.get("retry_count", 0) + 1
    titles = plan["title_variants"]
    if round_no == 1:
        simpler = [
            re.sub(r"\b(senior|sr|junior|jr|lead|principal|staff)\b\.?", "", t, flags=re.I).strip()
            for t in titles
        ]
        synonyms = {
            "software engineer": "software developer",
            "data analyst": "analytics analyst",
            "javascript developer": "javascript engineer",
        }
        plan["title_variants"] = list(
            dict.fromkeys(
                titles
                + [s for s in simpler if s]
                + [synonyms[t.lower()] for t in simpler if t.lower() in synonyms]
            )
        )[:10]
        plan["max_days_old"] = min(180, plan["max_days_old"] + 30)
    else:
        plan["distance"] = min(100, max(50, plan["distance"] * 2))
        plan["max_days_old"] = min(180, plan["max_days_old"] + 60)
    note = (
        f"Search widening {round_no}/{MAX_RETRIES}: {', '.join(plan['title_variants'])}, "
        f"{plan['max_days_old']} days, {plan['distance']} km around {plan['where']}."
    )
    return {
        "retry_count": round_no,
        "search_plan": plan,
        "tool_calls_this_round": 0,
        "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES)],
        "run_notes": [note],
    }
