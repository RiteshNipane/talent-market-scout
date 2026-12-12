"""Extract structured facts independently for one Send payload."""

from langchain_core.runnables import Runnable

from ..llm import structured
from ..prompts import ANALYZE_BATCH
from ..schemas import BatchAnalysis


def analyze_batch(task: dict, model: Runnable) -> dict:
    """Keep valid in-scope IDs even when the provider omits a posting."""
    rows = task["rows"]
    batch_id = task["batch_id"]
    evidence = [
        {k: row.get(k, "") for k in ("id", "title", "company", "location")}
        | {"snippet": row.get("description", "")[:1800]}
        for row in rows
    ]
    try:
        parsed, receipt = structured(
            model,
            BatchAnalysis,
            ANALYZE_BATCH,
            {"batch_id": batch_id, "scope": task["scope"], "postings": evidence},
        )
    except Exception as exc:
        return {
            "errors": [
                f"Batch {batch_id} failed ({type(exc).__name__}); {len(rows)} postings unanalysed."
            ]
        }
    accepted = {}
    allowed = {row["id"] for row in rows}
    for item in parsed.results:
        if item.id in allowed:
            accepted.setdefault(item.id, item.model_dump())
    missing = len(allowed) - len(accepted)
    return {
        "model_calls": [receipt],
        "batch_analyses": [{"batch_id": batch_id, "results": list(accepted.values())}],
        "run_notes": [f"Batch {batch_id} omitted {missing} postings."] if missing else [],
    }
