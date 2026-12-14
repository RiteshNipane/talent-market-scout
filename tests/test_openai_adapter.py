"""NVIDIA's OpenAI-compatible transport is exercised without network access."""

import json
import httpx
from langchain_openai import ChatOpenAI
from talent_scout.llm import get_model
from talent_scout.tools.adzuna import make_search_tool


def test_nvidia_wire_schema() -> None:
    """Expose only the public title and page arguments over chat completions."""

    def serve(request: httpx.Request) -> httpx.Response:
        """Return a local SDK response after inspecting the wire request."""
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        function = payload["tools"][0]["function"]
        assert set(function["parameters"]["properties"]) == {"title", "page"}
        return httpx.Response(
            200,
            json={
                "id": "test",
                "model": "fixture",
                "created": 1,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "done"},
                    }
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        chat = ChatOpenAI(
            api_key="fixture",
            model="fixture",
            base_url="https://integrate.api.nvidia.com/v1",
            http_client=client,
            use_responses_api=False,
        )
        bound = get_model(
            "fetch_agent", tools=[make_search_tool()], providers=[("nvidia", "fixture", chat)]
        )
        result, receipt = bound.invoke("Select a page")
        assert result.content == "done" and receipt["provider"] == "nvidia"


def test_nvidia_is_opt_in_for_the_default_provider_chain(monkeypatch) -> None:
    """Keep NVIDIA available for explicit checks without making it a default fallback."""
    from talent_scout import llm

    for key in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("NVIDIA_API_KEY", "fixture-key")
    monkeypatch.setenv("NVIDIA_INTAKE_MODEL", "fixture-model")
    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "0")
    monkeypatch.setattr(llm, "init_chat_model", lambda *_args, **_kwargs: object())

    assert llm.candidates("intake") == []

    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "1")
    candidates = llm.candidates("intake")
    assert [(provider, model) for provider, model, _ in candidates] == [("nvidia", "fixture-model")]
