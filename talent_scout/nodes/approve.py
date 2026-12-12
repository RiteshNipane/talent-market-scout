from langgraph.types import interrupt
from ..schemas import SearchPlan


def approve_plan(state: dict, required: bool = False) -> dict:
    """Review the initial plan only when the client requested approval."""
    if not required and not state.get("require_plan_approval"):
        return {}
    plan = state["search_plan"]
    changes = interrupt({"kind": "plan", "plan": plan})
    editable = set(SearchPlan.model_fields) - {"country"}
    if not isinstance(changes, dict) or set(changes) - editable:
        raise ValueError("Use a mapping of editable plan fields.")
    updated = SearchPlan.model_validate(plan | changes)
    if updated.min_relevant > updated.target_postings:
        raise ValueError("Minimum relevant postings exceeds target.")
    return {"plan_approved": True, "plan_edits": changes, "search_plan": updated.model_dump()}
