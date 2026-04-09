"""Deterministic pandas analytics service for the NL -> plan -> execute pipeline."""

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from langsmith import traceable

from app.models.analytics import ExecutionStep, QueryPlan, ResolvedSemanticQuery
from app.services.analytics_service import AnalyticsService
from app.services.data_loader_service import DataLoaderService
from app.services.insights_service import InsightsService
from app.services.query_parser_service import QueryParserService
from app.services.query_planner_service import QueryPlannerService
from app.services.semantic_catalog_service import DOCS_ROOT, SemanticCatalogService
from app.services.semantic_mapper_service import SemanticMapperService

SEMANTIC_LOOKUP_KEYWORDS = (
    "que es",
    "hablame",
    "define",
    "explicame",
    "sobre la metrica",
)
SEMANTIC_INTENT_KEYWORDS = (
    "que significa",
    "definicion",
    "explica",
    "como se calcula",
    "formula",
    "que columna",
    "descripcion",
    "diccionario",
)
ANALYTIC_INTENT_KEYWORDS = (
    "top",
    "bottom",
    "ranking",
    "mayor",
    "mayores",
    "menor",
    "menores",
    "suma",
    "total",
    "promedio",
    "media",
    "max",
    "min",
    "conteo",
    "cuantas",
    "cuanto",
    "por ",
    "filtra",
    "agrupa",
    "compara",
    "compare",
    "muestra",
    "tendencia",
    "evolucion",
    "trend",
    "anomalia",
    "anomal",
    "correlacion",
    "correlation",
    "alto",
    "bajo",
    "crecen",
    "crecimiento",
    "ultimas",
)
WEEK_COLUMN_PATTERN = re.compile(r"^(L\d+W)(?:_[A-Z0-9]+)?$", flags=re.IGNORECASE)


