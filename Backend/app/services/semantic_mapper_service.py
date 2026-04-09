"""Resolve business terms from a structured query into real dataset schema objects."""

import re
import unicodedata
from typing import Any, Optional

import pandas as pd

from app.models.analytics import (
    ResolvedFilter,
    ResolvedMetric,
    ResolvedMetricCondition,
    ResolvedSemanticQuery,
    StructuredAnalyticQuery,
)

BUSINESS_DIMENSION_ALIASES = {
    "country": {"country", "countries", "pais", "país", "paises", "países"},
    "city": {"city", "cities", "ciudad", "ciudades"},
    "zone": {"zone", "zones", "zona", "zonas"},
    "zone_type": {"zone type", "zone_type", "tipo de zona", "segmento", "segment"},
    "zone_prioritization": {"zone prioritization", "prioritization", "prioridad", "prioritizacion"},
    "metric": {"metric", "metrics", "metrica", "metricas", "indicador", "indicadores"},
    "week": {"week", "weeks", "semana", "semanas"},
    "value": {"value", "valor", "resultado"},
}
COUNTRY_CODE_ALIASES = {
    "mx": {"mx", "mexico", "méxico"},
    "uy": {"uy", "uruguay"},
    "pe": {"pe", "peru", "perú"},
    "br": {"br", "brazil", "brasil"},
    "co": {"co", "colombia"},
    "ar": {"ar", "argentina"},
    "cl": {"cl", "chile"},
    "ec": {"ec", "ecuador"},
    "cr": {"cr", "costa rica"},
}


