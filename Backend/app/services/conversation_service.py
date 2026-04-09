"""Minimal in-memory conversational memory for follow-up analytical questions."""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from typing import Any, Optional


def _normalize_text(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    lowered = normalized.lower().strip()
    lowered = re.sub(r"\s+", " ", lowered)
    return lowered


class ConversationStore:
    """Store a lightweight in-memory history keyed by conversation_id."""

    _conversations: dict[str, list[dict[str, Any]]] = {}

    def get(self, conversation_id: Optional[str]) -> list[dict[str, Any]]:
        if not conversation_id:
            return []
        return list(self._conversations.get(conversation_id, []))

    def save(self, conversation_id: Optional[str], message: dict[str, Any]) -> None:
        if not conversation_id:
            return
        self._conversations.setdefault(conversation_id, []).append(message)

    def clear(self, conversation_id: Optional[str] = None) -> None:
        if conversation_id:
            self._conversations.pop(conversation_id, None)
            return
        self._conversations.clear()

    def resolve_context(self, question: str, conversation_state: list[dict[str, Any]]) -> str:
        if not question or not conversation_state:
            return question

        last_entry = self._last_relevant_entry(conversation_state)
        if not last_entry:
            return question

        normalized = _normalize_text(question)
        parsed_query = last_entry.get("parsed_query") or {}
        entities = list(last_entry.get("result", {}).get("entities") or [])
        metric = self._primary_metric(last_entry)

        if self._is_compare_previous_followup(normalized) and metric and len(entities) >= 2:
            return self._build_comparison_followup(question, parsed_query, metric, entities[:2])

        if self._is_time_only_followup(normalized):
            rebuilt = self._rebuild_question_from_context(parsed_query, last_entry, override_time=self._time_override(normalized))
            return rebuilt or question

        resolved = question
        if "esa zona" in normalized and entities:
            resolved = re.sub(r"esa zona", entities[0], resolved, flags=re.IGNORECASE)
        if "la anterior" in normalized and len(entities) >= 2:
            resolved = re.sub(r"la anterior", entities[1], resolved, flags=re.IGNORECASE)
        if "comparala" in normalized and metric and len(entities) >= 2:
            return self._build_comparison_followup(question, parsed_query, metric, entities[:2])
        return resolved

    @staticmethod
    def _last_relevant_entry(conversation_state: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
        for entry in reversed(conversation_state):
            if entry.get("parsed_query") or entry.get("result", {}).get("entities"):
                return entry
        return conversation_state[-1] if conversation_state else None

    @staticmethod
    def _primary_metric(entry: dict[str, Any]) -> Optional[str]:
        parsed_query = entry.get("parsed_query") or {}
        metrics = parsed_query.get("metrics") or []
        if metrics:
            return str(metrics[0])
        used_metrics = entry.get("result", {}).get("used_metrics") or []
        return str(used_metrics[0]) if used_metrics else None

    @staticmethod
    def _is_compare_previous_followup(normalized: str) -> bool:
        return "comparala" in normalized and "anterior" in normalized

    @staticmethod
    def _is_time_only_followup(normalized: str) -> bool:
        return normalized.startswith("y ") and any(
            token in normalized for token in ("ultima semana", "ultimas semanas", "esta semana", "l0w", "l1w")
        )

    @staticmethod
    def _time_override(normalized: str) -> Optional[str]:
        if "esta semana" in normalized or "ultima semana" in normalized:
            return "L0W"
        explicit = re.search(r"\bL\d+W\b", normalized.upper())
        if explicit:
            return explicit.group(0).upper()
        return None

    def _build_comparison_followup(
        self,
        question: str,
        parsed_query: dict[str, Any],
        metric: str,
        entities: list[str],
    ) -> str:
        base_filters = self._render_filters(parsed_query, skip_values=set(entities))
        time_clause = self._render_time_clause(parsed_query, override_time=self._time_override(_normalize_text(question)))
        parts = [f"Compara {metric} entre {entities[0]} y {entities[1]}"]
        if base_filters:
            parts.append(base_filters)
        if time_clause:
            parts.append(time_clause)
        return " ".join(parts).strip()

    def _rebuild_question_from_context(
        self,
        parsed_query: dict[str, Any],
        entry: dict[str, Any],
        override_time: Optional[str] = None,
    ) -> Optional[str]:
        if not parsed_query:
            return None

        intent = parsed_query.get("intent")
        metrics = parsed_query.get("metrics") or entry.get("result", {}).get("used_metrics") or []
        metric = metrics[0] if metrics else None
        filters_clause = self._render_filters(parsed_query)
        time_clause = self._render_time_clause(parsed_query, override_time=override_time)

        if intent == "ranking" and metric:
            limit = parsed_query.get("limit") or 5
            dimension = (parsed_query.get("dimensions") or ["zonas"])[0]
            parts = [f"Top {limit} {dimension} por {metric}"]
        elif intent == "comparison" and metric:
            comparison_values = parsed_query.get("comparison_values") or []
            if len(comparison_values) < 2:
                return None
            parts = [f"Compara {metric} entre {comparison_values[0]} y {comparison_values[1]}"]
        elif intent == "trend" and metric:
            parts = [f"Tendencia de {metric}"]
        elif intent == "aggregation" and metric:
            aggregation = str(parsed_query.get("aggregation") or "mean")
            aggregation_label = {
                "sum": "Suma",
                "mean": "Promedio",
                "max": "Max",
                "min": "Min",
                "count": "Conteo",
            }.get(aggregation, "Promedio")
            parts = [f"{aggregation_label} de {metric}"]
        elif intent == "multi_metric":
            conditions = parsed_query.get("metric_conditions") or []
            phrases = []
            for condition in conditions:
                qualifier = str(condition.get("qualifier") or "")
                label = "alto" if qualifier == "high" else "bajo" if qualifier == "low" else qualifier
                phrases.append(f"{label} {condition.get('metric')}".strip())
            dimension = (parsed_query.get("dimensions") or ["zonas"])[0]
            if not phrases:
                return None
            parts = [f"{dimension} con {' pero '.join(phrases)}"]
        else:
            return None

        if filters_clause:
            parts.append(filters_clause)
        if time_clause:
            parts.append(time_clause)
        return " ".join(parts).strip()

    @staticmethod
    def _render_filters(parsed_query: dict[str, Any], skip_values: Optional[set[str]] = None) -> str:
        values = []
        skipped = {str(value) for value in (skip_values or set())}
        for filter_item in parsed_query.get("filters") or []:
            value = str(filter_item.get("value") or "").strip()
            if value and value not in skipped:
                values.append(value)
        if not values:
            return ""
        return "en " + " y ".join(values)

    @staticmethod
    def _render_time_clause(parsed_query: dict[str, Any], override_time: Optional[str] = None) -> str:
        if override_time:
            return f"en {override_time}"

        time_range = parsed_query.get("time_range") or {}
        weeks = time_range.get("weeks") or []
        mode = time_range.get("mode")
        if mode == "point" and weeks:
            return f"en {weeks[0]}"
        return ""

    @staticmethod
    def extract_entities_from_result_preview(result_preview: Optional[str]) -> list[str]:
        text = str(result_preview or "").strip()
        if not text or "," not in text:
            return []
        try:
            reader = csv.reader(io.StringIO(text))
            rows = list(reader)
        except Exception:
            return []
        if len(rows) < 2 or not rows[0]:
            return []
        first_column = rows[0][0]
        if first_column.upper() == "WEEK":
            return []
        entities = []
        for row in rows[1:]:
            if row and row[0] and row[0] not in entities:
                entities.append(row[0])
        return entities[:5]
