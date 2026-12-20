from django.urls import path

from dashboard.views import DashboardSummaryView, DashboardAdditionsPrintView, kitchen_calendar


urlpatterns = [
    path("kitchen-calendar/", kitchen_calendar, name="kitchen-calendar"),
    path("dashboard/", DashboardSummaryView.as_view(), name="dashboard-summary"),
    path(
        "dashboard/print-additions/",
        DashboardAdditionsPrintView.as_view(),
        name="dashboard-print-additions",
    ),
]
