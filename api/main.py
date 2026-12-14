"""Small authenticated HTTP surface for Vercel's Python runtime."""

import hmac
import json
import os
from io import BytesIO
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pypdf import PdfReader
from pydantic import BaseModel, Field, model_validator

from talent_scout.config import CONCURRENCY, missing_keys
from talent_scout.graph import build_graph
from talent_scout.schemas import ParsedRequest, SearchPlan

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
MAX_REQUEST_CHARS = 20_000
MAX_PDF_BYTES = 4 * 1024 * 1024
MAX_PDF_PAGES = 30
KEEPALIVE_SECONDS = 12


class StartRequest(BaseModel):
    request: str | None = Field(default=None, min_length=5, max_length=MAX_REQUEST_CHARS)
    local_intake: ParsedRequest | None = None

    @model_validator(mode="after")
    def validate_input(self) -> "StartRequest":
        if (self.request is None) == (self.local_intake is None):
            raise ValueError("Provide either request text or a local intake result.")
        return self


class ResumeRequest(BaseModel):
    answers: list[str] | None = None
    edits: dict[str, Any] | None = None
    local_intake: ParsedRequest | None = None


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
        pause = snapshot.interrupts[0].value
        if pause.get("kind") == "clarification":
            # Older saved pauses predate browser-local intake and need this context on restore.
            pause = {**pause, "parsed_request": state.get("parsed_request", {})}
        return {
            "status": "paused",
            "thread_id": thread_id,
            "pause": pause,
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


def produce_run_events(
    command: dict[str, Any] | Command,
    thread_id: str,
    owner: str,
    messages: Queue[str | None],
) -> None:
    """Run blocking graph steps away from the response loop so it can send keepalives."""
    try:
        config = graph_config(thread_id)
        for update in graph().stream(command, config, stream_mode="updates"):
            for node in update:
                messages.put(event("step", {"label": STEP_LABELS.get(node, "Working")}))
        messages.put(event("state", public_state(thread_id, owner)))
    except Exception as exc:
        # Provider exceptions can contain credentials or request URLs; return only the type.
        messages.put(
            event(
                "error",
                {
                    "message": "Run stopped. Check hosted configuration and provider quota.",
                    "error_type": type(exc).__name__,
                },
            )
        )
    finally:
        messages.put(None)


def stream_run(command: dict[str, Any] | Command, thread_id: str, owner: str) -> Iterator[str]:
    """Yield progress plus heartbeat events while a graph node is waiting on a provider."""
    messages: Queue[str | None] = Queue()
    worker = Thread(
        target=produce_run_events,
        args=(command, thread_id, owner, messages),
        daemon=True,
    )
    yield event("run", {"thread_id": thread_id})
    worker.start()
    while True:
        try:
            message = messages.get(timeout=KEEPALIVE_SECONDS)
        except Empty:
            # A long LLM or job-source call should not leave the browser stream idle.
            yield event("heartbeat", {"label": "The run is still processing..."})
            continue
        if message is None:
            return
        yield message


@app.get("/api/health")
def health() -> dict[str, str]:
    """Let deployment checks confirm the frontend and API are reachable."""
    return {"status": "ok"}


@app.get("/api/auth/check")
def check_auth(owner: str = Depends(user_id)) -> dict[str, bool]:
    """Validate the UI password without starting a market run."""
    return {"authenticated": bool(owner)}


def extract_pdf_text(content: bytes) -> str:
    """Extract bounded, selectable PDF text without persisting the uploaded file."""
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF is too large. The upload limit is 4 MB.")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(415, "Choose a valid PDF file.")
    try:
        reader = PdfReader(BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise HTTPException(422, "This PDF is password-protected. Unlock it before uploading.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise HTTPException(413, "This PDF has more than 30 pages. Upload a shorter job brief.")
        extracted_pages = []
        extracted_length = 0
        for page in reader.pages:
            page_text = (page.extract_text() or "").strip()
            if page_text:
                extracted_length += len(page_text)
                if extracted_length > MAX_REQUEST_CHARS:
                    raise HTTPException(
                        413,
                        "Extracted text exceeds 20,000 characters. Upload a shorter brief.",
                    )
                extracted_pages.append(page_text)
        text = "\n\n".join(extracted_pages)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            422, "This PDF could not be read. Try saving it as a standard PDF."
        ) from None
    if not text:
        raise HTTPException(
            422,
            "No selectable text was found. This may be a scanned PDF; paste its text instead.",
        )
    if len(text) > MAX_REQUEST_CHARS:
        raise HTTPException(
            413, "Extracted text exceeds 20,000 characters. Upload a shorter brief."
        )
    return text


@app.post("/api/extract")
async def extract_pdf(request: Request, _owner: str = Depends(user_id)) -> dict[str, str]:
    """Return text for user review before any job details are sent to a model."""
    content_type = request.headers.get("content-type", "").split(";", maxsplit=1)[0]
    if content_type.strip().lower() != "application/pdf":
        raise HTTPException(415, "Upload the job description as a PDF file.")
    try:
        content_length = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise HTTPException(400, "The upload size could not be read.") from None
    if content_length > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF is too large. The upload limit is 4 MB.")
    return {"text": extract_pdf_text(await request.body())}


@app.post("/api/runs")
def start_run(payload: StartRequest, owner: str = Depends(user_id)) -> StreamingResponse:
    """Start a run and stream visible progress to the minimal web UI."""
    try:
        graph()
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(503, str(exc)) from None
    thread_id = uuid4().hex
    command = {
        # Browser intake keeps the original prompt on-device and submits only parsed fields.
        "raw_request": payload.request or "",
        "require_plan_approval": True,
        "user_id": owner,
    }
    if payload.local_intake:
        command["local_intake"] = payload.local_intake.model_dump()
    return StreamingResponse(
        stream_run(command, thread_id, owner),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "X-Run-Id": thread_id,
        },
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
        if (payload.answers is None and payload.local_intake is None) or payload.edits is not None:
            raise HTTPException(422, "Provide clarification answers.")
        if payload.local_intake is not None and payload.answers is not None:
            raise HTTPException(422, "Send either local intake or raw answers, not both.")
        if payload.answers is not None and len(payload.answers) != len(pause["questions"]):
            raise HTTPException(422, "Answer each clarification question.")
        if payload.local_intake:
            scope = payload.local_intake
            resume = [local_answer_summary(question, scope) for question in pause["questions"]]
        else:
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
    update = None
    if payload.local_intake:
        if pause["kind"] != "clarification":
            raise HTTPException(422, "Local intake is only accepted with clarification answers.")
        update = {"local_intake": payload.local_intake.model_dump()}
    return StreamingResponse(
        stream_run(Command(resume=resume, update=update), thread_id, owner),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "X-Run-Id": thread_id,
        },
    )


def local_answer_summary(question: str, scope: ParsedRequest) -> str:
    """Persist only the resolved field when answers were interpreted in the browser."""
    text = question.casefold()
    if "role" in text or "specialism" in text:
        return f"Resolved locally: role is {scope.role or 'unspecified'}."
    location_words = ("city", "location", "country", "region", "focus")
    if any(word in text for word in location_words):
        location = scope.location or "unspecified"
        country = scope.country or "country unknown"
        return f"Resolved locally: location is {location} ({country})."
    return (
        f"Resolved locally: {scope.role or 'role unspecified'} in "
        f"{scope.location or 'location unspecified'} ({scope.country or 'country unknown'})."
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
