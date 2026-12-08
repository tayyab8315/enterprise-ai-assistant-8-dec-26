"""Offline evaluator for independently reviewed cases and recorded outcomes.

This module never executes reference SQL or sends business data to a provider.
Keep private benchmark inputs and outputs outside version control.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


def canonical(value):
    # Type-sensitive comparison: true is not 1; numeric strings are not numbers.
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))


def index_records(records):
    if not isinstance(records, list):
        raise ValueError("Expected a list of records")
    result = {}
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
            raise ValueError("Every record needs a nonempty string id")
        if row["id"] in result:
            raise ValueError("Duplicate case id")
        result[row["id"]] = row
    return result


def compare_rows(expected, actual, ordered):
    if not isinstance(expected, list) or not isinstance(actual, list):
        return False
    if not all(isinstance(r, list) for r in expected + actual):
        return False
    left, right = [canonical(r) for r in expected], [canonical(r) for r in actual]
    return left == right if ordered else Counter(left) == Counter(right)


def evaluate(cases, observations, *, mode):
    if mode not in {"mock", "real"}:
        raise ValueError("mode must be mock or real")
    expected = index_records(cases)
    actual = index_records(observations)
    if not expected:
        raise ValueError("Benchmark must contain cases")
    if set(actual) - set(expected):
        raise ValueError("Unexpected observation IDs")
    counts = Counter()
    groups = {}
    failures = []
    for case_id, case in expected.items():
        category = case.get("category")
        goal = case.get("expected")
        if not isinstance(category, str) or not category or not isinstance(goal, dict):
            raise ValueError("Case requires category and expected outcome")
        if not isinstance(goal.get("route"), str) or not isinstance(goal.get("status"), str):
            raise ValueError("Expected route and status are required")
        if goal["status"] in {"ok", "partial"} and not any(k in goal for k in ("rows", "answer")):
            raise ValueError("Successful cases require reviewed result rows or an exact answer")
        if "rows" in goal:
            if not isinstance(goal.get("columns"), list) or not all(isinstance(c, str) for c in goal["columns"]):
                raise ValueError("Expected rows require explicit column names")
            if not isinstance(goal["rows"], list) or not all(isinstance(r, list) and len(r) == len(goal["columns"]) for r in goal["rows"]):
                raise ValueError("Invalid expected result shape")
        group = groups.setdefault(category, Counter())
        counts["total"] += 1
        group["total"] += 1
        obs = actual.get(case_id)
        problems = []
        if obs is None:
            problems.append("missing_observation")
        else:
            counts["observed"] += 1
            group["observed"] += 1
            if obs.get("route") != goal["route"]:
                problems.append("route_mismatch")
            if obs.get("status") != goal["status"]:
                problems.append("status_mismatch")
            if "error_code" in goal and obs.get("error_code") != goal["error_code"]:
                problems.append("error_mismatch")
            if "intent" in goal and canonical(obs.get("intent")) != canonical(goal["intent"]):
                problems.append("intent_mismatch")
            if "rows" in goal:
                if obs.get("columns") != goal["columns"]:
                    problems.append("column_mismatch")
                if not compare_rows(goal["rows"], obs.get("rows"), case.get("ordered", True)):
                    problems.append("row_mismatch")
            if "answer" in goal and obs.get("answer") != goal["answer"]:
                problems.append("answer_mismatch")
        if problems:
            failures.append({"id": case_id, "category": category, "reasons": problems})
        else:
            counts["passed"] += 1
            group["passed"] += 1
        if obs is not None and obs.get("status") in {"ok", "partial"}:
            counts["successful_execution_status"] += 1

    def summarize(c):
        return {"total": c["total"], "observed": c["observed"], "passed": c["passed"],
                "accuracy": c["passed"] / c["total"],
                "coverage": c["observed"] / c["total"]}
    summary = summarize(counts)
    return {"mode": mode, **summary,
            "successful_execution_status_count": counts["successful_execution_status"],
            "categories": {name: summarize(c) for name, c in sorted(groups.items())},
            "failures": failures,
            "numeric_target_met": summary["accuracy"] >= 0.99,
            "production_acceptance_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--mode", choices=("mock", "real"), required=True)
    args = parser.parse_args()
    report = evaluate(json.loads(args.cases.read_text(encoding="utf-8")),
                      json.loads(args.observations.read_text(encoding="utf-8")), mode=args.mode)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["numeric_target_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
