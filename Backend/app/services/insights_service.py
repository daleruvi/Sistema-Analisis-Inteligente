"""Deterministic insight detection over analytical query scopes."""

from __future__ import annotations

from typing import Any, Optional

import pandas as pd

from app.models.analytics import Insight, ResolvedMetric, ResolvedSemanticQuery
from app.services.analytics_service import AnalyticsService


class InsightsService:
    """Generate a small ranked list of deterministic analytical insights."""

    def generate_insights(
        self,
        dataframe: pd.DataFrame,
        resolved_query: ResolvedSemanticQuery,
        analytics_service: AnalyticsService,
        max_insights: int = 3,
    ) -> list[Insight]:
        insights: list[Insight] = []

        anomaly = self._build_anomaly_insight(dataframe, resolved_query, analytics_service)
        if anomaly is not None:
            insights.append(anomaly)

        trend = self._build_trend_insight(dataframe, resolved_query, analytics_service)
        if trend is not None:
            insights.append(trend)

        correlation = self._build_correlation_insight(dataframe, resolved_query, analytics_service)
        if correlation is not None:
            insights.append(correlation)

        ranked = sorted(
            insights,
            key=lambda insight: (
                -self._severity_rank(insight.severity),
                -self._insight_magnitude(insight),
                insight.title,
            ),
        )
        return ranked[:max_insights]

    def generate_collection_insights(
        self,
        dataframe: pd.DataFrame,
        analytics_service: AnalyticsService,
        max_insights: int = 8,
    ) -> list[Insight]:
        if dataframe.empty or "METRIC" not in dataframe.columns:
            return []

        ranked: list[Insight] = []
        seen: set[tuple[str, str]] = set()

        metrics = [str(metric) for metric in dataframe["METRIC"].dropna().unique().tolist()]
        for metric in metrics:
            query = ResolvedSemanticQuery(
                dataset_ids=["report_scope"],
                metric_column="METRIC",
                value_column="VALUE",
                week_column="WEEK" if "WEEK" in dataframe.columns else None,
                resolved_metrics=[ResolvedMetric(requested_term=metric, resolved_value=metric)],
                resolved_filters=[],
                resolved_time_weeks=[],
            )

            for builder in (self._build_anomaly_insight, self._build_trend_insight):
                insight = builder(dataframe, query, analytics_service)
                if insight is None:
                    continue
                signature = (insight.category, insight.title)
                if signature not in seen:
                    seen.add(signature)
                    ranked.append(insight)

        correlation_query = ResolvedSemanticQuery(
            dataset_ids=["report_scope"],
            metric_column="METRIC",
            value_column="VALUE",
            week_column="WEEK" if "WEEK" in dataframe.columns else None,
            resolved_metrics=[],
            resolved_filters=[],
            resolved_time_weeks=[],
        )
        correlation = self._build_correlation_insight(dataframe, correlation_query, analytics_service)
        if correlation is not None:
            ranked.append(correlation)

        ranked = sorted(
            ranked,
            key=lambda insight: (
                -self._severity_rank(insight.severity),
                -self._insight_magnitude(insight),
                insight.title,
            ),
        )
        return ranked[:max_insights]

    def _build_anomaly_insight(
        self,
        dataframe: pd.DataFrame,
        resolved_query: ResolvedSemanticQuery,
        analytics_service: AnalyticsService,
    ) -> Optional[Insight]:
        metric = resolved_query.resolved_metrics[0].resolved_value if resolved_query.resolved_metrics else None
        anomalies_df = analytics_service.anomalies(
            dataframe=dataframe,
            metric=metric,
            filters=resolved_query.resolved_filters,
            weeks=resolved_query.resolved_time_weeks,
        )
        if anomalies_df.empty:
            return None

        ranked = anomalies_df.copy()
        ranked["ABS_CHANGE_PCT"] = pd.to_numeric(ranked["CHANGE_PCT"], errors="coerce").abs()
        ranked = ranked.dropna(subset=["ABS_CHANGE_PCT"])
        if ranked.empty:
            return None

        top_row = ranked.sort_values(by="ABS_CHANGE_PCT", ascending=False).iloc[0]
        change_pct = float(top_row["CHANGE_PCT"])
        metric_label = str(top_row.get("METRIC") or metric or "la metrica")
        zone_label = str(top_row.get("ZONE") or "la zona")
        severity = self._severity_from_threshold(abs(change_pct), high=20.0, medium=10.0)
        direction = "aumento" if change_pct > 0 else "cayo"

        return Insight(
            category="anomaly",
            title=f"{metric_label} {direction} con fuerza en {zone_label}",
            description=(
                f"{metric_label} {direction} {abs(change_pct):.1f}% WoW en {zone_label}, "
                f"comparando {top_row.get('BASE_WEEK')} contra {top_row.get('COMPARISON_WEEK')}."
            ),
            evidence={
                "metric": metric_label,
                "zone": zone_label,
                "country": str(top_row.get("COUNTRY") or ""),
                "city": str(top_row.get("CITY") or ""),
                "base_week": str(top_row.get("BASE_WEEK") or ""),
                "comparison_week": str(top_row.get("COMPARISON_WEEK") or ""),
                "change_pct": round(change_pct, 3),
            },
            severity=severity,
            recommendation=(
                "Revisa el driver operativo y valida si el cambio corresponde a una incidencia reciente "
                "o a una variacion estructural de la zona."
            ),
        )

    def _build_trend_insight(
        self,
        dataframe: pd.DataFrame,
        resolved_query: ResolvedSemanticQuery,
        analytics_service: AnalyticsService,
    ) -> Optional[Insight]:
        if not resolved_query.resolved_metrics:
            return None

        metric = resolved_query.resolved_metrics[0].resolved_value
        trend_df = analytics_service.trend(
            dataframe=dataframe,
            metric=metric,
            filters=resolved_query.resolved_filters,
            weeks=resolved_query.resolved_time_weeks,
        )
        if len(trend_df) < 3:
            return None

        recent = trend_df.sort_values(by="WEEK_INDEX", ascending=False).tail(3).reset_index(drop=True)
        values = [float(value) for value in recent["VALUE"].tolist()]
        deltas = [curr - prev for prev, curr in zip(values, values[1:])]

        if all(delta > 0 for delta in deltas):
            direction = "mejora"
        elif all(delta < 0 for delta in deltas):
            direction = "deterioro"
        else:
            return None

        baseline = values[0]
        total_change_pct = 0.0 if baseline == 0 else ((values[-1] - baseline) / abs(baseline)) * 100.0
        severity = self._severity_from_threshold(abs(total_change_pct), high=20.0, medium=10.0)
        week_sequence = [str(week) for week in recent["WEEK"].tolist()]

        return Insight(
            category="trend",
            title=f"{metric} muestra {direction} consecutiva",
            description=(
                f"{metric} presento una secuencia consistente de {direction} en las ultimas "
                f"{len(week_sequence)} semanas analizadas ({', '.join(week_sequence)})."
            ),
            evidence={
                "metric": metric,
                "weeks": week_sequence,
                "values": [round(value, 6) for value in values],
                "total_change_pct": round(total_change_pct, 3),
                "direction": direction,
            },
            severity=severity,
            recommendation=(
                "Confirma si la tendencia responde a una iniciativa reciente y comparala con otras metricas "
                "operativas antes de decidir una intervencion."
            ),
        )

    def _build_correlation_insight(
        self,
        dataframe: pd.DataFrame,
        resolved_query: ResolvedSemanticQuery,
        analytics_service: AnalyticsService,
    ) -> Optional[Insight]:
        metrics: Optional[list[str]] = None
        if len(resolved_query.resolved_metrics) > 1:
            metrics = [metric.resolved_value for metric in resolved_query.resolved_metrics]

        correlations_df = analytics_service.correlations(
            dataframe=dataframe,
            metrics=metrics,
            filters=resolved_query.resolved_filters,
            weeks=resolved_query.resolved_time_weeks,
        )
        if correlations_df.empty or "ROW_METRIC" not in correlations_df.columns:
            return None

        best_pair: Optional[tuple[str, str, float]] = None
        seen_pairs: set[tuple[str, str]] = set()

        for _, row in correlations_df.iterrows():
            row_metric = str(row.get("ROW_METRIC") or "").strip()
            if not row_metric:
                continue

            for column in correlations_df.columns:
                if column == "ROW_METRIC":
                    continue
                col_metric = str(column).strip()
                if not col_metric or col_metric == row_metric:
                    continue

                corr_value = pd.to_numeric(pd.Series([row[column]]), errors="coerce").iloc[0]
                if pd.isna(corr_value):
                    continue

                pair_key = tuple(sorted((row_metric, col_metric)))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)

                corr_float = float(corr_value)
                if abs(corr_float) < 0.5:
                    continue

                if best_pair is None or abs(corr_float) > abs(best_pair[2]):
                    best_pair = (pair_key[0], pair_key[1], corr_float)

        if best_pair is None:
            return None

        left_metric, right_metric, corr_value = best_pair
        severity = self._severity_from_threshold(abs(corr_value), high=0.7, medium=0.5)
        relation = "positiva" if corr_value > 0 else "negativa"

        return Insight(
            category="correlation",
            title=f"{left_metric} y {right_metric} muestran correlacion {relation}",
            description=(
                f"En el corte analizado, {left_metric} y {right_metric} presentan una correlacion "
                f"{relation} de {corr_value:.2f}."
            ),
            evidence={
                "left_metric": left_metric,
                "right_metric": right_metric,
                "correlation": round(corr_value, 6),
            },
            severity=severity,
            recommendation=(
                "Usala como senal exploratoria y valida con tendencia y anomalias antes de asumir causalidad."
            ),
        )

    @staticmethod
    def _severity_rank(severity: str) -> int:
        return {"high": 3, "medium": 2, "low": 1}.get(severity, 0)

    @staticmethod
    def _severity_from_threshold(value: float, high: float, medium: float) -> str:
        if value >= high:
            return "high"
        if value >= medium:
            return "medium"
        return "low"

    @staticmethod
    def _insight_magnitude(insight: Insight) -> float:
        evidence = insight.evidence or {}
        for key in ("change_pct", "total_change_pct", "correlation"):
            value = evidence.get(key)
            try:
                return abs(float(value))
            except (TypeError, ValueError):
                continue
        return 0.0
