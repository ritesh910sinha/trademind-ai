from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions, status
from rest_framework.response import Response
from trademind_quant.evidence import summarize
from trademind_quant.strategies import REGISTRY, get_strategy

from audit.services import record_audit
from core.pagination import DefaultCursorPagination
from marketdata.models import MarketDataSource
from tenancy.models import Role
from tenancy.views import TenantScopedAPIView

from . import backtests, services, tasks
from .models import BacktestRun, ScanRun, Signal, SignalOutcome, StrategyConfig
from .serializers import (
    BacktestCreateSerializer, BacktestDetailSerializer, BacktestSummarySerializer, WalkForwardCreateSerializer,
    KillSwitchSerializer, RiskPolicySerializer, RunCreateSerializer, ScanRunSerializer, SignalDetailSerializer,
    SignalSerializer, StrategyCreateSerializer, StrategySerializer,
)


class Conflict(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"
    default_detail = "The request conflicts with the current state."


class StrategyCatalogView(TenantScopedAPIView):
    def get(self, request):
        return Response([
            {"name": name, "version": cls.version, "description": (cls.__doc__ or "").strip(), "defaults": dict(cls.defaults)}
            for name, cls in sorted(REGISTRY.items())
        ])


class StrategyListView(TenantScopedAPIView):
    @property
    def required_role(self):
        return Role.ANALYST if self.request.method == "POST" else Role.VIEWER

    def get(self, request):
        qs = StrategyConfig.objects.for_tenant(request.tenant).prefetch_related("evidence_snapshots")
        return Response(StrategySerializer(qs, many=True).data)

    def post(self, request):
        body = StrategyCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            strategy = get_strategy(body.validated_data["name"], **body.validated_data["params"])
        except (ValueError, TypeError) as exc:
            raise exceptions.ValidationError({"params": [str(exc)]}) from None
        obj, created = StrategyConfig.objects.get_or_create(
            tenant=request.tenant, name=strategy.name, version=strategy.version, config_hash=strategy.config_hash,
            defaults={"params": strategy.params, "label": body.validated_data["label"], "created_by": request.user},
        )
        if created:
            record_audit("strategy.created", request=request, actor=request.user, subject=obj,
                         metadata={"name": obj.name, "config_hash": obj.config_hash})
        return Response(StrategySerializer(obj).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


def _strategy_or_404(request, pk) -> StrategyConfig:
    return get_object_or_404(StrategyConfig.objects.for_tenant(request.tenant), pk=pk)


class StrategyDetailView(TenantScopedAPIView):
    def get(self, request, pk):
        return Response(StrategySerializer(_strategy_or_404(request, pk)).data)


class StrategyEvidenceView(TenantScopedAPIView):
    def get(self, request, pk):
        strategy = _strategy_or_404(request, pk)
        finals = (
            SignalOutcome.objects.for_tenant(request.tenant)
            .filter(signal__strategy=strategy, realized_r__isnull=False).exclude(status="pending")
            .order_by("exit_session", "signal__created_at").values_list("realized_r", flat=True)
        )
        s = summarize(list(finals))
        return Response({
            "strategy": str(strategy.id),
            "evidence": {k: (str(v) if v is not None and not isinstance(v, (int, str)) else v) for k, v in s.__dict__.items()},
            "note": "Internal research statistics in R multiples; not a performance claim.",
        })


class StrategyRunsView(TenantScopedAPIView):
    required_role = Role.ANALYST

    def post(self, request, pk):
        strategy = _strategy_or_404(request, pk)
        body = RunCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        source = MarketDataSource.objects.filter(code=body.validated_data["source"], state=MarketDataSource.State.ACTIVE).first()
        if source is None:
            raise exceptions.ValidationError({"source": ["Unknown or disabled data source."]})
        key = request.headers.get("Idempotency-Key", "").strip()[:128] or None
        try:
            with transaction.atomic():
                run, created = services.create_scan_run(
                    request.tenant, strategy, source=source, as_of=body.validated_data.get("as_of") or timezone.now(),
                    user=request.user, idempotency_key=key,
                )
                if created:
                    transaction.on_commit(lambda: tasks.execute_scan_run.delay(str(run.id)))
        except services.RiskPolicyRequired as exc:
            raise Conflict(str(exc), code="risk_policy_required") from None
        return Response(
            {**ScanRunSerializer(run).data, "status_url": f"/api/v1/runs/{run.id}"},
            status=status.HTTP_202_ACCEPTED,
        )


class ScanRunDetailView(TenantScopedAPIView):
    def get(self, request, pk):
        run = get_object_or_404(ScanRun.objects.for_tenant(request.tenant).select_related("source", "risk_policy"), pk=pk)
        return Response(ScanRunSerializer(run).data)


class SignalPagination(DefaultCursorPagination):
    ordering = ("-created_at", "id")


class SignalListView(TenantScopedAPIView):
    def get(self, request):
        qs = Signal.objects.for_tenant(request.tenant).select_related("instrument", "risk_policy", "outcome")
        for param, field in (("status", "status"), ("run", "scan_run_id"), ("strategy", "strategy_id")):
            value = request.query_params.get(param)
            if value:
                qs = qs.filter(**{field: value})
        paginator = SignalPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(SignalSerializer(page, many=True).data)


class SignalDetailView(TenantScopedAPIView):
    def get(self, request, pk):
        signal = get_object_or_404(
            Signal.objects.for_tenant(request.tenant).select_related("instrument", "risk_policy").prefetch_related("analyses"),
            pk=pk,
        )
        return Response(SignalDetailSerializer(signal).data)


class RiskPolicyView(TenantScopedAPIView):
    @property
    def required_role(self):
        return Role.ADMIN if self.request.method == "PUT" else Role.VIEWER

    def get(self, request):
        policy = services.current_policy(request.tenant)
        if policy is None:
            raise exceptions.NotFound("No risk policy set yet.", code="risk_policy_required")
        return Response(RiskPolicySerializer(policy).data)

    def put(self, request):
        body = RiskPolicySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        note = data.pop("change_note", "")
        previous = services.current_policy(request.tenant)
        data["kill_switch"] = previous.kill_switch if previous else False
        try:
            policy = services.create_policy_version(request.tenant, user=request.user, note=note, **data)
        except ValueError as exc:
            raise exceptions.ValidationError({"policy": [str(exc)]}) from None
        return Response(RiskPolicySerializer(policy).data, status=status.HTTP_201_CREATED)


class KillSwitchView(TenantScopedAPIView):
    required_role = Role.ADMIN

    def post(self, request):
        body = KillSwitchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        if services.current_policy(request.tenant) is None:
            raise exceptions.NotFound("No risk policy set yet.", code="risk_policy_required")
        engaged = body.validated_data["engaged"]
        policy = services.create_policy_version(
            request.tenant, user=request.user, note=body.validated_data["reason"] or ("kill switch engaged" if engaged else "kill switch released"),
            kill_switch=engaged,
        )
        record_audit("risk.kill_switch_engaged" if engaged else "risk.kill_switch_released", request=request,
                     actor=request.user, subject=policy, metadata={"reason": body.validated_data["reason"]})
        return Response(RiskPolicySerializer(policy).data, status=status.HTTP_201_CREATED)


class _BacktestCreateBase(TenantScopedAPIView):
    required_role = Role.ANALYST
    kind = BacktestRun.Kind.BACKTEST
    serializer_class = BacktestCreateSerializer

    def post(self, request, pk):
        strategy = _strategy_or_404(request, pk)
        body = self.serializer_class(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        source = MarketDataSource.objects.filter(code=data.pop("source"), state=MarketDataSource.State.ACTIVE).first()
        if source is None:
            raise exceptions.ValidationError({"source": ["Unknown or disabled data source."]})
        start, end = data.pop("start"), data.pop("end")
        key = request.headers.get("Idempotency-Key", "").strip()[:128] or None
        try:
            with transaction.atomic():
                run, created = backtests.create_backtest(
                    request.tenant, strategy, kind=self.kind, source=source, start=start, end=end, config=data,
                    user=request.user, idempotency_key=key,
                )
                if created:
                    transaction.on_commit(lambda: tasks.execute_backtest.delay(str(run.id)))
        except services.RiskPolicyRequired as exc:
            raise Conflict(str(exc), code="risk_policy_required") from None
        except (backtests.BacktestRequestError, ValueError, TypeError) as exc:
            raise exceptions.ValidationError({"request": [str(exc)]}) from None
        return Response({**BacktestSummarySerializer(run).data, "status_url": f"/api/v1/backtests/{run.id}"},
                        status=status.HTTP_202_ACCEPTED)


class StrategyBacktestView(_BacktestCreateBase):
    pass


class StrategyWalkForwardView(_BacktestCreateBase):
    kind = BacktestRun.Kind.WALK_FORWARD
    serializer_class = WalkForwardCreateSerializer


class BacktestListView(TenantScopedAPIView):
    def get(self, request):
        qs = BacktestRun.objects.for_tenant(request.tenant).select_related("source", "risk_policy")
        if request.query_params.get("strategy"):
            qs = qs.filter(strategy_id=request.query_params["strategy"])
        return Response(BacktestSummarySerializer(qs[:100], many=True).data)


class BacktestDetailView(TenantScopedAPIView):
    def get(self, request, pk):
        run = get_object_or_404(BacktestRun.objects.for_tenant(request.tenant).select_related("source", "risk_policy"), pk=pk)
        return Response(BacktestDetailSerializer(run).data)
