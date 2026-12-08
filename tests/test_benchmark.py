import pytest

from enterprise_assistant.benchmark import evaluate


def case(case_id, rows, *, ordered=True):
    return {"id": case_id, "category": "database", "ordered": ordered,
            "expected": {"route": "database", "status": "ok", "columns": ["total"], "rows": rows}}


def observation(case_id, rows):
    return {"id": case_id, "route": "database", "status": "ok", "columns": ["total"], "rows": rows}


def test_successful_execution_is_not_accuracy():
    report = evaluate([case("total", [[3]]), case("active", [[1]])],
                      [observation("total", [[1]]), observation("active", [[1]])], mode="mock")
    assert report["successful_execution_status_count"] == 2
    assert report["accuracy"] == 0.5
    assert report["failures"][0]["reasons"] == ["row_mismatch"]


def test_missing_case_counts_as_failure():
    report = evaluate([case("a", [[1]]), case("b", [[2]])],
                      [observation("a", [[1]])], mode="real")
    assert report["coverage"] == 0.5
    assert report["accuracy"] == 0.5
    assert not report["production_acceptance_verified"]


def test_unordered_comparison_preserves_duplicates_and_types():
    report = evaluate([case("a", [[1], [2], [2]], ordered=False)],
                      [observation("a", [[2], [1], [2]])], mode="mock")
    assert report["numeric_target_met"]
    assert not report["production_acceptance_verified"]
    report = evaluate([case("a", [[1]], ordered=False)], [observation("a", [[True]])], mode="mock")
    assert report["accuracy"] == 0


def test_duplicate_ids_and_unreviewed_success_are_rejected():
    with pytest.raises(ValueError):
        evaluate([case("a", [[1]]), case("a", [[1]])], [], mode="mock")
    with pytest.raises(ValueError):
        evaluate([{"id": "a", "category": "db", "expected": {"route": "database", "status": "ok"}}],
                 [], mode="mock")
