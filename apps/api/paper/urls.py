from django.urls import path

from . import views

app_name = "paper"

urlpatterns = [
    path("paper/account", views.AccountView.as_view(), name="account"),
    path("paper/orders", views.OrdersView.as_view(), name="orders"),
    path("paper/orders/preview", views.OrderPreviewView.as_view(), name="order-preview"),
    path("paper/orders/<uuid:pk>/cancel", views.OrderCancelView.as_view(), name="order-cancel"),
    path("paper/trades", views.TradesView.as_view(), name="trades"),
    path("paper/ledger", views.LedgerView.as_view(), name="ledger"),
    path("paper/process", views.ProcessView.as_view(), name="process"),
    path("consents", views.ConsentView.as_view(), name="consents"),
    path("journal", views.JournalView.as_view(), name="journal"),
    path("journal/<uuid:pk>", views.JournalDetailView.as_view(), name="journal-detail"),
    path("insights", views.InsightsView.as_view(), name="insights"),
]
