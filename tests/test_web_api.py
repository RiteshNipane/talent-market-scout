"""HTTP checks for the optional hosted web interface."""

from types import SimpleNamespace
from pathlib import Path

from fastapi.testclient import TestClient

import api.main as web_api


def client() -> TestClient:
    return TestClient(web_api.app)


def test_hosted_ui_and_config_are_public() -> None:
    assert client().get("/api/health").json() == {"status": "ok"}
    assert "Talent Market Scout" in client().get("/").text
    assert client().get("/api/auth/check").status_code == 404


def test_public_config_exposes_browser_intake(monkeypatch) -> None:
    monkeypatch.setenv("BROWSER_INTAKE", "1")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-secret")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "0")

    response = client().get("/api/config")

    assert response.status_code == 200
    assert response.json() == {
        "browser_intake": True,
        "write_brief": {
            "available": True,
            "configured_providers": ["gemini"],
            "missing_keys": ["NVIDIA_API_KEY", "GROQ_API_KEY"],
            "key_variables": ["NVIDIA_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"],
            "model_overrides": [
                "NVIDIA_WRITE_BRIEF_MODEL",
                "GEMINI_WRITE_BRIEF_MODEL",
                "GROQ_WRITE_BRIEF_MODEL",
            ],
        },
    }
    assert "fixture-secret" not in response.text


def test_vercel_startup_reports_missing_key_names_only(monkeypatch, caplog) -> None:
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "0")
    monkeypatch.setenv("GEMINI_WRITE_BRIEF_MODEL", "model-private-value")

    web_api.report_hosted_configuration()

    assert "MISSING write_brief environment variables" in caplog.text
    assert "NVIDIA_API_KEY" in caplog.text and "GEMINI_API_KEY" in caplog.text
    assert "GROQ_API_KEY" in caplog.text
    assert "model-private-value" not in caplog.text


def test_hosted_startup_lists_missing_nvidia_writer_key(monkeypatch, caplog) -> None:
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "fixture-key")
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("SCOUT_ENABLE_NVIDIA", "0")

    web_api.report_hosted_configuration()

    assert "GROQ_API_KEY" in caplog.text
    assert "NVIDIA_API_KEY" in caplog.text


def test_server_intake_is_default_and_browser_failure_notice_is_visible(monkeypatch) -> None:
    from talent_scout import config

    monkeypatch.delenv("BROWSER_INTAKE", raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda *_args: None)
    frontend = Path(web_api.__file__).resolve().parents[1] / "frontend" / "index.html"
    source = frontend.read_text(encoding="utf-8")

    assert config.browser_intake_enabled() is False
    assert "let browserIntakeEnabled = false;" in source
    assert "Browser intake failed. Continuing with server-side intake" in source
    assert "let payload = { request };" in source
    assert "Enter your password" not in source
    assert "authHeaders" not in source


def test_start_reaches_graph_without_password(monkeypatch) -> None:
    called = False

    def should_not_build_graph():
        nonlocal called
        called = True
        raise ValueError("Missing a model configuration.")

    monkeypatch.setattr(web_api, "graph", should_not_build_graph)
    response = client().post("/api/runs", json={"request": "Data Analyst in Boston"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Missing a model configuration."}
    assert called


def test_start_returns_a_readable_configuration_error(monkeypatch) -> None:
    def missing_model_configuration():
        raise ValueError("Missing a model configuration.")

    monkeypatch.setattr(web_api, "graph", missing_model_configuration)
    response = client().post(
        "/api/runs",
        json={"request": "Engineer in Mumbai, India"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Missing a model configuration."}


def test_stream_reports_pause_for_public_owner(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_USER_ID", "owner")
    plan = {
        "title_variants": ["Data Analyst"],
        "country": "US",
        "where": "Boston",
        "max_days_old": 30,
        "target_postings": 100,
        "min_relevant": 30,
        "distance": 10,
    }

    class FakeGraph:
        def stream(self, command, config, stream_mode):
            assert command["user_id"] == "owner"
            assert stream_mode == "updates"
            yield {"intake": {}}

        def get_state(self, config):
            return SimpleNamespace(
                values={"user_id": "owner"},
                interrupts=[SimpleNamespace(value={"kind": "plan", "plan": plan})],
            )

    monkeypatch.setattr(web_api, "graph", lambda: FakeGraph())
    response = client().post(
        "/api/runs",
        json={"request": "Data Analyst in Boston"},
    )

    assert response.status_code == 200
    assert 'event: step\ndata: {"label": "Reading the hiring request"}' in response.text
    assert '"status": "paused"' in response.text
    assert '"kind": "plan"' in response.text


def test_run_state_is_not_visible_to_another_owner(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_USER_ID", "owner")

    class FakeGraph:
        def get_state(self, config):
            return SimpleNamespace(values={"user_id": "someone-else"}, interrupts=[])

    monkeypatch.setattr(web_api, "graph", lambda: FakeGraph())
    response = client().get("/api/runs/private-thread")

    assert response.status_code == 404


def test_resume_rejects_an_invalid_edited_plan_before_graph_resume(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_USER_ID", "owner")
    plan = {
        "title_variants": ["Data Analyst"],
        "country": "US",
        "where": "Boston",
        "max_days_old": 30,
        "target_postings": 20,
        "min_relevant": 10,
        "distance": 10,
    }

    class FakeGraph:
        stream_called = False

        def get_state(self, config):
            return SimpleNamespace(
                values={"user_id": "owner"},
                interrupts=[SimpleNamespace(value={"kind": "plan", "plan": plan})],
            )

        def stream(self, command, config, stream_mode):
            self.stream_called = True
            return iter(())

    fake_graph = FakeGraph()
    monkeypatch.setattr(web_api, "graph", lambda: fake_graph)
    response = client().post(
        "/api/runs/private-thread/resume",
        json={"edits": {"min_relevant": 30, "target_postings": 20}},
    )

    assert response.status_code == 422
    assert not fake_graph.stream_called
