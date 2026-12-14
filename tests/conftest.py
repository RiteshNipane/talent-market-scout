"""Keep persistent model-cache tests isolated from unrelated graph fixtures."""

import pytest


@pytest.fixture(autouse=True)
def isolate_model_cache(tmp_path, monkeypatch) -> None:
    """Give each test its own cache file so cached fixtures cannot mask a test's call path."""
    monkeypatch.setenv("LLM_CACHE", "1")
    monkeypatch.setenv("LLM_CACHE_PATH", str(tmp_path / "llm-responses.sqlite3"))
