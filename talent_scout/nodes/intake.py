from langchain_core.runnables import Runnable
import re
from ..config import COUNTRY_CURRENCY, MAX_QUESTIONS
from ..schemas import ParsedRequest
from ..llm import structured
from ..preferences import apply_currency_preference
from langgraph.config import get_store
from .intake_rules import GENERIC, INDIA_CITIES, fast_parse_request

VAGUE = {"any", "idk", "whatever", "anywhere", "i don't know", "unsure", ""}

INDIA_REGIONS = {"india", "karnataka", "telangana", "maharashtra", "tamil nadu"}


def correct_location_and_title(request: ParsedRequest, state: dict) -> None:
    """Keep a generic literal input and map Indian cities/regions when a provider guesses."""
    # On the first turn, a generic literal request cannot be made specific by a model guess.
    if not state["qa_pairs"]:
        raw = state.get("raw_request", "").strip()
        match = re.fullmatch(
            r"(engineer|manager|developer|analyst|scientist)(?:\s*(?:,|\bin\b)\s*(.+))?", raw, re.I
        )
        if match:
            request.role = match.group(1)
            request.location = match.group(2) or ""
    request.country = request.country.strip().lower()
    location = request.location.strip().casefold()
    if location in INDIA_CITIES or location in INDIA_REGIONS:
        request.country = "in"
    if location in INDIA_CITIES and request.location_scope == "unknown":
        request.location_scope = "city"


def questions_for(request: ParsedRequest) -> list[str]:
    """Ask only about fields that can materially change the supported-market search."""
    location = request.location.strip().casefold()
    questions = {}
    if not request.role.strip() or request.role.strip().lower() in GENERIC:
        questions["role"] = "Which role or specialism should I search for?"
    if not location or request.country not in COUNTRY_CURRENCY:
        questions["location"] = (
            "India searches use Jooble; supported international markets use Adzuna. "
            "Which supported country and city should I search? Adzuna markets include "
            "the US, UK, Canada, Australia, Germany, and France."
        )
    elif (
        request.location_scope in {"region", "country"} or location in INDIA_REGIONS
    ) and request.work_mode.lower() != "remote":
        if request.country == "in" or location in INDIA_REGIONS:
            questions["location"] = (
                "Which city in India should I focus on, or should I cover the whole region?"
            )
        else:
            questions["location"] = (
                f"Which city in {request.location}, or should I cover the broader area?"
            )
    for item in request.ambiguities:
        if item.field in {"role", "location", "country"}:
            questions.setdefault(item.field, item.suggested_question)
    return list(dict.fromkeys(questions.values()))[:3]


def parse_scope(state: dict, model: Runnable) -> tuple[ParsedRequest, list[dict], list[str], str]:
    """Use a browser parse only when supplied; otherwise call the server model."""
    receipts = []
    errors = []
    if state.get("local_intake"):
        return ParsedRequest.model_validate(state["local_intake"]), receipts, errors, "browser"
    fast_result = fast_parse_request(state.get("raw_request", ""), state.get("qa_pairs", []))
    if fast_result is not None:
        return fast_result, receipts, errors, "rules"
    try:
        request, receipt = structured(
            model,
            ParsedRequest,
            "Extract the hiring request using the clarification history. Use an empty string for "
            "unknown fields. India (country code 'in') uses Jooble. These Adzuna country codes "
            "are supported: us, gb, au, ca, de, fr, nl, be, at, ch, it, es, pl, sg, nz, za, br, mx. "
            "Use the two-letter code for the requested country. Preserve an unsupported country's "
            "code so validation can ask the user to choose a supported market. "
            "Flag missing or broad role and location. Optional fields never require clarification. "
            "Respect explicit region-wide and remote requests.",
            {
                "request": state.get("raw_request", ""),
                "current_scope": state.get("parsed_request", {}),
                "answers": state.get("qa_pairs", []),
            },
        )
        receipts.append(receipt)
        source = "llm"
    except Exception as exc:
        # An unavailable parser must not silently select a different labour market.
        request = ParsedRequest.model_validate(state.get("parsed_request", {}))
        errors.append(f"Intake unavailable ({type(exc).__name__}).")
        source = "llm"
    return request, receipts, errors, source


def intake(state: dict, model: Runnable) -> dict:
    """Parse hiring scope and emit the decision inputs for route_after_intake."""
    request, receipts, errors, source = parse_scope(state, model)
    notes = [f"intake: {source}"]
    last_prompts = state.get("questions", [])
    last_answers = state["qa_pairs"][-len(last_prompts) :] if last_prompts else []
    vague = bool(last_answers) and all(
        pair["answer"].strip().casefold() in VAGUE for pair in last_answers
    )
    if vague:
        request = ParsedRequest.model_validate(state["parsed_request"])
    correct_location_and_title(request, state)
    # User currency should persist across new graph threads, outside the working state.
    user_id = state.get("user_id")
    if user_id:
        request.currency = apply_currency_preference(get_store(), user_id, request.currency)
    prompts = questions_for(request)
    exhausted = state.get("clarification_rounds", 0) >= MAX_QUESTIONS
    if (prompts and exhausted) or vague or errors:
        notes.append(
            f"Unresolved scope. Using role '{request.role}' and "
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
