from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import exceptions, serializers, status
from rest_framework.response import Response

from marketdata.models import MarketDataSource
from signals.models import Signal
from signals.views import Conflict
from tenancy.models import Role
from tenancy.views import TenantScopedAPIView

from . import services
from .models import ConsentRecord, JournalEntry, PaperAccount, PaperLedgerEntry, PaperOrder, PaperTrade


def _json_safe(value):
    """API convention: money and prices as strings, dates as ISO strings."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _raise(exc: services.PaperError):
    if exc.code in {"paper_account_exists", "risk_policy_required"}:
        raise Conflict(str(exc), code=exc.code)
    if exc.code == "not_found":
        raise exceptions.NotFound(str(exc), code="not_found")
    raise exceptions.ValidationError({exc.code: [str(exc)]})


def _account(request) -> PaperAccount:
    account = PaperAccount.objects.filter(tenant=request.tenant).first()
    if account is None:
        raise exceptions.NotFound("No paper account yet.", code="paper_account_required")
    return account


class OrderSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol")
    signal = serializers.CharField(source="signal_id", allow_null=True)

    class Meta:
        model = PaperOrder
        fields = ["id", "symbol", "side", "quantity", "stop", "target", "status", "reason", "signal", "risk_checks",
                  "placed_at", "fill_session", "fill_price", "charges"]


class TradeSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol")

    class Meta:
        model = PaperTrade
        fields = ["id", "symbol", "setup", "entry_session", "exit_session", "entry_price", "exit_price", "quantity",
                  "stop", "target", "exit_reason", "holding_sessions", "gross_pnl", "charges", "net_pnl", "r_multiple"]


class LedgerSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaperLedgerEntry
        fields = ["kind", "amount", "balance_after", "memo", "created_at"]


class JournalSerializer(serializers.ModelSerializer):
    paper_trade = serializers.PrimaryKeyRelatedField(queryset=PaperTrade.objects.none(), required=False, allow_null=True)

    class Meta:
        model = JournalEntry
        fields = ["id", "paper_trade", "symbol", "setup", "entry_date", "exit_date", "entry_price", "exit_price", "quantity",
                  "planned_quantity", "stop", "charges", "notes", "tags", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_tags(self, value):
        if not isinstance(value, list) or len(value) > 10 or not all(isinstance(t, str) and len(t) <= 32 for t in value):
            raise serializers.ValidationError("Up to 10 short text tags.")
        return value


class AccountView(TenantScopedAPIView):
    @property
    def required_role(self):
        return Role.ADMIN if self.request.method == "POST" else Role.VIEWER

    def get(self, request):
        return Response(_json_safe(services.portfolio(_account(request))))

    def post(self, request):
        try:
            cash = Decimal(str(request.data.get("starting_cash") or "0"))
        except ArithmeticError:
            cash = Decimal(0)
        if not Decimal("10000") <= cash <= Decimal("100000000"):
            raise exceptions.ValidationError({"starting_cash": ["Between ₹10,000 and ₹10 crore."]})
        source = MarketDataSource.objects.filter(code=request.data.get("source", "fixture"), state="active").first()
        if source is None:
            raise exceptions.ValidationError({"source": ["Unknown or disabled data source."]})
        try:
            account = services.open_account(request.tenant, starting_cash=cash, source=source, user=request.user)
        except services.PaperError as exc:
            _raise(exc)
        return Response(_json_safe(services.portfolio(account)), status=status.HTTP_201_CREATED)


class OrdersView(TenantScopedAPIView):
    @property
    def required_role(self):
        return Role.ANALYST if self.request.method == "POST" else Role.VIEWER

    def get(self, request):
        qs = _account(request).orders.select_related("instrument")[:200]
        return Response(OrderSerializer(qs, many=True).data)

    def post(self, request):
        account = _account(request)
        key = request.headers.get("Idempotency-Key", "").strip()[:128]
        if not key:
            raise exceptions.ValidationError({"Idempotency-Key": ["Send an Idempotency-Key header with every order."]})
        side = request.data.get("side", "buy")
        if side not in {"buy", "sell"}:
            raise exceptions.ValidationError({"side": ["buy or sell"]})
        signal = None
        if request.data.get("signal"):
            signal = Signal.objects.for_tenant(request.tenant).filter(pk=request.data["signal"]).first()
            if signal is None:
                raise exceptions.NotFound("Signal not found.", code="not_found")
        try:
            qty = int(request.data["quantity"]) if request.data.get("quantity") else None
            order, created = services.place_order(
                account, request.user, side=side, signal=signal, symbol=request.data.get("symbol"), quantity=qty,
                stop=request.data.get("stop"), target=request.data.get("target"), idempotency_key=key, request=request,
            )
        except services.PaperError as exc:
            _raise(exc)
        except (ValueError, ArithmeticError) as exc:
            raise exceptions.ValidationError({"order": [str(exc)]}) from None
        return Response(OrderSerializer(order).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class OrderPreviewView(TenantScopedAPIView):
    """Dry run of a buy: allowed size, every risk check and the charges. Saves nothing."""

    required_role = Role.VIEWER

    def post(self, request):
        account = _account(request)
        signal = None
        if request.data.get("signal"):
            signal = Signal.objects.for_tenant(request.tenant).filter(pk=request.data["signal"]).first()
            if signal is None:
                raise exceptions.NotFound("Signal not found.", code="not_found")
        try:
            qty = int(request.data["quantity"]) if request.data.get("quantity") not in (None, "") else None
            preview = services.preview_buy(account, signal=signal, symbol=request.data.get("symbol"), quantity=qty,
                                           stop=request.data.get("stop"), target=request.data.get("target"))
        except services.PaperError as exc:
            _raise(exc)
        except (ValueError, ArithmeticError) as exc:
            raise exceptions.ValidationError({"order": [str(exc)]}) from None
        return Response(_json_safe(preview))


class OrderCancelView(TenantScopedAPIView):
    required_role = Role.ANALYST

    def post(self, request, pk):
        order = get_object_or_404(PaperOrder.objects.for_tenant(request.tenant), pk=pk)
        try:
            services.cancel_order(order, request.user, request=request)
        except services.PaperError as exc:
            _raise(exc)
        return Response(OrderSerializer(order).data)


class TradesView(TenantScopedAPIView):
    def get(self, request):
        return Response(TradeSerializer(_account(request).trades.select_related("instrument")[:500], many=True).data)


class LedgerView(TenantScopedAPIView):
    def get(self, request):
        return Response(LedgerSerializer(_account(request).ledger.all()[:1000], many=True).data)


class ProcessView(TenantScopedAPIView):
    required_role = Role.ADMIN

    def post(self, request):
        return Response(services.process_account(_account(request)))


class ConsentView(TenantScopedAPIView):
    def get(self, request):
        return Response({
            "notice_version": services.NOTICE_VERSION,
            "purposes": [
                {"purpose": value, "description": label, "granted": services.has_consent(request.tenant, request.user, value)}
                for value, label in ConsentRecord.Purpose.choices
            ],
        })

    def post(self, request):
        purpose = request.data.get("purpose")
        if purpose not in ConsentRecord.Purpose.values or not isinstance(request.data.get("granted"), bool):
            raise exceptions.ValidationError({"consent": ["Send purpose (one of the listed purposes) and granted (true/false)."]})
        with transaction.atomic():
            services.set_consent(request.tenant, request.user, purpose, request.data["granted"], request=request)
        return self.get(request)


def _require_journal_consent(request):
    if not services.has_consent(request.tenant, request.user, ConsentRecord.Purpose.JOURNAL_ANALYTICS):
        raise exceptions.PermissionDenied("Turn on journal and insights consent first.", code="consent_required")


class JournalView(TenantScopedAPIView):
    def get(self, request):
        _require_journal_consent(request)
        qs = JournalEntry.objects.for_tenant(request.tenant).filter(user=request.user)[:500]
        return Response(JournalSerializer(qs, many=True).data)

    def post(self, request):
        _require_journal_consent(request)
        body = JournalSerializer(data=request.data)
        account = PaperAccount.objects.filter(tenant=request.tenant).first()
        body.fields["paper_trade"].queryset = account.trades.all() if account else PaperTrade.objects.none()
        body.is_valid(raise_exception=True)
        entry = body.save(tenant=request.tenant, user=request.user)
        return Response(JournalSerializer(entry).data, status=status.HTTP_201_CREATED)


class JournalDetailView(TenantScopedAPIView):
    def delete(self, request, pk):
        entry = get_object_or_404(JournalEntry.objects.for_tenant(request.tenant).filter(user=request.user), pk=pk)
        entry.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class InsightsView(TenantScopedAPIView):
    def get(self, request):
        _require_journal_consent(request)
        return Response(_json_safe(services.user_insights(request.tenant, request.user)))
