import json
import re
from itertools import count
from typing import Any
from pydantic import BaseModel
from langchain_core.tools import BaseTool
from pathlib import Path

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from talent_scout.schemas import (
    BatchAnalysis,
    PostingAnalysis,
    BriefNarrative,
    ParsedRequest,
    SearchPlan,
)
from talent_scout.tools.adzuna import make_search_tool
from talent_scout.brief_facts import baseline
from talent_scout.schemas import HiringOutlook
from talent_scout.tools.cache import reserve_evaluation_call


def replay_request(payload: dict) -> ParsedRequest:
    """Resolve India markets from the supplied role, location and clarification answers."""
    raw = payload["request"].strip()
    answers = [pair["answer"] for pair in payload["answers"]]
    scope = " ".join([raw, *answers]).lower()
    role = re.split(r"\s+in\s+|,", raw, maxsplit=1, flags=re.I)[0].strip()
    for pair in payload["answers"]:
        if "role" in pair["question"].lower() and pair["answer"].lower() not in {"", "idk", "any"}:
            role = re.split(r"\s+in\s+|,", pair["answer"], maxsplit=1, flags=re.I)[0].strip()
    markets = [
        (r"\b(bangalore|bengaluru)\b", "Bangalore", "in", "city"),
        (r"\bhyderabad\b", "Hyderabad", "in", "city"),
        (r"\bpune\b", "Pune", "in", "city"),
        (r"\bmumbai\b", "Mumbai", "in", "city"),
        (r"\bchennai\b", "Chennai", "in", "city"),
        (r"\bdelhi\b", "Delhi", "in", "city"),
        (r"\bindia\b", "India", "in", "region"),
    ]
    for pattern, location, country, loc_scope in markets:
        if re.search(pattern, scope):
            return ParsedRequest(
                role=role, location=location, country=country, location_scope=loc_scope
            )
    if raw.casefold() == "data analyst":
        return ParsedRequest(role=role, location="Bangalore", country="in", location_scope="city")
    return ParsedRequest(role=role)


def replay_extraction(row: dict) -> PostingAnalysis:
    """Use literal skill mentions in the title-filtered replay, avoiding invented measurements."""
    text = f"{row['title']} {row['snippet']}"
    vocabulary = ("JavaScript", "Python", "SQL", "Excel", "Power BI", "AWS", "PostgreSQL")
    skills = [s for s in vocabulary if re.search(rf"\b{re.escape(s)}\b", text, re.I)]
    return PostingAnalysis(id=row["id"], is_relevant=True, canonical_skills=skills)


class FixtureModel:
    """Minimal adapter at the model boundary. LangGraph, ToolNode and the saver stay real."""

    def with_structured_output(self, schema: type[BaseModel]) -> RunnableLambda:
        """Simulate the four schema boundaries on the documented India fixture."""

        def respond(messages: list) -> BaseModel:
            """Return deterministic typed fixture data."""
            payload = json.loads(messages[-1][1])
            if schema is BatchAnalysis:
                return BatchAnalysis(
                    batch_id=payload["batch_id"],
                    results=[replay_extraction(row) for row in payload["postings"]],
                )
            if schema is BriefNarrative:
                stats = payload["market_stats"]
                relevant = stats["relevant"]
                summary = "This sample describes advertised demand for the requested role and market."
                if stats["thin"]:
                    summary += " Thin data limits confidence in the findings."
                else:
                    summary += " The postings provide a snapshot of employer demand."
                if relevant and stats["n_disclosed"] < relevant / 2:
                    summary += " Most postings do not disclose pay."
                skill_text = (
                    f"{stats['skills'][0]['name']} appears in the posting evidence."
                    if stats["skills"]
                    else "The snippets contain no identified skills."
                )
                employer_text = (
                    "The postings span multiple employers."
                    if stats["employer_count"]
                    else "Employer concentration could not be measured."
                )
                recency_text = (
                    "Posting dates provide context on recency."
                    if stats["dated"]
                    else "Posting dates provide limited recency evidence."
                )
                pay_text = (
                    "Most postings do not disclose pay."
                    if relevant and stats["n_disclosed"] < relevant / 2
                    else "Salary evidence comes from disclosed pay in the sample."
                )
                return BriefNarrative(
                    summary=summary,
                    insight_texts=[
                        "The sample reflects advertised demand for the requested role.",
                        pay_text,
                        skill_text,
                        employer_text,
                        recency_text,
                    ],
                )
            if schema is ParsedRequest:
                return replay_request(payload)
            if schema is SearchPlan:
                return SearchPlan(
                    title_variants=[payload["role"]],
                    country=payload["country"],
                    where=payload["location"],
                )
            raise AssertionError(schema)

        return RunnableLambda(respond)

    def bind_tools(self, tools: list) -> RunnableLambda:
        """Simulate one fetch decision followed by a stop."""
        assert tools[0].name == "search_jobs"

        def respond(history: list) -> AIMessage:
            """Request a single page until its tool response arrives."""
            if isinstance(history[-1], ToolMessage):
                return AIMessage(content="Done.")
            plan = json.loads(history[-1].content)
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_jobs",
                        "id": "fixture-call",
                        "args": {"title": plan["title_variants"][0], "page": 1},
                    }
                ],
            )

        return RunnableLambda(respond)


def fixture_tool(folder: Path, status: int | str = 200) -> BaseTool:
    """Use a local transport to replay one India source example."""
    # Subset of the published example at https://developer.adzuna.com/docs/search (example 1).
    data = json.loads((Path(__file__).with_name("fixture.json")).read_text())
    # Exercise total quotas and retries without real-time sleeps in the fixture suite.
    ticks = count(0, 60)

    def get(*args: Any, **kwargs: Any) -> httpx.Response:
        """Simulate the requested provider response without sending HTTP."""
        if status == "timeout":
            raise httpx.ReadTimeout("test")
        return httpx.Response(status, json=data)

    return make_search_tool(
        folder,
        get=get,
        sleep=lambda _: None,
        credentials={"app_id": "offline", "app_key": "offline"},
        offline=False,
        source_name="adzuna",
        reserve=lambda path: reserve_evaluation_call(path, now=next(ticks)),
    )
