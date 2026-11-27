from datetime import date, datetime, time, timedelta

from django.utils import timezone

from rest_framework import exceptions, serializers
from rest_framework.response import Response

from core.pagination import DefaultCursorPagination
from tenancy.views import TenantScopedAPIView

from .models import Candle, Instrument, MarketDataSource
from .overview import display_source, market_overview
from .providers.fixture import IST

MAX_CANDLES = 1000


class InstrumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Instrument
        fields = ["id", "exchange", "segment", "symbol", "isin", "name", "tick_size", "lot_size", "currency"]


class InstrumentPagination(DefaultCursorPagination):
    ordering = ("symbol", "id")


class InstrumentListView(TenantScopedAPIView):
    def get(self, request):
        queryset = Instrument.objects.all()
        symbol = request.query_params.get("symbol", "").strip().upper()
        if symbol:
            queryset = queryset.filter(symbol__startswith=symbol)
        paginator = InstrumentPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(InstrumentSerializer(page, many=True).data)


class CandleQuerySerializer(serializers.Serializer):
    instrument = serializers.UUIDField()
    interval = serializers.ChoiceField(choices=Candle.Interval.choices, default=Candle.Interval.DAY)
    source = serializers.SlugField(required=False)
    start = serializers.DateField()
    end = serializers.DateField()

    def validate(self, attrs):
        if attrs["end"] < attrs["start"]:
            raise serializers.ValidationError({"end": "Must be on or after start."})
        return attrs


class CandleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Candle
        fields = ["start_at", "end_at", "open", "high", "low", "close", "volume", "is_adjusted", "quality_flags"]


def _ist_day_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(start, time.min, tzinfo=IST),
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=IST),
    )


class CandleListView(TenantScopedAPIView):
    """Bars for one instrument, with source and freshness metadata on every response."""

    def get(self, request):
        query = CandleQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data

        instrument = Instrument.objects.filter(id=params["instrument"]).first()
        if instrument is None:
            raise exceptions.NotFound("Instrument not found.", code="instrument_not_found")

        sources = MarketDataSource.objects.filter(state=MarketDataSource.State.ACTIVE, display_allowed=True)
        if "source" in params:
            sources = sources.filter(code=params["source"])
        source = sources.order_by("is_synthetic", "code").first()
        if source is None:
            raise exceptions.NotFound("No displayable data source.", code="source_not_found")

        lower, upper = _ist_day_bounds(params["start"], params["end"])
        candles = list(
            Candle.objects.filter(
                source=source,
                instrument=instrument,
                interval=params["interval"],
                start_at__gte=lower,
                start_at__lt=upper,
            ).order_by("start_at")[: MAX_CANDLES + 1]
        )
        truncated = len(candles) > MAX_CANDLES
        candles = candles[:MAX_CANDLES]

        return Response(
            {
                "instrument": InstrumentSerializer(instrument).data,
                "interval": params["interval"],
                "source": {
                    "code": source.code,
                    "provider": source.provider,
                    "is_live": source.is_live,
                    "is_synthetic": source.is_synthetic,
                    "allowed_use": source.allowed_use,
                },
                "as_of": max((c.received_at for c in candles), default=None),
                "truncated": truncated,
                "candles": CandleSerializer(candles, many=True).data,
            }
        )


class MarketOverviewView(TenantScopedAPIView):
    """Quotes, technical stats and breadth for every listed instrument, from closed bars only."""

    def get(self, request):
        source = display_source(request.query_params.get("source") or None)
        if source is None:
            raise exceptions.NotFound("No displayable data source.", code="source_not_found")
        return Response(market_overview(source, timezone.now()))
