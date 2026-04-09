"""Notebook-derived analytical operations implemented as deterministic backend functions."""

from typing import Any, Optional

import pandas as pd

from app.models.analytics import QueryPlan, ResolvedFilter, ResolvedSemanticQuery


class AnalyticsService:
    """Execute analytical operations over the canonical merged dataframe."""

    def execute(
        self,
        dataframe: pd.DataFrame,
        query_plan: QueryPlan,
        resolved_query: ResolvedSemanticQuery,
    ) -> pd.DataFrame:
        operation = (query_plan.operation or "").strip()
        if not operation:
            raise ValueError("El plan analitico no define ninguna operacion ejecutable.")

        if operation == "top_zones":
            return self.top_zones(
                dataframe=dataframe,
                metric=resolved_query.resolved_metrics[0].resolved_value,
                filters=resolved_query.resolved_filters,
                weeks=resolved_query.resolved_time_weeks,
                zone_column=self._primary_dimension(resolved_query, fallback="ZONE"),
                limit=resolved_query.resolved_limit or 5,
                order=resolved_query.resolved_order or "desc",
            )
        if operation == "compare_zone_type":
            return self.compare_zone_type(
                dataframe=dataframe,
                metric=resolved_query.resolved_metrics[0].resolved_value,
                filters=resolved_query.resolved_filters,
                weeks=resolved_query.resolved_time_weeks,
                comparison_column=query_plan.comparison_column or resolved_query.comparison_column or "ZONE_TYPE",
                comparison_values=query_plan.comparison_values or resolved_query.comparison_values,
                aggregation=resolved_query.resolved_aggregation,
            )
        if operation == "trend":
            return self.trend(
                dataframe=dataframe,
                metric=resolved_query.resolved_metrics[0].resolved_value,
                filters=resolved_query.resolved_filters,
                weeks=resolved_query.resolved_time_weeks,
            )
        if operation == "growth_inference":
            return self.growth_inference(
                dataframe=dataframe,
                metric=resolved_query.resolved_metrics[0].resolved_value,
                filters=resolved_query.resolved_filters,
                weeks=resolved_query.resolved_time_weeks,
                zone_column=self._primary_dimension(resolved_query, fallback="ZONE"),
                limit=resolved_query.resolved_limit or 5,
            )
        if operation == "anomalies":
            metric = resolved_query.resolved_metrics[0].resolved_value if resolved_query.resolved_metrics else None
            return self.anomalies(
                dataframe=dataframe,
                metric=metric,
                filters=resolved_query.resolved_filters,
                weeks=resolved_query.resolved_time_weeks,
            )
        if operation == "correlations":
            metrics = [metric.resolved_value for metric in resolved_query.resolved_metrics]
            return self.correlations(
                dataframe=dataframe,
                metrics=metrics,
                filters=resolved_query.resolved_filters,
                weeks=resolved_query.resolved_time_weeks,
            )

        raise ValueError(f"La operacion analitica '{operation}' no esta soportada.")

    def top_zones(
        self,
        dataframe: pd.DataFrame,
        metric: str,
        filters: Optional[list[ResolvedFilter]] = None,
        weeks: Optional[list[str]] = None,
        zone_column: str = "ZONE",
        limit: int = 5,
        order: str = "desc",
    ) -> pd.DataFrame:
        working = self._filter_metric_scope(dataframe, metric=metric, filters=filters, weeks=weeks)
        if working.empty:
            return working

        target_week = self._latest_week_label(working) if not weeks else self._latest_week_label(working)
        working = working[working["WEEK"].astype(str) == target_week]
        grouped = (
            working.groupby([zone_column], dropna=False, observed=False)["VALUE"]
            .mean()
            .reset_index()
        )
        ascending = order == "asc"
        return grouped.sort_values(by="VALUE", ascending=ascending).head(limit).reset_index(drop=True)

    def compare_zone_type(
        self,
        dataframe: pd.DataFrame,
        metric: str,
        filters: Optional[list[ResolvedFilter]] = None,
        weeks: Optional[list[str]] = None,
        comparison_column: str = "ZONE_TYPE",
        comparison_values: Optional[list[str]] = None,
        aggregation: str = "mean",
    ) -> pd.DataFrame:
        working = self._filter_metric_scope(dataframe, metric=metric, filters=filters, weeks=weeks)
        if working.empty:
            return working

        if comparison_values:
            working = working[working[comparison_column].isin(comparison_values)]
        grouped = (
            working.groupby([comparison_column], dropna=False, observed=False)["VALUE"]
            .agg(aggregation)
            .reset_index(name="VALUE")
        )
        return grouped.sort_values(by=comparison_column).reset_index(drop=True)

    def trend(
        self,
        dataframe: pd.DataFrame,
        metric: str,
        filters: Optional[list[ResolvedFilter]] = None,
        weeks: Optional[list[str]] = None,
    ) -> pd.DataFrame:
        working = self._filter_metric_scope(dataframe, metric=metric, filters=filters, weeks=weeks)
        if working.empty:
            return working

        trend_df = (
            working.groupby(["WEEK", "WEEK_INDEX"], dropna=False, observed=False)["VALUE"]
            .mean()
            .reset_index()
        )
        return trend_df.sort_values(by="WEEK_INDEX", ascending=False).reset_index(drop=True)

    def growth_inference(
        self,
        dataframe: pd.DataFrame,
        metric: str,
        filters: Optional[list[ResolvedFilter]] = None,
        weeks: Optional[list[str]] = None,
        zone_column: str = "ZONE",
        limit: int = 5,
    ) -> pd.DataFrame:
        working = self._filter_metric_scope(dataframe, metric=metric, filters=filters, weeks=weeks)
        if working.empty or zone_column not in working.columns:
            return pd.DataFrame()

        candidate_weeks = self._resolve_candidate_weeks(working, weeks)
        if len(candidate_weeks) < 2:
            return pd.DataFrame()

        start_week = max(candidate_weeks, key=self._week_sort_key)
        end_week = min(candidate_weeks, key=self._week_sort_key)

        scoped = working[working["WEEK"].astype(str).isin([start_week, end_week])]
        if scoped.empty:
            return pd.DataFrame()

        pivot = scoped.pivot_table(
            index=[zone_column],
            columns="WEEK",
            values="VALUE",
            aggfunc="mean",
        ).reset_index()
        if start_week not in pivot.columns or end_week not in pivot.columns:
            return pd.DataFrame()

        pivot["ORDERS_START"] = pd.to_numeric(pivot[start_week], errors="coerce")
        pivot["ORDERS_END"] = pd.to_numeric(pivot[end_week], errors="coerce")
        pivot["ORDERS_GROWTH_PCT"] = (
            (pivot["ORDERS_END"] - pivot["ORDERS_START"])
            / pivot["ORDERS_START"].abs().replace(0, pd.NA)
        ) * 100.0
        pivot["START_WEEK"] = start_week
        pivot["END_WEEK"] = end_week

        pivot = pivot.dropna(subset=["ORDERS_START", "ORDERS_END", "ORDERS_GROWTH_PCT"]).reset_index(drop=True)
        if pivot.empty:
            return pd.DataFrame()

        growth_by_zone = {
            str(row[zone_column]): float(row["ORDERS_GROWTH_PCT"])
            for _, row in pivot.iterrows()
        }
        driver_lookup = self._build_growth_drivers(
            dataframe=dataframe,
            filters=filters,
            weeks=[start_week, end_week],
            zone_column=zone_column,
            metric=metric,
            growth_by_zone=growth_by_zone,
        )
        pivot["POSSIBLE_DRIVERS"] = pivot[zone_column].map(
            lambda zone: driver_lookup.get(str(zone), "Sin driver analítico claro con los datos actuales")
        )

        result = pivot[
            [
                zone_column,
                "START_WEEK",
                "END_WEEK",
                "ORDERS_START",
                "ORDERS_END",
                "ORDERS_GROWTH_PCT",
                "POSSIBLE_DRIVERS",
            ]
        ]
        return result.sort_values(by="ORDERS_GROWTH_PCT", ascending=False).head(limit).reset_index(drop=True)

    def anomalies(
        self,
        dataframe: pd.DataFrame,
        metric: Optional[str] = None,
        filters: Optional[list[ResolvedFilter]] = None,
        weeks: Optional[list[str]] = None,
        threshold: float = 0.10,
    ) -> pd.DataFrame:
        working = dataframe.copy()
        if metric:
            working = working[working["METRIC"] == metric]
        working = self._apply_filters(working, filters or [])

        candidate_weeks = self._resolve_candidate_weeks(working, weeks)
        if len(candidate_weeks) < 2:
            return pd.DataFrame()

        latest_week, previous_week = candidate_weeks[0], candidate_weeks[1]
        comparison_scope = working[working["WEEK"].astype(str).isin([latest_week, previous_week])]
        if comparison_scope.empty:
            return pd.DataFrame()

        pivot = comparison_scope.pivot_table(
            index=["COUNTRY", "CITY", "ZONE", "METRIC"],
            columns="WEEK",
            values="VALUE",
            aggfunc="mean",
        ).reset_index()
        if latest_week not in pivot.columns or previous_week not in pivot.columns:
            return pd.DataFrame()

        base = pd.to_numeric(pivot[previous_week], errors="coerce")
        current = pd.to_numeric(pivot[latest_week], errors="coerce")
        pivot["CHANGE_RATIO"] = (current - base) / base.replace(0, pd.NA)
        pivot["CHANGE_PCT"] = pivot["CHANGE_RATIO"] * 100.0
        pivot["BASE_WEEK"] = previous_week
        pivot["COMPARISON_WEEK"] = latest_week
        pivot = pivot[pivot["CHANGE_RATIO"].abs() > threshold]
        return pivot.sort_values(by="CHANGE_RATIO", ascending=False).reset_index(drop=True)

    def correlations(
        self,
        dataframe: pd.DataFrame,
        metrics: Optional[list[str]] = None,
        filters: Optional[list[ResolvedFilter]] = None,
        weeks: Optional[list[str]] = None,
    ) -> pd.DataFrame:
        working = self._apply_filters(dataframe.copy(), filters or [])
        if metrics:
            working = working[working["METRIC"].isin(metrics)]
        if working.empty:
            return pd.DataFrame()

        candidate_weeks = self._resolve_candidate_weeks(working, weeks)
        if not candidate_weeks:
            return pd.DataFrame()

        week_label = candidate_weeks[0]
        snapshot = working[working["WEEK"].astype(str) == week_label]
        pivot = snapshot.pivot_table(
            index=["COUNTRY", "CITY", "ZONE"],
            columns="METRIC",
            values="VALUE",
            aggfunc="mean",
        )
        if pivot.empty:
            return pd.DataFrame()
        return pivot.corr().reset_index().rename(columns={"METRIC": "ROW_METRIC"})

    def _filter_metric_scope(
        self,
        dataframe: pd.DataFrame,
        metric: str,
        filters: Optional[list[ResolvedFilter]],
        weeks: Optional[list[str]],
    ) -> pd.DataFrame:
        working = dataframe[dataframe["METRIC"] == metric].copy()
        working = self._apply_filters(working, filters or [])
        if weeks:
            working = working[working["WEEK"].astype(str).isin(weeks)]
        return working

    def _build_growth_drivers(
        self,
        dataframe: pd.DataFrame,
        filters: Optional[list[ResolvedFilter]],
        weeks: list[str],
        zone_column: str,
        metric: str,
        growth_by_zone: dict[str, float],
    ) -> dict[str, str]:
        fallback = "Sin driver analítico claro con los datos actuales"
        if zone_column not in dataframe.columns:
            return {}

        scoped = self._apply_filters(dataframe.copy(), filters or [])
        scoped = scoped[scoped["WEEK"].astype(str).isin(weeks)]
        scoped = scoped[scoped["METRIC"] != metric]
        if scoped.empty:
            return {}

        start_week = max(weeks, key=self._week_sort_key)
        end_week = min(weeks, key=self._week_sort_key)
        drivers_df = scoped.pivot_table(
            index=[zone_column, "METRIC"],
            columns="WEEK",
            values="VALUE",
            aggfunc="mean",
        ).reset_index()
        if start_week not in drivers_df.columns or end_week not in drivers_df.columns:
            return {}

        driver_lookup: dict[str, str] = {}
        for zone_value, group in drivers_df.groupby(zone_column, dropna=False, observed=False):
            zone_key = str(zone_value)
            order_growth = growth_by_zone.get(zone_key)
            if order_growth is None or pd.isna(order_growth) or float(order_growth) == 0.0:
                driver_lookup[zone_key] = fallback
                continue

            candidates: list[tuple[str, float]] = []
            for _, row in group.iterrows():
                start_value = pd.to_numeric(pd.Series([row[start_week]]), errors="coerce").iloc[0]
                end_value = pd.to_numeric(pd.Series([row[end_week]]), errors="coerce").iloc[0]
                if pd.isna(start_value) or pd.isna(end_value) or float(start_value) == 0.0:
                    continue

                growth_pct = float(((end_value - start_value) / abs(start_value)) * 100.0)
                if growth_pct == 0.0 or growth_pct * float(order_growth) <= 0.0:
                    continue
                candidates.append((str(row["METRIC"]), growth_pct))

            if not candidates:
                driver_lookup[zone_key] = fallback
                continue

            top_candidates = sorted(candidates, key=lambda item: abs(item[1]), reverse=True)[:2]
            driver_lookup[zone_key] = ", ".join(
                f"{metric_name} ({growth_pct:+.1f}%)" for metric_name, growth_pct in top_candidates
            )

        return driver_lookup

    @staticmethod
    def _apply_filters(dataframe: pd.DataFrame, filters: list[ResolvedFilter]) -> pd.DataFrame:
        working = dataframe
        for filter_item in filters:
            column = filter_item.column
            if column not in working.columns:
                continue
            if filter_item.operator == "eq":
                working = working[working[column] == filter_item.value]
            elif filter_item.operator == "neq":
                working = working[working[column] != filter_item.value]
            elif filter_item.operator == "gt":
                working = working[working[column] > filter_item.value]
            elif filter_item.operator == "gte":
                working = working[working[column] >= filter_item.value]
            elif filter_item.operator == "lt":
                working = working[working[column] < filter_item.value]
            elif filter_item.operator == "lte":
                working = working[working[column] <= filter_item.value]
            elif filter_item.operator == "in":
                values = filter_item.value if isinstance(filter_item.value, list) else [filter_item.value]
                working = working[working[column].isin(values)]
        return working

    @staticmethod
    def _primary_dimension(resolved_query: ResolvedSemanticQuery, fallback: str) -> str:
        if resolved_query.analysis_dimensions:
            return resolved_query.analysis_dimensions[0]
        if resolved_query.dimension_columns:
            return resolved_query.dimension_columns[0]
        return fallback

    @staticmethod
    def _latest_week_label(dataframe: pd.DataFrame) -> str:
        if dataframe.empty:
            return "L0W"
        week_index = pd.to_numeric(dataframe["WEEK_INDEX"], errors="coerce")
        latest_row = dataframe.loc[week_index.idxmin()]
        return str(latest_row["WEEK"])

    @staticmethod
    def _resolve_candidate_weeks(dataframe: pd.DataFrame, requested_weeks: Optional[list[str]]) -> list[str]:
        if dataframe.empty:
            return []

        if requested_weeks:
            weeks = sorted(
                {str(week).upper() for week in requested_weeks},
                key=AnalyticsService._week_sort_key,
            )
            return weeks

        week_pairs = (
            dataframe[["WEEK", "WEEK_INDEX"]]
            .dropna()
            .drop_duplicates()
            .sort_values(by="WEEK_INDEX", ascending=True)
        )
        return [str(value) for value in week_pairs["WEEK"].tolist()]

    @staticmethod
    def _week_sort_key(week_label: Any) -> int:
        text = str(week_label or "").upper()
        if not text.startswith("L") or not text.endswith("W"):
            return 999
        try:
            return int(text[1:-1])
        except ValueError:
            return 999
