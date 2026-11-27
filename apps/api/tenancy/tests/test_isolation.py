"""Cross-tenant isolation: the Stage 2 exit criterion (ARCHITECTURE.md §10)."""
import uuid

import pytest
from django.core.management import call_command

from audit.models import AuditEvent
from audit.services import record_audit
from tenancy.models import Role, Tenant, TenantMembership, role_at_least

pytestmark = pytest.mark.django_db


def as_user(client, user, tenant=None):
    client.force_authenticate(user)
    return {"X-Tenant-ID": str(tenant.id)} if tenant else {}


def test_role_hierarchy():
    assert role_at_least(Role.OWNER, Role.ADMIN)
    assert role_at_least(Role.ADMIN, Role.ADMIN)
    assert not role_at_least(Role.ANALYST, Role.ADMIN)
    assert not role_at_least("unknown", Role.VIEWER)


def test_member_reads_own_tenant(api_client, two_tenants):
    headers = as_user(api_client, two_tenants["alice"], two_tenants["a"])
    response = api_client.get("/api/v1/tenant", headers=headers)
    assert response.status_code == 200
    assert response.json()["id"] == str(two_tenants["a"].id)
    assert response.json()["role"] == "owner"


def test_single_membership_is_the_default_tenant(api_client, two_tenants):
    as_user(api_client, two_tenants["alice"])
    assert api_client.get("/api/v1/tenant").json()["id"] == str(two_tenants["a"].id)


def test_cannot_access_another_tenant(api_client, two_tenants):
    headers = as_user(api_client, two_tenants["alice"], two_tenants["b"])
    response = api_client.get("/api/v1/tenant", headers=headers)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "tenant_not_found"


def test_unknown_and_malformed_tenant_ids_look_the_same(api_client, two_tenants):
    as_user(api_client, two_tenants["alice"])
    for raw in (str(uuid.uuid4()), "not-a-uuid"):
        response = api_client.get("/api/v1/tenant", headers={"X-Tenant-ID": raw})
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "tenant_not_found"


def test_multiple_memberships_require_header(api_client, two_tenants, make_membership):
    make_membership(two_tenants["alice"], two_tenants["b"], Role.VIEWER)
    as_user(api_client, two_tenants["alice"])
    response = api_client.get("/api/v1/tenant")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "tenant_required"


def test_disabled_membership_loses_access(api_client, two_tenants):
    TenantMembership.objects.filter(user=two_tenants["alice"]).update(status=TenantMembership.Status.DISABLED)
    headers = as_user(api_client, two_tenants["alice"], two_tenants["a"])
    assert api_client.get("/api/v1/tenant", headers=headers).status_code == 404


def test_suspended_tenant_loses_access(api_client, two_tenants):
    Tenant.objects.filter(pk=two_tenants["a"].pk).update(status=Tenant.Status.SUSPENDED)
    headers = as_user(api_client, two_tenants["alice"], two_tenants["a"])
    assert api_client.get("/api/v1/tenant", headers=headers).status_code == 404


def test_audit_events_never_leak_across_tenants(api_client, two_tenants):
    record_audit("demo.a", tenant=two_tenants["a"], actor=two_tenants["alice"])
    record_audit("demo.b", tenant=two_tenants["b"], actor=two_tenants["bob"])
    record_audit("demo.system")  # no tenant

    headers = as_user(api_client, two_tenants["alice"], two_tenants["a"])
    response = api_client.get("/api/v1/audit-events", headers=headers)

    assert response.status_code == 200
    actions = [event["action"] for event in response.json()["results"]]
    assert actions == ["demo.a"]


def test_audit_events_require_admin(api_client, two_tenants, make_user, make_membership):
    viewer = make_user("viewer@example.com")
    make_membership(viewer, two_tenants["a"], Role.ANALYST)
    headers = as_user(api_client, viewer, two_tenants["a"])
    response = api_client.get("/api/v1/audit-events", headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_role"


def test_for_tenant_refuses_unscoped_query(two_tenants):
    with pytest.raises(ValueError):
        AuditEvent.objects.for_tenant(None)


def test_create_tenant_command(monkeypatch, django_user_model):
    monkeypatch.setenv("TRADEMIND_OWNER_PASSWORD", "a-long-local-password")
    call_command("create_tenant", name="My Desk", owner_email="Owner@Example.com")

    tenant = Tenant.objects.get(slug="my-desk")
    owner = django_user_model.objects.get(email="owner@example.com")
    assert TenantMembership.objects.get(tenant=tenant, user=owner).role == Role.OWNER
    assert owner.check_password("a-long-local-password")
    assert AuditEvent.objects.filter(action="tenant.created", tenant=tenant).exists()
