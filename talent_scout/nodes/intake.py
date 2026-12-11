from ..config import COUNTRY_CURRENCY, MAX_QUESTIONS
from ..schemas import ParsedRequest
from ..llm import structured

GENERIC = {"engineer", "manager", "developer", "analyst"}
VAGUE = {"any", "idk", "whatever", "anywhere", "i don't know", "unsure", ""}


def intake(state, model):
    request = structured(model, ParsedRequest,
        "Extract the hiring request using the clarification history. Use an empty string for "
        "unknown fields. Country is the Adzuna country code (UK=gb). Flag missing or broad "
        "role and location. Optional fields never require clarification. Respect explicit "
        "region-wide and remote requests.", {"request": state["raw_request"], "answers": state["answers"]})
    request.country = request.country.strip().lower()
    location = request.location.strip().casefold()
    if location in {"bangalore", "bengaluru"}:
        request.country = "in"
    questions = {}
    if not request.role.strip() or request.role.strip().lower() in GENERIC:
        questions["role"] = "Which role or specialism should I search for?"
    if not location or request.country not in COUNTRY_CURRENCY:
        questions["location"] = "Which city and country should I search?"
    elif request.location_scope in {"region", "country"} and request.work_mode.lower() != "remote":
        questions["location"] = "Which city should I focus on, or should I cover the whole region?"
    for item in request.ambiguities:
        if item.field in {"role", "location", "country"}:
            questions.setdefault(item.field, item.suggested_question)
    prompts = list(dict.fromkeys(questions.values()))[:3]
    last_answers = state["answers"][-len(state.get("questions", [])):] if state["answers"] else []
    exhausted = state.get("clarification_rounds", 0) >= MAX_QUESTIONS
    vague = last_answers and all(pair["answer"].strip().casefold() in VAGUE for pair in last_answers)
    notes = []
    if prompts and (exhausted or vague):
        notes.append(f"Unresolved scope after clarification. Using role '{request.role}' and "
                     f"location '{request.location}' as supplied. Missing role or unsupported country skips search.")
        prompts = []
    return {"parsed_request": request.model_dump(), "questions": prompts, "run_notes": notes}
