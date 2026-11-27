"""Optional AI explanation of a signal.

Hard boundaries (ARCHITECTURE.md §4, Stage 4 exit criteria):
- Runs only *after* the risk gate has decided. Its output is stored as a separate
  AgentAnalysis row and never changes the signal, its levels, quantity or status.
- Output must match a strict JSON schema. Any number in the text must be one that already
  appears in the evidence, so the model cannot introduce prices or statistics.
- Provider errors, timeouts and invalid output are recorded and swallowed; the signal stands.
- Disabled unless LLM_PROVIDER is configured.
"""
import hashlib
import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any, Protocol

from django.conf import settings

from .models import AgentAnalysis, Signal

logger = logging.getLogger(__name__)

PROMPT_VERSION = "signal-explainer.v1"
SCHEMA_VERSION = "explanation.v1"
MAX_SUMMARY = 800
MAX_POINT = 240
MAX_POINTS = 5
NUMBER_TOLERANCE = 0.005  # 0.5% relative
BANNED_PHRASES = ("guarantee", "sure shot", "sure-shot", "risk-free", "risk free", "can't lose", "cannot lose")

SYSTEM_PROMPT = (
    "You explain a rule-based stock screening result to a retail swing trader in India. "
    "Use only the facts in the evidence JSON. Do not add prices, numbers, news or predictions that "
    "are not in the evidence. Do not tell the reader to buy or sell. Mention the main risks. "
    "Reply with a single JSON object with exactly these keys: "
    '"summary" (string, max 800 characters), "supporting_points" (array of up to 5 short strings), '
    '"risks" (array of up to 5 short strings). No other text.'
)


class ProviderUnavailable(Exception):
    pass


class InvalidOutput(Exception):
    pass


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str) -> str: ...


class AnthropicProvider:
    """Minimal Messages API client using the standard library."""

    name = "anthropic"
    url = "https://api.anthropic.com/v1/messages"

    def __init__(self, api_key: str, model: str, timeout: float = 20.0, max_tokens: int = 800):
        self.api_key, self.model, self.timeout, self.max_tokens = api_key, model, timeout, max_tokens

    def complete(self, system: str, user: str) -> str:
        body = json.dumps({
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }).encode()
        request = urllib.request.Request(self.url, data=body, method="POST", headers={
            "content-type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
        })
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderUnavailable(f"{type(exc).__name__}: {exc}") from exc
        blocks = [b.get("text", "") for b in payload.get("content", []) if b.get("type") == "text"]
        if not blocks:
            raise ProviderUnavailable("Provider returned no text content.")
        return "".join(blocks)


def get_provider() -> LLMProvider | None:
    """The configured provider, or None when AI explanations are disabled."""
    name = (getattr(settings, "LLM_PROVIDER", "") or "disabled").lower()
    if name == "disabled":
        return None
    if name == "anthropic":
        key, model = getattr(settings, "ANTHROPIC_API_KEY", ""), getattr(settings, "LLM_MODEL", "")
        if not key or not model:
            logger.warning("LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY or LLM_MODEL is missing; AI explanations disabled.")
            return None
        return AnthropicProvider(key, model)
    logger.warning("Unknown LLM_PROVIDER %r; AI explanations disabled.", name)
    return None


def build_evidence(signal: Signal) -> dict[str, Any]:
    return {
        "symbol": signal.instrument.symbol,
        "session_date": signal.session_date.isoformat(),
        "strategy": {"name": signal.strategy.name, "version": signal.strategy.version, "params": signal.strategy.params},
        "risk_gate": {"status": signal.status, "failed_checks": [c["name"] for c in signal.risk_checks if not c["passed"]]},
        "levels": {"reference_close": str(signal.entry_reference), "stop": str(signal.stop), "target": str(signal.target),
                   "reward_to_risk": str(signal.reward_risk)},
        "conditions": signal.evidence.get("conditions", []),
        "indicators": signal.evidence.get("indicators", {}),
        "data": {"source": signal.scan_run.source.code, "synthetic": signal.scan_run.source.is_synthetic},
    }


def _numbers_in(obj: Any) -> list[float]:
    found: list[float] = []
    if isinstance(obj, bool) or obj is None:
        return found
    if isinstance(obj, (int, float)):
        return [float(obj)]
    if isinstance(obj, str):
        return [float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", obj)]
    if isinstance(obj, dict):
        for v in obj.values():
            found += _numbers_in(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            found += _numbers_in(v)
    return found


def _grounded(value: float, allowed: list[float]) -> bool:
    if value.is_integer() and value <= 100:
        return True  # small whole numbers: periods, counts, "2R", list numbering
    return any(abs(value - a) <= max(0.01, abs(a) * NUMBER_TOLERANCE) for a in allowed)


def validate_explanation(raw: str, evidence: dict[str, Any]) -> dict[str, Any]:
    text = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.S)
    if fence:
        text = fence.group(1)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InvalidOutput(f"not valid JSON: {exc}") from None
    if not isinstance(data, dict) or set(data) != {"summary", "supporting_points", "risks"}:
        raise InvalidOutput("must be an object with exactly: summary, supporting_points, risks")
    if not isinstance(data["summary"], str) or not data["summary"].strip() or len(data["summary"]) > MAX_SUMMARY:
        raise InvalidOutput("summary must be a non-empty string up to 800 characters")
    for key in ("supporting_points", "risks"):
        items = data[key]
        if not isinstance(items, list) or len(items) > MAX_POINTS:
            raise InvalidOutput(f"{key} must be a list of up to {MAX_POINTS} strings")
        if not all(isinstance(s, str) and s.strip() and len(s) <= MAX_POINT for s in items):
            raise InvalidOutput(f"{key} items must be non-empty strings up to {MAX_POINT} characters")
    if not data["risks"]:
        raise InvalidOutput("risks must not be empty")

    lowered = json.dumps(data).lower()
    banned = [p for p in BANNED_PHRASES if p in lowered]
    if banned:
        raise InvalidOutput(f"contains prohibited claims: {banned}")

    allowed = _numbers_in(evidence)
    ungrounded = sorted({v for v in _numbers_in(data) if not _grounded(v, allowed)})
    if ungrounded:
        raise InvalidOutput(f"numbers not present in evidence: {ungrounded[:5]}")
    return data


def explain_signal(signal: Signal, provider: LLMProvider | None = None) -> AgentAnalysis | None:
    """Ask the provider for an explanation and store the validated result. Never raises."""
    provider = provider if provider is not None else get_provider()
    if provider is None:
        return None
    evidence = build_evidence(signal)
    payload = json.dumps(evidence, sort_keys=True, default=str)
    record = dict(
        tenant=signal.tenant, signal=signal, provider=provider.name, model=getattr(provider, "model", ""),
        prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION,
        input_hash=hashlib.sha256(payload.encode()).hexdigest(),
    )
    try:
        raw = provider.complete(SYSTEM_PROMPT, f"Evidence JSON:\n{payload}")
        output = validate_explanation(raw, evidence)
    except InvalidOutput as exc:
        return AgentAnalysis.objects.create(**record, status=AgentAnalysis.Status.INVALID, error=str(exc)[:2000])
    except Exception as exc:  # noqa: BLE001 - provider failures must never affect the signal
        logger.warning("AI explanation unavailable for signal %s: %s", signal.id, exc)
        return AgentAnalysis.objects.create(**record, status=AgentAnalysis.Status.UNAVAILABLE,
                                            error=f"{type(exc).__name__}: {exc}"[:2000])
    return AgentAnalysis.objects.create(**record, status=AgentAnalysis.Status.OK, output=output)
