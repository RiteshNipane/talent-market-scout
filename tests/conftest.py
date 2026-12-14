"""Keep persistent model-cache tests isolated from unrelated graph fixtures."""

import pytest


@pytest.fixture(autouse=True)
def isolate_model_cache(tmp_path, monkeypatch) -> None:
    """Give each test its own cache file so cached fixtures cannot mask a test's call path."""
    monkeypatch.setenv("LLM_CACHE", "1")
    monkeypatch.setenv("LLM_CACHE_PATH", str(tmp_path / "llm-responses.sqlite3"))
    monkeypatch.setenv("ANALYSIS_CACHE", "1")
    monkeypatch.setenv("ANALYSIS_CACHE_PATH", str(tmp_path / "posting-analyses.sqlite3"))
    monkeypatch.setenv("ANALYZE_ONLY_TITLE_MATCHES", "1")
    monkeypatch.setenv("SNIPPET_MAX_CHARS", "500")
    monkeypatch.setenv("MAX_ANALYSED_POSTINGS", "500")
    monkeypatch.setenv("DEV_MODE", "0")
    monkeypatch.setenv("MAX_TOKENS_PER_RUN", "0")
