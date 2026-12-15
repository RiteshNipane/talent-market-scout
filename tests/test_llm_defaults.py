"""Provider model defaults need no local environment file or network access."""

from talent_scout import llm


def test_candidates_use_safe_defaults_and_keep_environment_overrides(monkeypatch) -> None:
    monkeypatch.setattr(llm, "load_dotenv", lambda *_args: None)
    for name in (
        "GEMINI_INTAKE_MODEL",
        "GEMINI_WRITE_BRIEF_MODEL",
        "GROQ_INTAKE_MODEL",
        "NVIDIA_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-key")
    monkeypatch.setenv("GROQ_API_KEY", "fixture-key")
    monkeypatch.setenv("GEMINI_WRITE_BRIEF_MODEL", "custom-gemini-model")
    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "0")
    monkeypatch.setattr(
        llm,
        "init_chat_model",
        lambda model, **_kwargs: model,
    )

    intake = llm.candidates("intake")
    lighter_tiers = {
        node: llm.candidates(node) for node in ("plan_search", "fetch_agent", "analyze_batch")
    }
    writing = llm.candidates("write_brief")

    assert [(provider, model) for provider, model, _ in intake] == [
        ("gemini", "gemini-3.1-flash-lite"),
        ("groq", "openai/gpt-oss-20b"),
    ]
    assert [(provider, model) for provider, model, _ in writing] == [
        ("gemini", "custom-gemini-model"),
        ("groq", "openai/gpt-oss-120b"),
    ]
    assert all(
        [model for _, model, _ in candidates] == ["gemini-3.1-flash-lite", "openai/gpt-oss-20b"]
        for candidates in lighter_tiers.values()
    )


def test_nvidia_nim_has_writer_priority_when_key_is_configured(monkeypatch) -> None:
    """NIM is the preferred writer even when other nodes keep NVIDIA disabled."""
    monkeypatch.setattr(llm, "load_dotenv", lambda *_args: None)
    monkeypatch.setenv("NVIDIA_API_KEY", "fixture-key")
    monkeypatch.setenv("NVIDIA_WRITE_BRIEF_MODEL", "nvidia/test-model")
    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-key")
    monkeypatch.setenv("GROQ_API_KEY", "fixture-key")
    calls = []

    def fake_init(model, **kwargs):
        calls.append((model, kwargs))
        return model

    monkeypatch.setattr(llm, "init_chat_model", fake_init)

    writing = llm.candidates("write_brief")
    intake = llm.candidates("intake")

    assert [provider for provider, _, _ in writing] == ["nvidia", "gemini", "groq"]
    assert writing[0][1] == "nvidia/test-model"
    assert calls[0][1]["base_url"] == "https://integrate.api.nvidia.com/v1"
    assert [provider for provider, _, _ in intake] == ["gemini", "groq"]
