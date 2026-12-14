"""The deterministic intake fast path must stay deliberately narrow."""

import pytest
from langchain_core.runnables import RunnableLambda

from talent_scout.nodes.intake import parse_scope
from talent_scout.nodes.intake_rules import fast_parse_request
from talent_scout.schemas import ParsedRequest


@pytest.mark.parametrize(
    ("text", "role", "location"),
    [
        ("Data Analyst in Bangalore", "Data Analyst", "Bangalore"),
        ("Software Engineer, Pune, India", "Software Engineer", "Pune"),
    ],
)
def test_specific_role_and_known_city_use_rules(text, role, location) -> None:
    result = fast_parse_request(text)

    assert result is not None
    assert (result.role, result.location, result.country) == (role, location, "in")


@pytest.mark.parametrize("text", ["Engineer, India", "Engineer in Mumbai", "Data Analyst in Texas"])
def test_ambiguous_or_out_of_scope_request_does_not_use_rules(text) -> None:
    assert fast_parse_request(text) is None


def test_fast_path_skips_model_and_ambiguous_request_uses_it() -> None:
    called = []

    def respond(messages):
        called.append(messages)
        return (
            ParsedRequest(
                role="Engineer", location="India", country="in", location_scope="country"
            ),
            {"node": "intake", "provider": "fake", "model": "test"},
        )

    model = RunnableLambda(respond)
    clear, _, _, clear_source = parse_scope(
        {"raw_request": "Data Analyst in Bangalore", "qa_pairs": []}, model
    )
    ambiguous, _, _, ambiguous_source = parse_scope(
        {"raw_request": "Engineer, India", "qa_pairs": []}, model
    )

    assert clear.role == "Data Analyst"
    assert clear_source == "rules"
    assert ambiguous.role == "Engineer"
    assert ambiguous_source == "llm"
    assert len(called) == 1
