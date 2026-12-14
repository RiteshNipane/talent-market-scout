"""Offline checks for the SQLite model-response cache."""

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from talent_scout import llm
from talent_scout.prompts import PROMPT_VERSIONS
from talent_scout.response_cache import cache_key, decode_response, encode_response
from talent_scout.schemas import ParsedRequest


class FakeChat:
    def __init__(self) -> None:
        self.calls = 0

    def with_structured_output(self, schema):
        def respond(_messages):
            self.calls += 1
            return schema(role="Data Analyst", location="Bangalore", country="in")

        return RunnableLambda(respond)


def test_second_identical_model_call_uses_disk_cache(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LLM_CACHE", "1")
    monkeypatch.setenv("LLM_CACHE_PATH", str(tmp_path / "responses.sqlite"))
    chat = FakeChat()
    model = llm.get_model("intake", schema=ParsedRequest, providers=[("fake", "small-model", chat)])
    messages = [("system", "Extract role."), ("human", '{"request":"Data Analyst in Bangalore"}')]

    first, first_receipt = model.invoke(messages)
    second, second_receipt = model.invoke(messages)

    assert first == second
    assert chat.calls == 1
    assert first_receipt["cache_hit"] is False
    assert second_receipt["cache_hit"] is True


def test_cache_key_changes_with_model_and_prompt_version(monkeypatch) -> None:
    messages = [("system", "Extract."), ("human", "{}")]
    original = cache_key("intake", "fake", "small-model", messages)

    assert cache_key("intake", "fake", "different-model", messages) != original
    monkeypatch.setitem(PROMPT_VERSIONS, "intake", "next-version")
    assert cache_key("intake", "fake", "small-model", messages) != original


def test_cached_tool_call_restores_as_ai_message() -> None:
    message = AIMessage(
        content="",
        tool_calls=[{"name": "search_jobs", "args": {"title": "Analyst"}, "id": "call-1"}],
    )

    restored = decode_response(encode_response(message))

    assert isinstance(restored, AIMessage)
    assert restored.tool_calls == message.tool_calls


def test_no_cache_setting_calls_model_each_time(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LLM_CACHE", "0")
    monkeypatch.setenv("LLM_CACHE_PATH", str(tmp_path / "responses.sqlite"))
    chat = FakeChat()
    model = llm.get_model("intake", schema=ParsedRequest, providers=[("fake", "small-model", chat)])
    messages = [("system", "Extract role."), ("human", '{"request":"Data Analyst in Bangalore"}')]

    model.invoke(messages)
    model.invoke(messages)

    assert chat.calls == 2
