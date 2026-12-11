from operator import add
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage


def merge_postings(previous: list[dict], incoming: list[dict]) -> list[dict]:
    # Preserve first-seen order so repeated pages give stable evidence IDs.
    by_id = {row["id"]: row for row in previous}
    for row in incoming:
        by_id.setdefault(row["id"], row)
    return list(by_id.values())


class ScoutState(TypedDict, total=False):
    """Scalar fields replace their previous value unless a reducer is specified.

    raw_request is the opening text. parsed_request is the validated intake as JSON.
    questions holds the current prompts. answers appends question/answer pairs.
    clarification_rounds counts completed pauses. search_plan is the current scope.
    messages is the current round's compact tool conversation. calls counts its calls.
    postings merges pages by source ID. unique_count includes irrelevant listings.
    relevant is the filtered, deduplicated list. fetch_log appends page audit records.
    run_notes and errors append assumptions and failures across the entire run.
    retry_count counts graph widenings, distinct from transport retries.
    batch_results appends independent Send outputs at the fan-in barrier.
    market_stats holds computed indicators and their per-posting evidence ledger.
    brief and brief_markdown hold the validated report and its deterministic rendering.
    require_plan_approval enables the review pause. plan_approved records the decision.
    fetch_stopped ends search after missing scope or a model outage.
    """

    raw_request: str
    parsed_request: dict
    questions: list[str]
    answers: Annotated[list[dict], add]
    clarification_rounds: int
    search_plan: dict
    messages: list[BaseMessage]
    calls: int
    postings: Annotated[list[dict], merge_postings]
    relevant: list[dict]
    unique_count: int
    fetch_log: Annotated[list[dict], add]
    run_notes: Annotated[list[str], add]
    errors: Annotated[list[str], add]
    retry_count: int
    batch_results: Annotated[list[dict], add]
    market_stats: dict
    brief: dict
    brief_markdown: str
    require_plan_approval: bool
    plan_approved: bool
    fetch_stopped: bool
