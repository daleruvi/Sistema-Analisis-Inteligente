"""Parse dictionary sheets and map them to selected datasets."""

import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from app.services.semantic_catalog_service import SemanticCatalogService


FIELD_SYNONYMS = {
    "column_field": {"column", "column_name", "field", "columna", "nombre_columna"},
    "type_field": {"type", "data_type", "datatype", "tipo"},
    "description_field": {
        "description",
        "description_inferred",
        "descripcion",
        "meaning",
        "definition",
        "definicion",
    },
    "examples_field": {"examples", "example", "ejemplo", "ejemplos", "sample"},
    "metric_field": {"metric", "metrics", "metrica", "metricas"},
}


def _normalize_name(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or ""))
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    lowered = normalized.lower().strip()
    lowered = re.sub(r"[^a-z0-9]+", "_", lowered)
    return lowered.strip("_")


class DictionaryMappingService:
    """Read a dictionary sheet, generate semantic JSON and map it to datasets."""

    def __init__(self, collection_name: str) -> None:
        self.catalog_service = SemanticCatalogService(collection_name=collection_name)

    def inspect_dictionary_sheet(self, file_path: Path, sheet_name: str) -> dict[str, Any]:
        dataframe = self._load_sheet(file_path, sheet_name)
        structure = self._detect_structure(dataframe)
        preview = self._build_preview(dataframe, structure)
        return {
            "preview": preview,
            "total_rows": int(len(dataframe)),
            "columns_detected": [str(column) for column in dataframe.columns],
            "suggested_structure": structure,
        }

    def generate_metadata_for_datasets(
        self,
        file_path: Path,
        dictionary_sheet: str,
        datasets: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        parsed_dictionary = self.parse_dictionary_sheet(file_path, dictionary_sheet)
        workbook = self._load_workbook(file_path)
        results: list[dict[str, Any]] = []

        for dataset_state in datasets:
            dataset_id = str(dataset_state.get("dataset_id") or "")
            sheet_name = dataset_state.get("sheet_name")
            dataframe = workbook[sheet_name] if sheet_name else pd.read_csv(file_path)
            dataframe = SemanticCatalogService.normalize_runtime_dataframe(dataframe)
            result = self.generate_dataset_dictionary(
                dataset_id=dataset_id,
                dataset_columns=[str(column) for column in dataframe.columns],
                parsed_dictionary=parsed_dictionary,
            )
            results.append(result)

        return results

    def parse_dictionary_sheet(self, file_path: Path, sheet_name: str) -> dict[str, Any]:
        dataframe = self._load_sheet(file_path, sheet_name).fillna("")
        structure = self._detect_structure(dataframe)
        column_field = structure.get("column_field")
        if not column_field:
            raise ValueError("No se pudo detectar la columna principal del diccionario.")

        parsed_columns: list[dict[str, Any]] = []
        parsed_metrics: list[dict[str, Any]] = []
        metric_catalog: list[dict[str, str]] = []

        for _, row in dataframe.iterrows():
            raw_column_name = str(row.get(column_field, "")).strip()
            if not raw_column_name:
                continue

            normalized_column_name = _normalize_name(raw_column_name)
            role = self._infer_role(
                raw_type=row.get(structure.get("type_field") or "", ""),
                raw_column_name=raw_column_name,
            )
            description = str(row.get(structure.get("description_field") or "", "")).strip()
            examples = self._parse_examples(row.get(structure.get("examples_field") or "", ""))

            if normalized_column_name in {"metric", "metrics", "metrica", "metricas"}:
                for example in examples:
                    metric_id = _normalize_name(example)
                    if metric_id:
                        metric_catalog.append({"metric_id": metric_id, "label": example})

            parsed_columns.append(
                {
                    "column_id": raw_column_name,
                    "data_type": self._normalize_dtype(row.get(structure.get("type_field") or "", "")),
                    "role": role,
                    "description": description or f"Columna '{raw_column_name}' del diccionario",
                    "aliases": [raw_column_name],
                    "examples": examples,
                }
            )

            metric_field = structure.get("metric_field")
            raw_metric_name = str(row.get(metric_field or "", "")).strip() if metric_field else ""
            if raw_metric_name:
                parsed_metrics.append(
                    {
                        "metric_id": _normalize_name(raw_metric_name),
                        "label": raw_metric_name,
                        "description": "Metrica detectada desde la hoja diccionario",
                        "aggregation": "sum" if role == "measure" else "count",
                        "source_column": raw_column_name,
                        "output_type": self._normalize_dtype(row.get(structure.get("type_field") or "", "")),
                        "format": "number",
                        "aliases": [],
                    }
                )

        return {
            "columns": parsed_columns,
            "metrics": parsed_metrics,
            "metric_catalog": metric_catalog,
            "source_rows": len(parsed_columns),
            "structure": structure,
        }

    def generate_dataset_dictionary(
        self,
        dataset_id: str,
        dataset_columns: list[str],
        parsed_dictionary: dict[str, Any],
    ) -> dict[str, Any]:
        matched_columns: list[str] = []
        unmatched_columns: list[str] = []
        warnings: list[str] = []
        mapped_columns: list[dict[str, Any]] = []
        mapped_metrics: list[dict[str, Any]] = []

        dataset_lookup = {_normalize_name(column): str(column) for column in dataset_columns}
        dataset_semantic_lookup: dict[str, list[str]] = {}
        for column in dataset_columns:
            semantic_key = self._semantic_column_key(column)
            dataset_semantic_lookup.setdefault(semantic_key, []).append(str(column))
        matched_dataset_columns: set[str] = set()

        for column in parsed_dictionary.get("columns") or []:
            source_name = str(column.get("column_id") or "").strip()
            matched_dataset_column, matching_warning = self._match_dataset_column(
                source_name=source_name,
                dataset_lookup=dataset_lookup,
                dataset_semantic_lookup=dataset_semantic_lookup,
            )
            if matching_warning:
                warnings.append(matching_warning)
            if not matched_dataset_column:
                unmatched_columns.append(source_name)
                warnings.append(f"El diccionario define {source_name} pero no existe en el dataset.")
                continue

            matched_columns.append(matched_dataset_column)
            matched_dataset_columns.add(matched_dataset_column)
            mapped_columns.append(
                {
                    "column_id": matched_dataset_column,
                    "data_type": column.get("data_type") or "string",
                    "role": column.get("role") or "dimension",
                    "description": column.get("description") or "",
                    "aliases": list(
                        {
                            alias
                            for alias in (column.get("aliases") or []) + [source_name]
                            if str(alias).strip()
                        }
                    ),
                    "examples": column.get("examples") or [],
                }
            )

        for dataset_column in dataset_columns:
            if dataset_column not in matched_dataset_columns:
                warnings.append(f"El dataset contiene {dataset_column} sin definicion en el diccionario.")

        metric_ids: list[str] = []
        for metric in parsed_dictionary.get("metrics") or []:
            source_column = str(metric.get("source_column") or "").strip()
            matched_dataset_column, matching_warning = self._match_dataset_column(
                source_name=source_column,
                dataset_lookup=dataset_lookup,
                dataset_semantic_lookup=dataset_semantic_lookup,
            )
            if matching_warning:
                warnings.append(matching_warning)
            if not matched_dataset_column:
                warnings.append(
                    f"La metrica {metric.get('metric_id')} no pudo mapearse porque {source_column} no existe en el dataset."
                )
                continue

            mapped_metrics.append(
                {
                    "metric_id": _normalize_name(metric.get("metric_id") or metric.get("label")),
                    "label": metric.get("label") or metric.get("metric_id"),
                    "description": metric.get("description") or "",
                    "aggregation": metric.get("aggregation") or "sum",
                    "source_column": matched_dataset_column,
                    "output_type": metric.get("output_type") or "float",
                    "format": metric.get("format") or "number",
                    "aliases": metric.get("aliases") or [],
                }
            )
            metric_ids.append(_normalize_name(metric.get("metric_id") or metric.get("label")))

        for metric in parsed_dictionary.get("metric_catalog") or []:
            metric_id = _normalize_name(metric.get("metric_id") or metric.get("label"))
            if metric_id and metric_id not in metric_ids:
                metric_ids.append(metric_id)

        if parsed_dictionary.get("metric_catalog"):
            warnings.append(
                "Se detecto un catalogo de metricas en la fila METRIC. "
                "Se conserva como semantica del dataset, pero requiere una formula declarativa adicional "
                "para ejecutarse automaticamente en pandas."
            )

        dictionary = {
            "dictionary_id": self.catalog_service.build_dictionary_id(dataset_id),
            "dataset_id": dataset_id,
            "columns": mapped_columns,
            "metrics": mapped_metrics,
        }

        return {
            "dataset_id": dataset_id,
            "matched_columns": matched_columns,
            "unmatched_columns": unmatched_columns,
            "metrics_detected": metric_ids,
            "warnings": warnings,
            "dictionary": dictionary,
        }

    def _load_sheet(self, file_path: Path, sheet_name: str) -> pd.DataFrame:
        workbook = self._load_workbook(file_path)
        if sheet_name not in workbook:
            raise ValueError(f"La hoja '{sheet_name}' no existe en el archivo {file_path.name}.")
        return workbook[sheet_name]

    @staticmethod
    def _load_workbook(file_path: Path) -> dict[str, pd.DataFrame]:
        if file_path.suffix.lower() != ".xlsx":
            raise ValueError("La seleccion de hoja diccionario solo aplica para archivos XLSX.")
        return pd.read_excel(file_path, sheet_name=None)

    def _detect_structure(self, dataframe: pd.DataFrame) -> dict[str, Any]:
        headers = [str(column) for column in dataframe.columns]
        structure: dict[str, Any] = {}
        for field_name, candidates in FIELD_SYNONYMS.items():
            for header in headers:
                normalized_header = _normalize_name(header)
                normalized_candidates = {_normalize_name(candidate) for candidate in candidates}
                if normalized_header in normalized_candidates or any(
                    normalized_header.startswith(candidate) for candidate in normalized_candidates
                ):
                    structure[field_name] = header
                    break

        if "column_field" not in structure and headers:
            structure["column_field"] = headers[0]

        return structure

    def _build_preview(self, dataframe: pd.DataFrame, structure: dict[str, Any]) -> list[dict[str, Any]]:
        preview: list[dict[str, Any]] = []
        for _, row in dataframe.fillna("").iterrows():
            preview.append(
                {
                    "column_name": str(row.get(structure.get("column_field") or "", "")).strip(),
                    "type": str(row.get(structure.get("type_field") or "", "")).strip(),
                    "description": str(row.get(structure.get("description_field") or "", "")).strip(),
                    "examples": str(row.get(structure.get("examples_field") or "", "")).strip(),
                    "metric": str(row.get(structure.get("metric_field") or "", "")).strip(),
                }
            )
        return preview

    @staticmethod
    def _parse_examples(raw_examples: Any) -> list[str]:
        text = str(raw_examples or "").strip()
        if not text:
            return []
        return [item.strip() for item in re.split(r"[;,|]", text) if item.strip()]

    @staticmethod
    def _semantic_column_key(value: Any) -> str:
        normalized = _normalize_name(value)
        match = re.match(r"^(l\d+w)(?:_|$)", normalized)
        if match:
            return match.group(1)
        return normalized

    def _match_dataset_column(
        self,
        source_name: str,
        dataset_lookup: dict[str, str],
        dataset_semantic_lookup: dict[str, list[str]],
    ) -> tuple[Optional[str], Optional[str]]:
        normalized_source = _normalize_name(source_name)
        exact_match = dataset_lookup.get(normalized_source)
        if exact_match:
            return exact_match, None

        semantic_key = self._semantic_column_key(source_name)
        semantic_matches = dataset_semantic_lookup.get(semantic_key) or []
        if not semantic_matches:
            return None, None

        if len(semantic_matches) == 1:
            matched_column = semantic_matches[0]
            if _normalize_name(matched_column) != normalized_source:
                return (
                    matched_column,
                    f"El diccionario define {source_name} y se mapeo semanticamente a {matched_column} por la clave base {semantic_key.upper()}.",
                )
            return matched_column, None

        ranked_matches = sorted(semantic_matches, key=lambda item: (len(_normalize_name(item)), _normalize_name(item)))
        matched_column = ranked_matches[0]
        return (
            matched_column,
            f"El diccionario define {source_name} y coincide con multiples columnas del dataset ({', '.join(semantic_matches)}). "
            f"Se usara {matched_column} por la clave base {semantic_key.upper()}.",
        )

    @staticmethod
    def _normalize_dtype(raw_type: Any) -> str:
        value = _normalize_name(raw_type)
        if value in {"int", "integer"}:
            return "int"
        if value in {"float", "double", "decimal", "number", "numeric"}:
            return "float"
        if value in {"date", "datetime", "timestamp"}:
            return "datetime"
        if value in {"bool", "boolean"}:
            return "bool"
        return "string"

    @staticmethod
    def _infer_role(raw_type: Any, raw_column_name: str) -> str:
        normalized_type = _normalize_name(raw_type)
        normalized_name = _normalize_name(raw_column_name)
        if normalized_name in {"metric", "metrics", "metrica", "metricas"}:
            return "semantic"
        if normalized_type in {"int", "integer", "float", "double", "decimal", "number", "numeric"}:
            return "measure"
        return "dimension"
