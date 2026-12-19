import pytest

from app.core.config import get_settings


def test_health_and_request_id(client):
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/health/ready")
    assert r.status_code == 200 and r.json()["database"] == "up"
    assert r.headers["X-Request-ID"]
    assert client.get("/health", headers={"X-Request-ID": "abc"}).headers["X-Request-ID"] == "abc"


def test_production_refuses_dev_secret(monkeypatch):
    from app.main import create_app
    from app.main import DEV_SECRET
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "session_secret", DEV_SECRET)
    with pytest.raises(RuntimeError):
        create_app()
