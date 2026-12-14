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
