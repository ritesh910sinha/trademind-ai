from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("core.urls")),
    path("api/v1/", include("accounts.urls")),
    path("api/v1/", include("tenancy.urls")),
    path("api/v1/", include("audit.urls")),
    path("api/v1/", include("marketdata.urls")),
    path("api/v1/", include("signals.urls")),
    path("api/v1/", include("paper.urls")),
]

handler404 = "core.views.not_found"
handler500 = "core.views.server_error"
