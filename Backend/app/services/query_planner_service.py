"""Build deterministic execution plans from resolved analytic queries."""

from app.models.analytics import (
    ExecutionStep,
    MetricBranchPlan,
    QueryPlan,
    ResolvedMetricCondition,
    ResolvedSemanticQuery,
    StructuredAnalyticQuery,
)


class QueryPlannerService:
    """Translate resolved schema bindings into deterministic execution steps."""

    def build_plan(
        self,
        structured_query: StructuredAnalyticQuery,
        resolved_query: ResolvedSemanticQuery,
        analytics_mode: bool = False,
    ) -> QueryPlan:
        if structured_query.intent == "multi_metric":
            return self._build_multi_metric_plan(resolved_query)
        specialized_plan = self._build_specialized_plan(structured_query.intent, resolved_query) if analytics_mode else None
        if specialized_plan is not None:
            return specialized_plan
        return self._build_single_plan(structured_query.intent, resolved_query)

    def _build_specialized_plan(self, intent: str, resolved_query: ResolvedSemanticQuery) -> QueryPlan | None:
        if intent == "ranking" and any(column == "ZONE" for column in resolved_query.analysis_dimensions or []):
            return QueryPlan(
                intent="ranking",
                dataset_ids=resolved_query.dataset_ids,
                operation="top_zones",
            )

        if intent == "comparison":
            return QueryPlan(
                intent="comparison",
                dataset_ids=resolved_query.dataset_ids,
                operation="compare_zone_type",
                comparison_column=resolved_query.comparison_column,
                comparison_values=resolved_query.comparison_values,
            )

        if intent == "trend":
            return QueryPlan(
                intent="trend",
                dataset_ids=resolved_query.dataset_ids,
                operation="trend",
            )

        if intent == "inference":
            return QueryPlan(
                intent="inference",
                dataset_ids=resolved_query.dataset_ids,
                operation="growth_inference",
            )

        if intent == "anomalies":
            return QueryPlan(
                intent="anomalies",
                dataset_ids=resolved_query.dataset_ids,
                operation="anomalies",
            )

        if intent == "correlation":
            return QueryPlan(
                intent="correlation",
                dataset_ids=resolved_query.dataset_ids,
                operation="correlations",
            )

        return None

    def _build_single_plan(self, intent: str, resolved_query: ResolvedSemanticQuery) -> QueryPlan:
        steps: list[ExecutionStep] = []
        primary_metric = resolved_query.resolved_metrics[0]

        steps.append(
            ExecutionStep(
                step="filter",
                column=resolved_query.metric_column,
                operator="eq",
                value=primary_metric.resolved_value,
            )
        )

        for filter_item in resolved_query.resolved_filters:
            steps.append(
                ExecutionStep(
                    step="filter",
                    column=filter_item.column,
                    operator=filter_item.operator,
                    value=filter_item.value,
                )
            )

        if resolved_query.week_column and resolved_query.resolved_time_weeks:
            if len(resolved_query.resolved_time_weeks) == 1:
                steps.append(
                    ExecutionStep(
                        step="filter",
                        column=resolved_query.week_column,
                        operator="eq",
                        value=resolved_query.resolved_time_weeks[0],
                    )
                )
            else:
                steps.append(
                    ExecutionStep(
                        step="filter",
                        column=resolved_query.week_column,
                        operator="in",
                        value=resolved_query.resolved_time_weeks,
                    )
                )

        group_columns = resolved_query.analysis_dimensions.copy()
        if intent == "comparison" and resolved_query.comparison_column and resolved_query.comparison_column not in group_columns:
            group_columns.append(resolved_query.comparison_column)

        if group_columns:
            steps.append(ExecutionStep(step="groupby", columns=group_columns))

        alias = self._metric_alias(primary_metric.resolved_value)
        steps.append(
            ExecutionStep(
                step="aggregate",
                column=resolved_query.value_column,
                function=resolved_query.resolved_aggregation,
                alias=alias,
            )
        )

        if intent == "trend" and resolved_query.week_column:
            steps.append(ExecutionStep(step="sort", column=resolved_query.week_column, order="asc"))
        elif resolved_query.resolved_order:
            steps.append(ExecutionStep(step="sort", column=alias, order=resolved_query.resolved_order))

        if resolved_query.resolved_limit:
            steps.append(ExecutionStep(step="limit", value=resolved_query.resolved_limit))

        return QueryPlan(
            intent=intent,
            dataset_ids=resolved_query.dataset_ids,
            steps=steps,
            comparison_column=resolved_query.comparison_column,
            comparison_values=resolved_query.comparison_values,
        )

    def _build_multi_metric_plan(self, resolved_query: ResolvedSemanticQuery) -> QueryPlan:
        branches: list[MetricBranchPlan] = []
        merge_on = resolved_query.analysis_dimensions.copy() or resolved_query.dimension_columns.copy()

        for condition in resolved_query.metric_conditions:
            branch_steps: list[ExecutionStep] = [
                ExecutionStep(
                    step="filter",
                    column=resolved_query.metric_column,
                    operator="eq",
                    value=condition.metric.resolved_value,
                )
            ]

            for filter_item in resolved_query.resolved_filters:
                branch_steps.append(
                    ExecutionStep(
                        step="filter",
                        column=filter_item.column,
                        operator=filter_item.operator,
                        value=filter_item.value,
                    )
                )

            if resolved_query.week_column and resolved_query.resolved_time_weeks:
                if len(resolved_query.resolved_time_weeks) == 1:
                    branch_steps.append(
                        ExecutionStep(
                            step="filter",
                            column=resolved_query.week_column,
                            operator="eq",
                            value=resolved_query.resolved_time_weeks[0],
                        )
                    )
                else:
                    branch_steps.append(
                        ExecutionStep(
                            step="filter",
                            column=resolved_query.week_column,
                            operator="in",
                            value=resolved_query.resolved_time_weeks,
                        )
                    )

            if merge_on:
                branch_steps.append(ExecutionStep(step="groupby", columns=merge_on))

            metric_alias = self._metric_alias(condition.metric.resolved_value)
            branch_steps.append(
                ExecutionStep(
                    step="aggregate",
                    column=resolved_query.value_column,
                    function=resolved_query.resolved_aggregation,
                    alias=metric_alias,
                )
            )
            branches.append(
                MetricBranchPlan(
                    metric_value=condition.metric.resolved_value,
                    metric_alias=metric_alias,
                    steps=branch_steps,
                    qualifier=condition.qualifier,
                    value=condition.value,
                )
            )

        return QueryPlan(
            intent="multi_metric",
            dataset_ids=resolved_query.dataset_ids,
            branches=branches,
            merge_on=merge_on,
        )

    @staticmethod
    def _metric_alias(metric_value: str) -> str:
        return metric_value.lower().replace("%", "pct").replace(" ", "_").replace("-", "_")
