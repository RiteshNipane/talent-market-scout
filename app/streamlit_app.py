import json
import hmac
import os
from dotenv import load_dotenv
import sys
from pathlib import Path
from uuid import uuid4

import streamlit as st
from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.types import Command

# Streamlit adds app/ to sys.path when launched as a script.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from talent_scout.graph import build_graph
from talent_scout.schemas import SearchPlan
from talent_scout.config import ROOT, CONCURRENCY, missing_keys
from talent_scout.preferences import (
    apply_currency_preference,
    get_preference_store,
    preferred_currency,
)


def advance(command: Command | dict) -> None:
    """Stream a single interaction, preserving the same thread through each pause."""
    graph = st.session_state.graph
    with st.status("Running search", expanded=True) as status:
        try:
            with get_usage_metadata_callback() as usage:
                for updates in graph.stream(
                    command, st.session_state.config, stream_mode="updates"
                ):
                    for node in updates:
                        if node != "__interrupt__":
                            st.write(node.replace("_", " ").capitalize())
            st.session_state.usage.append(usage.usage_metadata)
            status.update(label="Step complete", state="complete")
        except Exception as exc:
            status.update(label="Run stopped", state="error")
            st.error(f"Run stopped ({type(exc).__name__}). Check provider settings and quota.")
            st.stop()
    st.rerun()


def authorized() -> bool:
    """Require a password on a hosted instance before a graph can spend quota."""
    load_dotenv(ROOT / ".env")
    password = os.getenv("SCOUT_UI_PASSWORD", "")
    if not password:
        if os.getenv("SCOUT_HOSTED") == "1":
            st.error("Set SCOUT_UI_PASSWORD in the host environment.")
            return False
        return True
    supplied = st.text_input("Access password", type="password")
    return hmac.compare_digest(password.encode(), supplied.encode())


def main() -> None:
    """Render intake, review, or results from the current graph snapshot."""
    st.set_page_config(page_title="Talent Market Scout")
    st.title("Talent Market Scout")
    if not authorized():
        return
    user_id = os.getenv("SCOUT_USER_ID", "web")
    try:
        store = get_preference_store()
    except RuntimeError as exc:
        st.error(str(exc))
        return
    with st.sidebar:
        st.subheader("Long-term preference")
        currencies = ["INR", "USD", "GBP", "EUR"]
        saved = preferred_currency(store, user_id)
        default_index = currencies.index(saved) if saved in currencies else 0
        currency = st.selectbox("Report currency", currencies, index=default_index)
        if st.button("Save preference"):
            apply_currency_preference(store, user_id, currency)
            st.success("Currency preference saved for future runs.")
    if st.button("New request"):
        for key in ("graph", "config", "usage"):
            st.session_state.pop(key, None)
        st.rerun()
    if "graph" not in st.session_state:
        with st.form("request"):
            request = st.text_area("Hiring request", placeholder="Data analyst in Bangalore")
            submitted = st.form_submit_button("Plan search")
        if submitted and request.strip():
            missing = missing_keys()
            if missing:
                st.error("Configure these settings in .env: " + ", ".join(missing))
                return
            apply_currency_preference(store, user_id, currency)
            st.session_state.graph = build_graph(store=store)
            st.session_state.config = {
                "configurable": {"thread_id": uuid4().hex},
                "max_concurrency": CONCURRENCY,
                "recursion_limit": 150,
            }
            st.session_state.usage = []
            advance(
                {
                    "raw_request": request,
                    "require_plan_approval": True,
                    "user_id": user_id,
                }
            )
        return
    snapshot = st.session_state.graph.get_state(st.session_state.config)
    if snapshot.interrupts:
        prompt = snapshot.interrupts[0].value
        if prompt["kind"] == "clarification":
            with st.form("clarify" + str(prompt["round"])):
                answers = [
                    st.text_input(question, key=f"q{prompt['round']}_{i}")
                    for i, question in enumerate(prompt["questions"])
                ]
                submitted = st.form_submit_button("Continue")
            if submitted:
                advance(Command(resume=answers))
        else:
            st.subheader("Review search plan")
            plan = prompt["plan"]
            with st.form("plan"):
                st.write(f"Country: {plan['country'].upper()}")
                titles = st.text_area("Titles (one per line)", "\n".join(plan["title_variants"]))
                where = st.text_input("Location", plan["where"])
                days = st.number_input("Look back (days)", 1, 180, plan["max_days_old"])
                distance = st.number_input("Radius (km)", 1, 100, plan["distance"])
                minimum = st.number_input("Minimum relevant postings", 1, 100, plan["min_relevant"])
                target = st.number_input("Target postings", 1, 500, plan["target_postings"])
                approved = st.form_submit_button("Approve and search")
            if approved:
                changes = {
                    "title_variants": [t.strip() for t in titles.splitlines() if t.strip()],
                    "where": where,
                    "max_days_old": days,
                    "distance": distance,
                    "min_relevant": minimum,
                    "target_postings": target,
                }
                if (
                    minimum > target
                    or not where.strip()
                    or not 1 <= len(changes["title_variants"]) <= 5
                ):
                    st.error(
                        "Enter a location, one to five titles, and a minimum within the target."
                    )
                else:
                    SearchPlan.model_validate(plan | changes)
                    advance(Command(resume=changes))
        return
    state = snapshot.values
    if "brief" in state:
        st.markdown(state["brief_markdown"])
        report = state["brief"] | {
            "market_stats": state["market_stats"],
            "usage_by_step": st.session_state.usage,
        }
        st.download_button(
            "Download JSON and evidence",
            json.dumps(report, indent=2),
            "brief.json",
            "application/json",
        )
        st.download_button(
            "Download Markdown", state["brief_markdown"], "brief.md", "text/markdown"
        )


main()
