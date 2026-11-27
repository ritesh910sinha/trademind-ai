from django.urls import path

from . import views

app_name = "marketdata"

urlpatterns = [
    path("instruments", views.InstrumentListView.as_view(), name="instruments"),
    path("candles", views.CandleListView.as_view(), name="candles"),
    path("market/overview", views.MarketOverviewView.as_view(), name="market-overview"),
]
