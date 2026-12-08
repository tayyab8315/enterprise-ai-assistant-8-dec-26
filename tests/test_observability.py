from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError
from enterprise_assistant.rate_limit import RateLimiter
from enterprise_assistant.telemetry import summarize, usage, safe_identifier
from enterprise_assistant.llm_gateway import Attempt


def test_missing_usage_is_not_fabricated():
    a=Attempt("openrouter","model",None,"provider_timeout",10)
    result=usage([a])
    assert result[0]["total_tokens"] is None
    assert result[0]["reported_cost"] is None
    assert set(result[0]) == {"provider","model","actual_model","status","elapsed_ms","input_tokens","output_tokens","total_tokens","reported_cost"}


def test_summary_distinguishes_unknown_usage():
    a=Attempt("openrouter","model","actual","ok",10,2,3,5,0.001)
    b=Attempt("gemini","model",None,"provider_timeout",20)
    row=SimpleNamespace(action="chat.turn",details={"status":"ok","elapsed_ms":100,"attempts":usage([a,b])})
    result=summarize([row])
    assert result["llm_calls"]==2 and result["known_tokens"]==5
    assert result["unknown_token_calls"]==1 and result["unknown_cost_calls"]==1
    assert result["median_ms"]==100


def test_redaction_rejects_non_identifier():
    assert safe_identifier("Bearer secret") is None
    assert safe_identifier("line\nbreak") is None


def test_rate_limit_and_hashed_key():
    class Redis:
        calls=[]
        def eval(self,*args):
            self.calls.append(args)
            return len(self.calls)
    client=Redis()
    limiter=RateLimiter(client,"test-secret")
    limiter.check("login","192.0.2.1",1)
    with pytest.raises(HTTPException) as exc:
        limiter.check("login","192.0.2.1",1)
    assert exc.value.status_code==429
    assert "192.0.2.1" not in client.calls[0][2]


def test_redis_failure_fails_closed():
    class Redis:
        def eval(self,*args):
            raise RedisError("private detail")
    with pytest.raises(HTTPException) as exc:
        RateLimiter(Redis(),"test").check("user",str(uuid4()),5)
    assert exc.value.status_code==503
    assert "private detail" not in exc.value.detail
