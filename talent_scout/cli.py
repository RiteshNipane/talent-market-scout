import argparse
from collections.abc import Callable
from langgraph.graph.state import CompiledStateGraph
import json
import logging
import os
import sys
from pathlib import Path
from uuid import uuid4

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.types import Command

from talent_scout.config import CONCURRENCY, missing_keys, offline_enabled
from talent_scout.graph import build_graph
from talent_scout.model_usage import format_token_usage_table
from talent_scout.tools.diagnostics import format_run_log


def drive(graph: CompiledStateGraph, request: str, ask: Callable[[str], str] = input) -> dict:
    """Resume every clarification on the thread that asked the questions."""
    config = {
        "configurable": {"thread_id": uuid4().hex},
        "recursion_limit": 150,
        "max_concurrency": CONCURRENCY,
    }
    command = {"raw_request": request, "user_id": "cli"}
    while True:
        for update in graph.stream(command, config, stream_mode="updates"):
            for name in update:
                if name != "__interrupt__":
                    logging.info("Completed %s", name)
        snapshot = graph.get_state(config)
        if not snapshot.interrupts:
            return snapshot.values
        pause = snapshot.interrupts[0].value
        command = Command(resume=[ask(q + " ") for q in pause["questions"]])


def main() -> None:
    """Run a live request or a clearly labelled historical example."""
    parser = argparse.ArgumentParser(description="Scout hiring demand from job postings.")
    parser.add_argument("request")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use cached postings or the local Bangalore India fixture with a scripted model.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass the local model response cache for this process.",
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help="Limit analysis to 60 postings for a quicker demo run.",
    )
    args = parser.parse_args()
    if args.no_cache:
        os.environ["LLM_CACHE"] = "0"
    if args.dev:
        os.environ["DEV_MODE"] = "1"
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.offline or offline_enabled():
        sys.stdout.write("OFFLINE REPLAY | cached postings or historical fixture, scripted model\n")
        result = drive(build_graph(offline=True), args.request)
        folder = Path("runs") / "offline" / result["brief"]["metadata"]["run_id"]
        save_run(folder, result, {})
        sys.stdout.write(result["brief_markdown"])
        logging.info("Model token usage\n%s", format_token_usage_table(result["model_calls"]))
        logging.info("Saved offline report and evidence in %s", folder)
        return
    missing = missing_keys()
    if missing:
        parser.exit(2, "Set these variables in .env: " + ", ".join(missing) + "\n")
    with get_usage_metadata_callback() as usage:
        try:
            result = drive(build_graph(), args.request)
        except ValueError as exc:
            parser.exit(2, f"Cannot start Scout: {exc}\n")
    folder = Path("runs") / result["brief"]["metadata"]["run_id"]
    save_run(folder, result, usage.usage_metadata)
    sys.stdout.write(result["brief_markdown"])
    logging.info("Model token usage\n%s", format_token_usage_table(result["model_calls"]))
    logging.info("Saved report and evidence in %s", folder)


def save_run(folder: Path, state: dict, usage: dict) -> None:
    """Write a report and its audit evidence together under the caller-selected run folder."""
    folder.mkdir(parents=True, exist_ok=True)
    report = state["brief"] | {
        "market_stats": state["market_stats"],
        "token_usage": usage,
        "model_calls": state["model_calls"],
    }
    (folder / "brief.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8"
    )
    (folder / "brief.md").write_text(state["brief_markdown"], encoding="utf8")
    (folder / "run_log.md").write_text(
        format_run_log(
            state.get("fetch_log", []),
            status="COMPLETE",
            errors=state.get("errors", []),
            model_calls=state.get("model_calls", []),
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
