"""Bounded synchronous model gateway. No tools, database credentials or raw provider errors."""
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal
import json
import logging
import re

import httpx
from pydantic import BaseModel, ValidationError

from .settings import Settings

Provider = Literal["openrouter", "gemini"]
logger = logging.getLogger(__name__)


def validation_feedback(exc: ValidationError, schema: type[BaseModel]) -> str:
    """Only schema-owned field names and safe error types; never echo model values."""
    allowed = set()
    def visit(node):
        if isinstance(node, dict):
            allowed.update(node.get("properties", {}).keys())
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)
    visit(schema.model_json_schema())
    issues = []
    for error in exc.errors(include_input=False, include_context=False, include_url=False)[:12]:
        path = ".".join(str(part) if isinstance(part, int) or part in allowed else "<unknown>"
                        for part in error["loc"]) or "<object>"
        kind = error["type"]
        if not re.fullmatch(r"[a-z_]{1,80}", kind):
            kind = "validation_error"
        issues.append(f"{path}: {kind}")
    return "; ".join(issues)[:1500]


def validate_output(raw: str, schema: type[BaseModel]):
    # Accept only a single complete JSON object, optionally enclosed in one Markdown fence.
    # Never extract arbitrary JSON fragments or silently change semantic fields.
    match = re.fullmatch(r"\s*```(?:json)?\s*\n(.*?)\n```\s*", raw, flags=re.DOTALL | re.IGNORECASE)
    return schema.model_validate_json(match.group(1) if match else raw)


class ModelFailure(Exception):
    def __init__(self, code: str, *, fallback: bool = False):
        super().__init__(code)
        self.code = code
        self.fallback = fallback


@dataclass(frozen=True)
class ModelTarget:
    provider: Provider
    model: str
    api_key: str = field(repr=False)

    def __post_init__(self):
        if self.provider not in ("openrouter", "gemini") or not self.api_key:
            raise ValueError("Invalid model target")
        if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", self.model):
            raise ValueError("Invalid model identifier")
        if self.provider == "gemini" and not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", self.model):
            raise ValueError("Gemini requires a bare model identifier")


@dataclass(frozen=True)
class Attempt:
    provider: str
    requested_model: str
    actual_model: str | None
    status: str
    elapsed_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    reported_cost: float | None = None


@dataclass
class RequestBudget:
    max_calls: int
    timeout_seconds: float
    max_input_chars: int
    max_output_tokens: int
    max_reported_tokens: int
    started: float = field(default_factory=monotonic)
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def remaining(self):
        return self.timeout_seconds - (monotonic() - self.started)

    @property
    def reported_tokens(self):
        return sum(a.total_tokens or 0 for a in self.attempts)

    def before_call(self, system: str, user: str):
        if len(self.attempts) >= self.max_calls:
            raise ModelFailure("call_budget_exhausted")
        if self.remaining <= 0:
            raise ModelFailure("request_deadline_exceeded")
        if len(system) + len(user) > self.max_input_chars:
            raise ModelFailure("input_budget_exceeded")
        if self.reported_tokens >= self.max_reported_tokens:
            raise ModelFailure("token_budget_exhausted")
        return min(self.max_output_tokens, self.max_reported_tokens - self.reported_tokens)


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _cost(value):
    return float(value) if type(value) in (int, float) and 0 <= value < float("inf") else None


def _http_failure(status: int):
    if status == 402:
        return ModelFailure("provider_billing", fallback=True)
    if status == 429:
        return ModelFailure("provider_rate_limit", fallback=True)
    if status == 401:
        return ModelFailure("provider_credentials", fallback=True)
    if status == 403:
        return ModelFailure("provider_forbidden")
    if status in (408, 409, 425) or status >= 500:
        return ModelFailure("provider_unavailable", fallback=True)
    return ModelFailure("provider_request_rejected")


