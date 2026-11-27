from django.contrib import admin

from .models import ConsentRecord, JournalEntry, PaperAccount, PaperLedgerEntry, PaperOrder, PaperPosition, PaperTrade


class ReadOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


for model in (PaperAccount, PaperOrder, PaperPosition, PaperTrade, PaperLedgerEntry, ConsentRecord, JournalEntry):
    admin.site.register(model, ReadOnly)
