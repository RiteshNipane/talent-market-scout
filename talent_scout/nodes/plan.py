from ..llm import structured
from ..schemas import SearchPlan


def plan_search(state, model):
    request = state["parsed_request"]
    plan = structured(model, SearchPlan,
        "Plan a job search. Pick concise equivalent titles for the requested role and seniority. "
        "Default to 30 days, target 100 and minimum 30. Keep the original geography.", request)
    plan.country = request["country"]
    plan.where = request["location"]
    plan.min_relevant = min(plan.target_postings, plan.min_relevant)
    return {"search_plan": plan.model_dump(), "calls": 0, "messages": [], "retry_count": 0}
