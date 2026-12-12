"""Generate the assessment samples from the live providers. Run as python -m scripts.run_sample."""

import argparse
import logging
import os
from pathlib import Path

from langchain_core.callbacks import get_usage_metadata_callback

from talent_scout.cli import drive, save_run
from talent_scout.config import missing_keys, offline_enabled
from talent_scout.graph import build_graph
from talent_scout.tools.search import SOURCE_ADAPTERS

CASES = {
    "clear_data-analyst-bangalore": "Data analyst in Bangalore, India",
    "ambiguous_engineer-texas": "Engineer in Texas",
}


def main() -> None:
    """Export only a completed live run with the expected clarification behavior."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    case = parser.parse_args().case
    if offline_enabled():
        parser.exit(2, "OFFLINE=1 cannot generate a live sample.\n")
    if "jooble" not in SOURCE_ADAPTERS:
        parser.exit(2, "Live Jooble samples require a verified Jooble adapter.\n")
    # A fallback or a cache-only rehearsal cannot satisfy the Jooble submission.
    os.environ["JOBS_SOURCE"] = "jooble"
    missing = missing_keys()
    if missing:
        parser.exit(2, "Set in .env: " + ", ".join(missing) + "\n")
    # This is the demo user's scripted clarification. All postings and model outputs are live.
    reply = "Software engineer, in Austin, Texas, United States."

    def answer(question: str) -> str:
        """Provide the documented clarification for the Texas case."""
        if case.startswith("clear"):
            raise RuntimeError(
                "The clear example unexpectedly paused. Review intake before publication."
            )
        logging.info("%s %s", question, reply)
        return reply

    with get_usage_metadata_callback() as usage:
        result = drive(build_graph(), CASES[case], ask=answer)
    if result["errors"] or not result["fetch_log"] or not result["market_stats"]["analysed"]:
        raise SystemExit(
            "Sample incomplete. Check provider access, scope, and quota before publishing."
        )
    if case.startswith("ambiguous") and not result["qa_pairs"]:
        raise SystemExit("Ambiguous example did not exercise clarification.")
    pages = result["fetch_log"]
    if any(p.get("source") != "jooble" for p in pages) or not any(
        p["http_attempts"] for p in pages
    ):
        raise SystemExit("Sample requires a live Jooble search for this market.")
    target = Path("samples") / case
    save_run(target, result, usage.usage_metadata)
    if result["qa_pairs"]:
        (target / "questions_and_answers.md").write_text(
            "# Clarification\n\n"
            + "\n\n".join(f"**{a['question']}**\n\n{a['answer']}" for a in result["qa_pairs"]),
            encoding="utf8",
        )
    logging.info("Saved %s", target)


if __name__ == "__main__":
    main()