def _normalize_text(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    lowered = normalized.lower().strip()
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _metric_term_variants(metric_term: str) -> list[str]:
    normalized = _normalize_text(metric_term)
    variants = [normalized]

    alias_map = {
        "order": "orders",
        "orders": "order",
        "perfect order": "perfect orders",
        "perfect orders": "perfect order",
        "ordenes": "orders",
    }
    alias = alias_map.get(normalized)
    if alias and alias not in variants:
        variants.append(alias)

    if normalized.endswith(" order"):
        plural = f"{normalized}s"
        if plural not in variants:
            variants.append(plural)
    if normalized.endswith(" orders"):
        singular = normalized[:-1]
        if singular not in variants:
            variants.append(singular)

    return variants


class SemanticMapperService:
    """Map structured query terms to deterministic dataset schema entities."""

    def resolve(
        self,
        structured_query: StructuredAnalyticQuery,
        dataframes: dict[str, pd.DataFrame],
        dictionaries: dict[str, dict[str, Any]],
        datasets: dict[str, dict[str, Any]],
    ) -> ResolvedSemanticQuery:
        if not dataframes:
            raise ValueError("No hay datasets tabulares confirmados para esta coleccion.")

        dataset_indexes = {
            dataset_id: self._build_dataset_index(
                dataset_id=dataset_id,
                dataframe=dataframe,
                dictionary=dictionaries.get(dataset_id) or {},
                dataset=datasets.get(dataset_id) or {},
            )
            for dataset_id, dataframe in dataframes.items()
        }

        metric_matches = self._resolve_metrics(structured_query, dataset_indexes)
        comparison_values = list(structured_query.comparison_values)
        comparison_column = self._resolve_comparison_column(comparison_values, dataset_indexes) if comparison_values else None

        explicit_dimension_columns = self._resolve_dimensions(structured_query.dimensions, dataset_indexes)
        resolved_filters = self._resolve_filters(
            filters=structured_query.filters,
            dataset_indexes=dataset_indexes,
            comparison_column=comparison_column,
            comparison_values=comparison_values,
        )
        resolved_time_weeks = self._resolve_time_weeks(structured_query, dataset_indexes)

        candidate_dataset_ids = self._select_candidate_datasets(
            metric_matches=metric_matches,
            dimension_columns=explicit_dimension_columns,
            filters=resolved_filters,
            comparison_column=comparison_column,
            dataset_indexes=dataset_indexes,
        )
        if not candidate_dataset_ids:
            raise ValueError("No se encontro un dataset confirmado que satisfaga la consulta analitica.")

        metric_column = self._ensure_shared_column(candidate_dataset_ids, dataset_indexes, "metric_column")
        value_column = self._ensure_shared_column(candidate_dataset_ids, dataset_indexes, "value_column")
        week_column = self._ensure_shared_column(candidate_dataset_ids, dataset_indexes, "week_column", optional=True)

        metric_conditions: list[ResolvedMetricCondition] = []
        for condition in structured_query.metric_conditions:
            resolved_metric = self._resolve_single_metric(condition.metric, dataset_indexes, candidate_dataset_ids)
            metric_conditions.append(
                ResolvedMetricCondition(metric=resolved_metric, qualifier=condition.qualifier, value=condition.value)
            )

        analysis_dimensions = explicit_dimension_columns.copy()
        if comparison_column and comparison_column not in analysis_dimensions:
            analysis_dimensions.append(comparison_column)
        if structured_query.intent == "trend" and week_column and week_column not in analysis_dimensions:
            analysis_dimensions.append(week_column)

        return ResolvedSemanticQuery(
            dataset_ids=candidate_dataset_ids,
            metric_column=metric_column,
            value_column=value_column,
            week_column=week_column,
            dimension_columns=explicit_dimension_columns,
            resolved_metrics=metric_matches,
            resolved_filters=resolved_filters,
            resolved_time_weeks=resolved_time_weeks,
            resolved_aggregation=structured_query.aggregation,
            resolved_order=structured_query.order,
            resolved_limit=structured_query.limit,
            comparison_column=comparison_column,
            comparison_values=comparison_values,
            metric_conditions=metric_conditions,
            analysis_dimensions=analysis_dimensions,
        )

    def _build_dataset_index(
        self,
        dataset_id: str,
        dataframe: pd.DataFrame,
        dictionary: dict[str, Any],
        dataset: dict[str, Any],
    ) -> dict[str, Any]:
        column_alias_map: dict[str, str] = {}
        dimension_columns: set[str] = set()

        for column in dictionary.get("columns") or []:
            column_id = str(column.get("column_id") or "").strip()
            if not column_id:
                continue
            aliases = {column_id}
            aliases.update(str(alias).strip() for alias in column.get("aliases") or [] if str(alias).strip())
            aliases.update(_normalize_text(column.get("description")) .split())
            aliases.update(BUSINESS_DIMENSION_ALIASES.get(_normalize_text(column_id), set()))
            for alias in aliases:
                normalized_alias = _normalize_text(alias)
                if normalized_alias:
                    column_alias_map[normalized_alias] = column_id
            if str(column.get("role") or "") == "dimension" and column_id in dataframe.columns:
                dimension_columns.add(column_id)

        metric_column = self._find_special_column(dataframe.columns, {"metric", "metrics", "metrica", "metricas"})
        week_column = "WEEK" if "WEEK" in dataframe.columns else self._find_special_column(dataframe.columns, {"week", "weeks", "semana", "semanas"})
        value_column = "VALUE" if "VALUE" in dataframe.columns else self._find_special_column(dataframe.columns, {"value", "values", "valor"})
        if not value_column:
            numeric_columns = [column for column in dataframe.columns if pd.api.types.is_numeric_dtype(dataframe[column])]
            value_column = numeric_columns[0] if numeric_columns else None

        metric_values = self._distinct_values(dataframe, metric_column)
        dimension_values = {
            column: self._distinct_values(dataframe, column)
            for column in dimension_columns
        }
        week_values = self._distinct_values(dataframe, week_column)

        return {
            "dataset_id": dataset_id,
            "dataset": dataset,
            "dataframe": dataframe,
            "column_alias_map": column_alias_map,
            "dimension_columns": dimension_columns,
            "metric_column": metric_column,
            "metric_values": metric_values,
            "week_column": week_column,
            "week_values": week_values,
            "value_column": value_column,
            "dimension_values": dimension_values,
        }

    @staticmethod
    def _find_special_column(columns: Any, candidates: set[str]) -> Optional[str]:
        for column in columns:
            if _normalize_text(column) in candidates:
                return str(column)
        return None

    @staticmethod
    def _distinct_values(dataframe: pd.DataFrame, column: Optional[str]) -> dict[str, Any]:
        if not column or column not in dataframe.columns:
            return {}
        distinct_map: dict[str, Any] = {}
        for value in dataframe[column].dropna().tolist():
            normalized = _normalize_text(value)
            if normalized and normalized not in distinct_map:
                distinct_map[normalized] = value
        return distinct_map

    def _resolve_metrics(
        self,
        structured_query: StructuredAnalyticQuery,
        dataset_indexes: dict[str, dict[str, Any]],
    ) -> list[ResolvedMetric]:
        resolved = []
        for metric_term in structured_query.metrics:
            resolved.append(self._resolve_single_metric(metric_term, dataset_indexes, None))
        return resolved

    def _resolve_single_metric(
        self,
        metric_term: str,
        dataset_indexes: dict[str, dict[str, Any]],
        candidate_dataset_ids: Optional[list[str]],
    ) -> ResolvedMetric:
        dataset_ids = candidate_dataset_ids or list(dataset_indexes.keys())
        normalized_terms = _metric_term_variants(metric_term)
        matches: list[str] = []
        for dataset_id in dataset_ids:
            metric_values = dataset_indexes[dataset_id]["metric_values"]
            for normalized_term in normalized_terms:
                if normalized_term in metric_values:
                    matches.append(str(metric_values[normalized_term]))

        unique_matches = sorted(set(matches))
        if len(unique_matches) == 1:
            return ResolvedMetric(requested_term=metric_term, resolved_value=unique_matches[0])
        if len(unique_matches) > 1:
            raise ValueError(f"La metrica '{metric_term}' es ambigua entre multiples valores: {', '.join(unique_matches)}")
        raise ValueError(f"La metrica '{metric_term}' no existe como valor del campo METRIC en los datasets confirmados.")

    def _resolve_dimensions(
        self,
        dimensions: list[str],
        dataset_indexes: dict[str, dict[str, Any]],
    ) -> list[str]:
        resolved_columns: list[str] = []
        for dimension in dimensions:
            normalized_dimension = _normalize_text(dimension)
            stripped = normalized_dimension.rstrip("s")
            matches: set[str] = set()
            for dataset_index in dataset_indexes.values():
                alias_map = dataset_index["column_alias_map"]
                for candidate in {normalized_dimension, stripped}:
                    if candidate in alias_map:
                        matches.add(alias_map[candidate])
            if len(matches) == 1:
                resolved_column = matches.pop()
                if resolved_column not in resolved_columns:
                    resolved_columns.append(resolved_column)
                continue
            raise ValueError(f"No se pudo resolver la dimension '{dimension}' usando el diccionario del dataset.")
        return resolved_columns

    def _resolve_filters(
        self,
        filters: list[Any],
        dataset_indexes: dict[str, dict[str, Any]],
        comparison_column: Optional[str],
        comparison_values: list[str],
    ) -> list[ResolvedFilter]:
        resolved_filters: list[ResolvedFilter] = []
        for filter_item in filters:
            if filter_item.field:
                column = self._resolve_dimensions([filter_item.field], dataset_indexes)[0]
                value = self._resolve_filter_value(column, filter_item.value, dataset_indexes)
                resolved_filters.append(
                    ResolvedFilter(column=column, operator=filter_item.operator, value=value)
                )
                continue

            inferred_column = self._infer_filter_column(filter_item.value, dataset_indexes)
            if not inferred_column:
                raise ValueError(f"No se pudo inferir la columna del filtro '{filter_item.value}'.")
            value = self._resolve_filter_value(inferred_column, filter_item.value, dataset_indexes)
            resolved_filters.append(
                ResolvedFilter(column=inferred_column, operator=filter_item.operator, value=value)
            )

        if comparison_column and comparison_values:
            resolved_values = [
                self._resolve_filter_value(comparison_column, value, dataset_indexes) for value in comparison_values
            ]
            resolved_filters.append(
                ResolvedFilter(column=comparison_column, operator="in", value=resolved_values)
            )
        return resolved_filters

    def _resolve_comparison_column(
        self,
        comparison_values: list[str],
        dataset_indexes: dict[str, dict[str, Any]],
    ) -> Optional[str]:
        if not comparison_values:
            return None

        matching_columns: set[str] = set()
        for dataset_index in dataset_indexes.values():
            for column, distinct_values in dataset_index["dimension_values"].items():
                if all(self._match_dimension_value(value, distinct_values) is not None for value in comparison_values):
                    matching_columns.add(column)

        if len(matching_columns) == 1:
            return matching_columns.pop()
        if len(matching_columns) > 1:
            raise ValueError(
                f"Los valores de comparacion son ambiguos y coinciden con multiples dimensiones: {', '.join(sorted(matching_columns))}"
            )
        raise ValueError("No se encontro una dimension del dataset que contenga todos los valores de comparacion.")

    def _resolve_filter_value(
        self,
        column: str,
        raw_value: Any,
        dataset_indexes: dict[str, dict[str, Any]],
    ) -> Any:
        for dataset_index in dataset_indexes.values():
            distinct_values = dataset_index["dimension_values"].get(column) or dataset_index["metric_values"]
            matched = self._match_dimension_value(raw_value, distinct_values)
            if matched is not None:
                return matched
        return raw_value

    def _infer_filter_column(self, raw_value: Any, dataset_indexes: dict[str, dict[str, Any]]) -> Optional[str]:
        matching_columns: set[str] = set()
        for dataset_index in dataset_indexes.values():
            for column, distinct_values in dataset_index["dimension_values"].items():
                if self._match_dimension_value(raw_value, distinct_values) is not None:
                    matching_columns.add(column)
        if len(matching_columns) == 1:
            return matching_columns.pop()
        return None

    def _match_dimension_value(self, raw_value: Any, distinct_values: dict[str, Any]) -> Any:
        normalized_value = _normalize_text(raw_value)
        if normalized_value in distinct_values:
            return distinct_values[normalized_value]

        for canonical_code, aliases in COUNTRY_CODE_ALIASES.items():
            if normalized_value in aliases:
                for alias in aliases:
                    if alias in distinct_values:
                        return distinct_values[alias]
                if canonical_code in distinct_values:
                    return distinct_values[canonical_code]
        return None

    def _resolve_time_weeks(
        self,
        structured_query: StructuredAnalyticQuery,
        dataset_indexes: dict[str, dict[str, Any]],
    ) -> list[str]:
        requested_weeks = [week.upper() for week in structured_query.time_range.weeks]
        available_weeks = set()
        for dataset_index in dataset_indexes.values():
            available_weeks.update(str(value).upper() for value in dataset_index["week_values"].values())

        if structured_query.time_range.mode == "all":
            return sorted(available_weeks, key=self._week_sort_key)

        missing_weeks = [week for week in requested_weeks if week not in available_weeks]
        if missing_weeks:
            raise ValueError(f"Las semanas {', '.join(missing_weeks)} no existen en los datasets confirmados.")
        return sorted(requested_weeks, key=self._week_sort_key)

    def _select_candidate_datasets(
        self,
        metric_matches: list[ResolvedMetric],
        dimension_columns: list[str],
        filters: list[ResolvedFilter],
        comparison_column: Optional[str],
        dataset_indexes: dict[str, dict[str, Any]],
    ) -> list[str]:
        candidate_ids: list[str] = []
        for dataset_id, dataset_index in dataset_indexes.items():
            metric_column = dataset_index["metric_column"]
            value_column = dataset_index["value_column"]
            if not metric_column or not value_column:
                continue

            available_metric_values = set(dataset_index["metric_values"].values())
            if metric_matches and any(metric.resolved_value not in available_metric_values for metric in metric_matches):
                continue
            if any(column not in dataset_index["dataframe"].columns for column in dimension_columns):
                continue
            if comparison_column and comparison_column not in dataset_index["dataframe"].columns:
                continue
            if any(filter_item.column not in dataset_index["dataframe"].columns for filter_item in filters):
                continue
            candidate_ids.append(dataset_id)

        return candidate_ids

    @staticmethod
    def _ensure_shared_column(
        dataset_ids: list[str],
        dataset_indexes: dict[str, dict[str, Any]],
        field_name: str,
        optional: bool = False,
    ) -> Optional[str]:
        values = {dataset_indexes[dataset_id].get(field_name) for dataset_id in dataset_ids if dataset_indexes[dataset_id].get(field_name)}
        if not values and optional:
            return None
        if len(values) != 1:
            raise ValueError(f"No fue posible resolver un valor comun para '{field_name}' entre los datasets seleccionados.")
        return values.pop()

    @staticmethod
    def _week_sort_key(value: str) -> int:
        match = re.match(r"L(\d+)W", str(value).upper())
        if not match:
            return 9999
        return int(match.group(1))
