from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "MediTrack platform administration"
admin.site.site_title = "MediTrack admin"

urlpatterns = [
    path("platform-admin/", admin.site.urls),
    path("", include("core.urls")),
    path("account/", include("accounts.urls")),
    path("inventory/", include("inventory.urls")),
    path("purchases/", include("purchasing.urls")),
    path("sales/", include("sales.urls")),
    path("reports/", include("reports.urls")),
    path("audit/", include("audit.urls")),
]

handler404 = "core.views.error_404"
handler403 = "core.views.error_403"
handler500 = "core.views.error_500"
