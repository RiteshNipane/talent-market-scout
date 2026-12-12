import argparse
import json
import logging
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from uuid import uuid4

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.types import Command

from talent_scout.config import CONCURRENCY, missing_keys
from talent_scout.graph import build_graph


def drive(graph, request, ask=input):
    config = {
        "configurable": {"thread_id": uuid4().hex},
        "recursion_limit": 150,
        "max_concurrency": CONCURRENCY,
    }
    command = {"raw_request": request, "user_id":"cli"}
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


def main():
    parser = argparse.ArgumentParser(description="Scout hiring demand from Adzuna postings.")
    parser.add_argument("request")
    parser.add_argument("--offline", action="store_true", help="Use the published Marlow fixture and scripted model.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.offline:
        from .offline import FixtureModel, fixture_tool
        with TemporaryDirectory() as directory:
            graph = build_graph(model=FixtureModel(), search=fixture_tool(Path(directory)))
            sys.stdout.write("OFFLINE DEMO | historical Marlow fixture\n")
            result = drive(graph, args.request)
            sys.stdout.write(result["brief_markdown"])
        return
    missing = missing_keys()
    if missing:
        parser.exit(2, "Set these variables in .env: " + ", ".join(missing) + "\n")
    with get_usage_metadata_callback() as usage:
        result = drive(build_graph(), args.request)
    folder = Path("runs") / result["brief"]["metadata"]["run_id"]
    save_run(folder, result, usage.usage_metadata)
    sys.stdout.write(result["brief_markdown"])
    logging.info("Saved report and evidence in %s", folder)


def save_run(folder, state, usage):
    folder.mkdir(parents=True, exist_ok=True)
    report = state["brief"] | {"market_stats": state["market_stats"], "token_usage": usage}
    (folder / "brief.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8"
    )
    (folder / "brief.md").write_text(state["brief_markdown"], encoding="utf8")
    (folder / "run_log.md").write_text(
        "# Fetch log\n\n```json\n" + json.dumps(state["fetch_log"], indent=2) + "\n```\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    main()
