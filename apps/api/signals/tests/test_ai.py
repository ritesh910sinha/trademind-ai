import json
import urllib.error
from decimal import Decimal

import pytest

from signals import ai
from signals.models import AgentAnalysis, Signal
from tenancy.models import Role

from .conftest import AS_OF, FAST_PULLBACK, POLICY

EVIDENCE = {
    "symbol": "PULLA",
    "levels": {"reference_close": "133.30", "stop": "124.55", "target": "150.80"},
    "indicators": {"rsi": 61.18, "atr": 4.37},
    "strategy": {"params": {"sma_fast": 10, "sma_slow": 30}},
}


def output(summary="RSI at 61.18 sits in the pullback zone; reference close 133.30.", points=None, risks=None):
    return json.dumps({
        "summary": summary,
        "supporting_points": points if points is not None else ["Close above the 10-session average."],
        "risks": risks if risks is not None else ["A close below 124.55 invalidates the setup."],
    })


# ---- validation ----------------------------------------------------------------


def test_valid_grounded_output_passes():
    assert ai.validate_explanation(output(), EVIDENCE)["summary"].startswith("RSI")
    fenced = f"```json\n{output()}\n```"
    assert ai.validate_explanation(fenced, EVIDENCE)


@pytest.mark.parametrize(
    "raw, message",
    [
        ("not json", "not valid JSON"),
        (json.dumps({"summary": "x", "supporting_points": [], "risks": ["r"], "action": "BUY"}), "exactly"),
        (output(summary=""), "summary"),
        (output(risks=[]), "risks must not be empty"),
        (output(points=["x"] * 6), "up to 5"),
        (output(summary="Target 175.00 looks likely."), "numbers not present"),  # invented price
        (output(summary="Entry near 1,250.50 is attractive."), "numbers not present"),
        (output(summary="This is a guaranteed winner with RSI 61.18."), "prohibited"),
        (output(risks=["Basically risk-free."]), "prohibited"),
    ],
)
def test_invalid_output_rejected(raw, message):
    with pytest.raises(ai.InvalidOutput, match=message):
        ai.validate_explanation(raw, EVIDENCE)


def test_small_integers_and_near_matches_allowed():
    text = output(summary="Over 14 sessions, the 30-day average held; close 133.31 vs ref 133.30.")
    assert ai.validate_explanation(text, EVIDENCE)


# ---- provider configuration -------------------------------------------------------


def test_provider_disabled_by_default(settings):
    settings.LLM_PROVIDER = "disabled"
    assert ai.get_provider() is None


def test_anthropic_requires_key_and_model(settings):
    settings.LLM_PROVIDER, settings.ANTHROPIC_API_KEY, settings.LLM_MODEL = "anthropic", "k", ""
    assert ai.get_provider() is None
    settings.LLM_MODEL = "some-model"
    provider = ai.get_provider()
    assert provider.name == "anthropic" and provider.model == "some-model"


def test_anthropic_provider_http(monkeypatch):
    sent = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"content": [{"type": "text", "text": "hello"}]}).encode()

    def fake_urlopen(request, timeout):
        sent["headers"] = dict(request.header_items())
        sent["body"] = json.loads(request.data)
        return FakeResponse()

    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    assert ai.AnthropicProvider("secret", "m1").complete("sys", "user") == "hello"
    assert sent["body"]["model"] == "m1" and sent["body"]["system"] == "sys"
    assert sent["headers"]["X-api-key"] == "secret"

    def broken(request, timeout):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(ai.urllib.request, "urlopen", broken)
    with pytest.raises(ai.ProviderUnavailable):
        ai.AnthropicProvider("secret", "m1").complete("sys", "user")


# ---- end to end: AI can never change a signal --------------------------------------


class FakeProvider:
    name, model = "fake", "fake-1"

    def __init__(self, behaviour):
        self.behaviour = behaviour

    def complete(self, system, user):
        evidence = json.loads(user.split("\n", 1)[1])
        if self.behaviour == "error":
            raise TimeoutError("slow")
        if self.behaviour == "invent":
            return output(summary="Buy now, it will hit 999.99 tomorrow.")
        ref = evidence["levels"]["reference_close"]
        return output(summary=f"Reference close {ref}.", risks=[f"Stop at {evidence['levels']['stop']}."])


@pytest.fixture
def decided_signal(desk, market, django_capture_on_commit_callbacks):
    desk(Role.OWNER).put("/api/v1/risk/policy", POLICY, format="json")
    strategy = desk(Role.ANALYST).post("/api/v1/strategies", {"name": "trend_pullback", "params": FAST_PULLBACK}, format="json").json()
    with django_capture_on_commit_callbacks(execute=True):
        desk(Role.ANALYST).post(f"/api/v1/strategies/{strategy['id']}/runs", {"as_of": AS_OF.isoformat()}, format="json")
    return Signal.objects.select_related("instrument", "strategy", "scan_run__source").get()


SNAPSHOT_FIELDS = ("status", "entry_reference", "stop", "target", "quantity", "position_value", "risk_amount", "risk_checks")


@pytest.mark.django_db
@pytest.mark.parametrize("behaviour, expected", [("ok", "ok"), ("invent", "invalid"), ("error", "unavailable")])
def test_ai_outcomes_never_change_the_signal(decided_signal, behaviour, expected):
    before = {f: getattr(decided_signal, f) for f in SNAPSHOT_FIELDS}
    analysis = ai.explain_signal(decided_signal, provider=FakeProvider(behaviour))
    assert analysis.status == expected
    assert (analysis.output is not None) == (expected == "ok")
    fresh = Signal.objects.get(pk=decided_signal.pk)
    assert {f: getattr(fresh, f) for f in SNAPSHOT_FIELDS} == before
    assert AgentAnalysis.objects.filter(signal=decided_signal).count() == 1
    assert len(analysis.input_hash) == 64


@pytest.mark.django_db
def test_explanation_shows_on_signal_detail(desk, decided_signal):
    ai.explain_signal(decided_signal, provider=FakeProvider("ok"))
    detail = desk(Role.VIEWER).get(f"/api/v1/signals/{decided_signal.id}").json()
    assert detail["analyses"][0]["status"] == "ok"
    assert str(Decimal(detail["entry_reference"]).quantize(Decimal("0.01"))) in detail["analyses"][0]["output"]["summary"]
