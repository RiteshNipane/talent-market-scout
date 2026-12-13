"""Cross-run user preferences use LangGraph's Store API."""

import sqlite3

from langgraph.store.sqlite import SqliteStore

from talent_scout.preferences import (
    apply_currency_preference,
    preferred_currency,
    remember_currency,
)
from talent_scout.graph import build_graph
from tests.fakes import FixtureModel, fixture_tool


def open_store(path) -> SqliteStore:
    """Open a real file-backed LangGraph Store for persistence checks."""
    connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    store = SqliteStore(connection)
    store.setup()
    return store


def test_currency_preference_survives_reopening_the_store(tmp_path) -> None:
    """A new graph process can retrieve the user's last explicit currency."""
    path = tmp_path / "preferences.sqlite"
    first = open_store(path)
    remember_currency(first, "user-1", "usd")
    first.conn.close()

    reopened = open_store(path)
    assert preferred_currency(reopened, "user-1") == "USD"
    reopened.conn.close()


def test_currency_preference_is_user_scoped_and_validated(tmp_path) -> None:
    """Invalid values are ignored and one user's preference never leaks to another."""
    store = open_store(tmp_path / "preferences.sqlite")
    remember_currency(store, "user-1", "CAD")

    assert preferred_currency(store, "user-1") is None
    assert preferred_currency(store, "user-2") is None
    assert apply_currency_preference(store, "user-1", " eur ") == "EUR"
    assert preferred_currency(store, "user-1") == "EUR"
    store.conn.close()


def test_intake_applies_saved_currency_before_plan_pause(tmp_path) -> None:
    """The graph reads long-term preferences without changing its approval route."""
    store = open_store(tmp_path / "graph-preferences.sqlite")
    remember_currency(store, "user-1", "USD")
    graph = build_graph(
        model=FixtureModel(),
        search=fixture_tool(tmp_path),
        store=store,
    )
    config = {"configurable": {"thread_id": "new-run"}, "recursion_limit": 150}

    result = graph.invoke(
        {
            "raw_request": "Data Analyst",
            "user_id": "user-1",
            "require_plan_approval": True,
        },
        config,
    )

    assert result["__interrupt__"][0].value["kind"] == "plan"
    assert graph.get_state(config).values["parsed_request"]["currency"] == "USD"
    assert not graph.get_state(config).values.get("fetch_log")
    store.conn.close()
