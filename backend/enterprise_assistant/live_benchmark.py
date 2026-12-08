"""Operator-only benchmark against a running, authorized chat API.

Use a private development deployment, reviewed cases and a dedicated test account.
Never submit expected answers to the assistant. Never upload observations to public CI.
"""
import argparse
from getpass import getpass
import json
import math
import os
from pathlib import Path
from time import monotonic
from uuid import uuid4
from urllib.parse import urlsplit

import httpx

from .benchmark import evaluate, index_records


def validate_cases(cases):
    index_records(cases)
    evaluate(cases, [], mode="real")
    for case in cases:
        question = case.get("question")
        if not isinstance(question, str) or not question.strip() or len(question) > 20000:
            raise ValueError("Each case requires a valid question")
        group = case.get("conversation", case["id"])
        if not isinstance(group, str) or not group:
            raise ValueError("Invalid conversation group")


def run_cases(client, token, cases):
    validate_cases(cases)
    headers = {"Authorization": "Bearer " + token}
    conversations = {}
    observations = []
    for case in cases:
        group = case.get("conversation", case["id"])
        start = monotonic()
        observation = {"id": case["id"], "route": "transport_error", "status": "error"}
        try:
            if group not in conversations:
                response = client.post("/chat/conversations", headers=headers)
                response.raise_for_status()
                conversations[group] = response.json()["conversation_id"]
            cid = conversations[group]
            rid = str(uuid4())
            response = client.post(f"/chat/conversations/{cid}/turns", headers=headers,
                json={"request_id": rid, "text": case["question"], "response_format": "json"})
            response.raise_for_status()
            payload = response.json()
            if payload["request_id"] != rid or payload["conversation_id"] != cid:
                raise ValueError("Response identity mismatch")
            result = payload["result"]
            observation.update(route=payload["route"], status=result["status"],
                language=payload.get("language"), columns=result.get("data_columns", []),
                rows=result.get("data_rows", []), answer=result.get("answer"),
                error_code=result.get("error_code"), evidence_refs=result.get("evidence_refs", []))
        except httpx.HTTPStatusError as exc:
            observation["http_status"] = exc.response.status_code
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            observation["error_code"] = "benchmark_transport_or_contract_error"
        observation["elapsed_ms"] = round((monotonic()-start)*1000)
        observations.append(observation)
    return observations


def latency(observations):
    values = sorted(o["elapsed_ms"] for o in observations)
    def percentile(p):
        return values[max(0,math.ceil(len(values)*p)-1)] if values else None
    return {"p50_ms":percentile(.5), "p95_ms":percentile(.95), "p99_ms":percentile(.99)}


def private_write(path, value):
    # Exclusive creation prevents accidental overwrite. POSIX permissions 0600.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases",type=Path)
    parser.add_argument("observations",type=Path)
    parser.add_argument("--base-url",default="http://127.0.0.1:8000")
    parser.add_argument("--username",required=True)
    parser.add_argument("--provider-label",required=True,help="Operator-declared deployment/model label")
    parser.add_argument("--timeout",type=float,default=90)
    args=parser.parse_args()
    url=urlsplit(args.base_url)
    if url.username or url.password or url.query or url.fragment or url.path not in ("","/") or not url.hostname:
        parser.error("Use a server origin without credentials or path")
    if url.scheme!="https" and not (url.scheme=="http" and url.hostname in {"localhost","127.0.0.1","::1"}):
        parser.error("HTTPS required except for loopback")
    cases=json.loads(args.cases.read_text(encoding="utf-8"))
    validate_cases(cases)
    if args.observations.exists():
        parser.error("Choose a new private observation file")
    with httpx.Client(base_url=args.base_url,timeout=args.timeout,trust_env=False,follow_redirects=False) as client:
        response=client.post("/auth/login",json={"username":args.username,"password":getpass("Benchmark account password: ")})
        if response.status_code!=200:
            parser.error("Benchmark login failed")
        token=response.json()["access_token"]
        try:
            observations=run_cases(client,token,cases)
        finally:
            try:
                client.post("/auth/logout",headers={"Authorization":"Bearer "+token})
            except httpx.HTTPError:
                pass
    private_write(args.observations,observations)
    report=evaluate(cases,observations,mode="real")
    report.update(latency(observations))
    report["provider_label"]=args.provider_label
    report["provider_provenance_verified"]=False
    print(json.dumps(report,indent=2))
    return 0 if report["numeric_target_met"] else 1


if __name__=="__main__":
    raise SystemExit(main())
