import pytest
from django.contrib.auth import get_user_model

from audit.models import AuditEvent
from conftest import PASSWORD
from tenancy.models import Role

pytestmark = pytest.mark.django_db


def login(client, email, password=PASSWORD):
    return client.post("/api/v1/auth/login", {"email": email, "password": password}, format="json")


def test_user_manager_normalises_email():
    user = get_user_model().objects.create_user(email="  Mixed@Example.COM ", password=PASSWORD)
    assert user.email == "mixed@example.com"
    assert user.check_password(PASSWORD)


def test_create_user_without_password_is_unusable():
    user = get_user_model().objects.create_user(email="nopass@example.com")
    assert not user.has_usable_password()


def test_create_superuser_sets_flags():
    admin = get_user_model().objects.create_superuser(email="root@example.com", password=PASSWORD)
    assert admin.is_staff and admin.is_superuser


def test_login_success_returns_profile_and_memberships(api_client, make_user, make_tenant, make_membership):
    user = make_user("alice@example.com", full_name="Alice")
    tenant = make_tenant("Tenant A")
    make_membership(user, tenant, Role.ANALYST)

    response = login(api_client, "ALICE@example.com")

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "alice@example.com"
    assert body["memberships"] == [
        {"tenant": {"id": str(tenant.id), "name": "Tenant A", "slug": "tenant-a"}, "role": "analyst"}
    ]
    assert api_client.get("/api/v1/me").status_code == 200
    assert AuditEvent.objects.filter(action="auth.login", actor=user).exists()


def test_login_wrong_password_is_rejected_and_audited_without_raw_email(api_client, make_user):
    make_user("alice@example.com")
    response = login(api_client, "alice@example.com", "wrong")

    assert response.status_code in (401, 403)
    assert response.json()["error"]["code"] == "invalid_credentials"
    event = AuditEvent.objects.get(action="auth.login_failed")
    assert "alice@example.com" not in str(event.metadata)
    assert len(event.metadata["email_sha256"]) == 64


def test_inactive_user_cannot_log_in(api_client, make_user):
    make_user("gone@example.com", is_active=False)
    assert login(api_client, "gone@example.com").status_code in (401, 403)


def test_login_validation_error_uses_envelope(api_client):
    response = api_client.post("/api/v1/auth/login", {"email": "not-an-email"}, format="json")
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert set(error["details"]) == {"email", "password"}


def test_login_is_rate_limited(api_client, make_user):
    make_user("alice@example.com")
    for _ in range(3):  # test settings: login = 3/minute
        login(api_client, "alice@example.com", "wrong")
    response = login(api_client, "alice@example.com")

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "throttled"
    assert "Retry-After" in response


def test_me_requires_authentication(api_client):
    response = api_client.get("/api/v1/me", headers={"X-Request-ID": "req-42"})
    assert response.status_code in (401, 403)
    error = response.json()["error"]
    assert error["code"] == "not_authenticated"
    assert error["request_id"] == "req-42"


def test_logout_ends_session(api_client, make_user):
    user = make_user("alice@example.com")
    login(api_client, "alice@example.com")

    assert api_client.post("/api/v1/auth/logout").status_code == 204
    assert api_client.get("/api/v1/me").status_code in (401, 403)
    assert AuditEvent.objects.filter(action="auth.logout", actor=user).exists()


def test_csrf_endpoint_sets_cookie(api_client):
    response = api_client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    assert "csrftoken" in response.cookies


def test_login_enforces_csrf_for_browsers(make_user):
    from rest_framework.test import APIClient

    make_user("alice@example.com")
    strict = APIClient(enforce_csrf_checks=True)
    assert login(strict, "alice@example.com").status_code == 403

    token = strict.get("/api/v1/auth/csrf").json()["csrf_token"]
    response = strict.post(
        "/api/v1/auth/login",
        {"email": "alice@example.com", "password": PASSWORD},
        format="json",
        headers={"X-CSRFToken": token},
    )
    assert response.status_code == 200
