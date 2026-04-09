"""Structured analytics models for the deterministic NL -> plan -> execute pipeline."""

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


AggregationType = Literal["sum", "mean", "max", "min", "count"]
SortOrder = Literal["asc", "desc"]
IntentType = Literal["ranking", "aggregation", "trend", "comparison", "multi_metric", "anomalies", "correlation", "inference"]
FilterOperator = Literal["eq", "neq", "gt", "gte", "lt", "lte", "in"]
ConditionQualifier = Literal["high", "low", "eq", "gt", "gte", "lt", "lte"]
StepType = Literal["filter", "groupby", "aggregate", "sort", "limit"]
InsightCategory = Literal["anomaly", "trend", "correlation"]
InsightSeverity = Literal["high", "medium", "low"]


class Insight(BaseModel):
    category: InsightCategory
    title: str
    description: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    severity: InsightSeverity
    recommendation: str


class QueryFilter(BaseModel):
    field: Optional[str] = None
    operator: FilterOperator = "eq"
    value: Any


class QueryTimeRange(BaseModel):
    mode: Literal["point", "range", "all"] = "all"
    weeks: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_weeks(self) -> "QueryTimeRange":
        normalized_weeks = []
        for week in self.weeks:
            text = str(week or "").strip().upper()
            if text:
                normalized_weeks.append(text)
        self.weeks = normalized_weeks
        if self.mode in {"point", "range"} and not self.weeks:
            raise ValueError("time_range.weeks es requerido cuando mode es point o range.")
        return self


class MetricCondition(BaseModel):
    metric: str
    qualifier: ConditionQualifier
    value: Optional[float] = None


class StructuredAnalyticQuery(BaseModel):
    intent: IntentType
    metrics: list[str] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)
    filters: list[QueryFilter] = Field(default_factory=list)
    time_range: QueryTimeRange = Field(default_factory=QueryTimeRange)
    aggregation: AggregationType = "mean"
    order: Optional[SortOrder] = None
    limit: Optional[int] = None
    comparison_values: list[str] = Field(default_factory=list)
    metric_conditions: list[MetricCondition] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_query(self) -> "StructuredAnalyticQuery":
        self.metrics = [str(metric).strip() for metric in self.metrics if str(metric).strip()]
        self.dimensions = [str(dimension).strip() for dimension in self.dimensions if str(dimension).strip()]
        self.comparison_values = [
            str(value).strip() for value in self.comparison_values if str(value).strip()
        ]

        if self.intent in {"ranking", "aggregation", "trend", "comparison", "inference"} and not self.metrics:
            raise ValueError("La consulta estructurada debe incluir al menos una metrica.")
        if self.intent == "multi_metric" and not self.metric_conditions:
            raise ValueError("Las consultas multi_metric requieren metric_conditions.")
        if self.intent == "ranking" and self.limit is not None and self.limit <= 0:
            raise ValueError("limit debe ser mayor que cero.")
        return self


class ResolvedMetric(BaseModel):
    requested_term: str
    resolved_value: str


class ResolvedFilter(BaseModel):
    column: str
    operator: FilterOperator
    value: Any


class ResolvedMetricCondition(BaseModel):
    metric: ResolvedMetric
    qualifier: ConditionQualifier
    value: Optional[float] = None


class ResolvedSemanticQuery(BaseModel):
    dataset_ids: list[str]
    metric_column: str
    value_column: str
    week_column: Optional[str] = None
    dimension_columns: list[str] = Field(default_factory=list)
    resolved_metrics: list[ResolvedMetric] = Field(default_factory=list)
    resolved_filters: list[ResolvedFilter] = Field(default_factory=list)
    resolved_time_weeks: list[str] = Field(default_factory=list)
    resolved_aggregation: AggregationType = "mean"
    resolved_order: Optional[SortOrder] = None
    resolved_limit: Optional[int] = None
    comparison_column: Optional[str] = None
    comparison_values: list[str] = Field(default_factory=list)
    metric_conditions: list[ResolvedMetricCondition] = Field(default_factory=list)
    analysis_dimensions: list[str] = Field(default_factory=list)


class ExecutionStep(BaseModel):
    step: StepType
    column: Optional[str] = None
    operator: Optional[FilterOperator] = None
    value: Any = None
    columns: list[str] = Field(default_factory=list)
    function: Optional[AggregationType] = None
    alias: Optional[str] = None
    order: Optional[SortOrder] = None


class MetricBranchPlan(BaseModel):
    metric_value: str
    metric_alias: str
    steps: list[ExecutionStep] = Field(default_factory=list)
    qualifier: Optional[ConditionQualifier] = None
    value: Optional[float] = None


class QueryPlan(BaseModel):
    intent: IntentType
    dataset_ids: list[str] = Field(default_factory=list)
    operation: Optional[str] = None
    steps: list[ExecutionStep] = Field(default_factory=list)
    branches: list[MetricBranchPlan] = Field(default_factory=list)
    merge_on: list[str] = Field(default_factory=list)
    comparison_column: Optional[str] = None
    comparison_values: list[str] = Field(default_factory=list)
