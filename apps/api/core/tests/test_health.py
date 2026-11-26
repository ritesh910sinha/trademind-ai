import pytest

from core import health
from core.tasks import ping


def test_live_returns_ok(client):
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_live_rejects_post(client):
    assert client.post("/api/v1/health/live").status_code == 405


@pytest.mark.django_db
def test_ready_ok_when_dependencies_up(client, monkeypatch):
    monkeypatch.setattr(health, "check_redis", lambda: True)
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}


@pytest.mark.django_db
def test_ready_503_when_redis_down(client, monkeypatch):
    monkeypatch.setattr(health, "check_redis", lambda: False)
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"] == "unavailable"


def test_ready_503_when_database_down(client, monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: False)
    monkeypatch.setattr(health, "check_redis", lambda: True)
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"


def test_request_id_generated_and_echoed(client):
    response = client.get("/api/v1/health/live")
    assert len(response["X-Request-ID"]) == 36


def test_valid_inbound_request_id_is_reused(client):
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": "abc-123"})
    assert response["X-Request-ID"] == "abc-123"


def test_malformed_inbound_request_id_is_replaced(client):
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": "bad id\nInjected: x"})
    assert response["X-Request-ID"] != "bad id\nInjected: x"
    assert len(response["X-Request-ID"]) == 36


@pytest.mark.django_db
def test_unknown_route_uses_error_envelope(client, settings):
    settings.DEBUG = False
    response = client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "req-1"})
    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "The requested resource was not found.",
            "request_id": "req-1",
            "details": {},
        }
    }


def test_ping_task_runs_eagerly():
    assert ping.apply().get() == "pong"
