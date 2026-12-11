from ..llm import structured
from ..schemas import SearchPlan
from langgraph.types import interrupt


def plan_search(state, model):
    request = state["parsed_request"]
    errors = []
    try:
        plan = structured(
            model,
            SearchPlan,
            "Plan a job search. Pick concise equivalent titles for the requested role and seniority. "
            "Default to 30 days, target 100 and minimum 30. Keep the original geography.",
            request,
        )
    except Exception as exc:
        plan = SearchPlan(
            title_variants=[request["role"] or "Unspecified"],
            country=request["country"],
            where=request["location"],
        )
        errors.append(f"Used requested role as search plan after {type(exc).__name__}.")
    plan.country = request["country"]
    plan.where = request["location"]
    plan.min_relevant = min(plan.target_postings, plan.min_relevant)
    return {
        "search_plan": plan.model_dump(),
        "calls": 0,
        "messages": [],
        "retry_count": 0,
        "errors": errors,
    }


def approve_plan(state):
    plan = SearchPlan.model_validate(state["search_plan"])
    decision = interrupt({"kind": "plan", "plan": plan.model_dump()})
    # Only these fields are editable in the UI. The approved geographic market stays fixed.
    editable = {
        "title_variants",
        "where",
        "max_days_old",
        "distance",
        "min_relevant",
        "target_postings",
    }
    if not isinstance(decision, dict) or set(decision) - editable:
        raise ValueError("Resume plan review with the displayed editable fields.")
    updated = SearchPlan.model_validate(plan.model_dump() | decision)
    if updated.min_relevant > updated.target_postings:
        raise ValueError("The minimum cannot exceed the target.")
    return {
        "plan_approved": True,
        "search_plan": updated.model_dump(),
        "run_notes": [
            "User approved the search plan" + (" with edits." if updated != plan else ".")
        ],
    }
