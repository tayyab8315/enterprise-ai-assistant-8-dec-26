import json

import httpx
import pytest

from enterprise_assistant.contracts import Intent
from enterprise_assistant.llm_gateway import ModelFailure, ModelGateway, ModelTarget, RequestBudget


def budget(calls=3):
    return RequestBudget(calls, 30, 30000, 1000, 3000)


def intent():
    return {"kind": "database", "language": "roman-urdu", "resolved_question": "Count all records",
            "context_action": "new"}


def openrouter_response(payload):
    return httpx.Response(200, json={"model": "actual-model", "usage": {"prompt_tokens": 10,
        "completion_tokens": 20, "total_tokens": 30, "cost": 0.001},
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]})


def test_openrouter_structured_and_usage():
    def handler(request):
        assert request.headers["authorization"] == "Bearer fake"
        assert json.loads(request.content)["response_format"]["type"] == "json_object"
        return openrouter_response(intent())
    b = budget()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        gateway = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),))
        result = gateway.structured(system="Router", user="Question", schema=Intent, budget=b)
    assert result.language == "roman-urdu"
    assert b.reported_tokens == 30 and b.attempts[0].actual_model == "actual-model"
    assert b.attempts[0].reported_cost == 0.001


def test_billing_fallback_to_gemini():
    def handler(request):
        if request.url.host == "openrouter.ai":
            return httpx.Response(402)
        assert request.headers["x-goog-api-key"] == "fake2"
        assert "fake2" not in str(request.url)
        return httpx.Response(200, json={"modelVersion": "gemini-actual",
            "usageMetadata": {"totalTokenCount": 42},
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(intent())}]}}]})
    b = budget()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),
                                  ModelTarget("gemini", "gemini-test", "fake2")))
        assert g.structured(system="Router", user="Question", schema=Intent, budget=b).kind == "database"
    assert [a.status for a in b.attempts] == ["provider_billing", "ok"]


def test_invalid_output_repair_and_call_budget():
    b = budget(1)
    with httpx.Client(transport=httpx.MockTransport(lambda r: openrouter_response({"kind": "invalid"}))) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),))
        with pytest.raises(ModelFailure, match="call_budget_exhausted"):
            g.structured(system="Router", user="Question", schema=Intent, budget=b, repair_attempts=2)
    assert len(b.attempts) == 1
    assert b.attempts[0].status == "invalid_structured_output"


def test_content_block_is_not_bypassed():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"finish_reason": "content_filter",
            "message": {"content": None}}]})
    b = budget()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),
                                  ModelTarget("gemini", "gemini-test", "fake2")))
        with pytest.raises(ModelFailure, match="provider_content_blocked"):
            g.structured(system="Router", user="Question", schema=Intent, budget=b)
    assert len(b.attempts) == 1


def test_unknown_usage_not_fabricated():
    def handler(request):
        return httpx.Response(429, text="private provider information")
    b = budget()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),))
        with pytest.raises(ModelFailure, match="provider_rate_limit"):
            g.structured(system="Router", user="Question", schema=Intent, budget=b)
    assert b.attempts[0].total_tokens is None


def test_embedded_forbidden_does_not_fallback():
    b = budget()
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"error": {"code": 403}}))) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),
                                  ModelTarget("gemini", "gemini-test", "fake2")))
        with pytest.raises(ModelFailure, match="provider_forbidden"):
            g.structured(system="Router", user="Question", schema=Intent, budget=b)
    assert len(b.attempts) == 1


def test_repair_feedback_identifies_missing_schema_fields_without_values():
    seen = []
    def handler(request):
        seen.append(json.loads(request.content)["messages"][0]["content"])
        if len(seen) == 1:
            return openrouter_response({"kind": "private-invalid-value", "private-extra-key": "private-secret"})
        return openrouter_response(intent())
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),))
        assert g.structured(system="Router", user="Question", schema=Intent, budget=budget(), repair_attempts=1).kind == "database"
    assert "resolved_question: missing" in seen[1]
    assert "private-invalid-value" not in seen[1]
    assert "private-extra-key" not in seen[1]
    assert "private-secret" not in seen[1]


def test_single_json_fence_is_accepted_but_surrounding_prose_is_not():
    from enterprise_assistant.llm_gateway import validate_output
    from pydantic import ValidationError
    raw = json.dumps(intent())
    assert validate_output("\x60\x60\x60json\n" + raw + "\n\x60\x60\x60", Intent).kind == "database"
    with pytest.raises(ValidationError):
        validate_output("Explanation: " + raw, Intent)


def test_context_review_requires_object_not_bare_boolean():
    from enterprise_assistant.context_resolution import ContextReview
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return openrouter_response(True if len(seen) == 1 else {"approved": True})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        g = ModelGateway(client, (ModelTarget("openrouter", "provider/model", "fake"),))
        assert g.structured(system="Review", user="Question", schema=ContextReview, budget=budget(), repair_attempts=1).approved
    assert len(seen) == 2
