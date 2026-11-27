from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Role
from .permissions import HasTenantRole


class TenantScopedAPIView(APIView):
    """Base view for anything that reads or writes tenant data."""

    permission_classes = [IsAuthenticated, HasTenantRole]
    required_role = Role.VIEWER


class CurrentTenantView(TenantScopedAPIView):
    def get(self, request):
        tenant = request.tenant
        return Response(
            {
                "id": str(tenant.id),
                "name": tenant.name,
                "slug": tenant.slug,
                "status": tenant.status,
                "role": request.membership.role,
            }
        )