class ModelGateway:
    def __init__(self, client: httpx.Client, targets: tuple[ModelTarget, ...]):
        self.client = client
        self.targets = targets

    @classmethod
    def from_settings(cls, settings: Settings, client: httpx.Client):
        configured = {}
        if settings.openrouter_model and settings.openrouter_api_key and settings.openrouter_api_key.get_secret_value():
            configured["openrouter"] = ModelTarget("openrouter", settings.openrouter_model,
                                                   settings.openrouter_api_key.get_secret_value())
        if settings.gemini_model and settings.gemini_api_key and settings.gemini_api_key.get_secret_value():
            configured["gemini"] = ModelTarget("gemini", settings.gemini_model,
                                               settings.gemini_api_key.get_secret_value())
        primary = configured.get(settings.llm_primary_provider)
        if primary is None:
            return cls(client, ())
        targets = [primary]
        if settings.llm_allow_fallback:
            targets.extend(t for p, t in configured.items() if p != settings.llm_primary_provider)
        return cls(client, tuple(targets))

    def structured(self, *, system: str, user: str, schema: type[BaseModel],
                   budget: RequestBudget, repair_attempts: int = 0):
        if not self.targets:
            raise ModelFailure("provider_not_configured")
        # Provider JSON mode is only a syntax aid. Local Pydantic validation is mandatory.
        schema_text = json.dumps(schema.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
        instructions = system + "\nReturn one JSON object matching this schema exactly:\n" + schema_text
        last = ModelFailure("provider_unavailable")
        for target in self.targets:
            feedback = ""
            for attempt in range(repair_attempts + 1):
                prompt = instructions if attempt == 0 else instructions + "\nPrevious output failed validation. Correct these issues without changing the user intent: " + feedback + "\nUse exact schema field names, enum values, required fields and JSON types. Return one JSON object, not prose."
                limit = budget.before_call(prompt, user)
                started = monotonic()
                actual = None
                usage = (None, None, None, None)
                status = "provider_unavailable"
                try:
                    raw, actual, usage, failure = self._request(target, prompt, user, limit, budget.remaining)
                    if failure:
                        raise failure
                    if budget.remaining <= 0:
                        raise ModelFailure("request_deadline_exceeded")
                    if (usage[2] is not None and budget.reported_tokens + usage[2] > budget.max_reported_tokens):
                        raise ModelFailure("token_budget_exhausted")
                    try:
                        result = validate_output(raw, schema)
                    except ValidationError as exc:
                        feedback = validation_feedback(exc, schema)
                        logger.warning("Structured validation failed: schema=%s issues=%s", schema.__name__, feedback)
                        raise ModelFailure("invalid_structured_output", fallback=True) from None
                    except ValueError:
                        feedback = "Invalid JSON object"
                        raise ModelFailure("invalid_structured_output", fallback=True) from None
                    status = "ok"
                    return result
                except ModelFailure as exc:
                    last = exc
                    status = exc.code
                    if not exc.fallback:
                        raise
                    if exc.code != "invalid_structured_output":
                        break
                except httpx.TimeoutException:
                    last = ModelFailure("provider_timeout", fallback=True)
                    status = last.code
                    break
                except httpx.RequestError:
                    last = ModelFailure("provider_unavailable", fallback=True)
                    status = last.code
                    break
                finally:
                    budget.attempts.append(Attempt(target.provider, target.model, actual, status,
                        round((monotonic() - started) * 1000), *usage))
        raise last

    def _request(self, target, system, user, limit, remaining):
        timeout = httpx.Timeout(max(0.01, remaining))
        if target.provider == "openrouter":
            response = self.client.post("https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": "Bearer " + target.api_key},
                json={"model": target.model, "messages": [{"role": "system", "content": system},
                      {"role": "user", "content": user}], "max_tokens": limit,
                      "response_format": {"type": "json_object"},
                      "provider": {"require_parameters": True, "allow_fallbacks": False}},
                timeout=timeout, follow_redirects=False)
        else:
            response = self.client.post(
                "https://generativelanguage.googleapis.com/v1beta/models/" + target.model + ":generateContent",
                headers={"x-goog-api-key": target.api_key},
                json={"systemInstruction": {"parts": [{"text": system}]},
                      "contents": [{"role": "user", "parts": [{"text": user}]}],
                      "generationConfig": {"responseMimeType": "application/json",
                                           "maxOutputTokens": limit, "candidateCount": 1}},
                timeout=timeout, follow_redirects=False)
        if response.status_code != 200:
            raise _http_failure(response.status_code)
        actual = None
        usage = (None, None, None, None)
        try:
            data = response.json()
            if target.provider == "openrouter":
                if "error" in data:
                    error = data["error"]
                    code = error.get("code") if isinstance(error, dict) else None
                    # Unknown embedded errors are not safe to retry across providers.
                    failure = _http_failure(code) if type(code) is int else ModelFailure("provider_request_rejected")
                    return "", None, usage, failure
                actual = data.get("model")
                u = data.get("usage") or {}
                usage = (_count(u.get("prompt_tokens")), _count(u.get("completion_tokens")),
                         _count(u.get("total_tokens")), _cost(u.get("cost")))
                choice = data["choices"][0]
                finish = choice.get("finish_reason")
                if finish == "content_filter" or choice["message"].get("refusal"):
                    return "", actual, usage, ModelFailure("provider_content_blocked")
                if finish != "stop":
                    return "", actual, usage, ModelFailure("incomplete_model_output")
                raw = choice["message"]["content"]
            else:
                actual = data.get("modelVersion")
                u = data.get("usageMetadata") or {}
                usage = (_count(u.get("promptTokenCount")), _count(u.get("candidatesTokenCount")),
                         _count(u.get("totalTokenCount")), None)
                if (data.get("promptFeedback") or {}).get("blockReason"):
                    return "", actual, usage, ModelFailure("provider_content_blocked")
                candidate = data["candidates"][0]
                finish = candidate.get("finishReason")
                if finish in {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION"}:
                    return "", actual, usage, ModelFailure("provider_content_blocked")
                if finish != "STOP":
                    return "", actual, usage, ModelFailure("incomplete_model_output")
                raw = "".join(p.get("text", "") for p in candidate["content"]["parts"] if not p.get("thought"))
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError("Missing text")
            return raw, actual if isinstance(actual, str) else None, usage, None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            return "", actual if isinstance(actual, str) else None, usage, ModelFailure("invalid_provider_response", fallback=True)


def new_budget(settings: Settings) -> RequestBudget:
    return RequestBudget(settings.max_llm_calls, settings.request_timeout_seconds,
                         settings.llm_max_input_chars, settings.llm_max_output_tokens,
                         settings.llm_max_reported_tokens)
