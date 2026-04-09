"""Semantic catalog service for tabular datasets and dictionaries."""

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from langchain_core.documents import Document

DOCS_ROOT = Path(os.getenv("DOWNLOAD_DIR", "./docs"))
METADATA_ROOT = Path(os.getenv("METADATA_DIR", "./metadata"))
TABULAR_EXTENSIONS = {"csv", "xlsx"}
RESERVED_METRIC_COLUMNS = {"metricas", "metrica", "metric", "metrics"}
METRIC_AGGREGATION_ALIASES = {
    "sum": "sum",
    "suma": "sum",
    "total": "sum",
    "avg": "mean",
    "average": "mean",
    "mean": "mean",
    "promedio": "mean",
    "count": "count",
    "conteo": "count",
    "min": "min",
    "max": "max",
}


def _slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    ascii_value = "".join(char for char in normalized if not unicodedata.combining(char))
    ascii_value = ascii_value.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_value).strip("_").lower()
    return slug or "dataset"


def _to_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


class SemanticCatalogService:
    """Build, persist and load dataset dictionaries for tabular assets."""

    def __init__(
        self,
        collection_name: str,
        docs_root: Optional[Path] = None,
        metadata_root: Optional[Path] = None,
    ) -> None:
        self.collection_name = (collection_name or "").strip()
        if not self.collection_name:
            raise ValueError("collection_name es requerido para SemanticCatalogService.")
        self.docs_root = Path(docs_root or DOCS_ROOT)
        self.metadata_root = Path(metadata_root or METADATA_ROOT)

    @staticmethod
    def is_tabular_file(file_path: Path) -> bool:
        return file_path.suffix.lower().lstrip(".") in TABULAR_EXTENSIONS

    @staticmethod
    def detect_reserved_metric_column(columns: list[str]) -> Optional[str]:
        for column in columns:
            normalized = _slugify(column)
            if normalized in RESERVED_METRIC_COLUMNS:
                return column
        return None

    @classmethod
    def normalize_runtime_dataframe(cls, dataframe: pd.DataFrame) -> pd.DataFrame:
        cleaned, _ = cls.extract_metric_definitions(dataframe)
        return cleaned.fillna("")

    def get_collection_metadata_path(self) -> Path:
        return self.metadata_root / self.collection_name

    def get_dataset_metadata_path(self, dataset_id: str) -> Path:
        return self.get_collection_metadata_path() / f"{dataset_id}.json"

    def build_asset_id(self, file_path: Path) -> str:
        extension = file_path.suffix.lower().lstrip(".") or "file"
        return f"asset__{_slugify(self.collection_name)}__{_slugify(file_path.stem)}_{extension}"

    def build_dataset_id(self, file_path: Path, sheet_name: Optional[str] = None) -> str:
        base = f"{_slugify(self.collection_name)}__{_slugify(file_path.stem)}"
        if sheet_name:
            return f"{base}__{_slugify(sheet_name)}"
        return base

    def build_dictionary_id(self, dataset_id: str) -> str:
        return f"dict__{dataset_id}"

    def load_collection_catalog(self) -> dict[str, dict[str, Any]]:
        metadata_dir = self.get_collection_metadata_path()
        if not metadata_dir.exists():
            return {}

        catalog: dict[str, dict[str, Any]] = {}
        for metadata_file in sorted(metadata_dir.glob("*.json")):
            try:
                payload = json.loads(metadata_file.read_text(encoding="utf-8"))
            except Exception:
                continue

            dataset = payload.get("dataset") or {}
            dataset_id = str(dataset.get("dataset_id") or "").strip()
            if dataset_id:
                catalog[dataset_id] = payload
        return catalog

    def load_dataset_payload(self, dataset_id: str) -> Optional[dict[str, Any]]:
        path = self.get_dataset_metadata_path(dataset_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def save_dataset_payload(self, payload: dict[str, Any]) -> Path:
        dataset = payload.get("dataset") or {}
        dataset_id = str(dataset.get("dataset_id") or "").strip()
        if not dataset_id:
            raise ValueError("dataset_id es requerido para guardar metadata.")

        metadata_dir = self.get_collection_metadata_path()
        metadata_dir.mkdir(parents=True, exist_ok=True)
        path = self.get_dataset_metadata_path(dataset_id)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def delete_dataset_payload(self, dataset_id: str) -> None:
        self.get_dataset_metadata_path(dataset_id).unlink(missing_ok=True)

    def rebuild_from_files(self, file_paths: list[Path]) -> dict[str, dict[str, Any]]:
        """Legacy helper that infers payloads for every tabular file in a collection."""
        built_catalog: dict[str, dict[str, Any]] = {}
        active_dataset_ids: set[str] = set()

        for file_path in sorted(file_paths, key=lambda item: item.name.lower()):
            if not self.is_tabular_file(file_path):
                continue

            if file_path.suffix.lower() == ".csv":
                dataframe = pd.read_csv(file_path)
                payload = self.create_dataset_payload(file_path=file_path, dataframe=dataframe)
                dataset_id = payload["dataset"]["dataset_id"]
                active_dataset_ids.add(dataset_id)
                built_catalog[dataset_id] = payload
                self.save_dataset_payload(payload)
                continue

            workbook = pd.read_excel(file_path, sheet_name=None)
            for sheet_name, dataframe in workbook.items():
                payload = self.create_dataset_payload(
                    file_path=file_path,
                    dataframe=dataframe,
                    sheet_name=sheet_name,
                )
                dataset_id = payload["dataset"]["dataset_id"]
                active_dataset_ids.add(dataset_id)
                built_catalog[dataset_id] = payload
                self.save_dataset_payload(payload)

        for metadata_file in self.get_collection_metadata_path().glob("*.json"):
            if metadata_file.stem not in active_dataset_ids:
                metadata_file.unlink(missing_ok=True)

        return built_catalog

    def create_dataset_payload(
        self,
        file_path: Path,
        dataframe: pd.DataFrame,
        sheet_name: Optional[str] = None,
        dataset_description: Optional[str] = None,
        grain: Optional[str] = None,
        existing_payload: Optional[dict[str, Any]] = None,
        dictionary_override: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        existing_payload = existing_payload or {}
        existing_dataset = existing_payload.get("dataset") or {}
        existing_dictionary = existing_payload.get("dictionary") or {}

        cleaned_dataframe, migrated_metrics = self.extract_metric_definitions(dataframe)
        dataset_id = self.build_dataset_id(file_path, sheet_name)
        asset_id = self.build_asset_id(file_path)
        file_type = file_path.suffix.lower().lstrip(".")

        inferred_columns = self.infer_columns(cleaned_dataframe)
        merged_columns = self.merge_columns(
            inferred_columns,
            existing_dictionary.get("columns") or [],
            (dictionary_override or {}).get("columns") or [],
        )

        default_metrics = self.generate_default_metrics(merged_columns)
        merged_metrics = self.merge_metrics(
            default_metrics,
            migrated_metrics,
            existing_dictionary.get("metrics") or [],
            (dictionary_override or {}).get("metrics") or [],
            valid_columns={column["column_id"] for column in merged_columns},
        )

        dimension_columns = [
            column["column_id"] for column in merged_columns if column.get("role") == "dimension"
        ]
        dataset_payload = {
            "dataset_id": dataset_id,
            "dictionary_id": self.build_dictionary_id(dataset_id),
            "asset_id": asset_id,
            "collection_id": _slugify(self.collection_name),
            "file_name": file_path.name,
            "sheet_name": sheet_name,
            "file_type": file_type,
            "storage_path": str(file_path),
            "pandas_key": dataset_id,
            "description": dataset_description
            or existing_dataset.get("description")
            or self.build_dataset_description(file_path, sheet_name),
            "grain": grain or existing_dataset.get("grain") or "una fila por registro",
            "primary_dimensions": existing_dataset.get("primary_dimensions") or dimension_columns[:3],
        }

        dictionary_payload = {
            "dictionary_id": self.build_dictionary_id(dataset_id),
            "dataset_id": dataset_id,
            "columns": merged_columns,
            "metrics": merged_metrics,
        }

        return {"dataset": dataset_payload, "dictionary": dictionary_payload}

    def build_documents_for_asset(self, file_path: Path) -> list[Document]:
        if not self.is_tabular_file(file_path):
            return []

        catalog = self.load_collection_catalog()
        documents: list[Document] = []

        for payload in catalog.values():
            dataset = payload.get("dataset") or {}
            dictionary = payload.get("dictionary") or {}
            if dataset.get("file_name") != file_path.name:
                continue

            metadata = {
                "source_file": file_path.name,
                "source_path": str(file_path),
                "chunk_type": "dataset_dictionary",
                "knowledge_type": "dataset_dictionary",
                "dataset_id": dataset.get("dataset_id"),
                "dictionary_id": dataset.get("dictionary_id"),
                "asset_id": dataset.get("asset_id"),
                "sheet_name": dataset.get("sheet_name"),
                "column_ids": [column.get("column_id") for column in dictionary.get("columns") or []],
                "metric_ids": [metric.get("metric_id") for metric in dictionary.get("metrics") or []],
            }
            documents.append(Document(page_content=self.build_semantic_text(payload), metadata=metadata))

        return documents

    def build_semantic_text(self, payload: dict[str, Any]) -> str:
        dataset = payload.get("dataset") or {}
        dictionary = payload.get("dictionary") or {}
        column_lines = []
        for column in dictionary.get("columns") or []:
            aliases = ", ".join(column.get("aliases") or []) or "sin alias"
            examples = ", ".join(column.get("examples") or []) or "sin ejemplos"
            column_lines.append(
                f"- {column['column_id']} ({column['role']}, {column['data_type']}): "
                f"{column['description']}. Alias: {aliases}. Ejemplos: {examples}."
            )

        metric_lines = []
        for metric in dictionary.get("metrics") or []:
            aliases = ", ".join(metric.get("aliases") or []) or "sin alias"
            metric_lines.append(
                f"- {metric['metric_id']}: {metric['description']}. "
                f"Aggregation: {metric['aggregation']}. Source column: {metric['source_column']}. "
                f"Alias: {aliases}."
            )

        return (
            f"Tipo: dataset_dictionary\n"
            f"Dataset ID: {dataset.get('dataset_id')}\n"
            f"Dictionary ID: {dictionary.get('dictionary_id')}\n"
            f"Asset ID: {dataset.get('asset_id')}\n"
            f"Archivo: {dataset.get('file_name')}\n"
            f"Hoja: {dataset.get('sheet_name') or 'N/A'}\n"
            f"Descripcion: {dataset.get('description')}\n"
            f"Grano: {dataset.get('grain')}\n\n"
            f"Columnas:\n"
            f"{chr(10).join(column_lines) if column_lines else '- Sin columnas registradas.'}\n\n"
            f"Metricas:\n"
            f"{chr(10).join(metric_lines) if metric_lines else '- Sin metricas registradas.'}\n\n"
            f"Regla:\n"
            f"Los calculos numericos se resuelven en pandas. "
            f"Este documento solo describe el significado del dataset."
        )

    @classmethod
    def extract_metric_definitions(cls, dataframe: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
        metric_column = cls.detect_reserved_metric_column([str(column) for column in dataframe.columns])
        if not metric_column:
            return dataframe.copy(), []

        metric_values = [value for value in dataframe[metric_column].dropna().tolist() if str(value).strip()]
        if not metric_values:
            return dataframe.copy(), []

        migrated_metrics: list[dict[str, Any]] = []
        parsing_failures: list[Any] = []

        for raw_value in metric_values:
            try:
                for metric in cls.parse_metric_payload(raw_value):
                    if metric:
                        migrated_metrics.append(metric)
            except ValueError:
                parsing_failures.append(raw_value)

        if parsing_failures or not migrated_metrics:
            return dataframe.copy(), []

        cleaned_dataframe = dataframe.drop(columns=[metric_column]).copy()

        return cleaned_dataframe, migrated_metrics

    @classmethod
    def parse_metric_payload(cls, raw_value: Any) -> list[dict[str, Any]]:
        text_value = raw_value if isinstance(raw_value, (dict, list)) else str(raw_value).strip()
        if not text_value:
            return []

        try:
            parsed_value = text_value if isinstance(text_value, (dict, list)) else json.loads(text_value)
        except json.JSONDecodeError:
            parsed_value = cls._parse_metric_expression(str(text_value))

        payloads = parsed_value if isinstance(parsed_value, list) else [parsed_value]
        metrics: list[dict[str, Any]] = []
        for payload in payloads:
            metric = cls.normalize_metric_definition(payload)
            if metric:
                metrics.append(metric)
        return metrics

    @classmethod
    def normalize_metric_definition(cls, payload: Any) -> Optional[dict[str, Any]]:
        if not isinstance(payload, dict):
            return None

        metric_id = str(payload.get("metric_id") or payload.get("id") or payload.get("name") or "").strip()
        label = str(payload.get("label") or payload.get("name") or metric_id or "").strip()
        aggregation = str(
            payload.get("aggregation")
            or payload.get("formula", {}).get("aggregation")
            or payload.get("operation")
            or ""
        ).strip()
        source_column = str(
            payload.get("source_column")
            or payload.get("column")
            or payload.get("formula", {}).get("source_column")
            or payload.get("base_column")
            or ""
        ).strip()

        aggregation = METRIC_AGGREGATION_ALIASES.get(aggregation.lower(), aggregation.lower())
        if not metric_id:
            metric_id = _slugify(label)

        if not metric_id or not aggregation or not source_column:
            raise ValueError("Cada metrica migrada debe definir metric_id, aggregation y source_column.")

        return {
            "metric_id": _slugify(metric_id),
            "label": label or metric_id,
            "description": str(payload.get("description") or "").strip()
            or f"{aggregation} de la columna {source_column}",
            "aggregation": aggregation,
            "source_column": source_column,
            "output_type": str(payload.get("output_type") or "float"),
            "format": str(payload.get("format") or "number"),
            "aliases": _to_list(payload.get("aliases")),
        }

    @classmethod
    def infer_columns(cls, dataframe: pd.DataFrame) -> list[dict[str, Any]]:
        columns: list[dict[str, Any]] = []

        for column_name in dataframe.columns:
            series = dataframe[column_name]
            data_type = cls.infer_dtype(series)
            role = "measure" if pd.api.types.is_numeric_dtype(series) else "dimension"
            columns.append(
                {
                    "column_id": str(column_name),
                    "data_type": data_type,
                    "role": role,
                    "description": f"Columna '{column_name}' del dataset",
                    "aliases": [],
                }
            )

        return columns

    @staticmethod
    def infer_dtype(series: pd.Series) -> str:
        if pd.api.types.is_integer_dtype(series):
            return "int"
        if pd.api.types.is_float_dtype(series):
            return "float"
        if pd.api.types.is_bool_dtype(series):
            return "bool"
        if pd.api.types.is_datetime64_any_dtype(series):
            return "datetime"
        return "string"

    @classmethod
    def generate_default_metrics(cls, columns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        metrics: list[dict[str, Any]] = []

        for column in columns:
            if column.get("role") != "measure":
                continue

            column_id = str(column["column_id"])
            base_slug = _slugify(column_id)
            total_suffix = "totales" if base_slug.endswith("s") else "total"
            metrics.append(
                {
                    "metric_id": f"{base_slug}_{total_suffix}",
                    "label": f"{column_id} totales",
                    "description": f"Suma de la columna {column_id}",
                    "aggregation": "sum",
                    "source_column": column_id,
                    "output_type": column.get("data_type") or "float",
                    "format": "number",
                    "aliases": [f"total {column_id}", f"suma de {column_id}"],
                }
            )
            metrics.append(
                {
                    "metric_id": f"{base_slug}_promedio",
                    "label": f"{column_id} promedio",
                    "description": f"Promedio de la columna {column_id}",
                    "aggregation": "mean",
                    "source_column": column_id,
                    "output_type": column.get("data_type") or "float",
                    "format": "number",
                    "aliases": [f"promedio de {column_id}", f"media de {column_id}"],
                }
            )

        return metrics

    @classmethod
    def merge_columns(cls, *column_groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        merged_map: dict[str, dict[str, Any]] = {}
        for group in column_groups:
            for column in group:
                column_id = str(column.get("column_id") or "").strip()
                if not column_id:
                    continue
                existing = merged_map.get(column_id, {})
                merged_map[column_id] = {
                    "column_id": column_id,
                    "data_type": column.get("data_type") or existing.get("data_type") or "string",
                    "role": column.get("role") or existing.get("role") or "dimension",
                    "description": column.get("description") or existing.get("description") or "",
                    "aliases": _to_list(column.get("aliases")) or existing.get("aliases") or [],
                    "examples": _to_list(column.get("examples")) or existing.get("examples") or [],
                }
        return list(merged_map.values())

    @classmethod
    def merge_metrics(
        cls,
        *metric_groups: list[dict[str, Any]],
        valid_columns: set[str],
    ) -> list[dict[str, Any]]:
        merged_map: dict[str, dict[str, Any]] = {}

        for metric_group in metric_groups:
            for metric in metric_group:
                metric_id = str(metric.get("metric_id") or "").strip()
                source_column = str(metric.get("source_column") or "").strip()
                if not metric_id or not source_column or source_column not in valid_columns:
                    continue

                merged_map[_slugify(metric_id)] = {
                    "metric_id": _slugify(metric_id),
                    "label": str(metric.get("label") or metric_id),
                    "description": str(metric.get("description") or f"{metric.get('aggregation')} de {source_column}"),
                    "aggregation": METRIC_AGGREGATION_ALIASES.get(
                        str(metric.get("aggregation") or "").lower(),
                        str(metric.get("aggregation") or "").lower(),
                    ),
                    "source_column": source_column,
                    "output_type": str(metric.get("output_type") or "float"),
                    "format": str(metric.get("format") or "number"),
                    "aliases": _to_list(metric.get("aliases")),
                }
        return list(merged_map.values())

    @staticmethod
    def build_dataset_description(file_path: Path, sheet_name: Optional[str]) -> str:
        if sheet_name:
            return f"Dataset tabular derivado de la hoja '{sheet_name}' del archivo {file_path.name}"
        return f"Dataset tabular derivado del archivo {file_path.name}"

    @staticmethod
    def _parse_metric_expression(text: str) -> dict[str, Any]:
        value = str(text or "").strip()
        pattern = re.compile(
            r"(?P<metric>[A-Za-z0-9_ ]+)\s*=\s*(?P<aggregation>suma|sum|promedio|mean|average|count|conteo|min|max)\s+de\s+(?P<column>[A-Za-z0-9_ ]+)",
            flags=re.IGNORECASE,
        )
        match = pattern.search(value)
        if not match:
            raise ValueError("La columna de metricas debe contener JSON valido o expresiones tipo 'm = suma de x'.")

        metric_id = _slugify(match.group("metric"))
        aggregation = METRIC_AGGREGATION_ALIASES.get(match.group("aggregation").lower(), match.group("aggregation").lower())
        source_column = match.group("column").strip()
        return {
            "metric_id": metric_id,
            "label": match.group("metric").strip(),
            "description": f"{aggregation} de {source_column}",
            "aggregation": aggregation,
            "source_column": source_column,
            "output_type": "float",
            "format": "number",
            "aliases": [],
        }
