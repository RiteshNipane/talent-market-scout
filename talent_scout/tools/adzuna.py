import hashlib
import html
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated

import httpx
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState
from pydantic import BaseModel, Field, ValidationError
from tenacity import Retrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from ..config import CACHE_HOURS, COUNTRY_CURRENCY, ROOT
from ..schemas import Posting


class TemporaryFailure(Exception):
    """Only transient failures spend the HTTP retry budget."""


def reserve_evaluation_call(folder):
    # Reserve before sending so timeouts and simultaneous CLI/UI searches both count.
    try:
        limit = int(os.getenv("ADZUNA_CALL_LIMIT", "25"))
    except ValueError:
        raise ValueError("ADZUNA_CALL_LIMIT must be an integer from 0 to 25") from None
    if not 0 <= limit <= 25:
        raise ValueError("ADZUNA_CALL_LIMIT must be between 0 and 25")
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "evaluation.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS calls (attempt INTEGER PRIMARY KEY)")
        used = db.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        if used >= limit:
            raise ValueError(
                "Local Adzuna evaluation allowance exhausted. Cached pages still work."
            )
        db.execute("INSERT INTO calls DEFAULT VALUES")


def clean(text):
    return html.unescape(re.sub("<[^>]+>", "", str(text or ""))).strip()


def parse_row(row):
    title = clean(row.get("title"))
    company = clean((row.get("company") or {}).get("display_name"))
    location = clean((row.get("location") or {}).get("display_name"))
    if not title:
        raise ValueError("missing title")
    # Some feeds omit an ID. A stable local key keeps the row traceable on replay.
    identity = json.dumps([title, company, location, row.get("description")], ensure_ascii=False)
    key = str(row.get("id") or "local-" + hashlib.sha256(identity.encode()).hexdigest()[:20])
    return Posting(
        id=key,
        title=title,
        company=company,
        location=location,
        created=str(row.get("created") or ""),
        description=clean(row.get("description")),
        salary_min=row.get("salary_min"),
        salary_max=row.get("salary_max"),
        disclosed=str(row.get("salary_is_predicted")).lower() in {"0", "false"},
    ).model_dump()


class SearchArgs(BaseModel):
    """The model chooses only the title and page. The runtime supplies the current scope."""
    title: str
    page: int = Field(ge=1, le=10)
    state: Annotated[dict, InjectedState]


def make_search_tool(cache_dir=ROOT / ".cache", get=httpx.get, sleep=time.sleep, credentials=None):
    @tool(args_schema=SearchArgs, response_format="content_and_artifact")
    def search_jobs(
        title: str, page: int, state: Annotated[dict, InjectedState]
    ) -> tuple[str, dict]:
        """Fetch one page for a title variant in the current plan. Pages start at 1."""
        plan = state["search_plan"]
        country = plan["country"]
        params = {
            "what": title,
            "where": plan["where"],
            "max_days_old": plan["max_days_old"],
            "distance": plan["distance"],
            "results_per_page": 50,
        }
        log = {
            "page": page,
            "title": title,
            "country": country,
            "query": params,
            "raw": 0,
            "cache_hit": False,
            "http_attempts": 0,
            "error": "",
            "skipped": 0,
        }
        rows = []
        try:
            if country not in COUNTRY_CURRENCY or not state["parsed_request"]["role"]:
                raise ValueError("Missing role or unsupported country")
            if title not in plan["title_variants"] or not 1 <= page <= 10:
                raise ValueError("Choose a planned title and a page between 1 and 10")
            digest = hashlib.sha256(
                json.dumps([country, page, params], sort_keys=True).encode()
            ).hexdigest()
            path = Path(cache_dir) / (digest + ".json")
            data = None
            if path.exists() and time.time() - path.stat().st_mtime < CACHE_HOURS * 3600:
                try:
                    data = json.loads(path.read_text(encoding="utf8"))
                    log["cache_hit"] = isinstance(data, dict) and isinstance(
                        data.get("results"), list
                    )
                except (OSError, ValueError):
                    pass
            if not log["cache_hit"]:
                auth = credentials or {
                    key: os.getenv("ADZUNA_" + key.upper()) for key in ["app_id", "app_key"]
                }
                if not all(auth.values()):
                    raise ValueError("Configure ADZUNA_APP_ID and ADZUNA_APP_KEY in .env")
                url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
                for attempt in Retrying(
                    stop=stop_after_attempt(3),
                    wait=wait_exponential(max=8),
                    retry=retry_if_exception_type((httpx.TransportError, TemporaryFailure)),
                    sleep=sleep,
                    reraise=True,
                ):
                    with attempt:
                        reserve_evaluation_call(Path(cache_dir))
                        log["http_attempts"] += 1
                        response = get(
                            url,
                            params=params | auth,
                            timeout=12,
                            headers={"Accept": "application/json"},
                        )
                        status = response.status_code
                        if status == 429 or 500 <= status <= 599:
                            raise TemporaryFailure(f"Adzuna HTTP {status}")
                        if status != 200:
                            raise ValueError(f"Adzuna HTTP {status}")
                        data = response.json()
                if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                    raise ValueError("Unexpected Adzuna response shape")
                path.parent.mkdir(parents=True, exist_ok=True)
                # Atomic replacement lets concurrent readers see only complete responses.
                with NamedTemporaryFile(
                    dir=path.parent, mode="w", encoding="utf8", delete=False
                ) as tmp:
                    json.dump(data, tmp)
                os.replace(tmp.name, path)
            log["raw"] = len(data["results"])
            for row in data["results"]:
                try:
                    rows.append(parse_row(row))
                except (AttributeError, TypeError, ValueError, ValidationError):
                    log["skipped"] += 1
        except (httpx.TransportError, OSError, sqlite3.Error) as exc:
            # Network exception messages may contain the credential-bearing URL.
            log["error"] = f"Adzuna unavailable ({type(exc).__name__})"
        except (ValueError, TemporaryFailure) as exc:
            log["error"] = (
                str(exc) if not isinstance(exc, json.JSONDecodeError) else "Invalid Adzuna JSON"
            )
        new_ids = {row["id"] for row in rows} - {row["id"] for row in state["postings"]}
        for message in state.get("messages", []):
            artifact = getattr(message, "artifact", None) or {}
            new_ids.difference_update(row["id"] for row in artifact.get("rows", []))
        summary = log["error"] or json.dumps(
            {
                "records": len(rows),
                "new_unique_ids": len(new_ids),
                "example_titles": [row["title"] for row in rows[:3]],
            }
        )
        return summary, {"rows": rows, "log": log}

    return search_jobs
