from decimal import Decimal

from rest_framework import serializers
from trademind_quant.strategies import REGISTRY

from .models import AgentAnalysis, BacktestRun, RiskPolicyVersion, ScanRun, Signal, SignalOutcome, StrategyConfig, StrategyEvidenceSnapshot


class StrategyCreateSerializer(serializers.Serializer):
    name = serializers.ChoiceField(choices=sorted(REGISTRY))
    params = serializers.DictField(required=False, default=dict)
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class EvidenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = StrategyEvidenceSnapshot
        fields = ["n", "wins", "losses", "hit_rate", "hit_rate_low", "hit_rate_high", "avg_r", "profit_factor",
                  "max_drawdown_r", "status", "computed_at"]


class StrategySerializer(serializers.ModelSerializer):
    latest_evidence = serializers.SerializerMethodField()

    class Meta:
        model = StrategyConfig
        fields = ["id", "name", "version", "params", "config_hash", "label", "status", "created_at", "latest_evidence"]

    def get_latest_evidence(self, obj):
        snap = obj.evidence_snapshots.first()
        return EvidenceSerializer(snap).data if snap else None


class RunCreateSerializer(serializers.Serializer):
    as_of = serializers.DateTimeField(required=False)
    source = serializers.SlugField(required=False, default="fixture")

    def validate_as_of(self, value):
        if value.tzinfo is None:
            raise serializers.ValidationError("Must include a timezone.")
        return value


class ScanRunSerializer(serializers.ModelSerializer):
    strategy = serializers.CharField(source="strategy_id")
    source = serializers.CharField(source="source.code")
    risk_policy_version = serializers.IntegerField(source="risk_policy.version")

    class Meta:
        model = ScanRun
        fields = ["id", "strategy", "source", "risk_policy_version", "as_of", "expected_session", "status", "counts",
                  "calendar_version", "quant_version", "error", "created_at", "started_at", "finished_at"]


class OutcomeSerializer(serializers.ModelSerializer):
    class Meta:
        model = SignalOutcome
        fields = ["status", "horizon_sessions", "sessions_observed", "exit_session", "exit_price", "realized_r",
                  "mfe_r", "mae_r", "evaluated_through", "evaluated_at"]


class AnalysisSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentAnalysis
        fields = ["provider", "model", "status", "output", "error", "prompt_version", "schema_version", "created_at"]


class SignalSerializer(serializers.ModelSerializer):
    symbol = serializers.CharField(source="instrument.symbol")
    strategy = serializers.CharField(source="strategy_id")
    scan_run = serializers.CharField(source="scan_run_id")
    risk_policy_version = serializers.IntegerField(source="risk_policy.version")
    outcome = serializers.SerializerMethodField()

    class Meta:
        model = Signal
        fields = ["id", "symbol", "strategy", "scan_run", "session_date", "side", "status", "entry_reference", "stop",
                  "target", "reward_risk", "quantity", "position_value", "risk_amount", "risk_policy_version",
                  "created_at", "outcome"]

    def get_outcome(self, obj):
        outcome = getattr(obj, "outcome", None)
        return OutcomeSerializer(outcome).data if outcome else None


class SignalDetailSerializer(SignalSerializer):
    analyses = AnalysisSerializer(many=True, read_only=True)

    class Meta(SignalSerializer.Meta):
        fields = SignalSerializer.Meta.fields + ["evidence", "risk_checks", "analyses"]


class RiskPolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = RiskPolicyVersion
        fields = ["version", *RiskPolicyVersion.LIMIT_FIELDS, "change_note", "created_at"]
        read_only_fields = ["version", "kill_switch", "created_at"]
        extra_kwargs = {
            "risk_per_trade_pct": {"min_value": Decimal("0.01"), "max_value": Decimal("5")},
            "max_position_pct": {"min_value": Decimal("0.01"), "max_value": Decimal("100")},
            "capital": {"min_value": Decimal("1")},
            "max_open_positions": {"min_value": 1, "max_value": 100},
            "min_reward_risk": {"min_value": Decimal("0.5"), "max_value": Decimal("20")},
            "max_stop_distance_pct": {"min_value": Decimal("0.1"), "max_value": Decimal("50")},
            "min_price": {"min_value": Decimal("0")},
            "min_avg_turnover": {"min_value": Decimal("0")},
            "max_daily_loss_pct": {"min_value": Decimal("0.1"), "max_value": Decimal("100")},
        }


class KillSwitchSerializer(serializers.Serializer):
    engaged = serializers.BooleanField()
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class BacktestCreateSerializer(serializers.Serializer):
    start = serializers.DateField()
    end = serializers.DateField()
    source = serializers.SlugField(required=False, default="fixture")
    horizon_sessions = serializers.IntegerField(required=False, default=10, min_value=1, max_value=60)
    slippage_bps = serializers.DecimalField(required=False, default=Decimal("10"), max_digits=6, decimal_places=2,
                                            min_value=Decimal("0"), max_value=Decimal("500"))


class WalkForwardCreateSerializer(BacktestCreateSerializer):
    param_grid = serializers.DictField(child=serializers.ListField())
    train_sessions = serializers.IntegerField(required=False, default=120, min_value=40, max_value=1000)
    test_sessions = serializers.IntegerField(required=False, default=40, min_value=20, max_value=500)


class BacktestSummarySerializer(serializers.ModelSerializer):
    strategy = serializers.CharField(source="strategy_id")
    source = serializers.CharField(source="source.code")
    risk_policy_version = serializers.IntegerField(source="risk_policy.version")

    class Meta:
        model = BacktestRun
        fields = ["id", "kind", "strategy", "source", "risk_policy_version", "start_date", "end_date", "config",
                  "status", "metrics", "summary", "error", "created_at", "started_at", "finished_at"]


class BacktestDetailSerializer(BacktestSummarySerializer):
    class Meta(BacktestSummarySerializer.Meta):
        fields = BacktestSummarySerializer.Meta.fields + ["manifest", "equity_curve", "trades", "skipped_entries", "folds"]
