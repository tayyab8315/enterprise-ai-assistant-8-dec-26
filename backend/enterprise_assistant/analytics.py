"""Deterministic, bounded calculations over complete authorized query results."""
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

from pydantic import Field, model_validator

from .contracts import StrictModel, WorkflowResult
from .sql_workflow import md


class AnalysisFailure(Exception):
    pass


class Calculation(StrictModel):
    operation: Literal["sum", "mean", "min", "max", "median", "ratio", "percentage", "difference", "percent_change"]
    column: str = Field(min_length=1, max_length=128)
    other_column: str | None = Field(default=None, max_length=128)
    label: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_operands(self):
        binary = self.operation in {"ratio", "percentage", "difference", "percent_change"}
        if binary != bool(self.other_column):
            raise ValueError("Invalid calculation operands")
        return self


def number(value):
    # Reject nulls, booleans, malformed values and extreme magnitudes.
    if type(value) not in (int, float, str, Decimal) or len(str(value)) > 100:
        raise AnalysisFailure("analysis_non_numeric_value")
    try:
        n = Decimal(str(value))
        if not n.is_finite() or abs(n.adjusted()) > 40:
            raise AnalysisFailure("analysis_non_numeric_value")
        return n
    except InvalidOperation:
        raise AnalysisFailure("analysis_non_numeric_value") from None


def calculate(result, spec):
    if result.status != "ok" or result.semantic_review != "model_approved" or not result.data_rows:
        raise AnalysisFailure("analysis_complete_data_required")
    if len(result.data_rows) > 1000 or len(set(result.data_columns)) != len(result.data_columns):
        raise AnalysisFailure("analysis_invalid_data")
    try:
        a = result.data_columns.index(spec.column)
        b = result.data_columns.index(spec.other_column) if spec.other_column else None
    except ValueError:
        raise AnalysisFailure("analysis_unknown_column") from None
    with localcontext() as ctx:
        ctx.prec = 50
        left = [number(row[a]) for row in result.data_rows]
        if b is not None:
            # Binary metrics must use exactly one row with already reviewed operands.
            if len(left) != 1:
                raise AnalysisFailure("analysis_single_row_required")
            x, y = left[0], number(result.data_rows[0][b])
            if spec.operation == "difference":
                value = x-y
            else:
                if y == 0:
                    raise AnalysisFailure("analysis_zero_denominator")
                if spec.operation == "percent_change":
                    if y < 0:
                        raise AnalysisFailure("analysis_negative_baseline")
                    value = (x-y)/y*100
                else:
                    value = x/y*(100 if spec.operation == "percentage" else 1)
        elif spec.operation == "sum":
            value = sum(left, Decimal(0))
        elif spec.operation == "mean":
            value = sum(left, Decimal(0))/len(left)
        elif spec.operation == "min":
            value = min(left)
        elif spec.operation == "max":
            value = max(left)
        elif spec.operation == "median":
            ordered = sorted(left)
            k = len(ordered)//2
            value = ordered[k] if len(ordered)%2 else (ordered[k-1]+ordered[k])/2
        else:
            raise AnalysisFailure("analysis_unsupported_operation")
        # Explicit display rounding, never use binary float for calculated values.
        value = value.quantize(Decimal("0.000001")) if abs(value) < Decimal("1e40") else value
        return format(value, "f")


class ChartSpec(StrictModel):
    kind: Literal["bar", "line"]
    x_column: str
    y_column: str
    title: str = Field(min_length=1, max_length=120)


def chart_data(result, spec):
    if result.status != "ok" or result.semantic_review != "model_approved" or not 1 <= len(result.data_rows) <= 100:
        raise AnalysisFailure("chart_complete_data_required")
    try:
        x, y = result.data_columns.index(spec.x_column), result.data_columns.index(spec.y_column)
    except ValueError:
        raise AnalysisFailure("analysis_unknown_column") from None
    if x == y:
        raise AnalysisFailure("chart_distinct_columns_required")
    points = []
    seen = set()
    for row in result.data_rows:
        if row[x] is None or type(row[x]) not in (str,int,float):
            raise AnalysisFailure("chart_invalid_dimension")
        label = str(row[x])
        if label in seen or len(label) > 200:
            raise AnalysisFailure("chart_invalid_dimension")
        seen.add(label)
        points.append((label, format(number(row[y]), "f")))
    return {"kind": spec.kind, "title": spec.title, "x_column": spec.x_column,
            "y_column": spec.y_column, "points": points}
