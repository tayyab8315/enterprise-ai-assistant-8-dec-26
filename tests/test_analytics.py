import pytest

from enterprise_assistant.analytics import AnalysisFailure, Calculation, ChartSpec, calculate, chart_data
from enterprise_assistant.contracts import WorkflowResult


def result(rows, columns=("current", "previous"), status="ok"):
    return WorkflowResult(status=status, answer="Data", data_columns=columns, data_rows=rows,
                          semantic_review="model_approved")


@pytest.mark.parametrize("operation,expected", [
    ("ratio", "1.250000"), ("percentage", "125.000000"),
    ("difference", "5.000000"), ("percent_change", "25.000000"),
])
def test_binary_calculation(operation, expected):
    assert calculate(result(((25,20),)), Calculation(operation=operation,
        column="current", other_column="previous", label="Metric")) == expected


def test_decimal_mean_and_median():
    r = result((("0.1",), ("0.2",), ("0.3",)), ("value",))
    for operation in ("mean", "median"):
        assert calculate(r, Calculation(operation=operation, column="value", label="Value")) == "0.200000"


@pytest.mark.parametrize("rows,status", [(((3,0),),"ok"), (((3,2),),"partial"),
    (((None,2),),"ok"), (((True,2),),"ok"), (((3,2),(4,2)),"ok")])
def test_invalid_or_partial_calculation(rows,status):
    with pytest.raises(AnalysisFailure):
        calculate(result(rows,status=status), Calculation(operation="ratio", column="current",
                  other_column="previous", label="Ratio"))


def test_chart_uses_actual_values():
    r = result((("Jan", 12), ("Feb", 14)), ("month","count"))
    spec = ChartSpec(kind="line", x_column="month", y_column="count", title="Trend")
    assert chart_data(r,spec)["points"] == [("Jan","12"),("Feb","14")]
    with pytest.raises(AnalysisFailure):
        chart_data(r.model_copy(update={"status":"partial"}),spec)
