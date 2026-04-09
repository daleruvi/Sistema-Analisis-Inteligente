"""Deterministic executive report generation from analytical insights."""

from __future__ import annotations

from typing import Any

from app.models.analytics import Insight
from app.models.report import ExecutiveReport


class ReportService:
    """Build executive-ready reports without delegating logic to an LLM."""

    def generate_executive_report(self, insights: list[Insight], context: dict[str, Any]) -> ExecutiveReport:
        grouped = self._group_insights(insights)
        ranked = self._rank_insights(insights)
        summary = [self._summary_line(insight) for insight in ranked[:5]]
        recommendations = self._build_recommendations(ranked)
        metadata = {
            **context,
            "total_insights": len(insights),
            "categories": {category: len(items) for category, items in grouped.items()},
        }
        return ExecutiveReport(
            summary=summary[:5],
            insights_by_category=grouped,
            recommendations=recommendations,
            metadata=metadata,
        )

    def render_markdown(self, report: ExecutiveReport) -> str:
        lines = ["# Executive Report", ""]

        lines.append("## Summary")
        if report.summary:
            for item in report.summary:
                lines.append(f"- {item}")
        else:
            lines.append("- No se detectaron insights relevantes en el alcance analizado.")
        lines.append("")

        lines.append("## Insights By Category")
        if report.insights_by_category:
            for category, insights in report.insights_by_category.items():
                lines.append(f"### {category.title()}")
                for insight in insights:
                    lines.append(f"- [{insight.severity}] {insight.title}: {insight.description}")
                lines.append("")
        else:
            lines.append("- Sin insights agrupados.")
            lines.append("")

        lines.append("## Recommendations")
        if report.recommendations:
            for recommendation in report.recommendations:
                lines.append(f"- {recommendation}")
        else:
            lines.append("- No hay recomendaciones adicionales.")
        lines.append("")

        lines.append("## Metadata")
        for key, value in report.metadata.items():
            lines.append(f"- {key}: {value}")

        return "\n".join(lines).strip()

    def _group_insights(self, insights: list[Insight]) -> dict[str, list[Insight]]:
        grouped: dict[str, list[Insight]] = {}
        for insight in self._rank_insights(insights):
            grouped.setdefault(insight.category, []).append(insight)
        return grouped

    def _rank_insights(self, insights: list[Insight]) -> list[Insight]:
        return sorted(
            insights,
            key=lambda insight: (
                -self._severity_rank(insight.severity),
                -self._magnitude(insight),
                insight.title,
            ),
        )

    def _build_recommendations(self, insights: list[Insight]) -> list[str]:
        recommendations: list[str] = []
        seen: set[str] = set()
        for insight in insights:
            recommendation = self._recommendation_for_insight(insight)
            if recommendation and recommendation not in seen:
                seen.add(recommendation)
                recommendations.append(recommendation)
        return recommendations[:5]

    @staticmethod
    def _summary_line(insight: Insight) -> str:
        return f"{insight.title}. {insight.description}"

    @staticmethod
    def _recommendation_for_insight(insight: Insight) -> str:
        if insight.category == "anomaly":
            return "Investigar la operacion de las zonas con cambios abruptos y validar incidentes recientes."
        if insight.category == "trend":
            direction = str((insight.evidence or {}).get("direction") or "")
            if direction == "deterioro":
                return "Monitorear la tendencia negativa e intervenir con acciones operativas en las zonas afectadas."
            if direction == "mejora":
                return "Sostener la mejora observada y validar si hay practicas replicables en otras zonas."
            return "Monitorear la tendencia reciente y contrastarla con otras metricas operativas."
        if insight.category == "benchmark":
            return "Replicar las practicas de las zonas top performer y cerrar la brecha detectada."
        if insight.category == "correlation":
            return "Validar la relacion entre metricas con analisis adicional antes de asumir causalidad."
        return insight.recommendation

    @staticmethod
    def _severity_rank(severity: str) -> int:
        return {"high": 3, "medium": 2, "low": 1}.get(severity, 0)

    @staticmethod
    def _magnitude(insight: Insight) -> float:
        evidence = insight.evidence or {}
        for key in ("change_pct", "total_change_pct", "correlation"):
            value = evidence.get(key)
            try:
                return abs(float(value))
            except (TypeError, ValueError):
                continue
        return 0.0
