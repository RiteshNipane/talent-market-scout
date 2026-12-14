"""Generate the assessment samples from the live providers. Run as python -m scripts.run_sample."""

import argparse
import json
import logging
import os
from pathlib import Path

from langchain_core.callbacks import get_usage_metadata_callback

from talent_scout.cli import drive, save_run
from talent_scout.config import missing_keys, offline_enabled
from talent_scout.graph import build_graph
from talent_scout.tools.diagnostics import (
    format_attempt_table,
    format_run_log,
    redact_secrets,
    sanitize_fetch_log,
    scrub,
)
from talent_scout.tools.search import SOURCE_ADAPTERS

CASES = {
    "clear_data-analyst-bangalore": "Data analyst in Bangalore, India",
    "ambiguous_engineer-india": "Engineer, India",
}


def default_answer(question: str) -> str:
    """Supply the documented India answers when running non-interactively."""
    return "ai/ml engineer" if "role" in question.lower() else "Mumbai"


def validate_sample(case: str, result: dict, *, credentials: dict | None = None) -> list[str]:
    """Enforce live Jooble provenance and sample completeness without weakening checks."""
    reasons: list[str] = []
    pages = result.get("fetch_log") or []
    if not pages:
        reasons.append("No fetch attempts were recorded in fetch_log.")
    if result.get("errors"):
        cleaned = "; ".join(scrub(err, credentials) for err in result["errors"])
        reasons.append(f"Run recorded errors: {cleaned}")
    if not (result.get("market_stats") or {}).get("analysed"):
        reasons.append("Sample incomplete: 0 postings were analysed.")
    if not result.get("postings"):
        reasons.append("Sample is missing saved source postings for an independent audit.")
    if case.startswith("ambiguous") and not result.get("qa_pairs"):
        reasons.append("Ambiguous example did not exercise clarification.")
    if pages and any(p.get("source") != "jooble" for p in pages):
        sources = ", ".join(sorted({str(p.get("source", "unknown")) for p in pages}))
        reasons.append(
            f"Sample requires a live Jooble search for this market (final source: {sources})."
        )
    elif pages and not any(p.get("http_attempts") for p in pages):
        reasons.append(
            "Sample requires a live Jooble search for this market (0 live HTTP attempts; cache only)."
        )
    return reasons


def export_sample(
    case: str,
    result: dict,
    usage: dict,
    target: Path,
    *,
    credentials: dict | None = None,
) -> None:
    """Export a valid sample or write INCOMPLETE diagnostics and explain every refusal reason."""
    reasons = validate_sample(case, result, credentials=credentials)
    if reasons:
        target.mkdir(parents=True, exist_ok=True)
        clean_log = sanitize_fetch_log(result.get("fetch_log") or [], credentials)
        clean_errors = [scrub(e, credentials) for e in result.get("errors") or []]
        clean_reasons = [scrub(r, credentials) for r in reasons]
        incomplete_payload = {
            "status": "INCOMPLETE",
            "case": case,
            "reasons": clean_reasons,
            "errors": clean_errors,
            "fetch_log": clean_log,
        }
        (target / "fetch_log.json").write_text(
            json.dumps(incomplete_payload, indent=2, ensure_ascii=False),
            encoding="utf8",
        )
        (target / "run_log.md").write_text(
            format_run_log(
                clean_log,
                status="INCOMPLETE",
                case=case,
                reasons=clean_reasons,
                errors=clean_errors,
                credentials=credentials,
                model_calls=result.get("model_calls", []),
            ),
            encoding="utf8",
        )
        table = format_attempt_table(clean_log, credentials)
        print(f"Sample export refused ({case}) — marked INCOMPLETE:")
        for reason in clean_reasons:
            print(f"- {reason}")
        print()
        print(table)
        raise SystemExit("Sample export refused (INCOMPLETE): " + "; ".join(clean_reasons))

    (target / "fetch_log.json").unlink(missing_ok=True)
    save_run(target, result, usage)
    brief_path = target / "brief.json"
    brief = json.loads(brief_path.read_text(encoding="utf8"))
    brief["source_postings"] = [
        {
            "id": row["id"],
            "source": row.get("source", ""),
            "title": redact_secrets(row.get("title"), credentials),
            "company": redact_secrets(row.get("company"), credentials),
            "location": redact_secrets(row.get("location"), credentials),
            # Dedupe compares this same 160-character prefix; keep enough for a replay.
            "description": redact_secrets(row.get("description", "")[:160], credentials),
        }
        for row in result["postings"]
    ]
    brief["fetch_pages"] = [
        {
            "source": page.get("source", ""),
            "title": redact_secrets(page.get("title"), credentials),
            "page": page.get("page"),
            "raw": page.get("raw", 0),
            "posting_ids": list(page.get("posting_ids", [])),
        }
        for page in result.get("fetch_log", [])
    ]
    brief_path.write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf8")
    if result.get("qa_pairs"):
        (target / "questions_and_answers.md").write_text(
            "# Clarification\n\n"
            + "\n\n".join(f"**{a['question']}**\n\n{a['answer']}" for a in result["qa_pairs"]),
            encoding="utf8",
        )


def main() -> None:
    """Export only a completed live run with the expected clarification behavior."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Prompt on stdin for clarification answers instead of using the scripted reply.",
    )
    args = parser.parse_args()
    case = args.case
    if offline_enabled():
        parser.exit(2, "OFFLINE=1 cannot generate a live sample.\n")
    if "jooble" not in SOURCE_ADAPTERS:
        parser.exit(2, "Live Jooble samples require the Jooble adapter.\n")
    # A fallback or a cache-only rehearsal cannot satisfy the Jooble submission.
    os.environ["JOBS_SOURCE"] = "jooble"
    missing = missing_keys()
    if missing:
        parser.exit(2, "Set in .env: " + ", ".join(missing) + "\n")

    def answer(question: str) -> str:
        """Provide the documented clarification for the ambiguous India case."""
        if case.startswith("clear"):
            raise RuntimeError(
                "The clear example unexpectedly paused. Review intake before publication."
            )
        reply = input(question).strip() if args.interactive else default_answer(question)
        logging.info("%s %s", question, reply)
        return reply

    with get_usage_metadata_callback() as usage:
        result = drive(build_graph(), CASES[case], ask=answer)
    target = Path("samples") / case
    export_sample(case, result, usage.usage_metadata, target)
    logging.info("Saved %s", target)


if __name__ == "__main__":
    main()
