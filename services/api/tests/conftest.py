import pytest

from app.main import API_SESSIONS, app


@pytest.fixture(autouse=True)
def explicit_loopback_auth_bypass_for_test_client(monkeypatch):
    monkeypatch.delenv("AI_VIDEO_STUDIO_API_TOKEN", raising=False)
    monkeypatch.setenv("AI_VIDEO_STUDIO_DEV_AUTH_BYPASS", "1")
    monkeypatch.setattr(app.state, "test_loopback_auth_bypass", True, raising=False)
    API_SESSIONS.clear()
    yield
    API_SESSIONS.clear()
