from django.urls import path

from . import views

app_name = "tenancy"

urlpatterns = [
    path("tenant", views.CurrentTenantView.as_view(), name="current-tenant"),
]
