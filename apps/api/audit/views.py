from rest_framework import serializers

from core.pagination import DefaultCursorPagination
from tenancy.models import Role
from tenancy.views import TenantScopedAPIView

from .models import AuditEvent


class AuditEventSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", default=None, read_only=True)

    class Meta:
        model = AuditEvent
        fields = [
            "id", "action", "actor_email", "subject_type", "subject_id",
            "request_id", "ip_address", "metadata", "created_at",
        ]


class AuditEventPagination(DefaultCursorPagination):
    ordering = ("-created_at", "-id")


class AuditEventListView(TenantScopedAPIView):
    required_role = Role.ADMIN

    def get(self, request):
        queryset = AuditEvent.objects.for_tenant(request.tenant).select_related("actor")
        paginator = AuditEventPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(AuditEventSerializer(page, many=True).data)
