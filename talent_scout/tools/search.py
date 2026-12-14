import json
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated
import httpx
from langchain_core.tools import BaseTool, tool
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import InjectedState
from pydantic import BaseModel, Field
from ..config import COUNTRY_CURRENCY, ROOT, PAGE_SIZE, offline_enabled
from .sources.adzuna import AdzunaSource
from .sources.base import JobSource
from .sources.jooble import JOOBLE_MARKETS, JoobleSource
from .cache import (
    remaining_evaluation_calls,
    remaining_source_calls,
    reserve_evaluation_call,
    reserve_source_call,
)
from .diagnostics import mark_fallback
from .transport import TemporaryFailure

# Selection and sample preflight consult the same set of working adapters.
SOURCE_ADAPTERS = {"adzuna": AdzunaSource, "jooble": JoobleSource}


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
    cache_dir: Path | None = None,
    get: Callable = httpx.get,
    sleep: Callable = time.sleep,
    credentials: dict | None = None,
    *,
    post: Callable = httpx.post,
    offline: bool | None = None,
    reserve: Callable[[Path], None] = reserve_evaluation_call,
    source_name: str | None = None,
) -> BaseTool:
    """Inject transport and cache paths to run the real tool offline."""
    if offline is None:
        offline = offline_enabled()
    if cache_dir is None:
        # Vercel's deployment filesystem is read-only; /tmp is writable but instance-local.
        default_cache = (
            Path("/tmp/talent-market-scout-cache") if os.getenv("VERCEL") else ROOT / ".cache"
        )
        cache_dir = Path(os.getenv("SCOUT_CACHE_DIR", str(default_cache)))

    @tool(args_schema=SearchArgs, response_format="content_and_artifact")
    def search_jobs(
        title: str,
        page: int,
        state: Annotated[dict, InjectedState],
        config: RunnableConfig,
    ) -> tuple[str, dict]:
        """Search one page for a title from the current plan."""
        plan = state["search_plan"]
        log = audit(title, page, plan)
        rows = []
        run_id = str((config or {}).get("configurable", {}).get("thread_id", ""))
        try:
            selection = (source_name or os.getenv("JOBS_SOURCE", "auto")).strip().lower()
            if selection not in {"auto", "adzuna", "jooble"}:
                raise ValueError("JOBS_SOURCE must be auto, jooble or adzuna.")
            if plan["country"].casefold() in JOOBLE_MARKETS and selection != "adzuna":
                log["source"] = "jooble"
            if plan["country"] not in COUNTRY_CURRENCY or title not in plan["title_variants"]:
                raise ValueError("Choose a planned title in a supported country")
            rows = search_with_routing(
                selection,
                title,
                plan,
                page,
                Path(cache_dir),
                log,
                run_id,
                get,
                post,
                sleep,
                credentials,
                offline,
                reserve,
            )
        except (httpx.TransportError, OSError, sqlite3.Error) as exc:
            log["error"] = f"{log['source'].title()} unavailable ({type(exc).__name__})"
        except (ValueError, TemporaryFailure) as exc:
            log["error"] = safe_failure(exc, log["source"].title(), log, credentials)
        try:
            log["calls_remaining"] = {"adzuna": remaining_evaluation_calls(Path(cache_dir))}
            log["run_calls_remaining"] = {
                source: remaining_source_calls(Path(cache_dir), run_id, source)
                for source in ("adzuna", "jooble")
            }
        except (ValueError, OSError, sqlite3.Error):
            # An unavailable counter cannot prove that the full allowance is unused.
            log["calls_remaining"] = {}
        return summarize(rows, log, state)

    return search_jobs


