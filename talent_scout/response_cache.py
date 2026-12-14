"""Small disk cache for successful structured and tool-call model responses."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from langchain_core.messages import BaseMessage, message_to_dict
from pydantic import BaseModel

from .config import ROOT
from .prompts import PROMPT_VERSIONS


def _canonical(value: Any) -> Any:
    """Convert model inputs into stable JSON before hashing them."""
    if isinstance(value, BaseMessage):
        message = message_to_dict(value)
        # LangChain assigns random IDs and stores tool artifacts/usage that the model never sees.
        for field in ("id", "artifact", "response_metadata", "usage_metadata"):
            message["data"].pop(field, None)
        return {"message": message}
    if isinstance(value, BaseModel):
        return {"model": value.model_dump(mode="json")}
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def cache_key(node: str, provider: str, model: str, messages: list) -> str:
    """Include the prompt revision and exact input so edits naturally invalidate old entries."""
    payload = {
        "node": node,
        "provider": provider,
        "model": model,
        "prompt_version": PROMPT_VERSIONS[node],
        "input": _canonical(messages),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _path() -> Path:
    """Allow isolated test and hosted cache locations without changing cache semantics."""
    return Path(os.getenv("LLM_CACHE_PATH", ROOT / ".cache" / "llm_responses.sqlite3"))


def _connect() -> sqlite3.Connection:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return db


def get_cached(key: str) -> dict | None:
    """Read one successful response, returning none for a cold or unavailable cache."""
    try:
        with closing(_connect()) as db:
            row = db.execute("SELECT value FROM responses WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
    except (OSError, sqlite3.Error, json.JSONDecodeError):
        return None


def set_cached(key: str, value: dict) -> None:
    """Persist only completed outputs; cache problems must not fail a model call."""
    try:
        with closing(_connect()) as db:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO responses (key, value) VALUES (?, ?)",
                    (key, json.dumps(value, ensure_ascii=False)),
                )
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return


def encode_response(value: Any) -> dict | None:
    """Serialize the response shapes used by structured nodes and the tool-calling agent."""
    if isinstance(value, BaseMessage):
        return {"kind": "message", "value": message_to_dict(value)}
    if isinstance(value, BaseModel):
        return {"kind": "model", "value": value.model_dump(mode="json")}
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return None
    return {"kind": "json", "value": value}


def decode_response(value: dict) -> Any:
    """Restore a cached response into the LangChain or Pydantic type expected downstream."""
    if value["kind"] == "message":
        from langchain_core.messages import messages_from_dict

        return messages_from_dict([value["value"]])[0]
    return value["value"]
