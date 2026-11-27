"""Resolve the request's tenant and enforce role checks on the server side.

The client names its tenant in the X-Tenant-ID header. If the header is missing and the
user belongs to exactly one tenant, that tenant is used. A tenant the user is not an
active member of is reported as not found, so tenant IDs cannot be probed.
"""
import uuid

from rest_framework import exceptions
from rest_framework.permissions import BasePermission

from .models import Role, TenantMembership, role_at_least

TENANT_HEADER = "X-Tenant-ID"


def resolve_membership(request) -> TenantMembership:
    memberships = TenantMembership.objects.active().filter(user=request.user).select_related("tenant")
    raw = request.headers.get(TENANT_HEADER, "").strip()

    if not raw:
        found = list(memberships[:2])
        if len(found) == 1:
            return found[0]
        if not found:
            raise exceptions.NotFound("Tenant not found.", code="tenant_not_found")
        raise exceptions.ParseError(f"Send the {TENANT_HEADER} header to choose a tenant.", code="tenant_required")

    try:
        tenant_id = uuid.UUID(raw)
    except ValueError:
        raise exceptions.NotFound("Tenant not found.", code="tenant_not_found") from None

    membership = memberships.filter(tenant_id=tenant_id).first()
    if membership is None:
        raise exceptions.NotFound("Tenant not found.", code="tenant_not_found")
    return membership


class HasTenantRole(BasePermission):
    """Sets request.tenant / request.membership and checks view.required_role."""

    def has_permission(self, request, view) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False
        membership = resolve_membership(request)
        request.membership = membership
        request.tenant = membership.tenant
        required = getattr(view, "required_role", Role.VIEWER)
        if not role_at_least(membership.role, required):
            raise exceptions.PermissionDenied(
                "Your role does not allow this action.", code="insufficient_role"
            )
        return True
