from django.contrib import admin

from .models import AgentAnalysis, BacktestRun, RiskPolicyVersion, ScanRun, Signal, SignalOutcome, StrategyConfig, StrategyEvidenceSnapshot


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(StrategyConfig)
class StrategyConfigAdmin(admin.ModelAdmin):
    list_display = ["name", "version", "config_hash", "label", "tenant", "status", "created_at"]
    list_filter = ["name", "status"]
    readonly_fields = ["name", "version", "params", "config_hash", "tenant", "created_by", "created_at"]


@admin.register(RiskPolicyVersion)
class RiskPolicyAdmin(ReadOnlyAdmin):
    list_display = ["tenant", "version", "capital", "risk_per_trade_pct", "max_open_positions", "kill_switch", "created_at"]


@admin.register(ScanRun)
class ScanRunAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "tenant", "strategy", "as_of", "status"]
    list_filter = ["status"]


@admin.register(Signal)
class SignalAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "tenant", "instrument", "status", "entry_reference", "stop", "target", "quantity"]
    list_filter = ["status"]


admin.site.register(SignalOutcome, ReadOnlyAdmin)
admin.site.register(StrategyEvidenceSnapshot, ReadOnlyAdmin)
admin.site.register(AgentAnalysis, ReadOnlyAdmin)



@admin.register(BacktestRun)
class BacktestRunAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "tenant", "strategy", "kind", "start_date", "end_date", "status"]
    list_filter = ["kind", "status"]
