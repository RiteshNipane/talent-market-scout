"""Extract structured facts independently for one Send payload."""

from langchain_core.runnables import Runnable

from ..analysis_cache import get_analysis, set_analysis
from ..config import (
    analysis_cache_enabled,
    analyze_title_filter_enabled,
    snippet_max_chars,
)
from ..llm import structured
from ..prompts import ANALYZE_BATCH
from ..schemas import BatchAnalysis, PostingAnalysis
from .dedupe import words


def title_matches_scope(row: dict, scope: dict) -> bool:
    """Use the same inexpensive token containment rule as search deduplication."""
    if not row.get("title"):
        return True
    variants = scope.get("title_variants") or [scope.get("role", "")]
    title_words = set(words(row["title"]))
    return any(
        (variant_words := set(words(variant))) and variant_words <= title_words
        for variant in variants
    )


def analysis_evidence(rows: list[dict], max_chars: int) -> list[dict]:
    """Send only named fields and a bounded description snippet to the model."""
    return [
        {key: row.get(key, "") for key in ("id", "title", "company", "location")}
        | {"snippet": (row.get("description") or "")[:max_chars]}
        for row in rows
    ]


def analyze_batch(task: dict, model: Runnable) -> dict:
    """Reuse saved facts and keep valid in-scope IDs when a provider omits a posting."""
    rows = task["rows"]
    batch_id = task["batch_id"]
    scope = task["scope"]
    dropped = 0
    if analyze_title_filter_enabled():
        matched = [row for row in rows if title_matches_scope(row, scope)]
        dropped = len(rows) - len(matched)
        rows = matched
    cached = {}
    pending = rows
    role = scope.get("role", "")
    if analysis_cache_enabled():
        for row in rows:
            result = get_analysis(row["id"], role)
            if result is not None:
                try:
                    cached[row["id"]] = PostingAnalysis.model_validate(result).model_dump()
                except Exception:
                    # Bad or old cache records are treated as misses and safely re-analysed.
                    continue
        pending = [row for row in rows if row["id"] not in cached]
    notes = []
    if dropped:
        notes.append(f"Title filter dropped {dropped} postings before analysis.")
    if cached:
        notes.append(f"analyze_batch posting cache hits: {len(cached)}.")
    if not pending:
        cache_receipt = {
            "node": "analyze_batch",
            "provider": "posting_cache",
            "model": "posting-analysis-cache",
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_hit": True,
            "cache_hits": len(cached),
        }
        return {
            "model_calls": [cache_receipt] if cached else [],
            "batch_analyses": [{"batch_id": batch_id, "results": list(cached.values())}],
            "run_notes": notes,
        }
    evidence = analysis_evidence(pending, snippet_max_chars())
    try:
        parsed, receipt = structured(
            model,
            BatchAnalysis,
            ANALYZE_BATCH,
            {"batch_id": batch_id, "scope": scope, "postings": evidence},
        )
    except Exception as exc:
        return {
            "errors": [
                f"Batch {batch_id} failed ({type(exc).__name__}); {len(pending)} postings unanalysed."
            ],
            "run_notes": notes,
        }
    accepted = dict(cached)
    allowed = {row["id"] for row in pending}
    for item in parsed.results:
        if item.id in allowed:
            accepted.setdefault(item.id, item.model_dump())
            if analysis_cache_enabled():
                set_analysis(item.id, role, accepted[item.id])
    missing = len(allowed) - sum(posting_id in accepted for posting_id in allowed)
    if cached:
        receipt["analysis_cache_hits"] = len(cached)
    if missing:
        notes.append(f"Batch {batch_id} omitted {missing} postings.")
    return {
        "model_calls": [receipt],
        "batch_analyses": [{"batch_id": batch_id, "results": list(accepted.values())}],
        "run_notes": notes,
    }
