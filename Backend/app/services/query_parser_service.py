"""Parse natural language questions into structured analytics JSON."""

import json
import os
import re
import unicodedata
from typing import Optional

from langchain_google_genai import ChatGoogleGenerativeAI

from app.models.analytics import MetricCondition, QueryFilter, QueryTimeRange, StructuredAnalyticQuery


def _strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    return "".join(char for char in normalized if not unicodedata.combining(char))


def _normalize_metric_alias(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", value or "").strip(" ,.?")
    normalized = _strip_accents(cleaned).lower()

    alias_map = {
        "order": "Orders",
        "orders": "Orders",
        "ordenes": "Orders",
        "perfect order": "Perfect Orders",
        "perfect orders": "Perfect Orders",
    }
    if normalized in alias_map:
        return alias_map[normalized]
    if normalized.endswith(" order"):
        return f"{cleaned[:-5].strip()} Orders".strip()
    return cleaned


class QueryParserService:
    """Convert NL questions into validated structured JSON."""

    def __init__(self, model_name: str = "gemini-2.5-flash") -> None:
        self.model_name = model_name
        self._llm = None

    def _get_llm(self):
        if self._llm is not None:
            return self._llm

        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            return None

        try:
            self._llm = ChatGoogleGenerativeAI(
                model=self.model_name,
                temperature=0.0,
                max_output_tokens=1024,
                api_key=api_key,
            )
        except Exception:
            self._llm = None

        return self._llm

    def parse(self, question: str) -> StructuredAnalyticQuery:
        """Return a validated structured query from NL input."""
        question = (question or "").strip()
        if not question:
            raise ValueError("La pregunta no puede estar vacia.")

        llm = self._get_llm()
        if llm is not None:
            try:
                return self._parse_with_llm(question, llm)
            except Exception:
                pass

        return self._parse_heuristically(question)

    def _parse_with_llm(self, question: str, llm) -> StructuredAnalyticQuery:
        schema = {
            "intent": "ranking|aggregation|trend|comparison|multi_metric|anomalies|correlation|inference",
            "metrics": ["business metric names mentioned by the user"],
            "dimensions": ["business grouping terms exactly as requested by the user"],
            "filters": [{"field": "optional business field term or null", "operator": "eq", "value": "raw filter value"}],
            "time_range": {"mode": "point|range|all", "weeks": ["L8W", "L1W"]},
            "aggregation": "sum|mean|max|min|count",
            "order": "asc|desc|null",
            "limit": 5,
            "comparison_values": ["segment A", "segment B"],
            "metric_conditions": [{"metric": "Lead Penetration", "qualifier": "high|low|eq|gt|gte|lt|lte", "value": None}],
        }
        prompt = f"""
Convierte la pregunta analitica a JSON estricto.
Responde SOLO JSON valido, sin markdown, sin explicaciones.

Esquema requerido:
{json.dumps(schema, ensure_ascii=False)}

Reglas:
- No inventes columnas fisicas.
- metrics y dimensions deben conservar los terminos de negocio del usuario.
- Usa filters solo cuando el usuario exprese restricciones.
- Para semanas usa formato L0W..L8W.
- "ultimas 8 semanas" debe representarse como mode=range y weeks=["L8W","L7W","L6W","L5W","L4W","L3W","L2W","L1W","L0W"].
- "top N" implica intent=ranking, order=desc, limit=N.
- "bottom N" implica intent=ranking, order=asc, limit=N.
- "compara X entre A y B" implica intent=comparison y comparison_values=["A","B"].
- "alto" y "bajo" en una misma pregunta implican intent=multi_metric y metric_conditions.
- "anomalia", "anomalía" o "outlier" implican intent=anomalies.
- "correlacion" o "correlación" implican intent=correlation.

- Preguntas sobre zonas que mas crecen en ordenes y que podria explicar el crecimiento implican intent=inference con metrics=["Orders"] y dimensions=["zonas"].

Pregunta:
{question}
""".strip()
        response = llm.invoke(prompt)
        raw_text = getattr(response, "content", None) or str(response)
        cleaned = raw_text.strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        return StructuredAnalyticQuery.model_validate_json(cleaned)

    def _parse_heuristically(self, question: str) -> StructuredAnalyticQuery:
        normalized = _strip_accents(question).lower().strip()
        intent = self._detect_intent(normalized)
        time_range = self._extract_time_range(question, normalized)
        aggregation = self._detect_aggregation(normalized, intent)
        order = self._detect_order(normalized)
        limit = self._extract_limit(normalized)

        if intent == "ranking":
            metric = self._extract_metric_from_ranking(question)
            dimension = self._extract_ranking_dimension(question)
            return StructuredAnalyticQuery(
                intent="ranking",
                metrics=[metric] if metric else [],
                dimensions=[dimension] if dimension else [],
                filters=self._extract_generic_filters(question, normalized),
                time_range=time_range,
                aggregation=aggregation,
                order=order or "desc",
                limit=limit or 5,
            )

        if intent == "anomalies":
            metric = self._extract_metric_after_connector(question, ["anomalias de", "anomalías de", "anomaly of", "anomalies of"])
            return StructuredAnalyticQuery(
                intent="anomalies",
                metrics=[metric] if metric else [],
                dimensions=[],
                filters=self._extract_generic_filters(question, normalized),
                time_range=time_range,
                aggregation=aggregation,
                order="desc",
            )

        if intent == "correlation":
            metrics = self._extract_metrics_from_correlation(question)
            return StructuredAnalyticQuery(
                intent="correlation",
                metrics=metrics,
                dimensions=[],
                filters=self._extract_generic_filters(question, normalized, drop_comparison_values=metrics),
                time_range=time_range,
                aggregation=aggregation,
            )

        if intent == "trend":
            metric = self._extract_phrase_after_keyword(
                question,
                [
                    "tendencia de",
                    "evolucion de",
                    "evolución de",
                    "muestra la evolucion de",
                    "muestra la evolución de",
                    "trend of",
                ],
            )
            filters = self._extract_generic_filters(question, normalized)
            return StructuredAnalyticQuery(
                intent="trend",
                metrics=[metric] if metric else [],
                dimensions=[],
                filters=filters,
                time_range=time_range,
                aggregation="mean",
                order="asc",
            )

        if intent == "comparison":
            metric = self._extract_phrase_after_keyword(question, ["compara", "compare"])
            comparison_values = self._extract_comparison_values(question)
            filters = self._extract_generic_filters(question, normalized, drop_comparison_values=comparison_values)
            return StructuredAnalyticQuery(
                intent="comparison",
                metrics=[metric] if metric else [],
                dimensions=[],
                filters=filters,
                time_range=time_range,
                aggregation=aggregation,
                comparison_values=comparison_values,
            )

        if intent == "multi_metric":
            dimensions = self._extract_multi_metric_dimension(question)
            metric_conditions = self._extract_metric_conditions(question)
            return StructuredAnalyticQuery(
                intent="multi_metric",
                metrics=[condition.metric for condition in metric_conditions],
                dimensions=[dimensions] if dimensions else [],
                filters=self._extract_generic_filters(question, normalized),
                time_range=time_range,
                aggregation=aggregation,
                order="desc",
                metric_conditions=metric_conditions,
            )

        if intent == "inference":
            sanitized_question = self._prepare_inference_question_for_filters(question)
            sanitized_normalized = _strip_accents(sanitized_question).lower().strip()
            return StructuredAnalyticQuery(
                intent="inference",
                metrics=["Orders"],
                dimensions=["zonas"],
                filters=self._extract_generic_filters(sanitized_question, sanitized_normalized),
                time_range=time_range,
                aggregation="mean",
                order="desc",
                limit=limit or 5,
            )

        metric = self._extract_aggregation_metric(question, normalized)
        dimensions = self._extract_aggregation_dimensions(question)
        return StructuredAnalyticQuery(
            intent="aggregation",
            metrics=[metric] if metric else [],
            dimensions=dimensions,
            filters=self._extract_generic_filters(question, normalized),
            time_range=time_range,
            aggregation=aggregation,
            order=order,
            limit=limit,
        )

    @staticmethod
    def _detect_intent(normalized: str) -> str:
        if "anomalia" in normalized or "anomalias" in normalized or "anomaly" in normalized or "outlier" in normalized:
            return "anomalies"
        if "correlacion" in normalized or "correlaciones" in normalized or "correlation" in normalized:
            return "correlation"
        if QueryParserService._looks_like_inference_query(normalized):
            return "inference"
        if QueryParserService._looks_like_ranking_query(normalized):
            return "ranking"
        if "tendencia" in normalized or "trend" in normalized or "evolucion" in normalized:
            return "trend"
        if "compara" in normalized or "compare" in normalized or " versus " in normalized or " vs " in normalized:
            return "comparison"
        if (" alto " in f" {normalized} " or " baja " in f" {normalized} " or " bajo " in f" {normalized} ") and (
            " pero " in f" {normalized} " or " y " in f" {normalized} "
        ):
            return "multi_metric"
        return "aggregation"

    @staticmethod
    def _detect_aggregation(normalized: str, intent: str) -> str:
        if "promedio" in normalized or "average" in normalized or "mean" in normalized:
            return "mean"
        if "suma" in normalized or "total" in normalized or "sum" in normalized:
            return "sum"
        if "max" in normalized or "maximo" in normalized or "máximo" in normalized:
            return "max"
        if "min" in normalized or "minimo" in normalized or "mínimo" in normalized:
            return "min"
        if "conteo" in normalized or "count" in normalized or "cuantas" in normalized or "cuantos" in normalized:
            return "count"
        if intent == "ranking":
            return "max"
        return "mean"

    @staticmethod
    def _detect_order(normalized: str) -> Optional[str]:
        if "bottom" in normalized or "menor" in normalized or "menores" in normalized:
            return "asc"
        if "top" in normalized or "mayor" in normalized or "mayores" in normalized:
            return "desc"
        return None

    @staticmethod
    def _extract_limit(normalized: str) -> Optional[int]:
        match = re.search(r"\b(?:top|bottom)\s+(\d+)", normalized)
        if match:
            return int(match.group(1))
        match = re.search(r"\b(?:cuales|que)\s+son\s+las?\s+(\d+)\b", normalized)
        if match:
            return int(match.group(1))
        match = re.search(r"\b(\d+)\s+\w+\s+con\s+(?:mayor|mayores|menor|menores)\b", normalized)
        if match:
            return int(match.group(1))
        return None

    def _extract_time_range(self, question: str, normalized: str) -> QueryTimeRange:
        explicit_weeks = re.findall(r"\bL\d+W\b", question.upper())
        if explicit_weeks:
            return QueryTimeRange(mode="point" if len(explicit_weeks) == 1 else "range", weeks=explicit_weeks)

        if "esta semana" in normalized or "ultima semana" in normalized:
            return QueryTimeRange(mode="point", weeks=["L0W"])
        if "semana pasada" in normalized:
            return QueryTimeRange(mode="point", weeks=["L1W"])

        range_match = re.search(r"ultimas?\s+(\d+)\s+seman", normalized)
        if range_match:
            return QueryTimeRange(mode="range", weeks=self._weeks_window(int(range_match.group(1))))

        return QueryTimeRange(mode="all", weeks=[])

    @staticmethod
    def _weeks_window(number_of_weeks: int) -> list[str]:
        upper_bound = max(number_of_weeks, 0)
        return [f"L{week}W" for week in range(upper_bound, -1, -1)]

    @staticmethod
    def _clean_phrase(value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value or "").strip(" ,.?")
        cleaned = re.sub(r"^(de|del|la|las|los|el)\s+", "", cleaned, flags=re.IGNORECASE)
        return cleaned.strip()

    def _extract_metric_from_ranking(self, question: str) -> Optional[str]:
        patterns = [
            r"(?:top|bottom)\s+\d+\s+.+?\s+por\s+(.+?)(?:\s+en\s+L\d+W|\s+esta\s+semana|\s+ultimas?\s+\d+\s+semanas?|\?|$)",
            r"(?:cuales|que)\s+son\s+las?\s+\d+\s+.+?\s+con\s+(?:mayor|mayores|menor|menores)\s+(.+?)(?:\s+esta\s+semana|\s+en\s+L\d+W|\s+ultimas?\s+\d+\s+semanas?|\?|$)",
            r"\d+\s+.+?\s+con\s+(?:mayor|mayores|menor|menores)\s+(.+?)(?:\s+esta\s+semana|\s+en\s+L\d+W|\s+ultimas?\s+\d+\s+semanas?|\?|$)",
        ]
        for pattern in patterns:
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if match:
                return _normalize_metric_alias(self._clean_phrase(match.group(1)))
        return None

    def _extract_ranking_dimension(self, question: str) -> Optional[str]:
        patterns = [
            r"(?:top|bottom)\s+\d+\s+(.+?)\s+por\s+",
            r"(?:cuales|que)\s+son\s+las?\s+\d+\s+(.+?)\s+con\s+(?:mayor|mayores|menor|menores)\s+",
            r"\d+\s+(.+?)\s+con\s+(?:mayor|mayores|menor|menores)\s+",
        ]
        for pattern in patterns:
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if match:
                return self._clean_phrase(match.group(1))
        return None

    @staticmethod
    def _looks_like_ranking_query(normalized: str) -> bool:
        padded = f" {normalized} "
        if "top" in normalized or "bottom" in normalized or "ranking" in normalized:
            return True
        if not any(token in padded for token in (" mayor ", " mayores ", " menor ", " menores ")):
            return False
        return bool(re.search(r"\b(?:cuales|que)\s+son\s+las?\s+\d+\b", normalized)) or bool(
            re.search(r"\b\d+\s+\w+\s+con\s+(?:mayor|mayores|menor|menores)\b", normalized)
        )

    @staticmethod
    def _looks_like_inference_query(normalized: str) -> bool:
        padded = f" {normalized} "
        mentions_growth = any(token in padded for token in (" crecen ", " crecimiento ", " mas crecen "))
        mentions_explanation = any(
            token in padded
            for token in (" podria explicar ", " podria explicar el crecimiento ", " que podria explicar ")
        )
        mentions_orders = any(token in padded for token in (" ordenes ", " orders ", " order "))
        return mentions_growth and mentions_explanation and mentions_orders

    def _extract_aggregation_metric(self, question: str, normalized: str) -> Optional[str]:
        patterns = [
            r"(?:promedio|average|mean)\s+de\s+(.+?)(?:\s+por\s+|\s+en\s+|\?|$)",
            r"(?:suma|total|sum)\s+de\s+(.+?)(?:\s+por\s+|\s+en\s+|\?|$)",
            r"(?:max|maximo|máximo)\s+de\s+(.+?)(?:\s+por\s+|\s+en\s+|\?|$)",
            r"(?:min|minimo|mínimo)\s+de\s+(.+?)(?:\s+por\s+|\s+en\s+|\?|$)",
        ]
        for pattern in patterns:
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if match:
                return _normalize_metric_alias(self._clean_phrase(match.group(1)))

        if normalized.startswith("cual es ") or normalized.startswith("que es "):
            trailing = re.sub(r"^(cual es|que es)\s+", "", question, flags=re.IGNORECASE)
            return _normalize_metric_alias(self._clean_phrase(trailing))
        return None

    def _extract_aggregation_dimensions(self, question: str) -> list[str]:
        match = re.search(r"\spor\s+(.+?)(?:\s+en\s+|\?|$)", question, flags=re.IGNORECASE)
        if not match:
            return []
        dimension_text = self._clean_phrase(match.group(1))
        return [dimension_text] if dimension_text else []

    def _extract_phrase_after_keyword(self, question: str, keywords: list[str]) -> Optional[str]:
        for keyword in keywords:
            pattern = rf"{keyword}\s+(.+?)(?:\s+entre\s+|\s+en\s+|\s+ultimas?\s+\d+\s+semanas?|\?|$)"
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if match:
                return _normalize_metric_alias(self._clean_phrase(match.group(1)))
        return None

    def _extract_metric_after_connector(self, question: str, keywords: list[str]) -> Optional[str]:
        for keyword in keywords:
            pattern = rf"{keyword}\s+(.+?)(?:\s+en\s+|\s+ultimas?\s+\d+\s+semanas?|\?|$)"
            match = re.search(pattern, question, flags=re.IGNORECASE)
            if match:
                return _normalize_metric_alias(self._clean_phrase(match.group(1)))
        return None

    def _extract_comparison_values(self, question: str) -> list[str]:
        match = re.search(r"\sentre\s+(.+?)\s+y\s+(.+?)(?:\s+en\s+|\?|$)", question, flags=re.IGNORECASE)
        if not match:
            return []
        return [self._clean_comparison_value(match.group(1)), self._clean_comparison_value(match.group(2))]

    def _extract_metrics_from_correlation(self, question: str) -> list[str]:
        match = re.search(r"\sentre\s+(.+?)(?:\s+y\s+(.+?))?(?:\s+en\s+|\?|$)", question, flags=re.IGNORECASE)
        if not match:
            return []
        metrics = [self._clean_phrase(value) for value in match.groups() if value]
        generic_terms = {"metricas", "métricas", "metrics", "indicadores"}
        cleaned_metrics = [metric for metric in metrics if metric]
        if len(cleaned_metrics) == 1 and _strip_accents(cleaned_metrics[0]).lower() in generic_terms:
            return []
        return cleaned_metrics

    def _extract_multi_metric_dimension(self, question: str) -> Optional[str]:
        normalized_question = re.sub(r"^[^a-z0-9]+", "", _strip_accents(question).lower())
        if re.search(r"^(?:que|cuales)\s+zonas\s+tienen\s+", normalized_question, flags=re.IGNORECASE):
            return "zonas"
        match = re.search(r"^(.+?)\s+con\s+", question, flags=re.IGNORECASE)
        if match:
            return self._clean_phrase(match.group(1))
        return None

    def _extract_metric_conditions(self, question: str) -> list[MetricCondition]:
        conditions: list[MetricCondition] = []
        for qualifier, metric_text in re.findall(
            r"\b(alto|alta|high|bajo|baja|low)\s+(.+?)(?=\s+pero\s+|\s+y\s+|$)",
            question,
            flags=re.IGNORECASE,
        ):
            normalized_qualifier = _strip_accents(qualifier).lower()
            mapped_qualifier = "high" if normalized_qualifier in {"alto", "alta", "high"} else "low"
            conditions.append(
                MetricCondition(metric=_normalize_metric_alias(self._clean_phrase(metric_text)), qualifier=mapped_qualifier)
            )
        return conditions

    def _extract_generic_filters(
        self,
        question: str,
        normalized: str,
        drop_comparison_values: Optional[list[str]] = None,
    ) -> list[QueryFilter]:
        filters: list[QueryFilter] = []
        drop_values = {_strip_accents(value).lower() for value in (drop_comparison_values or [])}

        for match in re.finditer(
            r"\ben\s+(.+?)(?=\s+(?:L\d+W|ultimas?\s+\d+\s+semanas?|últimas?\s+\d+\s+semanas?|y|pero)|\?|$)",
            question,
            flags=re.IGNORECASE,
        ):
            raw_value = self._clean_phrase(match.group(1))
            normalized_value = _strip_accents(raw_value).lower()
            if (
                not raw_value
                or normalized_value in drop_values
                or normalized_value in {"la", "las", "el", "los"}
                or re.fullmatch(r"L\d+W", raw_value.upper())
            ):
                continue
            filters.append(QueryFilter(field=None, operator="eq", value=raw_value))

        if "en bogota" in normalized and not any(_strip_accents(str(item.value)).lower() == "bogota" for item in filters):
            filters.append(QueryFilter(field=None, operator="eq", value="Bogotá"))
        return filters

    @staticmethod
    def _clean_comparison_value(value: str) -> str:
        cleaned = QueryParserService._clean_phrase(value)
        cleaned = re.sub(r"^(?:tipo\s+de\s+zona|tipos\s+de\s+zona|zona|zonas)\s+", "", cleaned, flags=re.IGNORECASE)
        return cleaned.strip()

    @staticmethod
    def _prepare_inference_question_for_filters(question: str) -> str:
        sanitized = re.sub(r"\bcrecen\s+en\s+(?:ordenes|órdenes|orders?)\b", "crecen", question, flags=re.IGNORECASE)
        sanitized = re.sub(r"\bcrecimiento\s+en\s+(?:ordenes|órdenes|orders?)\b", "crecimiento", sanitized, flags=re.IGNORECASE)
        return sanitized