def search_with_routing(
    selection: str,
    title: str,
    plan: dict,
    page: int,
    folder: Path,
    log: dict,
    run_id: str,
    get: Callable,
    post: Callable,
    sleep: Callable,
    credentials: dict | None,
    offline: bool,
    reserve: Callable[[Path], None],
) -> list[dict]:
    """Route India searches to Jooble first and keep Adzuna India as a usable backup."""
    country = plan["country"].casefold()
    if selection == "adzuna" or country not in JOOBLE_MARKETS:
        if selection == "jooble" and country not in JOOBLE_MARKETS:
            # A country-scoped Jooble credential cannot serve another market.
            log["fallback_reason"] = "Jooble supports only India; using Adzuna."
        log["source"] = "adzuna"
        return run_source(
            "adzuna",
            folder,
            log,
            title,
            plan,
            page,
            run_id,
            get,
            post,
            sleep,
            credentials,
            offline,
            reserve,
        )

    adzuna_query = log["query"].copy()
    try:
        rows = run_source(
            "jooble",
            folder,
            log,
            title,
            plan,
            page,
            run_id,
            get,
            post,
            sleep,
            credentials,
            offline,
            reserve,
        )
    except (httpx.TransportError, OSError, sqlite3.Error, ValueError, TemporaryFailure) as exc:
        log["fallback_reason"] = safe_failure(exc, "Jooble", log, credentials)
        rows = []
    if rows:
        return rows

    fallback_reason = log.get("fallback_reason", "Jooble returned no jobs.")
    mark_fallback(log, "adzuna", fallback_reason, credentials=credentials, source="jooble")
    # Jooble and Adzuna use different request bodies and have separate cache keys.
    log.update(source="adzuna", query=adzuna_query, cache_hit=False, raw=0, skipped=0, error="")
    return run_source(
        "adzuna",
        folder,
        log,
        title,
        plan,
        page,
        run_id,
        get,
        post,
        sleep,
        credentials,
        offline,
        reserve,
    )


def run_source(
    name: str,
    folder: Path,
    log: dict,
    title: str,
    plan: dict,
    page: int,
    run_id: str,
    get: Callable,
    post: Callable,
    sleep: Callable,
    credentials: dict | None,
    offline: bool,
    reserve: Callable[[Path], None],
) -> list[dict]:
    """Run one adapter while keeping the model-facing tool contract unchanged."""
    adapter = SOURCE_ADAPTERS[name]
    source_reserve = make_source_reserver(name, run_id, reserve)
    if name == "jooble":
        source: JobSource = adapter(folder, log, post, sleep, credentials, offline, source_reserve)
    else:
        source = adapter(folder, log, get, sleep, credentials, offline, source_reserve)
    return [p.model_dump() for p in source.search(title, plan["where"], plan["country"], page)]


def make_source_reserver(
    source: str, run_id: str, adzuna_reserve: Callable[[Path], None]
) -> Callable[[Path], None]:
    """Enforce a per-run source cap while retaining Adzuna's shared evaluation allowance."""
    if source == "adzuna" and adzuna_reserve is reserve_evaluation_call:
        return lambda folder: reserve_source_call(folder, run_id, source)

    def reserve(folder: Path) -> None:
        # Check the per-run limit first so a blocked run never leaks the workspace Adzuna cap.
        reserve_source_call(folder, run_id, source, include_adzuna_budget=False)
        if source == "adzuna":
            adzuna_reserve(folder)

    return reserve


def safe_failure(
    error: Exception, source: str, log: dict | None = None, credentials: dict | None = None
) -> str:
    """Keep provider URLs and response bodies out of audit data and model messages."""
    from .diagnostics import scrub

    if log and log.get("attempts"):
        attempt = log["attempts"][-1]
        body = attempt.get("error_body", "")
        status = attempt.get("http_status")
        if body or status:
            status_text = f" HTTP {status}" if status else ""
            detail = f": {body}" if body else ""
            return scrub(f"{source}{status_text}{detail}", credentials)
    if isinstance(error, httpx.TransportError):
        return f"{source} unavailable ({type(error).__name__})."
    if isinstance(error, json.JSONDecodeError):
        return f"{source} returned invalid JSON."
    return f"{source} error: {scrub(error, credentials)}"
