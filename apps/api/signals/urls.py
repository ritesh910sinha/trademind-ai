from django.urls import path

from . import views

app_name = "signals"

urlpatterns = [
    path("strategies/catalog", views.StrategyCatalogView.as_view(), name="strategy-catalog"),
    path("strategies", views.StrategyListView.as_view(), name="strategies"),
    path("strategies/<uuid:pk>", views.StrategyDetailView.as_view(), name="strategy-detail"),
    path("strategies/<uuid:pk>/runs", views.StrategyRunsView.as_view(), name="strategy-runs"),
    path("strategies/<uuid:pk>/evidence", views.StrategyEvidenceView.as_view(), name="strategy-evidence"),
    path("strategies/<uuid:pk>/backtests", views.StrategyBacktestView.as_view(), name="strategy-backtests"),
    path("strategies/<uuid:pk>/walk-forward", views.StrategyWalkForwardView.as_view(), name="strategy-walk-forward"),
    path("backtests", views.BacktestListView.as_view(), name="backtests"),
    path("backtests/<uuid:pk>", views.BacktestDetailView.as_view(), name="backtest-detail"),
    path("runs/<uuid:pk>", views.ScanRunDetailView.as_view(), name="run-detail"),
    path("signals", views.SignalListView.as_view(), name="signals"),
    path("signals/<uuid:pk>", views.SignalDetailView.as_view(), name="signal-detail"),
    path("risk/policy", views.RiskPolicyView.as_view(), name="risk-policy"),
    path("risk/kill-switch", views.KillSwitchView.as_view(), name="kill-switch"),
]
