import httpx
from enterprise_assistant.live_benchmark import run_cases, latency
from enterprise_assistant.benchmark import evaluate

def test_conversation_group_and_no_expected_answer_disclosure():
    seen=[]
    def handler(request):
        import json
        body=json.loads(request.content or b"{}")
        seen.append((request.url.path,body))
        assert request.headers["Authorization"]=="Bearer fixture"
        if request.url.path=="/chat/conversations":
            return httpx.Response(201,json={"conversation_id":"fixture"})
        return httpx.Response(200,json={"request_id":body["request_id"],"conversation_id":"fixture",
            "route":"database","language":"roman-urdu","result":{"status":"ok","data_columns":["total"],"data_rows":[[2]]}})
    cases=[{"id":str(i),"category":"followup","conversation":"shared","question":q,
        "expected":{"route":"database","status":"ok","columns":["total"],"rows":[[2]]}}
        for i,q in enumerate(["How many?","Total?"])]
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handler)) as client:
        observations=run_cases(client,"fixture",cases)
    assert len(seen)==3
    assert all("expected" not in body for _,body in seen)
    assert evaluate(cases,observations,mode="mock")["accuracy"]==1

def test_transport_failure_is_retained():
    cases=[{"id":"a","category":"database","question":"Count records","expected":{"route":"database","status":"ok","rows":[[1]],"columns":["total"]}}]
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(lambda r:httpx.Response(503))) as client:
        observed=run_cases(client,"fixture",cases)
    assert observed[0]["http_status"]==503
    assert evaluate(cases,observed,mode="mock")["accuracy"]==0
    assert latency(observed)["p95_ms"]>=0
