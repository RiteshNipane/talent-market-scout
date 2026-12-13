"""Small authenticated HTTP surface for Vercel's Python runtime."""

import hmac
import json
import os
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from talent_scout.config import CONCURRENCY, missing_keys
from talent_scout.graph import build_graph
from talent_scout.schemas import SearchPlan

app = FastAPI(title="Talent Market Scout API", docs_url=None, redoc_url=None)
basic_auth = HTTPBasic()
STEP_LABELS = {
    "intake": "Reading the hiring request",
    "clarify": "Preparing a clarification",
    "plan_search": "Preparing the search plan",
    "approve_plan": "Waiting for plan approval",
    "fetch_agent": "Searching job sources",
    "fetch_tools": "Fetching postings",
    "normalize_dedupe": "Removing duplicates",
    "broaden_query": "Widening the search",
    "analyze_batch": "Analyzing a batch of postings",
    "aggregate": "Calculating market evidence",
    "write_brief": "Writing the brief",
}


class StartRequest(BaseModel):
    request: str = Field(min_length=5, max_length=2000)


class ResumeRequest(BaseModel):
    answers: list[str] | None = None
    edits: dict[str, Any] | None = None


@lru_cache(maxsize=1)
def graph() -> CompiledStateGraph:
    """Build once per warm function while Postgres preserves cross-request state."""
    missing = missing_keys()
    if missing:
        raise RuntimeError("Configure hosted credentials: " + ", ".join(missing))
    try:
        return build_graph(require_plan_approval=True)
    except RuntimeError:
        # Do not return a database DSN or other credential-bearing error text.
        raise RuntimeError("Configure SCOUT_STORE_DSN for durable hosted sessions.") from None


def user_id(credentials: HTTPBasicCredentials = Depends(basic_auth)) -> str:
    """Authenticate the single-owner hosted UI without logging its password."""
    expected = os.getenv("SCOUT_UI_PASSWORD", "")
    if not expected:
        raise HTTPException(503, "Hosted access password is not configured.")
    if not hmac.compare_digest(credentials.password.encode(), expected.encode()):
        raise HTTPException(401, "Access denied.", headers={"WWW-Authenticate": "Basic"})
    return os.getenv("SCOUT_USER_ID", "web")


def graph_config(thread_id: str) -> dict[str, Any]:
    """Keep concurrency bounded across model and source calls."""
    return {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": 150,
        "max_concurrency": CONCURRENCY,
    }


def public_state(thread_id: str, owner: str) -> dict[str, Any]:
    """Return only the pause or report needed by the browser client."""
    snapshot = graph().get_state(graph_config(thread_id))
    state = snapshot.values
    if not state or state.get("user_id") != owner:
        raise HTTPException(404, "Run not found.")
    if snapshot.interrupts:
        return {
            "status": "paused",
            "thread_id": thread_id,
            "pause": snapshot.interrupts[0].value,
        }
    if "brief" in state:
        return {
            "status": "complete",
            "thread_id": thread_id,
            "brief": state["brief"],
            "brief_markdown": state["brief_markdown"],
            "market_stats": state["market_stats"],
        }
    return {"status": "running", "thread_id": thread_id}


def event(name: str, payload: dict[str, Any]) -> str:
    """Encode one Server-Sent Event without exposing graph internals."""
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def stream_run(command: dict[str, Any] | Command, thread_id: str, owner: str) -> Iterator[str]:
    """Yield real-time node updates, then the next pause or completed brief."""
    config = graph_config(thread_id)
    try:
        yield event("run", {"thread_id": thread_id})
        for update in graph().stream(command, config, stream_mode="updates"):
            for node in update:
                yield event("step", {"label": STEP_LABELS.get(node, "Working")})
        yield event("state", public_state(thread_id, owner))
    except Exception as exc:
        # Provider exceptions can contain credentials or request URLs; return only the type.
        yield event(
            "error",
            {
                "message": "Run stopped. Check hosted configuration and provider quota.",
                "error_type": type(exc).__name__,
            },
        )


@app.get("/api/health")
def health() -> dict[str, str]:
    """Let deployment checks confirm the frontend and API are reachable."""
    return {"status": "ok"}


@app.get("/api/auth/check")
def check_auth(owner: str = Depends(user_id)) -> dict[str, bool]:
    """Validate the UI password without starting a market run."""
    return {"authenticated": bool(owner)}


@app.post("/api/runs")
def start_run(payload: StartRequest, owner: str = Depends(user_id)) -> StreamingResponse:
    """Start a run and stream visible progress to the minimal web UI."""
    try:
        graph()
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(503, str(exc)) from None
    thread_id = uuid4().hex
    command = {
        "raw_request": payload.request,
        "require_plan_approval": True,
        "user_id": owner,
    }
    return StreamingResponse(
        stream_run(command, thread_id, owner),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/runs/{thread_id}/resume")
def resume_run(
    thread_id: str,
    payload: ResumeRequest,
    owner: str = Depends(user_id),
) -> StreamingResponse:
    """Resume either clarification or plan review on the saved LangGraph thread."""
    state = public_state(thread_id, owner)
    if state["status"] != "paused":
        raise HTTPException(409, "This run is not waiting for an answer.")
    pause = state["pause"]
    if pause["kind"] == "clarification":
        if payload.answers is None or payload.edits is not None:
            raise HTTPException(422, "Provide clarification answers.")
        if len(payload.answers) != len(pause["questions"]):
            raise HTTPException(422, "Answer each clarification question.")
        resume = payload.answers
    else:
        if payload.edits is None or payload.answers is not None:
            raise HTTPException(422, "Provide search plan edits.")
        try:
            edited_plan = SearchPlan.model_validate(pause["plan"] | payload.edits)
            if edited_plan.min_relevant > edited_plan.target_postings:
                raise ValueError("Minimum relevant count exceeds the target.")
        except Exception:
            raise HTTPException(422, "The edited search plan is invalid.") from None
        resume = payload.edits
    return StreamingResponse(
        stream_run(Command(resume=resume), thread_id, owner),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/runs/{thread_id}")
def get_run(thread_id: str, owner: str = Depends(user_id)) -> dict:
    """Restore an existing pause or report after a browser refresh."""
    return public_state(thread_id, owner)


# StaticFiles keeps the UI and API on one origin; Vercel can serve these files via its CDN.
app.mount(
    "/",
    StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend", html=True),
    name="frontend",
)
