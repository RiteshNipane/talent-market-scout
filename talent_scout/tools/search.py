import json
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated
import httpx
from langchain_core.tools import BaseTool, tool
from langgraph.prebuilt import InjectedState
from pydantic import BaseModel, Field
from ..config import COUNTRY_CURRENCY, ROOT, PAGE_SIZE, offline_enabled
from .sources.adzuna import AdzunaSource
from .sources.base import JobSource
from .cache import remaining_evaluation_calls, reserve_evaluation_call
from .transport import TemporaryFailure

# Selection and sample preflight consult the same set of working adapters.
SOURCE_ADAPTERS = {"adzuna": AdzunaSource}


class SearchArgs(BaseModel):
    """The model chooses only the title and page. The runtime supplies the current scope."""

    title: str
    page: int = Field(ge=1, le=10)
    state: Annotated[dict, InjectedState]


def audit(title: str, page: int, plan: dict) -> dict:
    """Describe the query before the call so failures still have an audit record."""
    params = {
        "what": title,
        "where": plan["where"],
        "max_days_old": plan["max_days_old"],
        "distance": plan["distance"],
        "results_per_page": PAGE_SIZE,
    }
    return {
        "title": title,
        "source": "adzuna",
        "page": page,
        "country": plan["country"],
        "query": params,
        "raw": 0,
        "cache_hit": False,
        "http_attempts": 0,
        "error": "",
        "skipped": 0,
    }


def summarize(rows: list[dict], log: dict, state: dict) -> tuple[str, dict]:
    """Return compact model feedback and keep the record evidence in the artifact."""
    seen = {row["id"] for row in state["postings"]}
    for message in state.get("messages", []):
        artifact = getattr(message, "artifact", None) or {}
        seen.update(row["id"] for row in artifact.get("rows", []))
    new = {row["id"] for row in rows} - seen
    content = log["error"] or json.dumps(
        {
            "records": len(rows),
            "new_unique_ids": len(new),
            "example_titles": [r["title"] for r in rows[:3]],
        }
    )
    log["posting_ids"] = [row["id"] for row in rows]
    return content, {"rows": rows, "log": log}


def make_search_tool(
    cache_dir: Path = ROOT / ".cache",
    get: Callable = httpx.get,
    sleep: Callable = time.sleep,
    credentials: dict | None = None,
    *,
    offline: bool | None = None,
    reserve: Callable[[Path], None] = reserve_evaluation_call,
    source_name: str | None = None,
) -> BaseTool:
    """Inject transport and cache paths to run the real tool offline."""
    if offline is None:
        offline = offline_enabled()

    @tool(args_schema=SearchArgs, response_format="content_and_artifact")
    def search_jobs(
        title: str, page: int, state: Annotated[dict, InjectedState]
    ) -> tuple[str, dict]:
        """Search one page for a title from the current plan."""
        plan = state["search_plan"]
        log = audit(title, page, plan)
        rows = []
        try:
            selection = (source_name or os.getenv("JOBS_SOURCE", "auto")).strip().lower()
            if selection not in {"auto", "adzuna", "jooble"}:
                raise ValueError("JOBS_SOURCE must be auto, jooble or adzuna.")
            selected_source = "adzuna" if selection == "auto" else selection
            log["source"] = selected_source
            if selected_source not in SOURCE_ADAPTERS:
                raise ValueError("Jooble source unavailable pending verification.")
            if plan["country"] not in COUNTRY_CURRENCY or title not in plan["title_variants"]:
                raise ValueError("Choose a planned title in a supported country")
            source: JobSource = SOURCE_ADAPTERS[selected_source](
                Path(cache_dir), log, get, sleep, credentials, offline, reserve
            )
            rows = [
                p.model_dump() for p in source.search(title, plan["where"], plan["country"], page)
            ]
        except (httpx.TransportError, OSError, sqlite3.Error) as exc:
            log["error"] = f"Adzuna unavailable ({type(exc).__name__})"
        except (ValueError, TemporaryFailure) as exc:
            log["error"] = (
                "Invalid Adzuna JSON" if isinstance(exc, json.JSONDecodeError) else str(exc)
            )
        try:
            log["calls_remaining"] = {"adzuna": remaining_evaluation_calls(Path(cache_dir))}
        except (ValueError, OSError, sqlite3.Error):
            # An unavailable counter cannot prove that the full allowance is unused.
            log["calls_remaining"] = {}
        return summarize(rows, log, state)

    return search_jobs
