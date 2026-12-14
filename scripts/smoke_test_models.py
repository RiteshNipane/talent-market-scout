"""Opt-in live checks for eligible provider accounts. No Adzuna calls are made."""

import logging
from typing import Any
from langchain_core.runnables import Runnable
from langchain_core.messages import HumanMessage, AIMessage
from talent_scout.llm import candidates, get_model, structured
from talent_scout.nodes.analyze import analyze_batch
from talent_scout.schemas import BatchAnalysis, ParsedRequest
from talent_scout.tools.adzuna import make_search_tool


def check_provider(provider: str) -> None:
    """Check the three node-specific adapters with one request for each capability."""
    intake = bound_node(provider, "intake", schema=ParsedRequest)
    result, _ = structured(
        intake, ParsedRequest, "Extract the request.", {"request": "Data analyst in Bangalore"}
    )
    if not result.role or not result.location:
        raise ValueError("Intake omitted role or location")
    agent = bound_node(provider, "fetch_agent", tools=[make_search_tool()])
    answer, _ = agent.invoke(
        [HumanMessage(content="Call search_jobs for title Data Analyst and page 1.")]
    )
    if (
        not isinstance(answer, AIMessage)
        or not answer.tool_calls
        or answer.tool_calls[0]["name"] != "search_jobs"
    ):
        raise ValueError("Expected a search_jobs call")
    rows = [
        {
            "id": str(i),
            "title": "Data Analyst",
            "description": "SQL and Python",
            "salary_min": None,
            "salary_max": None,
        }
        for i in range(5)
    ]
    result = analyze_batch(
        {"batch_id": "smoke", "rows": rows, "scope": {"role": "Data Analyst"}},
        bound_node(provider, "analyze_batch", schema=BatchAnalysis),
    )
    if sum(len(b["results"]) for b in result.get("batch_analyses", [])) != 5:
        raise ValueError("Expected five matching extractions")


def bound_node(provider: str, node: str, **options: Any) -> Runnable:
    """Isolate a provider so a fallback cannot mask a failing smoke check."""
    picks = [item for item in candidates(node) if item[0] == provider]
    return get_model(node, providers=picks, **options)


def main() -> None:
    """Print one pass, fail or skip per configured provider without logging credentials."""
    import os
    from dotenv import load_dotenv
    from talent_scout.config import ROOT

    load_dotenv(ROOT / ".env")
    failed = False
    for provider in ("gemini", "groq", "nvidia"):
        if not os.getenv(provider.upper() + "_API_KEY"):
            logging.info("SKIP %s (no key)", provider)
            continue
        try:
            check_provider(provider)
            logging.info("PASS %s", provider)
        except Exception as exc:
            logging.error("FAIL %s (%s)", provider, type(exc).__name__)
            failed = True
    raise SystemExit(int(failed))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
