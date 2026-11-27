from rest_framework import serializers

from tenancy.models import TenantMembership


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=256, trim_whitespace=False, write_only=True)


def serialize_me(user) -> dict:
    memberships = (
        TenantMembership.objects.active()
        .filter(user=user)
        .select_related("tenant")
        .order_by("tenant__name")
    )
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "memberships": [
            {
                "tenant": {"id": str(m.tenant.id), "name": m.tenant.name, "slug": m.tenant.slug},
                "role": m.role,
            }
            for m in memberships
        ],
    }
