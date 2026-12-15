from operator import add
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


def merge_postings(previous: list[dict], incoming: list[dict]) -> list[dict]:
    """Combine page results by stable source ID in first-seen order."""
    # Preserve first-seen order so repeated pages give stable evidence IDs.
    by_id = {row["id"]: row for row in previous}
    for row in incoming:
        by_id.setdefault(row["id"], row)
    return list(by_id.values())


class ScoutState(TypedDict, total=False):
    """Scalar fields replace their previous value unless a reducer is specified.

    raw_request is the opening text. parsed_request is the validated intake as JSON.
    local_intake is the optional browser-side intake result. questions holds the
    current prompts. qa_pairs appends question/answer pairs.
    clarification_rounds counts completed pauses. search_plan is the current scope.
    messages is the current round's compact tool conversation. tool_calls_this_round counts its calls.
    fetch_stopped marks the fetch loop as ended. postings merges pages by source ID.
    unique_count includes irrelevant listings.
    relevant is the filtered, deduplicated list. fetch_log appends page audit records.
    run_notes and errors append assumptions and failures across the entire run.
    retry_count counts graph widenings, distinct from transport retries.
    batch_analyses appends independent Send outputs at the fan-in barrier.
    market_stats holds computed indicators and their per-posting evidence ledger.
    brief and brief_markdown hold the validated report and its deterministic rendering.
    require_plan_approval enables the review pause. plan_approved records the decision.
    user_id identifies the requester. needs_clarification gates the pause.
    thin_data marks limited coverage. plan_edits contains approved overrides.
    brief_json is the export. model_calls appends actual provider/model receipts.
    add_messages reconciles message IDs across steps; each round clears its old dialogue.
    """

    # 1. Request and intake
    user_id: str
    raw_request: str
    local_intake: dict
    parsed_request: dict
    needs_clarification: bool

    # 2. Clarification pause
    questions: list[str]
    qa_pairs: Annotated[list[dict], add]
    clarification_rounds: int

    # 3. Search plan and review pause
    search_plan: dict
    require_plan_approval: bool
    plan_approved: bool
    plan_edits: dict

    # 4. Fetch loop
    messages: Annotated[list[BaseMessage], add_messages]
    tool_calls_this_round: int
    fetch_stopped: bool
    postings: Annotated[list[dict], merge_postings]
    unique_count: int
    relevant: list[dict]
    fetch_log: Annotated[list[dict], add]
    retry_count: int

    # 5. Analysis and report
    batch_analyses: Annotated[list[dict], add]
    market_stats: dict
    thin_data: bool
    brief: dict
    brief_markdown: str
    brief_json: str

    # 6. Run records
    run_notes: Annotated[list[str], add]
    errors: Annotated[list[str], add]
    model_calls: Annotated[list[dict], add]
