import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from tenancy.models import Role, Tenant, TenantMembership

PASSWORD = "correct horse battery staple"


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()  # throttle counters live in the cache
    yield
    cache.clear()


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def make_user(django_user_model):
    def _make(email="user@example.com", password=PASSWORD, **extra):
        return django_user_model.objects.create_user(email=email, password=password, **extra)

    return _make


@pytest.fixture
def make_tenant():
    def _make(name="Tenant A", slug=None, **extra):
        return Tenant.objects.create(name=name, slug=slug or name.lower().replace(" ", "-"), **extra)

    return _make


@pytest.fixture
def make_membership():
    def _make(user, tenant, role=Role.VIEWER, **extra):
        return TenantMembership.objects.create(user=user, tenant=tenant, role=role, **extra)

    return _make


@pytest.fixture
def two_tenants(make_user, make_tenant, make_membership):
    """Alice owns tenant A, Bob owns tenant B. Neither belongs to the other's tenant."""
    alice, bob = make_user("alice@example.com"), make_user("bob@example.com")
    tenant_a, tenant_b = make_tenant("Tenant A"), make_tenant("Tenant B")
    make_membership(alice, tenant_a, Role.OWNER)
    make_membership(bob, tenant_b, Role.OWNER)
    return {"alice": alice, "bob": bob, "a": tenant_a, "b": tenant_b}
