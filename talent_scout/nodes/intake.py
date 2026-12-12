import re
from ..config import COUNTRY_CURRENCY, MAX_QUESTIONS
from ..schemas import ParsedRequest
from ..llm import structured

GENERIC = {"engineer", "manager", "developer", "analyst", "scientist"}
VAGUE = {"any", "idk", "whatever", "anywhere", "i don't know", "unsure", ""}


def intake(state: dict, model) -> dict:
    """Parse the current scope, then enforce deterministic ambiguity checks."""
    receipts = []
    notes = []
    errors = []
    try:
        request, receipt = structured(
            model,
            ParsedRequest,
            "Extract the hiring request using the clarification history. Use an empty string for "
            "unknown fields. Country is the Adzuna country code (UK=gb). Flag missing or broad "
            "role and location. Optional fields never require clarification. Respect explicit "
            "region-wide and remote requests.",
            {"request": state["raw_request"], "answers": state["qa_pairs"]},
        )
        receipts.append(receipt)
    except Exception as exc:
        # An unavailable parser must not silently select a different labour market.
        request = ParsedRequest.model_validate(state.get("parsed_request", {}))
        errors.append(f"Intake unavailable ({type(exc).__name__}).")
    # On the first turn, a generic literal request cannot be made specific by a model guess.
    if not state["qa_pairs"]:
        raw = state["raw_request"].strip()
        match = re.fullmatch(r"(engineer|manager|developer|analyst|scientist)(?:\s*(?:,|\bin\b)\s*(.+))?", raw, re.I)
        if match:
            request.role = match.group(1)
            request.location = match.group(2) or ""
    request.country = request.country.strip().lower()
    location = request.location.strip().casefold()
    if location in {"bangalore", "bengaluru"}:
        request.country = "in"
    if location == "india":
        request.country = "in"
    if location == "texas":
        request.country = "us"
    questions = {}
    if not request.role.strip() or request.role.strip().lower() in GENERIC:
        questions["role"] = "Which role or specialism should I search for?"
    if not location or request.country not in COUNTRY_CURRENCY:
        questions["location"] = "Which city and country should I search?"
    elif (request.location_scope in {"region", "country"} or location in {"texas", "usa","united states","india","uk","california"}) and request.work_mode.lower() != "remote":
        questions["location"] = "Which city should I focus on, or should I cover the whole region?"
    for item in request.ambiguities:
        if item.field in {"role", "location", "country"}:
            questions.setdefault(item.field, item.suggested_question)
    prompts = list(dict.fromkeys(questions.values()))[:3]
    last_answers = state["qa_pairs"][-len(state.get("questions", [])) :] if state["qa_pairs"] else []
    exhausted = state.get("clarification_rounds", 0) >= MAX_QUESTIONS
    vague = last_answers and all(
        pair["answer"].strip().casefold() in VAGUE for pair in last_answers
    )
    if prompts and (exhausted or vague):
        notes.append(
            f"Unresolved scope after clarification. Using role '{request.role}' and "
            f"location '{request.location}' as supplied. Missing role or unsupported country skips search."
        )
        prompts = []
    return {
        "parsed_request": request.model_dump(),
        "questions": prompts,
        "needs_clarification": bool(prompts),
        "model_calls": receipts,
        "run_notes": notes,
        "errors": errors,
    }
