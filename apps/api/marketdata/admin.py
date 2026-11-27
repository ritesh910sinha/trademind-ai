from django.contrib import admin

from .models import Candle, CorporateAction, Instrument, MarketDataSource


@admin.register(Instrument)
class InstrumentAdmin(admin.ModelAdmin):
    list_display = ["symbol", "name", "exchange", "segment", "tick_size", "lot_size"]
    list_filter = ["exchange", "segment"]
    search_fields = ["symbol", "name", "isin"]


@admin.register(MarketDataSource)
class MarketDataSourceAdmin(admin.ModelAdmin):
    list_display = ["code", "provider", "is_live", "is_synthetic", "display_allowed", "state"]


@admin.register(Candle)
class CandleAdmin(admin.ModelAdmin):
    list_display = ["instrument", "interval", "start_at", "open", "high", "low", "close", "volume", "source"]
    list_filter = ["source", "interval"]
    date_hierarchy = "start_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False



@admin.register(CorporateAction)
class CorporateActionAdmin(admin.ModelAdmin):
    list_display = ["instrument", "kind", "ex_date", "old_shares", "new_shares", "cash_amount", "source"]
    list_filter = ["kind"]
    search_fields = ["instrument__symbol"]