class PandasService:
    """Load normalized tabular datasets and execute deterministic analytics plans."""

    _collection_cache: dict[str, dict[str, Any]] = {}

    def __init__(self, collection_name: Optional[str] = None) -> None:
        self.collection_name = collection_name
        self.query_parser = QueryParserService()
        self.semantic_mapper = SemanticMapperService()
        self.query_planner = QueryPlannerService()
        self.analytics_service = AnalyticsService()
        self.insights_service = InsightsService()

    def _resolve_collection(self, collection_name: Optional[str] = None) -> str:
        value = (collection_name or self.collection_name or "").strip()
        if not value:
            raise ValueError("La coleccion es requerida para usar PandasService.")
        return value

    def _get_catalog_service(self, collection_name: Optional[str] = None) -> SemanticCatalogService:
        return SemanticCatalogService(collection_name=self._resolve_collection(collection_name))

    def invalidate_collection(self, collection_name: Optional[str] = None) -> None:
        collection = self._resolve_collection(collection_name)
        self._collection_cache.pop(collection, None)

    @traceable(name="load_tabular_dataframes")
    def get_dataframes(self, collection_name: Optional[str] = None) -> dict[str, pd.DataFrame]:
        collection = self._resolve_collection(collection_name)
        return self._get_collection_context(collection)["dataframes"]

    def get_dictionaries(self, collection_name: Optional[str] = None) -> dict[str, dict[str, Any]]:
        collection = self._resolve_collection(collection_name)
        return self._get_collection_context(collection)["dictionaries"]

    def get_dataset_metadata(self, collection_name: Optional[str] = None) -> dict[str, dict[str, Any]]:
        collection = self._resolve_collection(collection_name)
        return self._get_collection_context(collection)["datasets"]

    def get_analytics_context(self, collection_name: Optional[str] = None) -> Optional[dict[str, Any]]:
        collection = self._resolve_collection(collection_name)
        return self._get_collection_context(collection).get("analytics_context")

    def get_execution_dataframe(self, collection_name: Optional[str] = None) -> pd.DataFrame:
        collection = self._resolve_collection(collection_name)
        context = self._get_collection_context(collection)
        analytics_context = context.get("analytics_context") or {}
        merged = analytics_context.get("merged_dataframe")
        if isinstance(merged, pd.DataFrame) and not merged.empty:
            return merged.copy()
        return self._build_execution_dataframe(list(context["dataframes"].keys()), context["dataframes"])

    def get_semantic_terms(self, collection_name: Optional[str] = None) -> dict[str, set[str]]:
        analytics_context = self.get_analytics_context(collection_name)
        if analytics_context:
            metric_terms = {
                self._normalize_text(metric.get("label"))
                for metric in analytics_context.get("metric_definitions", [])
            }
            metric_terms.update(
                self._normalize_text(alias)
                for metric in analytics_context.get("metric_definitions", [])
                for alias in metric.get("aliases", [])
            )

            dictionaries = self.get_dictionaries(collection_name)
            column_terms: set[str] = set()
            for dictionary in dictionaries.values():
                for column in dictionary.get("columns") or []:
                    column_terms.add(self._normalize_text(column.get("column_id")))
                    column_terms.update(self._normalize_text(alias) for alias in column.get("aliases") or [])

            return {
                "metric_terms": {item for item in metric_terms if item},
                "column_terms": {item for item in column_terms if item},
            }

        dictionaries = self.get_dictionaries(collection_name)
        metric_terms: set[str] = set()
        column_terms: set[str] = set()

        for dictionary in dictionaries.values():
            for column in dictionary.get("columns") or []:
                column_terms.add(self._normalize_text(column.get("column_id")))
                column_terms.update(self._normalize_text(alias) for alias in column.get("aliases") or [])
            for metric in dictionary.get("metrics") or []:
                metric_terms.add(self._normalize_text(metric.get("metric_id")))
                metric_terms.add(self._normalize_text(metric.get("label")))
                metric_terms.update(self._normalize_text(alias) for alias in metric.get("aliases") or [])

        return {
            "metric_terms": {item for item in metric_terms if item},
            "column_terms": {item for item in column_terms if item},
        }

    def classify_question(self, question: str, collection_name: Optional[str] = None) -> str:
        normalized = self._normalize_text(question)
        if not normalized:
            return "rag"

        try:
            terms = self.get_semantic_terms(collection_name)
        except FileNotFoundError:
            terms = {"metric_terms": set(), "column_terms": set()}

        mentions_metric = self._matches_metric_term(normalized, terms["metric_terms"])
        mentions_column = any(term and term in normalized for term in terms["column_terms"])
        has_known_semantic_vocab = bool(terms["metric_terms"] or terms["column_terms"])
        has_analytic_intent = any(keyword in normalized for keyword in ANALYTIC_INTENT_KEYWORDS)
        has_explicit_week = bool(re.search(r"\bL\d+W\b", question.upper()))
        has_time_window = bool(re.search(r"\bultimas?\s+\d+\s+seman", normalized))
        has_quantified_ranking_shape = bool(
            re.search(r"\b(?:cuales|que)\s+son\s+las?\s+\d+\s+\w+", normalized)
        ) or bool(re.search(r"\b\d+\s+\w+\s+con\s+(?:mayor|mayores|menor|menores)\b", normalized))
        has_semantic_lookup_intent = any(keyword in normalized for keyword in SEMANTIC_LOOKUP_KEYWORDS)
        has_semantic_intent = any(keyword in normalized for keyword in SEMANTIC_INTENT_KEYWORDS)
        mentions_semantic_entity = mentions_metric or mentions_column or "metrica" in normalized or "columna" in normalized

        if has_semantic_lookup_intent and mentions_semantic_entity and not (has_analytic_intent or has_explicit_week):
            return "semantic_lookup"
        if has_semantic_intent and not (has_analytic_intent or has_explicit_week):
            return "rag"

        if has_explicit_week:
            return "pandas"
        if mentions_metric and has_time_window:
            return "pandas"
        if has_analytic_intent and (
            not has_known_semantic_vocab or mentions_metric or mentions_column or has_quantified_ranking_shape
        ):
            return "pandas"
        return "rag"

    @staticmethod
    def _matches_metric_term(normalized_question: str, metric_terms: set[str]) -> bool:
        alias_map = {
            "orders": {"order", "ordenes"},
            "perfect orders": {"perfect order"},
        }

        for term in metric_terms:
            if term and term in normalized_question:
                return True
            for alias in alias_map.get(term, set()):
                if alias in normalized_question:
                    return True
        return False

    def _get_collection_context(self, collection_name: Optional[str] = None) -> dict[str, Any]:
        collection = self._resolve_collection(collection_name)
        if collection in self._collection_cache:
            return self._collection_cache[collection]

        collection_dir = DOCS_ROOT / collection
        if not collection_dir.exists():
            raise FileNotFoundError(f"La coleccion '{collection}' no existe.")

        analytics_context = DataLoaderService(collection_name=collection).load_collection_context()
        if analytics_context is not None:
            self._collection_cache[collection] = analytics_context
            return analytics_context

        catalog_service = self._get_catalog_service(collection)
        catalog = catalog_service.load_collection_catalog()

        dataframes: dict[str, pd.DataFrame] = {}
        dictionaries: dict[str, dict[str, Any]] = {}
        datasets: dict[str, dict[str, Any]] = {}

        for dataset_id, payload in catalog.items():
            dataset = payload.get("dataset") or {}
            dictionary = payload.get("dictionary") or {}
            file_name = str(dataset.get("file_name") or "").strip()
            if not file_name:
                continue

            file_path = collection_dir / file_name
            if not file_path.exists():
                continue

            dataframe = self._load_runtime_dataframe(file_path=file_path, dataset=dataset, dictionary=dictionary)
            if dataframe.empty:
                continue

            dataframes[dataset_id] = dataframe
            dictionaries[dataset_id] = dictionary
            datasets[dataset_id] = dataset

        cache = {
            "dataframes": dataframes,
            "dictionaries": dictionaries,
            "datasets": datasets,
            "analytics_context": None,
        }
        self._collection_cache[collection] = cache
        return cache

    def _load_runtime_dataframe(
        self,
        file_path: Path,
        dataset: dict[str, Any],
        dictionary: dict[str, Any],
    ) -> pd.DataFrame:
        if file_path.suffix.lower() == ".csv":
            dataframe = pd.read_csv(file_path)
        else:
            workbook = pd.read_excel(file_path, sheet_name=None)
            sheet_name = dataset.get("sheet_name")
            if sheet_name not in workbook:
                raise ValueError(
                    f"La hoja '{sheet_name}' no existe en el archivo {file_path.name} para el dataset {dataset.get('dataset_id')}"
                )
            dataframe = workbook[sheet_name]

        cleaned = SemanticCatalogService.normalize_runtime_dataframe(dataframe)
        return self._normalize_for_analytics(cleaned, dictionary)

    def _normalize_for_analytics(self, dataframe: pd.DataFrame, dictionary: dict[str, Any]) -> pd.DataFrame:
        if dataframe.empty:
            return dataframe.copy()

        week_columns = [str(column) for column in dataframe.columns if WEEK_COLUMN_PATTERN.match(str(column))]
        if not week_columns:
            return self._fill_string_columns(dataframe.copy())

        id_columns = [str(column) for column in dataframe.columns if str(column) not in week_columns]
        long_df = dataframe.melt(
            id_vars=id_columns,
            value_vars=week_columns,
            var_name="SOURCE_WEEK_COLUMN",
            value_name="VALUE",
        )
        long_df["WEEK"] = long_df["SOURCE_WEEK_COLUMN"].map(self._extract_week_label)
        long_df["VALUE"] = pd.to_numeric(long_df["VALUE"], errors="coerce")
        long_df = long_df.dropna(subset=["VALUE"]).reset_index(drop=True)

        ordered_weeks = sorted(long_df["WEEK"].dropna().unique().tolist(), key=self._week_sort_key, reverse=True)
        if ordered_weeks:
            long_df["WEEK"] = pd.Categorical(long_df["WEEK"], categories=ordered_weeks, ordered=True)
        return self._fill_string_columns(long_df)

    @staticmethod
    def _fill_string_columns(dataframe: pd.DataFrame) -> pd.DataFrame:
        for column in dataframe.columns:
            series = dataframe[column]
            if pd.api.types.is_categorical_dtype(series):
                continue
            if pd.api.types.is_object_dtype(series) or pd.api.types.is_string_dtype(series):
                dataframe[column] = series.fillna("")
        return dataframe

    @staticmethod
    def _extract_week_label(column_name: Any) -> str:
        match = WEEK_COLUMN_PATTERN.match(str(column_name or ""))
        if not match:
            return str(column_name)
        return match.group(1).upper()

    @staticmethod
    def _week_sort_key(value: Any) -> int:
        match = re.match(r"L(\d+)W", str(value).upper())
        if not match:
            return -1
        return int(match.group(1))

    def _build_execution_dataframe(
        self,
        dataset_ids: list[str],
        dataframes: dict[str, pd.DataFrame],
    ) -> pd.DataFrame:
        frames = []
        for dataset_id in dataset_ids:
            frame = dataframes[dataset_id].copy()
            frame["_dataset_id"] = dataset_id
            frames.append(frame)
        if not frames:
            raise ValueError("No se encontraron datasets para ejecutar el plan.")
        return pd.concat(frames, ignore_index=True)

    def _apply_filter(self, dataframe: pd.DataFrame, step: ExecutionStep) -> pd.DataFrame:
        if not step.column or step.column not in dataframe.columns:
            raise ValueError(f"No se puede aplicar filtro sobre la columna '{step.column}'.")

        if step.operator == "eq":
            return dataframe[dataframe[step.column] == step.value]
        if step.operator == "neq":
            return dataframe[dataframe[step.column] != step.value]
        if step.operator == "gt":
            return dataframe[dataframe[step.column] > step.value]
        if step.operator == "gte":
            return dataframe[dataframe[step.column] >= step.value]
        if step.operator == "lt":
            return dataframe[dataframe[step.column] < step.value]
        if step.operator == "lte":
            return dataframe[dataframe[step.column] <= step.value]
        if step.operator == "in":
            values = step.value if isinstance(step.value, list) else [step.value]
            return dataframe[dataframe[step.column].isin(values)]
        raise ValueError(f"Operador de filtro no soportado: {step.operator}")

    def _apply_aggregate(
        self,
        dataframe: pd.DataFrame,
        group_columns: list[str],
        step: ExecutionStep,
    ) -> pd.DataFrame:
        if not step.column or step.column not in dataframe.columns:
            raise ValueError(f"No se puede agregar la columna '{step.column}'.")
        alias = step.alias or step.column
        function = step.function or "mean"

        if group_columns:
            aggregated = (
                dataframe.groupby(group_columns, dropna=False, observed=False)[step.column]
                .agg(function)
                .reset_index(name=alias)
            )
        else:
            value = getattr(dataframe[step.column], function)()
            aggregated = pd.DataFrame([{alias: value}])
        return aggregated

    def _execute_steps(self, dataframe: pd.DataFrame, steps: list[ExecutionStep]) -> pd.DataFrame:
        working = dataframe.copy()
        group_columns: list[str] = []

        for step in steps:
            if step.step == "filter":
                working = self._apply_filter(working, step)
            elif step.step == "groupby":
                group_columns = [column for column in step.columns if column in working.columns]
            elif step.step == "aggregate":
                working = self._apply_aggregate(working, group_columns, step)
                group_columns = []
            elif step.step == "sort":
                if not step.column or step.column not in working.columns:
                    raise ValueError(f"No se puede ordenar por la columna '{step.column}'.")
                ascending = step.order == "asc"
                working = working.sort_values(by=step.column, ascending=ascending).reset_index(drop=True)
            elif step.step == "limit":
                limit = int(step.value or 0)
                if limit > 0:
                    working = working.head(limit).reset_index(drop=True)
            else:
                raise ValueError(f"Paso no soportado en la ejecucion deterministica: {step.step}")

        return working.reset_index(drop=True)

    def _execute_multi_metric_plan(self, dataframe: pd.DataFrame, plan: QueryPlan) -> pd.DataFrame:
        merged: Optional[pd.DataFrame] = None

        for branch in plan.branches:
            branch_result = self._execute_steps(dataframe, branch.steps)
            if merged is None:
                merged = branch_result
            elif plan.merge_on:
                merged = merged.merge(branch_result, on=plan.merge_on, how="inner")
            else:
                for column in branch_result.columns:
                    if column not in merged.columns:
                        merged[column] = branch_result.iloc[0][column]

        if merged is None:
            return pd.DataFrame()

        for branch in plan.branches:
            if branch.metric_alias not in merged.columns:
                continue
            threshold = branch.value
            if threshold is None:
                threshold = float(merged[branch.metric_alias].median())

            if branch.qualifier == "high":
                merged = merged[merged[branch.metric_alias] >= threshold]
            elif branch.qualifier == "low":
                merged = merged[merged[branch.metric_alias] <= threshold]
            elif branch.qualifier == "gt":
                merged = merged[merged[branch.metric_alias] > threshold]
            elif branch.qualifier == "gte":
                merged = merged[merged[branch.metric_alias] >= threshold]
            elif branch.qualifier == "lt":
                merged = merged[merged[branch.metric_alias] < threshold]
            elif branch.qualifier == "lte":
                merged = merged[merged[branch.metric_alias] <= threshold]
            elif branch.qualifier == "eq":
                merged = merged[merged[branch.metric_alias] == threshold]

        if plan.branches:
            merged = merged.sort_values(by=plan.branches[0].metric_alias, ascending=False).reset_index(drop=True)

        return merged

    def _execute_plan(
        self,
        query_plan: QueryPlan,
        resolved_query: ResolvedSemanticQuery,
        dataframes: dict[str, pd.DataFrame],
        analytics_context: Optional[dict[str, Any]] = None,
    ) -> pd.DataFrame:
        execution_df = self._build_execution_dataframe(query_plan.dataset_ids, dataframes)
        if query_plan.operation and analytics_context is not None:
            return self.analytics_service.execute(execution_df, query_plan, resolved_query)
        if query_plan.intent == "multi_metric":
            return self._execute_multi_metric_plan(execution_df, query_plan)
        return self._execute_steps(execution_df, query_plan.steps)

    @staticmethod
    def _normalize_text(value: Any) -> str:
        lowered = str(value or "").lower()
        lowered = "".join(
            character
            for character in unicodedata.normalize("NFKD", lowered)
            if not unicodedata.combining(character)
        )
        normalized = re.sub(r"\s+", " ", lowered)
        return normalized.strip()

    def _serialize_result(self, result: Any) -> str:
        if isinstance(result, pd.DataFrame):
            return result.head(20).to_csv(index=False).strip()
        if isinstance(result, pd.Series):
            return result.to_string()
        if isinstance(result, (dict, list, tuple)):
            return json.dumps(result, ensure_ascii=False, default=str)
        return str(result)

    def _build_answer(
        self,
        result_df: pd.DataFrame,
        structured_query: Any,
        resolved_query: ResolvedSemanticQuery,
    ) -> str:
        if result_df.empty:
            return "La consulta se ejecuto correctamente, pero no encontro resultados para los filtros solicitados."

        preview = self._serialize_result(result_df)
        if structured_query.intent == "anomalies":
            return f"Anomalias detectadas:\n{preview}"
        if structured_query.intent == "correlation":
            return f"Correlaciones calculadas:\n{preview}"
        if structured_query.intent == "trend":
            return f"Tendencia calculada para {resolved_query.resolved_metrics[0].resolved_value}:\n{preview}"
        if structured_query.intent == "comparison":
            return f"Comparacion calculada para {resolved_query.resolved_metrics[0].resolved_value}:\n{preview}"
        if structured_query.intent == "multi_metric":
            metrics = ", ".join(condition.metric.resolved_value for condition in resolved_query.metric_conditions)
            return f"Analisis multivariable calculado para {metrics}:\n{preview}"
        if structured_query.intent == "inference":
            return f"Inferencia guiada de crecimiento para {resolved_query.resolved_metrics[0].resolved_value}:\n{preview}"
        return f"Resultado analitico calculado para {resolved_query.resolved_metrics[0].resolved_value}:\n{preview}"

    @traceable(name="run_pandas_query")
    def run_query(self, question: str, collection_name: Optional[str] = None) -> dict[str, Any]:
        collection = self._resolve_collection(collection_name)
        context = self._get_collection_context(collection)
        dataframes = context["dataframes"]
        dictionaries = context["dictionaries"]
        datasets = context["datasets"]
        analytics_context = context.get("analytics_context")

        if not dataframes:
            return {
                "answer": "No hay datos tabulares disponibles en esta coleccion para responder la pregunta.",
                "data_used": [],
                "dataset_ids": [],
                "used_columns": [],
                "used_metrics": [],
                "files_consulted": [],
                "result_preview": None,
                "parsed_query": None,
                "query_plan": None,
                "insights": [],
            }

        structured_query = self.query_parser.parse(question)
        resolved_query = self.semantic_mapper.resolve(structured_query, dataframes, dictionaries, datasets)
        query_plan = self.query_planner.build_plan(
            structured_query,
            resolved_query,
            analytics_mode=analytics_context is not None,
        )
        result_df = self._execute_plan(query_plan, resolved_query, dataframes, analytics_context=analytics_context)
        result_preview = self._serialize_result(result_df)
        execution_df = self._build_execution_dataframe(query_plan.dataset_ids, dataframes)
        insights = (
            [insight.model_dump() for insight in self.insights_service.generate_insights(execution_df, resolved_query, self.analytics_service)]
            if analytics_context is not None
            else []
        )

        files_consulted = []
        dataset_ids_for_files = resolved_query.dataset_ids
        if analytics_context and analytics_context.get("semantic_dataset_ids"):
            dataset_ids_for_files = analytics_context["semantic_dataset_ids"]

        for dataset_id in dataset_ids_for_files:
            file_name = datasets.get(dataset_id, {}).get("file_name")
            if file_name and file_name not in files_consulted:
                files_consulted.append(file_name)
        if analytics_context and analytics_context.get("file_name") and analytics_context["file_name"] not in files_consulted:
            files_consulted.append(analytics_context["file_name"])

        used_columns = list(
            dict.fromkeys(
                [
                    resolved_query.metric_column,
                    resolved_query.value_column,
                    *(resolved_query.analysis_dimensions or []),
                    *(filter_item.column for filter_item in resolved_query.resolved_filters),
                    *(
                        [resolved_query.week_column]
                        if resolved_query.week_column
                        and resolved_query.resolved_time_weeks
                        and structured_query.time_range.mode != "all"
                        else []
                    ),
                ]
            )
        )
        used_metrics = [metric.resolved_value for metric in resolved_query.resolved_metrics]
        for condition in resolved_query.metric_conditions:
            if condition.metric.resolved_value not in used_metrics:
                used_metrics.append(condition.metric.resolved_value)

        return {
            "answer": self._build_answer(result_df, structured_query, resolved_query),
            "data_used": resolved_query.dataset_ids,
            "dataset_ids": resolved_query.dataset_ids,
            "semantic_dataset_ids": analytics_context.get("semantic_dataset_ids", []) if analytics_context else [],
            "used_columns": [column for column in used_columns if column],
            "used_metrics": used_metrics,
            "files_consulted": files_consulted,
            "result_preview": result_preview,
            "parsed_query": structured_query.model_dump(),
            "query_plan": query_plan.model_dump(),
            "insights": insights,
        }
