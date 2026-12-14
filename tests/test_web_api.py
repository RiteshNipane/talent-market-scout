"""HTTP checks for the optional hosted web interface."""

from types import SimpleNamespace
from pathlib import Path

from fastapi.testclient import TestClient

import api.main as web_api


def client() -> TestClient:
    return TestClient(web_api.app)


def test_auth_check_requires_the_configured_password(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")

    assert client().get("/api/health").json() == {"status": "ok"}
    assert "Talent Market Scout" in client().get("/").text
    assert client().get("/api/auth/check").status_code == 401
    assert client().get("/api/auth/check", auth=("scout", "wrong-password")).status_code == 401
    response = client().get("/api/auth/check", auth=("scout", "safe-test-password"))

    assert response.status_code == 200
    assert response.json() == {"authenticated": True}


def test_auth_check_reports_unconfigured_hosted_password(monkeypatch) -> None:
    monkeypatch.delenv("SCOUT_UI_PASSWORD", raising=False)

    response = client().get("/api/auth/check", auth=("scout", "unused"))

    assert response.status_code == 503
    assert response.json() == {"detail": "Hosted access password is not configured."}


def test_config_exposes_browser_intake_only_after_authentication(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")
    monkeypatch.setenv("BROWSER_INTAKE", "1")

    assert client().get("/api/config").status_code == 401
    response = client().get("/api/config", auth=("scout", "safe-test-password"))

    assert response.status_code == 200
    assert response.json() == {"browser_intake": True}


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


def test_start_requires_authentication_before_building_graph(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")

    def should_not_build_graph():
        raise AssertionError("unauthenticated requests must not initialize providers")

    monkeypatch.setattr(web_api, "graph", should_not_build_graph)
    response = client().post("/api/runs", json={"request": "Data Analyst in Boston"})

    assert response.status_code == 401


def test_start_returns_a_readable_configuration_error(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")

    def missing_model_configuration():
        raise ValueError("Missing a model configuration.")

    monkeypatch.setattr(web_api, "graph", missing_model_configuration)
    response = client().post(
        "/api/runs",
        json={"request": "Engineer in Mumbai, India"},
        auth=("scout", "safe-test-password"),
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Missing a model configuration."}


def test_stream_reports_pause_and_limits_run_to_authenticated_owner(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")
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
        auth=("scout", "safe-test-password"),
    )

    assert response.status_code == 200
    assert 'event: step\ndata: {"label": "Reading the hiring request"}' in response.text
    assert '"status": "paused"' in response.text
    assert '"kind": "plan"' in response.text


def test_run_state_is_not_visible_to_another_owner(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")
    monkeypatch.setenv("SCOUT_USER_ID", "owner")

    class FakeGraph:
        def get_state(self, config):
            return SimpleNamespace(values={"user_id": "someone-else"}, interrupts=[])

    monkeypatch.setattr(web_api, "graph", lambda: FakeGraph())
    response = client().get("/api/runs/private-thread", auth=("scout", "safe-test-password"))

    assert response.status_code == 404


def test_resume_rejects_an_invalid_edited_plan_before_graph_resume(monkeypatch) -> None:
    monkeypatch.setenv("SCOUT_UI_PASSWORD", "safe-test-password")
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
        auth=("scout", "safe-test-password"),
    )

    assert response.status_code == 422
    assert not fake_graph.stream_called
