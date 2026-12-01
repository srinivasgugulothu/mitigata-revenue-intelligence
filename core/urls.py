from django.urls import path

from core import views

urlpatterns = [
    path("", views.overview, name="overview"),
    path("reconciliation/", views.reconciliation, name="reconciliation"),
    path("kpis/", views.kpis, name="kpis"),
    path("forecast/", views.forecast, name="forecast"),
    path("capacity/", views.capacity, name="capacity"),
    path("accounts/", views.accounts, name="accounts"),
    path("quality/", views.quality, name="quality"),
    path("downloads/", views.downloads, name="downloads"),
    path("download/<path:name>", views.download, name="download"),
]
