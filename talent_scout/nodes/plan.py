from langchain_core.runnables import Runnable
from ..llm import structured
from ..schemas import SearchPlan


def plan_search(state: dict, model: Runnable) -> dict:
    """Ask for equivalent titles while preserving the country chosen at intake."""
    request = state["parsed_request"]
    receipts = []
    errors = []
    try:
        plan, receipt = structured(
            model,
            SearchPlan,
            "Plan a job search. Pick concise equivalent titles for the requested role and seniority. "
            "Default to 30 days, target 100 and minimum 30. Keep the original geography.",
            request,
        )
        receipts.append(receipt)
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
        "tool_calls_this_round": 0,
        "messages": [],
        "retry_count": 0,
        "model_calls": receipts,
        "errors": errors,
    }
