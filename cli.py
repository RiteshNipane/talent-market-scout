import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.types import Command

from talent_scout.config import settings
from talent_scout.graph import build_graph


def drive(graph, request, ask=input):
    config = {"configurable": {"thread_id": uuid4().hex}, "recursion_limit": 150, "max_concurrency": 3}
    command = {"raw_request": request}
    while True:
        for update in graph.stream(command, config, stream_mode="updates"):
            for name in update:
                if name != "__interrupt__":
                    print(f"  {name}", flush=True)
        snapshot = graph.get_state(config)
        if not snapshot.interrupts:
            return snapshot.values
        pause = snapshot.interrupts[0].value
        command = Command(resume=[ask(q + " ") for q in pause["questions"]])


def main():
    parser = argparse.ArgumentParser(description="Scout hiring demand from Adzuna postings.")
    parser.add_argument("request")
    args = parser.parse_args()
    config = settings()
    keys = ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"]
    if config["provider"] == "anthropic":
        keys.append("ANTHROPIC_API_KEY")
    missing = [key for key in keys if not os.getenv(key)]
    if missing:
        parser.exit(2, "Set these variables in .env: " + ", ".join(missing) + "\n")
    with get_usage_metadata_callback() as usage:
        result = drive(build_graph(), args.request)
    folder = Path("runs") / result["brief"]["metadata"]["run_id"]
    save_run(folder, result, usage.usage_metadata)
    print(result["brief_markdown"])
    print(f"Saved report and evidence in {folder}")


def save_run(folder, state, usage):
    folder.mkdir(parents=True, exist_ok=True)
    report = state["brief"] | {"market_stats": state["market_stats"], "token_usage": usage}
    (folder / "brief.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    (folder / "brief.md").write_text(state["brief_markdown"], encoding="utf8")
    (folder / "run_log.md").write_text("# Fetch log\n\n```json\n" + json.dumps(
        state["fetch_log"], indent=2) + "\n```\n", encoding="utf8")


if __name__ == "__main__":
    main()
