"""Generate the assessment samples from the live providers. Run as python -m scripts.run_sample."""

import argparse
from pathlib import Path

from langchain_core.callbacks import get_usage_metadata_callback

from cli import drive, save_run
from talent_scout.config import missing_keys
from talent_scout.graph import build_graph

CASES = {
    "clear_data-analyst-bangalore": "Data analyst in Bangalore, India",
    "ambiguous_engineer-texas": "Engineer in Texas",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    case = parser.parse_args().case
    missing = missing_keys()
    if missing:
        parser.exit(2, "Set in .env: " + ", ".join(missing) + "\n")
    # This is the demo user's scripted clarification. All postings and model outputs are live.
    reply = "Software engineer, in Austin, Texas, United States."

    def answer(question):
        if case.startswith("clear"):
            raise RuntimeError(
                "The clear example unexpectedly paused. Review intake before publication."
            )
        print(question, reply)
        return reply

    with get_usage_metadata_callback() as usage:
        result = drive(build_graph(), CASES[case], ask=answer)
    if result["errors"] or not result["fetch_log"] or not result["market_stats"]["analysed"]:
        raise SystemExit(
            "Sample incomplete. Check provider access, scope, and quota before publishing."
        )
    if case.startswith("ambiguous") and not result["answers"]:
        raise SystemExit("Ambiguous example did not exercise clarification.")
    target = Path("samples") / case
    save_run(target, result, usage.usage_metadata)
    if result["answers"]:
        (target / "questions_and_answers.md").write_text(
            "# Clarification\n\n"
            + "\n\n".join(f"**{a['question']}**\n\n{a['answer']}" for a in result["answers"]),
            encoding="utf8",
        )
    print(f"Saved {target}")


if __name__ == "__main__":
    main()
