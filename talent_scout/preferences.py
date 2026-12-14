"""Durable user preferences shared by all LangGraph threads."""

import os
import sqlite3
from functools import lru_cache
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore
from langgraph.store.sqlite import SqliteStore

from .config import FX_PER_USD, ROOT


@lru_cache(maxsize=4)
def _sqlite_store(path: str) -> SqliteStore:
    """Keep the local SQLite connection open for the app process lifetime."""
    location = Path(path)
    location.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(location, check_same_thread=False, isolation_level=None)
    store = SqliteStore(connection)
    store.setup()
    return store


_POSTGRES_CONTEXTS: list[object] = []
_POSTGRES_CHECKPOINTER_CONTEXTS: list[object] = []


@lru_cache(maxsize=2)
def _postgres_store(dsn: str) -> BaseStore:
    """Keep the Postgres connection pool open for the app process lifetime."""
    from langgraph.store.postgres import PostgresStore

    context = PostgresStore.from_conn_string(dsn)
    store = context.__enter__()
    _POSTGRES_CONTEXTS.append(context)
    store.setup()
    return store


@lru_cache(maxsize=2)
def _postgres_checkpointer(dsn: str) -> BaseCheckpointSaver:
    """Keep hosted interrupt checkpoints outside short-lived function memory."""
    from langgraph.checkpoint.postgres import PostgresSaver

    context = PostgresSaver.from_conn_string(dsn)
    saver = context.__enter__()
    _POSTGRES_CHECKPOINTER_CONTEXTS.append(context)
    saver.setup()
    return saver


def get_preference_store() -> BaseStore:
    """Use a durable backend and reject ephemeral storage for hosted deployments."""
    dsn = os.getenv("SCOUT_STORE_DSN") or os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL")
    if dsn:
        try:
            return _postgres_store(dsn)
        except Exception:
            # A connection error must not reveal credentials embedded in a DSN.
            raise RuntimeError(
                "Could not initialize the LangGraph Store. Check SCOUT_STORE_DSN."
            ) from None

    if os.getenv("SCOUT_HOSTED") == "1" or os.getenv("VERCEL") == "1":
        raise RuntimeError("Hosted runs need SCOUT_STORE_DSN for durable preferences.")

    path = os.getenv("SCOUT_STORE_PATH", str(ROOT / ".cache" / "scout_store.sqlite"))
    return _sqlite_store(path)


def get_checkpointer() -> BaseCheckpointSaver | None:
    """Use Postgres for hosted pauses; local graph runs keep the in-memory default."""
    dsn = os.getenv("SCOUT_STORE_DSN") or os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL")
    if not dsn:
        return None
    try:
        return _postgres_checkpointer(dsn)
    except Exception:
        # Never include connection details in startup errors.
        raise RuntimeError(
            "Could not initialize graph checkpoints. Check SCOUT_STORE_DSN."
        ) from None


def preferred_currency(store: BaseStore, user_id: str) -> str | None:
    """Load a supported report currency from the user's cross-run profile."""
    item = store.get(("scout_preferences", user_id), "profile")
    currency = str(item.value.get("currency", "")).upper() if item else ""
    return currency if currency in FX_PER_USD else None


def remember_currency(store: BaseStore, user_id: str, currency: str) -> None:
    """Save only currencies the market calculator can convert safely."""
    normalized = currency.strip().upper()
    if normalized in FX_PER_USD:
        store.put(("scout_preferences", user_id), "profile", {"currency": normalized})


def apply_currency_preference(store: BaseStore, user_id: str, currency: str) -> str:
    """Persist an explicit choice; otherwise reuse the last saved preference."""
    requested = currency.strip().upper()
    if requested in FX_PER_USD:
        remember_currency(store, user_id, requested)
        return requested
    return preferred_currency(store, user_id) or ""
